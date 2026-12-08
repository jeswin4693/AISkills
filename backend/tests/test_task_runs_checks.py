"""Slice AW, task 4: a run carries a check plan, and checks happen inside it (`builder/task_runs.py`, `builder/loop_checker.py`, docs/check-loop.md).

Here: what Start refuses before any row is made (consent, a test command the project does not offer, a sandbox that is not ready, packages that would be sent); that the plan the person made is
KEPT in the row and the background job builds its checker from the row, never from memory; that a run without checks is exactly what it was; that the same test failing twice ends the row; that a
pause or a restart between two checks keeps the count and the names; that a check which cannot be made is said in words and does not end the run; and that the options a page shows ask no
model, use no sandbox and name no path. The model is scripted and so is the sandbox (a real one is tried in the last tasks).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import inspect, select, text, update
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import OK, FakeRunner, unittest_run
from test_plan_api import leaks, root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_task_checks import FOLDERS, SAVED, ScriptedInstaller, to_install
from test_task_runs import Lab, act, ask, edit, finish, raw_row, replace

from skillforge.builder import BadRequest, SessionNotFound
from skillforge.builder.check_request import SENDS_PACKAGES
from skillforge.builder.loop_checker import CONFIRM_OUTPUT, SENDS_OUTPUT, make_checker, plan_view, read_plan
from skillforge.builder.task_runs import TaskRuns
from skillforge.conductor import check_copy
from skillforge.conductor.checks import TEST_LABELS
from skillforge.conductor.loop_check import ANSWER_MAX, MAX_CHECKS, OUTPUT_TO_MODEL, CheckNotRun
from skillforge.conductor.runner import NOT_RUN, STOPPED_SAME_TEST, RunState
from skillforge.db import Database, TaskRun
from skillforge.sandbox import SandboxUnavailable

CHECK =act("check_change")
SECOND = replace("src/util.py", "return 1", "return 2")  # a different change from `edit()`'s, so the model may check again
FAIL = "tests.test_util.T.test_add"
ON = {"tests": "none", "folder": "", "install": False, "confirm_packages_sent": False, "confirm_test_output_sent": True}


class Down(FakeRunner):
    def status(self):
        return False, "Docker is not running."


def thrash() -> FakeRunner:
    """A scripted sandbox whose unittest runs alternate: the run before a change is clean and the run after it fails `FAIL`, check after check."""
    count = [0]

    def respond(image, folder, argv, limits):
        if "unittest" not in argv:
            return OK
        count[0] += 1
        return unittest_run() if count[0] % 2 == 1 else unittest_run(FAIL)

    return FakeRunner(respond)


class Loop(Lab):
    """A run of the small repository whose builder has a scripted sandbox and a scripted package installer."""

    def __init__(self, make, root, runner=None, *actions, installer=None) -> None:
        self.runner = runner or FakeRunner()
        self.installer = installer or ScriptedInstaller()
        super().__init__(lambda brain: make(brain, check_runner=self.runner, installer=self.installer), root, *actions)

    def go(self, **over) -> dict:
        return self.start(checks={**ON, **over})

    def records(self, rid: str) -> list[dict]:
        return RunState.from_json(self.row(rid).state).checks

    def nothing_was_made(self) -> bool:
        with self.env.db.session() as s:
            return s.execute(select(TaskRun)).first() is None and self.brain.prompts == [] and self.runner.calls == [] and self.installer.calls == []


# ---- starting with checks -------------------------------------------------------------------------------------------------------------------


def test_start_with_checks_keeps_the_plan_and_the_view_shows_it_without_the_folder(make, root):
    lab = Loop(make, root, None, finish())
    view = lab.go(tests="python-unittest", confirm_packages_sent=True)  # a confirmation with nothing to install is no consent to anything: it is not kept
    assert view["check_plan"] == {"tests": "python-unittest", "label": TEST_LABELS["python-unittest"], "folder": "", "install": False}
    assert lab.row(view["id"]).check_plan == {"tests": "python-unittest", "folder": "", "install": False, "confirmed": False, "output_confirmed": True}
    assert not leaks(root, view) and str(root) not in json.dumps(view)
    assert [r["check_plan"] for r in lab.runs.list()] == [view["check_plan"]]  # the list shows it too (without the records)
    assert "checks" not in lab.runs.list()[0]


@pytest.mark.parametrize(
    "over,says",
    [
        ({"confirm_test_output_sent": False}, "checks print"),
        ({"confirm_test_output_sent": "yes"}, "checks print"),  # only a real True is consent
        ({"tests": "node-test"}, "no Node tests"),
        ({"tests": "pytest"}, "not one of the test commands"),
        ({"tests": 5}, "not one of the test commands"),
        ({"folder": "backend"}, "folder is for running tests"),
        ({"install": True}, "Installing packages is for running tests"),
        ({"tests": "python-unittest", "install": "yes"}, "install"),
        ({"tests": "python-unittest", "install": True}, "cannot be installed"),  # the default installer here reads no list: the reason is the installer's, in words
        ({"folder": 5}, "folder"),
        ({"confirm_packages_sent": "yes"}, "confirm"),
    ],
)
def test_start_refuses_in_words_and_makes_no_row(make, root, over, says):
    lab = Loop(make, root, None, finish())
    with pytest.raises(BadRequest, match=says):
        lab.go(**over)
    assert lab.nothing_was_made()


def test_packages_that_would_be_sent_need_the_persons_confirmation_and_saved_ones_do_not(make, repo):
    installer = ScriptedInstaller({("python", "backend"): to_install(), ("python", "svc"): to_install(cached=SAVED)})
    lab = Loop(make, repo(FOLDERS), None, finish(), installer=installer)
    with pytest.raises(BadRequest, match="names and versions"):
        lab.go(tests="python-unittest", folder="backend", install=True)  # not saved: their names would go to the public registry, so it needs a tick
    assert lab.nothing_was_made()
    assert lab.go(tests="python-unittest", folder="svc", install=True)["check_plan"]["install"] is True  # saved: nothing would be sent


def test_the_consent_sentence_is_the_one_the_page_shows_and_a_missing_key_is_a_refusal_too(make, root):
    lab = Loop(make, root, None, finish())
    body = {k: v for k, v in ON.items() if k != "confirm_test_output_sent"}
    with pytest.raises(BadRequest) as exc:
        lab.start(checks=body)
    assert str(exc.value) == CONFIRM_OUTPUT
    with pytest.raises(BadRequest, match="not understood"):
        lab.start(checks="yes")
    assert lab.nothing_was_made()


def test_a_sandbox_that_is_not_ready_is_refused_in_words_and_makes_no_row(make, root):
    lab = Loop(make, root, Down(), finish())
    with pytest.raises(BadRequest, match="Docker is not running"):
        lab.go()
    assert lab.nothing_was_made()


def test_the_consent_is_asked_before_the_sandbox(make, root):
    lab = Loop(make, root, Down(), finish())
    with pytest.raises(BadRequest, match="checks print"):
        lab.go(confirm_test_output_sent=False)


def test_the_consent_is_asked_before_the_server_is_found_to_have_no_sandbox_at_all(make, root):
    # Slice BB task 3 (slice AW review, Minor): the docstring of `_check_plan` says the consent comes first, and it did for a sandbox that is down, but a server with NO sandbox said so before it asked.
    lab = Lab(make, root, finish())
    lab.runs.check_runner = None  # a `Builder` always makes a sandbox object, so the sandbox is taken away from its runs: this is the case a `TaskRuns` made without one is in
    with pytest.raises(BadRequest, match="checks print"):
        lab.start(checks={**ON, "confirm_test_output_sent": False})
    with pytest.raises(BadRequest, match="no sandbox"):
        lab.start(checks=ON)  # with the consent given, the missing sandbox is what is said
    with pytest.raises(BadRequest, match="not understood"):
        lab.start(checks="yes")  # and a body that is not a choice is still refused before either


def test_a_server_with_no_sandbox_cannot_turn_checks_on_and_a_run_without_checks_still_starts(make, root):
    lab = Loop(make, root, None, finish())
    b = lab.env.builder
    runs = TaskRuns(b.db, b.runner, b.access.provider_for, b.plans)  # no sandbox and no installer were given
    with pytest.raises(BadRequest, match="no sandbox"):
        runs.start(lab.pid, str(root), confirm_contents_sent=True, checks=dict(ON))
    assert lab.nothing_was_made()
    assert runs.start(lab.pid, str(root), confirm_contents_sent=True)["check_plan"] is None


# ---- a run without checks -------------------------------------------------------------------------------------------------------------------


def test_a_run_started_without_checks_is_exactly_as_before(make, root):
    lab = Loop(make, root, None, edit(), finish("Done."))
    view = lab.start()
    assert view["status"] == "done" and view["check_plan"] is None
    assert view["checks"] == {"made": 0, "used": 0, "max": MAX_CHECKS, "items": []}
    assert view["not_run"] == list(NOT_RUN)
    assert lab.row(view["id"]).check_plan is None
    calls = [c for c in lab.env.mock.calls if c["system"] and "check_change" in c["system"]]
    assert calls == [] and all("Checks made" not in p for p in lab.brain.prompts)  # the model was never told checks exist
    assert lab.runner.calls == []  # and no sandbox was used


# ---- the job ---------------------------------------------------------------------------------------------------------------------------------


def test_the_job_builds_its_checker_from_the_saved_row(make, root):
    seen: list[Path] = []

    def respond(image, folder, argv, limits):
        seen.append(Path(folder))
        return OK

    lab = Loop(make, root, FakeRunner(respond), edit(), CHECK, finish("Done."))
    before = lab.tree()
    view = lab.go()
    assert view["status"] == "done", view
    work = lab.env.builder.builds_root.parent / "checks"
    assert seen and {p.name for p in seen} == {f"{view['id']}-1"} and {p.parent for p in seen} == {work}  # the copy is named by the run and the check's number
    assert not any(p.exists() for p in seen)  # and it is gone afterwards
    records = lab.records(view["id"])
    assert len(records) == 1 and (records[0]["n"], records[0]["step"]) == (1, 2)
    assert records[0]["headline"].split(" Did not run:")[0] in lab.brain.prompts[-1] and "Checks made: 1 of 3." in lab.brain.prompts[-1]  # the model saw the verdict (the page's sentence also lists what did not run), and the count
    assert lab.tree() == before  # the person's folder is byte for byte as it was
    assert view["checks"]["made"] == 1 and view["checks"]["used"] == 1 and view["checks"]["items"] == records
    assert "1 check" in view["not_run"][1] and "No test was run" not in " ".join(view["not_run"])


def test_what_the_job_asks_is_what_the_row_holds_and_a_saved_install_never_uses_the_network(make, repo):
    installer = ScriptedInstaller({("python", "backend"): to_install(cached=SAVED)})
    lab = Loop(make, repo(FOLDERS), FakeRunner(lambda i, f, argv, l: OK), edit(), CHECK, finish("Done."), installer=installer)
    view = lab.go(tests="python-unittest", folder="backend", install=True)  # the packages are saved, so nothing is sent and nothing is confirmed
    assert view["status"] == "done" and view["check_plan"]["folder"] == "backend" and view["check_plan"]["install"] is True
    assert installer.calls == [{"kind": "python", "folder": "backend", "allow_network": False, "root_is_the_persons_folder": True}]
    assert lab.row(view["id"]).check_plan["confirmed"] is False


def test_a_confirmed_install_may_use_the_network(make, repo):
    installer = ScriptedInstaller({("python", "backend"): to_install()})
    lab = Loop(make, repo(FOLDERS), FakeRunner(lambda i, f, argv, l: OK), edit(), CHECK, finish("Done."), installer=installer)
    lab.go(tests="python-unittest", folder="backend", install=True, confirm_packages_sent=True)
    assert [c["allow_network"] for c in installer.calls] == [True]


@pytest.mark.parametrize(
    "damaged",
    [
        "yes", [], {}, {"tests": "none"},
        {"tests": "pytest", "folder": "", "install": False, "confirmed": False, "output_confirmed": True},
        {"tests": "none", "folder": "", "install": False, "confirmed": False, "output_confirmed": False},  # the consent is part of the record: without it nothing runs
        {"tests": "none", "folder": "", "install": False, "confirmed": False},
        {"tests": "none", "folder": "../x", "install": False, "confirmed": False, "output_confirmed": True},
        {"tests": "none", "folder": "", "install": "no", "confirmed": False, "output_confirmed": True},
        {"tests": "none", "folder": "backend", "install": False, "confirmed": False, "output_confirmed": True},  # a folder with no tests to start in
    ],
)
def test_a_damaged_check_plan_fails_the_run_in_words_and_asks_no_model(make, root, damaged):
    """A record that is not a usable plan is never read as "checks off" (a run that quietly did something other than what was asked) and never as consent nobody gave."""
    lab = Loop(make, root, None, edit(), finish())
    with lab.env.db.session() as s:
        s.add(raw_row(id="d" * 32, status="working", plan_id=lab.pid, plan_fingerprint=lab.plan["approval"]["fingerprint"], repo_name="repo1", repo_ref=str(root), check_plan=damaged,
                      state=RunState().as_json()))
    lab.runs._execute("d" * 32)
    row = lab.row("d" * 32)
    assert row.status == "failed" and row.retryable is False and "check" in row.error.lower() and "damaged" in row.error
    assert lab.brain.prompts == [] and lab.runner.calls == []
    assert lab.runs.get("d" * 32)["check_plan"] is None  # the view does not pretend to show a plan it could not read


def test_a_run_with_a_check_plan_on_a_server_without_a_sandbox_fails_in_words(make, root):
    lab = Loop(make, root, None, edit(), finish())
    b = lab.env.builder
    runs = TaskRuns(b.db, b.runner, b.access.provider_for, b.plans)
    plan = {"tests": "none", "folder": "", "install": False, "confirmed": False, "output_confirmed": True}
    with lab.env.db.session() as s:
        s.add(raw_row(id="e" * 32, status="working", plan_id=lab.pid, plan_fingerprint=lab.plan["approval"]["fingerprint"], repo_name="repo1", repo_ref=str(root), check_plan=plan,
                      state=RunState().as_json()))
    runs._execute("e" * 32)
    row = lab.row("e" * 32)
    assert row.status == "failed" and "no sandbox" in row.error and row.retryable is False and lab.brain.prompts == []


# ---- the rule that stops a run -------------------------------------------------------------------------------------------------------------------


def test_the_same_test_twice_ends_the_row_stopped_same_test(make, root):
    lab = Loop(make, root, thrash(), edit(), CHECK, SECOND, CHECK, finish("never reached"))
    view = lab.go(tests="python-unittest")
    assert (view["status"], view["outcome"]) == ("stopped", STOPPED_SAME_TEST)
    assert "test_add" in view["verdict"] and "did not decide the change is wrong" in view["verdict"]
    assert [i["newly_failing"] for i in view["checks"]["items"]] == [[FAIL], [FAIL]] and view["checks"]["made"] == 2
    assert view["proposed"] == 1 and len(lab.brain.actions) == 1  # what was proposed is kept, and the model was not asked again
    assert view["error"] == "" and view["retryable"] is False and view["pause"] is None


def test_a_run_that_fails_a_different_test_each_time_is_not_stopped(make, root):
    names = iter(["tests.test_util.T.test_a", "tests.test_util.T.test_b"])
    count = [0]

    def respond(image, folder, argv, limits):
        if "unittest" not in argv:
            return OK
        count[0] += 1
        return unittest_run() if count[0] % 2 == 1 else unittest_run(next(names))

    lab = Loop(make, root, FakeRunner(respond), edit(), CHECK, SECOND, CHECK, finish("Done."))
    view = lab.go(tests="python-unittest")
    assert (view["status"], view["outcome"]) == ("done", "finished") and view["checks"]["made"] == 2


def test_a_pause_between_two_checks_keeps_the_count_and_the_names(make, root):
    lab = Loop(make, root, thrash(), edit(), CHECK, ask("Which test should I look at?"), SECOND, CHECK, finish("never reached"))
    paused = lab.go(tests="python-unittest")
    assert paused["status"] == "paused" and paused["checks"]["made"] == 1
    done = lab.runs.answer(paused["id"], paused["rev"], "The first one.")
    assert (done["status"], done["outcome"]) == ("stopped", STOPPED_SAME_TEST)
    assert [r["n"] for r in lab.records(done["id"])] == [1, 2] and "Checks made: 1 of 3." in lab.brain.prompts[-1]  # the model asked again after the pause was told one was made
    assert lab.row(done["id"]).check_plan["tests"] == "python-unittest"  # and the second stretch built its checker from the row again


def test_a_restart_between_two_checks_keeps_the_count_and_the_names(make, root):
    lab = Loop(make, root, thrash(), edit(), CHECK, ask("Which test should I look at?"), SECOND, CHECK, finish("never reached"))
    paused = lab.go(tests="python-unittest")
    with lab.env.db.session() as s:  # the server died while a step was going on
        s.execute(update(TaskRun).where(TaskRun.id == paused["id"]).values(status="working", pause=None))
    assert lab.env.db.recover_interrupted() >= 1
    failed = lab.runs.get(paused["id"])
    assert failed["status"] == "failed" and failed["retryable"] is True and failed["checks"]["made"] == 1  # the check made before it is not lost
    done = lab.runs.retry(paused["id"])
    assert (done["status"], done["outcome"]) == ("stopped", STOPPED_SAME_TEST) and done["checks"]["made"] == 2


def test_a_row_from_before_this_slice_still_works(make, root):
    lab = Loop(make, root, None, ask("Which function?"), finish("Done."))
    paused = lab.start()
    with lab.env.db.session() as s:  # what a run saved before slice AW holds: no check plan and no "checks" in its state
        row = s.get(TaskRun, paused["id"])
        old = {k: v for k, v in row.state.items() if k != "checks"}
        s.execute(update(TaskRun).where(TaskRun.id == paused["id"]).values(state=old, check_plan=None))
    shown = lab.runs.get(paused["id"])
    assert shown["check_plan"] is None and shown["checks"] == {"made": 0, "used": 0, "max": MAX_CHECKS, "items": []} and shown["not_run"] == list(NOT_RUN)
    done = lab.runs.answer(paused["id"], paused["rev"], "parse_config.")
    assert done["status"] == "done" and done["checks"]["made"] == 0


def test_the_database_gets_the_check_plan_column_on_upgrade_and_old_rows_have_none(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'u.db').as_posix()}")
    db.migrate("0015")
    with db.engine.connect() as c:
        assert "check_plan" not in {col["name"] for col in inspect(c).get_columns("task_runs")}
    with db.engine.begin() as c:  # a row of the schema as it was
        c.execute(text(
            "INSERT INTO task_runs (id, created_at, updated_at, user_id, plan_id, plan_fingerprint, tier, task, repo_name, repo_ref, status, outcome, rev, reading_budget, max_model_tokens, "
            "state, error, retryable, stop_requested, max_changed_lines) VALUES ('a', 'x', 'x', 'local', 'p', 'f', 2, 't', 'r', 'x', 'done', 'finished', 0, 1000, 40000, '{}', '', 0, 0, 0)"
        ))
    db.migrate()
    with db.engine.connect() as c:
        assert "check_plan" in {col["name"] for col in inspect(c).get_columns("task_runs")}
    with db.session() as s:
        assert s.execute(select(TaskRun)).scalars().one().check_plan is None
    db.close()


def test_the_check_plan_column_goes_back_down_without_touching_runs(tmp_path):
    from alembic import command
    from alembic.config import Config

    from skillforge.db.database import MIGRATIONS

    db = Database(f"sqlite:///{(tmp_path / 'd.db').as_posix()}")
    db.migrate()
    with db.session() as s:
        s.add(raw_row(id="r" * 32, status="done", check_plan={"tests": "none"}))
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with db.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0015")
    with db.engine.connect() as c:
        assert "check_plan" not in {col["name"] for col in inspect(c).get_columns("task_runs")}
        assert c.execute(text("SELECT count(*) FROM task_runs")).scalar_one() == 1  # the run is still there
    db.close()


# ---- a check that cannot be made --------------------------------------------------------------------------------------------------------------


def test_a_check_that_cannot_be_made_is_words_and_does_not_end_the_run(make, repo):
    """The test folder is gone by the time the model asks: the model is told in words (no path), the check counts, and the run goes on to finish."""
    root = repo(FOLDERS)
    lab = Loop(make, root, None, edit(), CHECK, finish("Done."))
    lab.brain.on_call[1] = lambda: shutil.rmtree(root / "backend")  # while the model is being asked for its second action
    view = lab.go(tests="python-unittest", folder="backend")
    assert view["status"] == "done" and view["outcome"] == "finished"
    told = lab.brain.prompts[-1]
    assert "could not be made" in told and "'backend' is not in the project" in told and not leaks(root, told)
    [record] = lab.records(view["id"])
    assert record["outcome"] == "not_made" and record["newly_failing"] == []
    assert view["checks"]["made"] == 0 and view["checks"]["used"] == 1  # it counts toward the limit, and it is not a check that was made
    assert view["not_run"] == list(NOT_RUN)  # no test ran, so the list still says so
    work = lab.env.builder.builds_root.parent / "checks"
    assert not work.exists() or list(work.iterdir()) == []


def test_a_project_too_large_to_copy_is_words_and_the_run_goes_on(make, root, monkeypatch):
    lab = Loop(make, root, None, edit(), CHECK, finish("Done."))
    monkeypatch.setattr(check_copy, "COPY_MAX_FILES", 1)
    view = lab.go()
    assert view["status"] == "done" and "too many to check" in lab.brain.prompts[-1] and not leaks(root, lab.brain.prompts[-1])
    assert lab.records(view["id"])[0]["outcome"] == "not_made" and lab.runner.calls == []


def test_a_sandbox_that_cannot_be_used_during_the_run_is_a_check_that_could_not_run_and_never_a_pass(make, root):
    """It was ready when the run started (Start asked); by the time of the check it is gone. Only the patch check (git, on the copy) could run, so the check is made and says what could not:
    the compile and the tests are listed as "could not run" in what the model is shown, and no test name is invented."""
    lab = Loop(make, root, FakeRunner(lambda image, folder, argv, limits: SandboxUnavailable("gone")), edit(), CHECK, finish("Done."))
    view = lab.go(tests="python-unittest")
    [record] = lab.records(view["id"])
    told = lab.brain.prompts[-1]
    assert view["status"] == "done" and record["outcome"] == "nothing_found" and record["newly_failing"] == [] and record["compared_by"] == ""
    assert told.count("could not run") >= 2 and "Did not run:" in told
    assert "Nothing ran except inside the 1 check" in view["not_run"][1] and "tests ran" not in " ".join(view["not_run"]).lower()


# ---- what a page shows before it starts -------------------------------------------------------------------------------------------------------


def test_check_options_is_read_only_and_pathless(make, root):
    lab = Loop(make, root, None)
    asked = len(lab.env.mock.calls)
    options = lab.runs.check_options(lab.pid, str(root))
    assert len(lab.env.mock.calls) == asked and lab.runner.calls == [] and lab.installer.calls == []  # no model, no sandbox command, no install
    assert options["sandbox"] == {"available": True, "reason": "fake"}
    assert [(t["id"], t["folder"]) for t in options["tests"]] == [("python-unittest", "")]
    assert [n["id"] for n in options["not_offered"]] == ["python-pytest"]
    assert options["sends_output"] == SENDS_OUTPUT and options["sends_packages"] == SENDS_PACKAGES
    assert options["limits"] == {"max_checks": MAX_CHECKS, "output_chars": OUTPUT_TO_MODEL, "answer_chars": ANSWER_MAX}
    assert not leaks(root, options) and str(root) not in json.dumps(options)


def test_check_options_says_when_the_sandbox_is_not_ready(make, root):
    lab = Loop(make, root, Down())
    assert lab.runs.check_options(lab.pid, str(root))["sandbox"] == {"available": False, "reason": "Docker is not running."}


def test_check_options_is_refused_for_another_persons_plan_and_for_another_repository(make, root, repo):
    lab = Loop(make, root, None)
    with pytest.raises(SessionNotFound):
        lab.runs.check_options(lab.pid, str(root), user="a" * 32)
    with pytest.raises(BadRequest, match='made for "repo1", not "repo2"'):
        lab.runs.check_options(lab.pid, str(repo({"x.py": "x = 1\n"})))
    with pytest.raises(BadRequest, match="Give the folder"):
        lab.runs.check_options(lab.pid, "  ")


def test_check_options_without_a_sandbox_offers_nothing_and_says_so(make, root):
    lab = Loop(make, root, None)
    b = lab.env.builder
    runs = TaskRuns(b.db, b.runner, b.access.provider_for, b.plans)
    options = runs.check_options(lab.pid, str(root))
    assert options["sandbox"]["available"] is False and "no sandbox" in options["sandbox"]["reason"] and options["tests"] == [] and options["not_offered"] == []


# ---- the checker and the plan, on their own ------------------------------------------------------------------------------------------------------


def test_the_checker_turns_a_refused_copy_or_folder_into_words_and_leaves_other_failures_alone(tmp_path):
    from skillforge.conductor.actions import make_proposal

    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "util.py").write_text("x = 1\n", encoding="utf-8")
    proposals = [make_proposal(root, "src/util.py", "x = 2\n")]
    request = {"folder": "gone", "install": False, "confirmed": False}
    check = make_checker(root, request, "python-unittest", FakeRunner(), ScriptedInstaller(), tmp_path / "work", "r" * 32)
    with pytest.raises(CheckNotRun, match="'gone' is not in the project"):
        check(proposals, 1)
    plain = make_checker(root, {"folder": "", "install": False, "confirmed": False}, "none", FakeRunner(), ScriptedInstaller(), tmp_path / "work", "r" * 32)
    assert plain(proposals, 2).outcome  # a report, from a copy named by the run and the number
    assert not (tmp_path / "work" / f"{'r' * 32}-2").exists()


def test_a_bare_value_error_inside_a_check_is_a_fixed_sentence_never_the_exceptions_own_text(tmp_path, caplog):
    # Slice BB task 3 (slice AW review, Minor): `CheckNotRun` is "words that are safe to show the model (no path, no exception text)", but a ValueError's text was copied into it. The known
    # refusals are in words by design; any other ValueError is something that cannot happen with the settings the person was refused for, and says so without its text.
    from skillforge.conductor.actions import make_proposal

    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "util.py").write_text("x = 1\n", encoding="utf-8")
    proposals = [make_proposal(root, "src/util.py", "x = 2\n")]
    check = make_checker(root, {"folder": "", "install": False, "confirmed": False}, "a-command-from-no-list", FakeRunner(), ScriptedInstaller(), tmp_path / "work", "r" * 32)
    with caplog.at_level("WARNING"), pytest.raises(CheckNotRun) as caught:
        check(proposals, 1)
    assert "a-command-from-no-list" not in str(caught.value) and "could not be made" in str(caught.value)
    assert "a-command-from-no-list" in caplog.text  # the real reason is kept for whoever runs the server
    assert not (tmp_path / "work" / f"{'r' * 32}-1").exists()


def test_a_checker_made_without_an_install_never_calls_the_installer_even_with_a_test_command(tmp_path):
    from skillforge.conductor.actions import make_proposal

    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "util.py").write_text("x = 1\n", encoding="utf-8")
    proposals = [make_proposal(root, "src/util.py", "x = 2\n")]
    cleared, ticked = ScriptedInstaller(), ScriptedInstaller()
    make_checker(root, {"folder": "", "install": False, "confirmed": False}, "python-unittest", FakeRunner(), cleared, tmp_path / "work", "r" * 32)(proposals, 1)
    assert cleared.calls == []  # Install was not ticked: a test command is chosen, and nothing is installed
    make_checker(root, {"folder": "", "install": True, "confirmed": True}, "python-unittest", FakeRunner(), ticked, tmp_path / "work", "r" * 32)(proposals, 2)
    assert [c["allow_network"] for c in ticked.calls] == [True]  # the same call with the box ticked does reach the installer, so the line above is not an empty promise


def test_a_plan_is_read_strictly():
    good = {"tests": "python-unittest", "folder": "backend", "install": True, "confirmed": True, "output_confirmed": True}
    assert read_plan(None) is None
    assert read_plan(good) == {"tests": "python-unittest", "folder": "backend", "install": True, "confirmed": True}
    assert read_plan({**good, "install": False}) == {"tests": "python-unittest", "folder": "backend", "install": False, "confirmed": False}  # a tick never outlives its install
    assert plan_view(read_plan(good)) == {"tests": "python-unittest", "label": TEST_LABELS["python-unittest"], "folder": "backend", "install": True}
    for bad in ({**good, "output_confirmed": 1}, {**good, "tests": "x"}, {**good, "folder": "../x"}, {**good, "confirmed": "y"}, {k: v for k, v in good.items() if k != "folder"}):
        with pytest.raises(ValueError):
            read_plan(bad)
