"""Slice AX, task 4: what applying a run's change would do, before anything is written (`builder/task_applies.py`, docs/apply-change.md).

`TaskApplies.preview` is a read: it looks at the run, its checks, the plan and the folder as they are NOW, asks no model, writes nothing and never returns the folder's path. It lists EVERY reason an
apply is refused (not only the first), says what the last check found about THESE proposals (a check of another change says nothing about this one), and never says the change works.
"""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import update
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import OK, UT_OK, FakeRunner
from test_plan_api import leaks, root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_task_applies_db import raw_apply
from test_task_checks import checking, raw_check, working_check
from test_task_runs import raw_row

from skillforge.builder import SessionNotFound, WrongState
from skillforge.builder.task_applies import apply_view, worst_outcome
from skillforge.conductor.actions import Proposal, make_proposal
from skillforge.conductor.apply import ACK_CODES, LIVE
from skillforge.conductor.checks import OUTCOMES, headline
from skillforge.conductor.loop_check import changed_tests, digest_of
from skillforge.conductor.runner import RunState
from skillforge.db import TaskApply, TaskCheck, TaskRun

SENTENCE = "No problem found by the checks that ran. That is evidence, not proof: the change may still be wrong."


def applies(lab):
    return lab.env.builder.task_applies


def proposals_of(lab) -> list[Proposal]:
    with lab.env.db.session() as s:
        return [Proposal(**p) for p in RunState.parse(s.get(TaskRun, lab.rid).state).proposals.values()]


def digest(lab) -> str:
    return digest_of(proposals_of(lab))


def change_state(lab, mutate) -> None:
    with lab.env.db.session() as s:
        row = s.get(TaskRun, lab.rid)
        state = RunState.parse(row.state)
        mutate(state)
        row.state = state.as_json()


def set_run(lab, **values) -> None:
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == lab.rid).values(**values))


def manual(lab, outcome: str, *, for_digest: str | None = "current", did_not_run: list[str] | None = None, **over) -> str:
    """A finished manual check of this run, made for `for_digest` ("current": the proposals as they are now; None: a check from before this slice, which names no change)."""
    mine = digest(lab) if for_digest == "current" else for_digest
    row = raw_check(lab.rid, outcome=outcome, proposals_digest=mine, result={"did_not_run": did_not_run or []}, **over)
    with lab.env.db.session() as s:
        s.add(row)
    return row.id


def model_record(for_digest: str, outcome: str = "nothing_found", *, n: int = 1, words: str = SENTENCE, names: list[str] | None = None) -> dict:
    return {
        "n": n, "step": 3, "outcome": outcome, "headline": words, "compared_by": "names" if names else "", "newly_failing": names or [], "digest": for_digest, "changed_tests": [], "shown": "",
    }


def add_model_records(lab, *records: dict) -> None:
    change_state(lab, lambda st: st.checks.extend(records))


def live_apply(lab, status: str = "applied", **over) -> str:
    row = raw_apply(lab.rid, status=status, files=[{"path": "src/util.py", "new": False, "before_sha": "a" * 64, "after_sha": "b" * 64, "added": 1, "removed": 1}], **over)
    with lab.env.db.session() as s:
        s.add(row)
    return row.id


# ---- the plain case --------------------------------------------------------------------------------------------------------------------------


def test_preview_of_a_finished_local_run_is_allowed_and_lists_the_files_and_a_fingerprint(make, root):
    lab = checking(make, root)
    view = applies(lab).preview(lab.rid)
    assert view["allowed"] is True and view["reasons"] == []
    assert view["run_id"] == lab.rid and view["run_status"] == "done" and view["local"] is True
    assert [f["path"] for f in view["files"]] == ["src/util.py"]
    assert set(view["files"][0]) == {"path", "new", "added", "removed"} and view["files"][0]["new"] is False and view["files"][0]["added"] >= 1
    assert view["digest"] == digest(lab) and len(view["digest"]) == 16
    assert view["verdict"] and "Nothing was applied" in view["verdict"]  # the run's own words, which already say nothing was applied
    assert view["check"] is None and view["apply"] is None and view["changed_tests"] == []
    assert not leaks(root, view)  # a person's own folder is never in an answer
    assert (root / "src" / "util.py").read_text(encoding="utf-8") == "def parse_config(path):\n    return open(path).read()\n\n\ndef helper():\n    return 1\n"  # and a preview writes nothing


def test_preview_lists_every_reason(make, root):
    lab = checking(make, root)
    working_check(lab)  # a check is still going
    live_apply(lab, "applied")  # the change is already applied
    (root / "src" / "util.py").write_text("def parse_config(path):\n    return None  # edited since the run read it\n", encoding="utf-8")  # and the file moved on
    view = applies(lab).preview(lab.rid)
    assert view["allowed"] is False
    assert len(view["reasons"]) == 3, view["reasons"]
    joined = " | ".join(view["reasons"])
    assert "check" in joined and "already applied" in joined and "'src/util.py'" in joined and "changed since the run read it" in joined


def test_a_github_link_run_is_not_local_and_cannot_be_applied(make, root, monkeypatch):
    lab = checking(make, root)
    from skillforge.builder import github

    def no_download(*a, **k):
        raise AssertionError("a preview downloaded something")

    monkeypatch.setattr(github, "open_snapshot", no_download)
    state = RunState(proposals={"x.py": {"path": "x.py", "diff": "", "added": 1, "removed": 0, "new": True, "text": "x = 1\n", "base": ""}}).as_json()
    with lab.env.db.session() as s:
        s.add(raw_row(id="9" * 32, status="done", repo_ref="https://github.com/octo/hello", repo_name="octo/hello", state=state))
    view = applies(lab).preview("9" * 32)
    assert view["local"] is False and view["allowed"] is False
    assert len(view["reasons"]) == 1 and "GitHub" in view["reasons"][0]  # one reason, and the plan and the folder were never looked at
    assert "github.com" not in json.dumps(view)  # not even the link: a page shows `owner/repo`, never a stored source


@pytest.mark.parametrize("status", ["working", "paused", "failed"])
def test_a_run_that_has_not_ended_well_cannot_be_applied(make, root, status):
    lab = checking(make, root)
    set_run(lab, status=status)
    view = applies(lab).preview(lab.rid)
    assert view["allowed"] is False and view["run_status"] == status
    assert any("finished" in r and "stopped" in r for r in view["reasons"]), view["reasons"]


def test_a_run_the_person_stopped_can_be_applied(make, root):
    lab = checking(make, root)
    set_run(lab, status="stopped", outcome="stopped_by_person")
    view = applies(lab).preview(lab.rid)
    assert view["allowed"] is True and view["reasons"] == []


def test_a_run_without_proposals_has_nothing_to_apply(make, root):
    lab = checking(make, root)
    change_state(lab, lambda st: st.proposals.clear())
    view = applies(lab).preview(lab.rid)
    assert view["allowed"] is False and view["files"] == [] and view["digest"] == ""
    assert any("no edit" in r for r in view["reasons"])


def test_a_damaged_record_is_a_reason_and_not_a_crash(make, root):
    lab = checking(make, root)
    set_run(lab, state={"nonsense": 1})
    view = applies(lab).preview(lab.rid)
    assert view["allowed"] is False and any("damaged" in r for r in view["reasons"])


# ---- the plan and the folder, as they are now ------------------------------------------------------------------------------------------------


def test_a_plan_that_was_reopened_after_the_run_refuses_in_words(make, root):
    lab = checking(make, root)
    assert lab.env.client.post(f"/api/plans/{lab.pid}/reopen").status_code == 200
    view = applies(lab).preview(lab.rid)
    assert view["allowed"] is False and any("approved" in r for r in view["reasons"]), view["reasons"]


def test_a_folder_that_became_another_repository_refuses_in_words(make, root, repo):
    lab = checking(make, root)
    set_run(lab, repo_ref=str(repo({"x.py": "x = 1\n"})))
    view = applies(lab).preview(lab.rid)
    assert view["allowed"] is False and any("made for" in r for r in view["reasons"]), view["reasons"]
    assert not leaks(root, view)


def test_a_folder_that_moved_refuses_in_words_without_naming_it(make, root):
    lab = checking(make, root)
    root.rename(root.with_name("moved-away"))
    view = applies(lab).preview(lab.rid)
    assert view["allowed"] is False and any("Not a directory" in r for r in view["reasons"])
    assert "moved-away" not in json.dumps(view)


# ---- what the last check found about THESE proposals -----------------------------------------------------------------------------------------


def test_preview_says_not_checked_when_no_check_was_made_for_these_proposals(make, root):
    lab = checking(make, root)
    assert applies(lab).preview(lab.rid)["check"] is None


def test_a_manual_check_of_these_proposals_is_shown_and_one_of_another_change_is_not(make, root):
    lab = checking(make, root)
    manual(lab, "patch_fails", for_digest="0" * 16)  # a check of some other change
    manual(lab, "syntax_errors", for_digest=None)  # a check made before this slice: it names no change
    assert applies(lab).preview(lab.rid)["check"] is None
    manual(lab, "nothing_found", did_not_run=["Linting."])
    check = applies(lab).preview(lab.rid)["check"]
    assert check == {"outcome": "nothing_found", "words": headline("nothing_found", ["Linting."]), "needs_acknowledge": False}
    assert "Did not run: Linting." in check["words"]  # what did not run travels with the sentence


def test_a_model_check_of_these_proposals_counts_and_a_not_made_one_does_not(make, root):
    lab = checking(make, root)
    now = digest(lab)
    add_model_records(lab, model_record("0" * 16, "patch_fails", n=1), model_record(now, "not_made", n=2, words="The check could not be made."))
    assert applies(lab).preview(lab.rid)["check"] is None  # one is of another change and one compared nothing
    add_model_records(lab, model_record(now, "tests_regressed", n=3, words="Tests that did not fail before the change fail after it.", names=["tests.test_x"]))
    check = applies(lab).preview(lab.rid)["check"]
    assert check == {"outcome": "tests_regressed", "words": "Tests that did not fail before the change fail after it.", "needs_acknowledge": True}


def test_the_worst_outcome_wins_and_stale_is_ignored(make, root):
    lab = checking(make, root)
    manual(lab, "nothing_found")
    manual(lab, "stale")  # the files had changed, so nothing was checked: it is not a check of these proposals
    assert applies(lab).preview(lab.rid)["check"]["outcome"] == "nothing_found"
    add_model_records(lab, model_record(digest(lab), "syntax_errors", words="A changed file does not compile."))
    assert applies(lab).preview(lab.rid)["check"]["outcome"] == "syntax_errors"  # worse than what the manual check found
    manual(lab, "patch_fails")
    assert applies(lab).preview(lab.rid)["check"]["outcome"] == "patch_fails"


def test_a_check_that_is_only_stale_says_not_checked(make, root):
    lab = checking(make, root)
    manual(lab, "stale")
    assert applies(lab).preview(lab.rid)["check"] is None


def test_a_check_row_that_is_not_finished_never_becomes_a_verdict(make, root):
    lab = checking(make, root)
    manual(lab, "tests_regressed", status="working")  # cannot happen today (the outcome is written together with "done"), but a damaged row must not turn into a reason to ask for a second tick
    manual(lab, "syntax_errors", status="failed")
    assert applies(lab).preview(lab.rid)["check"] is None


def test_the_words_shown_are_those_of_the_newest_check_with_the_worst_outcome(make, root):
    lab = checking(make, root)
    now = digest(lab)
    add_model_records(lab, model_record(now, "syntax_errors", n=2, words="New words."), model_record(now, "syntax_errors", n=1, words="Old words."))  # stored out of order on purpose
    assert applies(lab).preview(lab.rid)["check"] == {"outcome": "syntax_errors", "words": "New words.", "needs_acknowledge": True}


def test_a_check_cannot_start_while_an_apply_is_writing(make, root):
    lab = checking(make, root, FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK))
    live_apply(lab, "applying")  # a copy made while files are being replaced would be a mix of old and new
    with pytest.raises(WrongState) as caught:
        lab.checks.start(lab.rid, "none")
    assert "being applied right now" in str(caught.value)
    with lab.env.db.session() as s:
        assert s.query(TaskCheck).count() == 0  # and no row of a check was made


def test_only_patch_fails_syntax_errors_and_tests_regressed_need_acknowledgement(make, root):
    assert ACK_CODES == ("patch_fails", "syntax_errors", "tests_regressed")
    for outcome in OUTCOMES:
        if outcome == "stale":
            continue
        lab = checking(make, root)
        manual(lab, outcome)
        check = applies(lab).preview(lab.rid)["check"]
        assert check["outcome"] == outcome and check["needs_acknowledge"] is (outcome in ACK_CODES), outcome


def test_the_manual_check_stores_the_fingerprint_of_what_it_checked(make, root):
    lab = checking(make, root, FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK))
    made = lab.checks.start(lab.rid, "none")
    with lab.env.db.session() as s:
        assert s.get(TaskCheck, made["id"]).proposals_digest == digest(lab)
    assert applies(lab).preview(lab.rid)["check"] is not None  # and the preview finds it again by that fingerprint


def test_a_manual_check_made_before_the_change_moved_on_no_longer_describes_it(make, root):
    lab = checking(make, root)
    manual(lab, "nothing_found")
    assert applies(lab).preview(lab.rid)["check"] is not None
    change_state(lab, lambda st: st.proposals["src/util.py"].update(text=st.proposals["src/util.py"]["text"] + "# one more line\n"))
    assert applies(lab).preview(lab.rid)["check"] is None  # the proposals are another change now


def test_worst_outcome_ranks_ignores_stale_and_what_it_does_not_know():
    assert worst_outcome([]) == ""
    assert worst_outcome(["stale"]) == "" and worst_outcome(["not_made", "banana"]) == ""
    assert worst_outcome(["not_run", "nothing_found"]) == "nothing_found"
    assert worst_outcome(["nothing_found", "tests_regressed", "not_run"]) == "tests_regressed"
    assert worst_outcome(iter(["tests_regressed", "syntax_errors", "stale"])) == "syntax_errors"  # any iterable
    assert worst_outcome(["syntax_errors", "patch_fails"]) == "patch_fails"


# ---- tests that were changed -----------------------------------------------------------------------------------------------------------------


def test_changed_test_files_are_listed(make, root):
    lab = checking(make, root)
    extra = make_proposal(root, "tests/test_util.py", "def test_parse_config():\n    assert True\n")
    change_state(lab, lambda st: st.proposals.__setitem__(extra.path, extra.as_dict()))
    view = applies(lab).preview(lab.rid)
    assert view["changed_tests"] == changed_tests(proposals_of(lab)) == ["tests/test_util.py"]
    assert [f["path"] for f in view["files"]] == ["src/util.py", "tests/test_util.py"]  # path order


# ---- the latest apply ------------------------------------------------------------------------------------------------------------------------


def test_the_latest_apply_is_the_one_shown(make, root):
    lab = checking(make, root)
    older = raw_apply(lab.rid, status="undone", created_at="2026-12-03T01:00:00.000+00:00", updated_at="2026-12-03T01:00:00.000+00:00")
    newer = raw_apply(lab.rid, status="kept", created_at="2026-12-03T02:00:00.000+00:00", updated_at="2026-12-03T02:00:00.000+00:00")
    with lab.env.db.session() as s:
        s.add_all([older, newer])
    shown = applies(lab).preview(lab.rid)["apply"]
    assert shown["id"] == newer.id and shown["status"] == "kept" and shown["live"] is False


def test_a_live_apply_is_shown_even_when_a_history_row_sorts_after_it(make, root):
    # Slice BB task 3 (slice AX review, Minor 3): if the computer's clock stepped back, a history row could sort above the live one by time, and the page would offer no Undo until it was read again.
    lab = checking(make, root)
    history = raw_apply(lab.rid, status="undone", created_at="2026-12-03T10:00:00.000+00:00", updated_at="2026-12-03T10:00:00.000+00:00")
    live = raw_apply(lab.rid, status="applied", created_at="2026-12-03T09:00:00.000+00:00", updated_at="2026-12-03T09:00:00.000+00:00")
    with lab.env.db.session() as s:
        s.add_all([history, live])
    shown = applies(lab).preview(lab.rid)["apply"]
    assert shown["id"] == live.id and shown["live"] is True and shown["can_undo"] is True


@pytest.mark.parametrize("status,qualified", [("applied", True), ("interrupted", True), ("restore_failed", True), ("kept", True), ("undone", False), ("failed", False)])
def test_the_runs_nothing_was_applied_sentence_is_qualified_once_the_folder_holds_its_change(make, root, status, qualified):
    # Slice BB task 3 (slice AX review, Minor 9): the preview repeated "Nothing was applied to your folder" while an apply was live. It was true when the run ended and is not true now.
    lab = checking(make, root)
    plain = applies(lab).preview(lab.rid)["verdict"]
    assert "Nothing was applied" in plain and "since been applied" not in plain  # no apply: the run's own sentence, unchanged
    with lab.env.db.session() as s:
        s.add(raw_apply(lab.rid, status=status))
    said = applies(lab).preview(lab.rid)["verdict"]
    if qualified:
        assert said.startswith(plain) and "since been applied to your folder" in said and "when the run ended" in said
    else:
        assert said == plain  # an undone apply put every file back, and a failed one wrote nothing: the sentence is true again


def test_an_apply_is_shown_without_a_hash_or_a_path(make, root):
    lab = checking(make, root)
    live_apply(lab, "applied", error="")
    shown = applies(lab).preview(lab.rid)["apply"]
    assert set(shown) == {"id", "status", "live", "created_at", "updated_at", "files", "error", "can_undo", "can_keep", "commit"}
    assert shown["commit"] is None  # no commit was tried (slice AZ): there is nothing to say
    assert shown["files"] == [{"path": "src/util.py", "new": False, "added": 1, "removed": 1}]
    assert "a" * 64 not in json.dumps(shown) and "b" * 64 not in json.dumps(shown)  # the fingerprints stay in the row


@pytest.mark.parametrize("status", ["applying", "applied", "interrupted", "restore_failed", "undone", "failed", "kept"])
def test_only_an_apply_that_holds_a_way_back_can_be_undone_or_kept(status):
    shown = apply_view(raw_apply("r" * 32, status=status))
    way_back = status in ("applied", "interrupted", "restore_failed")
    assert shown["can_undo"] is way_back and shown["can_keep"] is way_back
    assert shown["live"] is (status in LIVE)  # `applying` is live but cannot be undone while it is still writing


def test_a_damaged_record_of_files_shows_no_files_and_does_not_crash():
    for bad in ("not a list", [{"path": "a.py"}], [None]):
        assert apply_view(raw_apply("r" * 32, files=bad))["files"] == []


# ---- who may ask, and what is never said -----------------------------------------------------------------------------------------------------


def test_another_persons_run_is_a_404_like_a_missing_one(make, root):
    lab = checking(make, root)
    with pytest.raises(SessionNotFound):
        applies(lab).preview(lab.rid, user="f" * 32)
    for bad in ("0" * 32, "not-an-id", "", "../x"):
        with pytest.raises(SessionNotFound):
            applies(lab).preview(bad)


def test_no_string_says_the_change_works_is_safe_is_correct_or_was_tested(make, root):
    banned = re.compile(r"\b(works|working fine|is safe|safe to|is correct|is right|was tested|were tested|all checks passed|all tests pass|passes?)\b", re.IGNORECASE)
    for outcome in OUTCOMES:
        lab = checking(make, root)
        manual(lab, outcome, did_not_run=["Tests for any other runner."])
        add_model_records(lab, model_record(digest(lab), outcome if outcome != "stale" else "not_run"))
        text = json.dumps(applies(lab).preview(lab.rid))
        assert not banned.search(text), (outcome, banned.search(text).group(0))
    lab = checking(make, root)
    working_check(lab)
    live_apply(lab, "interrupted", error="The server stopped while this was writing. Some files may already be changed. Use Restore the originals.")
    assert not banned.search(json.dumps(applies(lab).preview(lab.rid)))


def test_a_preview_changes_nothing(make, root):
    lab = checking(make, root)
    before_tree = lab.tree()
    with lab.env.db.session() as s:
        row = s.get(TaskRun, lab.rid)
        before_row = (row.status, row.rev, row.updated_at, json.dumps(row.state, sort_keys=True))
    for _ in range(2):
        applies(lab).preview(lab.rid)
    assert lab.tree() == before_tree  # no file written, no folder made
    with lab.env.db.session() as s:
        row = s.get(TaskRun, lab.rid)
        assert (row.status, row.rev, row.updated_at, json.dumps(row.state, sort_keys=True)) == before_row
        assert s.query(TaskApply).count() == 0 and s.query(TaskCheck).count() == 0  # and no row of an apply or a check made
