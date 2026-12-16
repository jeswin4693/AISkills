"""Slice AS, task 3: a run as a kept, polled and resumable row (`Builder.task_runs`, docs/runner.md).

The loop and its rules are tested in test_runner_loop.py and test_runner_actions.py. Here: that a run starts only from an approved plan that is still intact, with the person's consent and
the repository the plan was made for; that a pause waits as long as it takes and a stale click cannot move it; that a resume is refused (and the run stays paused) when the plan was reopened
or the folder moved; that a lost run is retried from its saved steps; and that a run belongs to one person. The model is scripted; the plan is made, answered and approved through the API.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect, select, update
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_conductor import SMALL, q, reading
from test_plan_api import TASK, root  # noqa: F401  (root is a pytest fixture: a small repository)

from skillforge.ai.service import AIService
from skillforge.builder import BadRequest, SessionNotFound, WrongState
from skillforge.builder.task_runs import MAX_MODEL_CAP, MIN_MODEL_CAP, default_cap
from skillforge.conductor.actions import Action
from skillforge.conductor.models import GapAsked, RuleSelection, TaskReading
from skillforge.conductor.runner import CHANGE_LINES, MAX_STEPS, NOT_RUN, Ending, RunState
from skillforge.db import Database, ModelCall, PlanSession, TaskRun
from skillforge.providers import ProviderError

PLAN_READING = reading(
    summary="Add a JSON option.", stated=[q("Add a --json option", "Add a --json option to parse_config")], named_targets=["parse_config"],
    gaps=[GapAsked(question="What should the JSON look like?", why="Without it the output cannot be tested.", blocking=True, kind="other", about="")],
)
NEW_UTIL = "def parse_config(path, as_json=False):\n    return open(path).read()\n\n\ndef helper():\n    return 1\n"
PAIRS = [(a, b) for a in range(1, 7) for b in range(a, 7)]  # 21 different ranges of the 6 lines of src/util.py: a model that keeps reading something new


def act(action: str, path: str = "", first: int = 0, last: int = 0, text: str = "", old: str = "") -> dict:
    return {"action": action, "path": path, "first_line": first, "last_line": last, "old_text": old, "text": text}


def replace(path: str, old: str, new: str) -> dict:
    return act("replace_text", path, text=new, old=old)


def read(path: str = "src/util.py", first: int = 0, last: int = 0) -> dict:
    return act("read_file", path, first, last)


def edit(text: str = NEW_UTIL, path: str = "src/util.py") -> dict:
    return act("propose_edit", path, text=text)


def ask(question: str) -> dict:
    return act("ask", text=question)


def finish(summary: str = "Done.") -> dict:
    return act("finish", text=summary)


class Brain:
    """One scripted model for planning and for the runner: the plan's two questions answer as a plan needs, an Action comes from the script (an item may be an exception to raise)."""

    def __init__(self, *actions) -> None:
        self.actions = list(actions)
        self.prompts: list[str] = []
        self.on_call: dict[int, Callable[[], None]] = {}  # something to do while the model is being asked for call number N (counting from 0): a person pressing Stop, say

    def __call__(self, schema, prompt, system):
        if schema is Action:
            self.prompts.append(prompt)
            hook = self.on_call.get(len(self.prompts) - 1)
            if hook is not None:
                hook()
            assert self.actions, "the script ran out: the run asked for more steps than the test planned"
            return self.actions.pop(0)
        if schema is TaskReading:
            return PLAN_READING
        assert schema is RuleSelection
        return RuleSelection(applicable=[])


def approved(env, **body) -> dict:
    """A kept plan for TASK, its one blocking question answered, and approved: as the page reads it."""
    r = env.client.post("/api/plans", json={"task": TASK, **body})
    assert r.status_code == 201, r.text
    doc = r.json()
    saved = env.client.post(f"/api/plans/{doc['id']}/answers", json={"rev": doc["rev"], "questions": {"0": "A list of names."}, "assumptions": {}})
    assert saved.status_code == 200, saved.text
    done = env.client.post(f"/api/plans/{doc['id']}/approve", json={"rev": saved.json()["rev"]})
    assert done.status_code == 200, done.text
    return done.json()


class Lab:
    def __init__(self, make, root, *actions) -> None:
        self.brain = Brain(*actions)
        self.env = make(self.brain)
        self.root = root
        self.plan = approved(self.env, repo=str(root))
        self.runs = self.env.builder.task_runs

    @property
    def pid(self) -> str:
        return self.plan["id"]

    def start(self, **kw) -> dict:
        kw.setdefault("confirm_contents_sent", True)
        return self.runs.start(self.pid, str(self.root), **kw)

    def row(self, rid: str) -> TaskRun:
        with self.env.db.session() as s:
            return s.get(TaskRun, rid)

    def tree(self) -> dict[str, bytes]:
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()}


def raw_row(**over) -> TaskRun:
    base = dict(
        id=uuid.uuid4().hex, created_at="2026-12-01T00:00:00.000+00:00", updated_at="2026-12-01T00:00:00.000+00:00", user_id="local", plan_id="p" * 32, plan_fingerprint="f" * 64,
        tier=2, task="t", repo_name="repo1", repo_ref="x", status="working", outcome="", rev=0, reading_budget=1000, max_model_tokens=40_000, state={}, pause=None, error="", retryable=False,
    )
    return TaskRun(**{**base, **over})


# ---- the database -----------------------------------------------------------------------------------------------------------------------


def test_a_database_from_before_this_slice_upgrades_and_gets_an_empty_task_runs_table(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    db.migrate("0012")
    with db.engine.connect() as c:
        assert "task_runs" not in inspect(c).get_table_names()
    db.migrate()
    with db.engine.connect() as c:
        assert "task_runs" in inspect(c).get_table_names()
    with db.session() as s:
        assert s.execute(select(TaskRun)).first() is None
    db.close()


# ---- starting -------------------------------------------------------------------------------------------------------------------------------


def test_a_run_starts_only_from_an_approved_plan_whose_record_is_intact(make, root):
    brain = Brain(finish())
    env = make(brain)
    runs = env.builder.task_runs
    r = env.client.post("/api/plans", json={"task": TASK, "repo": str(root)})
    open_plan = r.json()["id"]
    with pytest.raises(WrongState, match="Approve the plan first"):
        runs.start(open_plan, str(root), confirm_contents_sent=True)
    plan = approved(env, repo=str(root))
    with env.db.session() as s:  # the record is changed by hand after the approval
        row = s.get(PlanSession, plan["id"])
        s.execute(update(PlanSession).where(PlanSession.id == plan["id"]).values(plan={**row.plan, "prompt": row.plan["prompt"] + " and delete everything"}))
    with pytest.raises(BadRequest, match="changed after it was approved"):
        runs.start(plan["id"], str(root), confirm_contents_sent=True)
    with pytest.raises(SessionNotFound):
        runs.start("0" * 32, str(root), confirm_contents_sent=True)
    with env.db.session() as s:
        assert s.execute(select(TaskRun)).first() is None and brain.prompts == []  # nothing started, no model asked


def test_a_run_needs_the_consent_a_repository_and_the_same_one_the_plan_was_made_for(make, root, repo):
    lab = Lab(make, root, finish())
    with pytest.raises(BadRequest, match="contents"):
        lab.runs.start(lab.pid, str(root), confirm_contents_sent=False)
    with pytest.raises(BadRequest, match="Give the folder"):
        lab.runs.start(lab.pid, "  ", confirm_contents_sent=True)
    other = repo({"x.py": "x = 1\n"})
    with pytest.raises(BadRequest, match='made for "repo1", not "repo2"'):
        lab.runs.start(lab.pid, str(other), confirm_contents_sent=True)
    with pytest.raises(BadRequest):
        lab.runs.start(lab.pid, "relative/path", confirm_contents_sent=True)
    bare = approved(lab.env)  # a plan made with no repository has nothing to run on
    with pytest.raises(BadRequest, match="without a repository"):
        lab.runs.start(bare["id"], str(root), confirm_contents_sent=True)
    assert lab.brain.prompts == []


def test_the_model_meter_cap_has_a_default_and_bounds(make, root):
    lab = Lab(make, root, finish(), finish(), finish())
    for bad in (MIN_MODEL_CAP - 1, MAX_MODEL_CAP + 1, 0, -5):
        with pytest.raises(BadRequest, match="tokens"):
            lab.start(max_model_tokens=bad)
    # The floor is 120,000: a real run on a 73-file plan cost about 8,000 tokens a call whatever little it read, so the old floor of 40,000 allowed five calls and paused a tier 0 run at its fourth.
    assert default_cap(1) == 120_000 and default_cap(100_000) == 300_000 and default_cap(10_000_000) == MAX_MODEL_CAP
    view = lab.start()
    assert view["meters"]["model"]["cap"] == default_cap(view["meters"]["reading"]["budget"])
    assert lab.start(max_model_tokens=MIN_MODEL_CAP)["meters"]["model"]["cap"] == MIN_MODEL_CAP


def test_the_preview_asks_no_model_and_shows_what_the_run_will_use(make, root):
    lab = Lab(make, root)
    calls = len(lab.env.mock.calls)
    p = lab.runs.preview(lab.pid)
    assert len(lab.env.mock.calls) == calls
    assert p["repo"] == "repo1" and p["reading_budget"] > 0 and p["max_model_tokens"] == default_cap(p["reading_budget"]) and "src/util.py" in p["allowed"] and p["allowed_count"] >= 1
    assert p["limits"]["max_steps"] == MAX_STEPS and p["not_run"] == list(NOT_RUN) and "leaves this computer" in p["sends"] and str(root) not in json.dumps(p)
    with pytest.raises(WrongState):
        lab.runs.preview(lab.env.client.post("/api/plans", json={"task": TASK, "repo": str(root)}).json()["id"])


# ---- a run ----------------------------------------------------------------------------------------------------------------------------------


def test_a_run_goes_to_the_end_and_its_view_holds_the_proposal_the_meters_and_a_verdict_from_code(make, root):
    lab = Lab(make, root, read("src/util.py", 1, 3), edit(), finish("Added the option."))
    before = lab.tree()
    view = lab.start()
    assert (view["status"], view["outcome"], view["repo"], view["tier"]) == ("done", "finished", "repo1", lab.plan["plan"]["tier"]["tier"])
    assert [p["path"] for p in view["proposals"]] == ["src/util.py"] and view["proposals"][0]["diff"].startswith("--- a/src/util.py\n+++ b/src/util.py\n")
    assert [s["action"] for s in view["steps"]] == ["read_file", "propose_edit", "finish"] and all("key" not in s for s in view["steps"])
    assert view["meters"]["reading"]["used"] > 0 and view["meters"]["model"]["basis"] == "estimated" and view["summary"] == "Added the option."
    assert "Nothing was applied" in view["verdict"] and view["not_run"] == list(NOT_RUN) and view["pause"] is None and view["error"] == ""
    assert lab.tree() == before  # the folder is untouched


def test_a_change_by_replacement_is_in_the_view_as_a_diff_and_the_proposed_text_stays_in_the_row(make, root):
    """The full proposed text is kept so the next replacement can build on it; it is never returned (it can be big), only the diff is."""
    lab = Lab(make, root, replace("src/util.py", "return open(path).read()", "return open(path).read().strip()"), finish())
    view = lab.start()
    (proposal,) = view["proposals"]
    assert proposal["path"] == "src/util.py" and (proposal["added"], proposal["removed"]) == (1, 1) and "text" not in proposal and "base" not in proposal and ".strip()" in proposal["diff"]
    assert ".strip()" in lab.row(view["id"]).state["proposals"]["src/util.py"]["text"]
    assert ".strip()" in lab.runs.patch(view["id"])


def test_no_view_holds_the_folders_path_but_the_row_does(make, root):
    lab = Lab(make, root, read("src/util.py", 1, 3), act("list_folder"), finish())
    view = lab.start()
    shown = json.dumps([view, lab.runs.get(view["id"]), lab.runs.list(lab.pid), lab.runs.preview(lab.pid)])
    for where in (str(root), root.as_posix(), str(root).replace("\\", "\\\\")):
        assert where not in shown
    assert lab.row(view["id"]).repo_ref == str(root.resolve())  # a paused run must find its folder again


def test_a_second_start_while_a_run_is_going_or_paused_returns_that_run(make, root):
    lab = Lab(make, root, ask("Which function?"), finish("Fresh run."))
    first = lab.start()
    assert first["status"] == "paused"
    assert lab.start()["id"] == first["id"] and len(lab.runs.list(lab.pid)) == 1
    lab.runs.stop(first["id"], first["rev"])
    second = lab.start()
    assert second["id"] != first["id"] and second["status"] == "done" and len(lab.runs.list(lab.pid)) == 2


def test_a_question_pauses_the_run_and_an_answer_resumes_it(make, root):
    lab = Lab(make, root, ask("Which function?"), finish("Used parse_config."))
    view = lab.start()
    assert view["status"] == "paused" and view["outcome"] == "waiting_question" and view["pause"] == {"kind": "question", "meter": "", "text": "Which function?"}
    with pytest.raises(WrongState):  # a window that did not see the pause cannot move it
        lab.runs.answer(view["id"], view["rev"] + 1, "parse_config")
    for bad in ("   ", "x" * 4_001):
        with pytest.raises(BadRequest):
            lab.runs.answer(view["id"], view["rev"], bad)
    with pytest.raises(WrongState):  # this is a question, not a budget
        lab.runs.proceed(view["id"], view["rev"])
    assert lab.row(view["id"]).status == "paused"
    done = lab.runs.answer(view["id"], view["rev"], "parse_config")
    assert done["status"] == "done" and done["pause"] is None and done["answers"] == [{"at": done["answers"][0]["at"], "question": "Which function?", "answer": "parse_config"}]
    assert "<person_answer>" in lab.brain.prompts[1] and "parse_config" in lab.brain.prompts[1]
    with pytest.raises(WrongState):  # it is not paused any more
        lab.runs.answer(view["id"], done["rev"], "again")


def test_a_pause_that_moved_between_the_check_and_the_hand_over_is_not_resumed_twice(make, root):
    """Two clicks together: both pass the first check, but only one can hand the run back to the background. The hand-over itself checks the state the person saw."""
    lab = Lab(make, root, ask("Which function?"), finish())
    view = lab.start()
    state = RunState.from_json(lab.row(view["id"]).state)
    with pytest.raises(WrongState, match="another window"):
        lab.runs._resume(view["id"], view["rev"] + 1, state, "local", "t")
    assert lab.row(view["id"]).status == "paused" and len(lab.brain.prompts) == 1


def test_every_pause_is_a_new_state_the_person_must_have_seen(make, root):
    """After an answer the run is working (one revision), and the next pause is another: a window that only saw the working state cannot answer the second question."""
    lab = Lab(make, root, ask("First?"), ask("Second?"), finish())
    first = lab.start()
    second = lab.runs.answer(first["id"], first["rev"], "one")
    assert second["status"] == "paused" and second["pause"]["text"] == "Second?" and second["rev"] >= first["rev"] + 2
    with pytest.raises(WrongState, match="another window"):
        lab.runs.answer(first["id"], first["rev"] + 1, "two")  # the revision the run had while it was working


def test_a_budget_at_80_percent_waits_for_the_person_and_stop_keeps_the_proposals(make, root):
    lab = Lab(make, root, edit(), *[read("src/util.py", a, b) for a, b in PAIRS], finish())
    view = lab.start(max_model_tokens=40_000)
    assert (view["status"], view["outcome"], view["pause"]["kind"], view["pause"]["meter"]) == ("paused", "waiting_budget", "budget", "model")
    assert 80 <= view["meters"]["model"]["percent"] < 100
    with pytest.raises(WrongState):  # a budget pause is not answered with words
        lab.runs.answer(view["id"], view["rev"], "go on")
    stopped = lab.runs.stop(view["id"], view["rev"])
    assert (stopped["status"], stopped["outcome"], stopped["pause"]) == ("stopped", "stopped_by_person", None) and [p["path"] for p in stopped["proposals"]] == ["src/util.py"]
    with pytest.raises(WrongState):
        lab.runs.stop(view["id"], stopped["rev"])


def test_continuing_past_80_percent_runs_to_the_limit_and_stops_there_not_beyond(make, root):
    lab = Lab(make, root, edit(), *[read("src/util.py", a, b) for a, b in PAIRS], finish())
    view = lab.start(max_model_tokens=40_000)
    done = lab.runs.proceed(view["id"], view["rev"])
    assert (done["status"], done["outcome"]) == ("stopped", "stopped_budget") and done["meters"]["model"]["percent"] >= 100 and len(done["proposals"]) == 1
    assert "budget" in done["verdict"]


# ---- a pause that cannot be resumed -------------------------------------------------------------------------------------------------------


def test_resume_is_refused_in_words_when_the_plan_was_reopened_and_the_run_stays_paused(make, root):
    lab = Lab(make, root, ask("Which function?"), finish())
    view = lab.start()
    assert lab.env.client.post(f"/api/plans/{lab.pid}/reopen").status_code == 200
    with pytest.raises(WrongState, match="approved"):
        lab.runs.answer(view["id"], view["rev"], "parse_config")
    assert lab.row(view["id"]).status == "paused" and len(lab.brain.prompts) == 1


def test_resume_is_refused_when_the_folder_has_moved_and_the_run_stays_paused(make, root):
    lab = Lab(make, root, ask("Which function?"), finish())
    view = lab.start()
    root.rename(root.with_name("moved-away"))
    with pytest.raises(BadRequest, match="Not a directory"):
        lab.runs.answer(view["id"], view["rev"], "parse_config")
    assert lab.row(view["id"]).status == "paused"
    root.with_name("moved-away").rename(root)
    assert lab.runs.answer(view["id"], view["rev"], "parse_config")["status"] == "done"  # put back, it goes on


def test_resume_is_refused_when_the_folder_is_another_repository_now(make, root, repo):
    lab = Lab(make, root, ask("Which function?"), finish())
    view = lab.start()
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == view["id"]).values(repo_ref=str(repo({"x.py": "x = 1\n"}))))
    with pytest.raises(BadRequest, match="made for"):
        lab.runs.answer(view["id"], view["rev"], "parse_config")


# ---- failing and retrying ---------------------------------------------------------------------------------------------------------------


def test_a_model_that_cannot_answer_fails_the_run_retryably_and_a_retry_continues_from_the_saved_steps(make, root):
    lab = Lab(make, root, read("src/util.py", 1, 1), read("src/util.py", 1, 2), ProviderError("The key was refused.", kind="auth"))
    view = lab.start()
    assert (view["status"], view["retryable"], len(view["steps"])) == ("failed", True, 2) and "key was refused" in view["error"]
    lab.brain.actions += [read("src/util.py", 1, 3), finish("Done after the retry.")]
    done = lab.runs.retry(view["id"])
    assert done["status"] == "done" and done["error"] == "" and len(done["steps"]) == 4
    assert "Step 1" in lab.brain.prompts[3] and "Step 2" in lab.brain.prompts[3] and len(lab.brain.prompts) == 5  # the two earlier steps were not asked for again
    with pytest.raises(WrongState):
        lab.runs.retry(view["id"])


def test_a_refusal_of_the_model_is_not_retryable(make, root):
    lab = Lab(make, root, read("src/util.py", 1, 1), ProviderError("The request was refused.", kind="refused"))
    view = lab.start()
    assert (view["status"], view["retryable"]) == ("failed", False)


def test_a_server_restart_fails_a_working_run_retryably_and_a_retry_goes_on(make, root):
    lab = Lab(make, root, ask("Which function?"), finish("Went on."))
    view = lab.start()
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == view["id"]).values(status="working", pause=None))  # as if the server stopped in the middle of a step
    assert lab.env.db.recover_interrupted() >= 1
    failed = lab.runs.get(view["id"])
    assert (failed["status"], failed["retryable"]) == ("failed", True) and "server stopped" in failed["error"]
    assert lab.runs.retry(view["id"])["status"] == "done"


def test_a_retry_is_refused_while_the_plan_is_not_approved(make, root):
    lab = Lab(make, root, read("src/util.py", 1, 1), ProviderError("down", kind="auth"))
    view = lab.start()
    lab.env.client.post(f"/api/plans/{lab.pid}/reopen")
    with pytest.raises(WrongState, match="approved"):
        lab.runs.retry(view["id"])
    assert lab.runs.get(view["id"])["status"] == "failed"


# ---- the independent review's findings (slice AS) -------------------------------------------------------------------------------------------


def reapprove(lab: Lab, answer: str) -> None:
    """Reopen the plan, change its blocking answer and approve it again: a different approval of the same request."""
    c = lab.env.client
    assert c.post(f"/api/plans/{lab.pid}/reopen").status_code == 200
    view = c.get(f"/api/plans/{lab.pid}").json()
    saved = c.post(f"/api/plans/{lab.pid}/answers", json={"rev": view["rev"], "questions": {"0": answer}, "assumptions": {}})
    assert saved.status_code == 200, saved.text
    assert c.post(f"/api/plans/{lab.pid}/approve", json={"rev": saved.json()["rev"]}).status_code == 200


def test_a_paused_run_does_not_go_on_under_a_different_approval_and_can_still_be_stopped(make, root):
    """Found by the independent review: reopening stopped a waiting run only until the plan was approved again, and then it went on with the new text."""
    lab = Lab(make, root, ask("Which function?"), finish())
    view = lab.start()
    reapprove(lab, "A different answer, approved later.")
    with pytest.raises(WrongState, match="approved again"):
        lab.runs.answer(view["id"], view["rev"], "parse_config")
    assert lab.row(view["id"]).status == "paused" and len(lab.brain.prompts) == 1  # the model was not asked
    with pytest.raises(WrongState, match="earlier approval"):
        lab.start()  # the waiting run is not handed out as if it belonged to this approval
    assert lab.runs.stop(view["id"], view["rev"])["outcome"] == "stopped_by_person"
    assert lab.start()["status"] == "done"  # and with it out of the way a run of the new approval starts


# ---- slice AT: stop a run that is working, and the size of the change -------------------------------------------------------------------------


def as_if_working(lab: Lab, rid: str, **more) -> None:
    """Put a run into the state a background job would have it in (the inline job runner finishes before a test can look)."""
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == rid).values(status="working", pause=None, **more))


def test_a_run_that_is_working_can_be_asked_to_stop_and_says_it_is_stopping(make, root):
    lab = Lab(make, root, ask("Which function?"), finish())
    view = lab.start()
    as_if_working(lab, view["id"])
    asked = lab.runs.stop(view["id"], view["rev"])
    assert (asked["status"], asked["stopping"]) == ("working", True) and lab.row(view["id"]).stop_requested is True
    assert lab.runs.stop(view["id"], view["rev"])["stopping"] is True  # asking twice changes nothing


def test_the_job_that_finds_the_stop_flag_ends_the_run_without_asking_the_model(make, root):
    lab = Lab(make, root, ask("Which function?"), finish())
    view = lab.start()
    as_if_working(lab, view["id"], stop_requested=True)
    asked_before = len(lab.brain.prompts)
    lab.runs._execute(view["id"])
    done = lab.runs.get(view["id"])
    assert (done["status"], done["outcome"], done["stopping"]) == ("stopped", "stopped_by_person", False) and "You stopped the run" in done["verdict"]
    assert len(lab.brain.prompts) == asked_before and lab.row(view["id"]).stop_requested is False


def test_a_stop_that_comes_while_the_model_is_answering_ends_the_run_and_keeps_the_earlier_proposals(make, root):
    lab = Lab(make, root, replace("src/util.py", "return open(path).read()", "return open(path).read().strip()"), read("src/util.py", 1, 2), finish())

    def press_stop() -> None:
        with lab.env.db.session() as s:
            s.execute(update(TaskRun).where(TaskRun.status == "working").values(stop_requested=True))

    lab.brain.on_call[1] = press_stop  # while the second action is being asked for
    view = lab.start()
    assert (view["status"], view["outcome"], view["step_count"], view["proposed"]) == ("stopped", "stopped_by_person", 1, 1)
    assert len(lab.brain.prompts) == 2  # the model was not asked a third time, and its second answer was not carried out


def test_a_stop_that_arrives_just_as_the_run_pauses_wins_over_the_pause(make, root):
    lab = Lab(make, root, ask("Which function?"), finish())
    view = lab.start()
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == view["id"]).values(status="working", stop_requested=True))
    state = RunState.from_json(lab.row(view["id"]).state)
    lab.runs._settle(view["id"], state, Ending("paused", "waiting_question", {"kind": "question", "meter": "", "text": "Which function?"}))
    done = lab.runs.get(view["id"])
    assert (done["status"], done["outcome"], done["pause"], done["stopping"]) == ("stopped", "stopped_by_person", None, False)


def test_a_stop_of_a_run_that_has_ended_or_is_not_yours_is_refused(make, root):
    lab = Lab(make, root, finish())
    view = lab.start()
    with pytest.raises(WrongState, match="nothing to stop"):
        lab.runs.stop(view["id"], view["rev"])
    with pytest.raises(SessionNotFound):
        lab.runs.stop(view["id"], view["rev"], user="c" * 32)


def test_a_restart_clears_a_stop_that_was_asked_and_a_retry_goes_on(make, root):
    lab = Lab(make, root, ask("Which function?"), finish("Went on after the retry."))
    view = lab.start()
    as_if_working(lab, view["id"], stop_requested=True)
    assert lab.env.db.recover_interrupted() >= 1
    failed = lab.runs.get(view["id"])
    assert (failed["status"], failed["stopping"]) == ("failed", False) and lab.row(view["id"]).stop_requested is False
    assert lab.runs.retry(view["id"])["status"] == "done"  # the stop that was asked before the restart did not silently cancel the retry


def test_a_stop_that_finds_the_run_already_paused_stops_it_and_is_not_lost(make, root):
    """Found by the review: stop() read 'working', the run paused before its update, the update matched no row and the call returned as if the stop had been taken."""
    lab = Lab(make, root, ask("Which function?"), finish())
    view = lab.start()  # paused
    real, looks = lab.runs._row, {"n": 0}

    def a_moment_too_early(s, rid, user):
        looks["n"] += 1
        row = real(s, rid, user)
        return SimpleNamespace(status="working") if looks["n"] == 1 else row  # the first look sees the run still working

    lab.runs._row = a_moment_too_early
    stopped = lab.runs.stop(view["id"], view["rev"])
    assert (stopped["status"], stopped["outcome"], stopped["pause"]) == ("stopped", "stopped_by_person", None)


def test_the_background_job_enforces_the_stored_limit_on_changed_lines(make, root):
    """Found by the review: nothing proved the job gave the loop the limit; with it dropped the page would show 'x of 40 lines' while nothing was limited."""
    lab = Lab(make, root, ask("Which function?"), replace("src/util.py", "return open(path).read()", "return open(path).read().strip()"), finish("never reached"))
    view = lab.start()
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == view["id"]).values(max_changed_lines=2))
    done = lab.runs.answer(view["id"], view["rev"], "parse_config")
    assert (done["status"], done["pause"]["meter"], done["meters"]["change"]) == ("paused", "change", {"used": 2, "cap": 2, "percent": 100})
    assert len(lab.brain.actions) == 1  # the run did not go on to the last action


def test_a_retry_never_inherits_a_stop_that_was_asked_before(make, root):
    """Every real path to a retry has already cleared the flag (the failure itself, a restart), so this is the guard for a stale one: a retry that inherited it would cancel itself at once."""
    lab = Lab(make, root, read("src/util.py", 1, 1), ProviderError("down", kind="auth"), finish("Went on."))
    failed = lab.start()
    assert failed["status"] == "failed"
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == failed["id"]).values(stop_requested=True))
    assert lab.runs.retry(failed["id"])["status"] == "done"


def test_a_working_run_cannot_be_deleted_and_the_words_say_to_stop_it_first(make, root):
    lab = Lab(make, root, finish())
    with lab.env.db.session() as s:
        s.add(raw_row(id="b" * 32, status="working"))
    with pytest.raises(WrongState, match="Stop it first"):
        lab.runs.delete("b" * 32)


def test_a_run_starts_with_the_changed_lines_limit_of_its_plans_tier(make, root):
    lab = Lab(make, root, finish())
    view = lab.start()
    assert view["meters"]["change"] == {"used": 0, "cap": CHANGE_LINES[view["tier"]], "percent": 0} and lab.row(view["id"]).max_changed_lines == CHANGE_LINES[view["tier"]]
    assert lab.runs.preview(lab.pid)["max_changed_lines"] == CHANGE_LINES[view["tier"]]


def test_a_run_made_before_the_limit_existed_uses_its_tiers_default(make, root):
    lab = Lab(make, root)
    with lab.env.db.session() as s:
        s.add(raw_row(id="d" * 32, status="done", tier=1, max_changed_lines=0, state=RunState().as_json()))
    assert lab.runs.get("d" * 32)["meters"]["change"]["cap"] == CHANGE_LINES[1] == 150


def test_continuing_past_the_size_of_the_change_is_allowed_once_like_the_other_meters(make, root):
    lab = Lab(make, root, ask("Which function?"), finish("Went on."))
    view = lab.start()
    with lab.env.db.session() as s:  # the pause a change at 80% of its limit would have made
        s.execute(update(TaskRun).where(TaskRun.id == view["id"]).values(pause={"kind": "budget", "meter": "change", "text": "The change is 80% of what the plan's tier allows."}))
    done = lab.runs.proceed(view["id"], view["rev"])
    assert done["status"] == "done" and "change" in RunState.from_json(lab.row(view["id"]).state).acked


def test_the_database_gets_the_stop_flag_and_the_limit_on_upgrade(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'u.db').as_posix()}")
    db.migrate("0013")
    with db.engine.connect() as c:
        assert not {"stop_requested", "max_changed_lines"} & {col["name"] for col in inspect(c).get_columns("task_runs")}
    db.migrate()
    with db.engine.connect() as c:
        assert {"stop_requested", "max_changed_lines"} <= {col["name"] for col in inspect(c).get_columns("task_runs")}
    with db.session() as s:
        s.add(raw_row())
    with db.session() as s:
        row = s.execute(select(TaskRun)).scalars().first()
        assert (row.stop_requested, row.max_changed_lines) == (False, 0)
    db.close()


def test_a_failed_run_cannot_be_retried_while_another_run_of_the_plan_is_live(make, root):
    """Found by the independent review: a retry could bring a second live run of one plan, which the design forbids."""
    lab = Lab(make, root, read("src/util.py", 1, 1), ProviderError("down", kind="auth"), ask("Which function?"))
    failed = lab.start()
    assert failed["status"] == "failed"
    live = lab.start()
    assert live["status"] == "paused" and live["id"] != failed["id"]
    with pytest.raises(WrongState, match="already going or waiting"):
        lab.runs.retry(failed["id"])
    assert lab.runs.get(failed["id"])["status"] == "failed"


def test_a_run_whose_saved_record_is_damaged_does_not_start_again_from_nothing(make, root):
    """Found by the independent review: a damaged record used to be read as an empty one, so a resume began again with both meters at zero and said nothing."""
    lab = Lab(make, root, ask("Which function?"), read("src/util.py", 1, 1), ProviderError("down", kind="auth"), finish())
    paused = lab.start()
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == paused["id"]).values(state={"steps": "damaged"}))
    with pytest.raises(WrongState, match="damaged"):
        lab.runs.answer(paused["id"], paused["rev"], "parse_config")
    assert lab.row(paused["id"]).status == "paused" and len(lab.brain.prompts) == 1  # the model was not asked
    lab.runs.stop(paused["id"], paused["rev"])
    lab.runs.delete(paused["id"])  # a person can still end it and remove it
    failed = lab.start()
    assert failed["status"] == "failed"
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == failed["id"]).values(state={"proposals": 3}))
    with pytest.raises(WrongState, match="damaged"):
        lab.runs.retry(failed["id"])


# ---- the record -----------------------------------------------------------------------------------------------------------------------------


def test_the_patch_is_the_proposals_as_a_diff_and_a_run_with_no_edit_has_none(make, root):
    lab = Lab(make, root, edit(), finish(), finish())
    with_edit = lab.start()
    text = lab.runs.patch(with_edit["id"])
    assert text.startswith("diff --git a/src/util.py b/src/util.py\n--- a/src/util.py\n+++ b/src/util.py\n") and "+def parse_config(path, as_json=False):" in text
    without = lab.start()
    with pytest.raises(BadRequest, match="no edit"):
        lab.runs.patch(without["id"])


def test_a_run_can_be_deleted_unless_it_is_working_and_a_deleted_plan_leaves_its_run_whole(make, root):
    lab = Lab(make, root, finish("First."), finish("Second."))
    first = lab.start()
    assert lab.env.client.delete(f"/api/plans/{lab.pid}").status_code == 200
    assert lab.runs.get(first["id"])["summary"] == "First." and lab.runs.list()[0]["plan_id"] == lab.pid
    lab.runs.delete(first["id"])
    with pytest.raises(SessionNotFound):
        lab.runs.get(first["id"])
    with lab.env.db.session() as s:
        s.add(raw_row(id="a" * 32, status="working"))
    with pytest.raises(WrongState, match="still going"):
        lab.runs.delete("a" * 32)


def test_the_list_is_short_newest_first_and_for_one_plan(make, root):
    lab = Lab(make, root, finish("one"), finish("two"))
    a, b = lab.start(), lab.start()
    listed = lab.runs.list(lab.pid)
    assert [r["id"] for r in listed] == [b["id"], a["id"]] and all("steps" not in r and "proposals" not in r for r in listed)
    assert listed[0]["proposed"] == 0 and listed[0]["step_count"] == 1 and lab.runs.list("1" * 32) == []


def test_the_model_calls_are_recorded_under_the_conduct_task(make, root):
    lab = Lab(make, root, read("src/util.py", 1, 2), finish())
    lab.env.builder.provider_factory = lambda: AIService.single(lab.env.mock)  # the real service, so each call writes a usage row
    lab.start()
    with lab.env.db.session() as s:
        tasks = [row.task for row in s.execute(select(ModelCall)).scalars()]
    assert tasks.count("conduct") == 2


# ---- whose it is, and what it counts toward -----------------------------------------------------------------------------------------------


def test_another_persons_run_is_no_such_run_and_so_is_a_plan_that_is_not_theirs(make, root):
    lab = Lab(make, root, finish())
    view = lab.start()
    stranger = "c" * 32
    with pytest.raises(SessionNotFound):
        lab.runs.get(view["id"], user=stranger)
    with pytest.raises(SessionNotFound):
        lab.runs.patch(view["id"], user=stranger)
    with pytest.raises(SessionNotFound):
        lab.runs.delete(view["id"], user=stranger)
    with pytest.raises(SessionNotFound):
        lab.runs.start(lab.pid, str(root), confirm_contents_sent=True, user=stranger)
    assert lab.runs.list(user=stranger) == [] and lab.runs.get(view["id"])["id"] == view["id"]


def test_working_for_counts_a_working_run_and_not_a_paused_one(make, root):
    lab = Lab(make, root)
    assert lab.env.builder.working_for("local") == 0
    with lab.env.db.session() as s:
        s.add(raw_row(status="paused"))
        s.add(raw_row(status="done"))
    assert lab.env.builder.working_for("local") == 0
    with lab.env.db.session() as s:
        s.add(raw_row(status="working"))
    assert lab.env.builder.working_for("local") == 1 and lab.env.builder.working_for("d" * 32) == 0
