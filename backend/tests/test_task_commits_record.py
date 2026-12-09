"""Slice BA, task 5 (review item M4 of slice AZ; docs/superpowers/specs/2026-12-08-unsaved-record-design.md): the database refuses the write that ends a commit.

Git has already finished when the service writes how the commit ended. If that write fails, the branch exists, but the apply's row still says `committing`: nothing else can undo it, keep it, check it or
erase its person until the server restarts, and the person had been told nothing (a bare database error). Now the write is tried a few times, and if it still fails the person is told in words what
happened, the row's final state is kept in memory and written the next time the page asks, and the restart's recovery stays as the last resort.

Real git, in a real repository made under a temporary home, like test_task_commits.py; the database's refusal is a `TaskCommits._set` that raises, as a failing disk would.
"""

from __future__ import annotations

import json
import threading
import time

import pytest
from gitkit import HAS_GIT, git
from sqlalchemy.exc import OperationalError
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_plan_api import leaks, root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_task_applies_write import keep, undo
from test_task_commits import applied_lab, branches, commit, commits, preview, row, set_row

from skillforge.builder import task_commits as service
from skillforge.builder.errors import RecordNotSaved
from skillforge.conductor.commit import CommitFailed, CommitRefused, branch_name

pytestmark = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
REAL_PAUSES = service.SAVE_PAUSES  # read before the fixture below replaces it: the real constant is checked by one test of its own
SECRET = "/private/place/secret.db"


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(service, "SAVE_PAUSES", (0.0, 0.0))  # the tries are the same, the waiting between them is not


@pytest.fixture
def busy_neighbour():
    """Another thread that keeps sleeping while the test runs. On Linux this is what Python's own subprocess code does while it waits for a git that is slow to finish (it sleeps
    0.001, 0.002, 0.004 ... 0.05 s in a loop, through the process-wide `time.sleep`), which a busy machine makes likely. A test that counts the code's own waits must not count these."""
    stop = threading.Event()

    def noise():
        while not stop.wait(0.002):  # `Event.wait` is not `time.sleep`, so a patched sleep cannot turn this loop into a spin
            time.sleep(0.001)

    thread = threading.Thread(target=noise, daemon=True)
    thread.start()
    yield
    stop.set()
    thread.join(5)


def record_sleeps(monkeypatch) -> list[float]:
    """Record the waits the code under test makes, and only those. `service.time` IS the process-wide `time` module, so patching its `sleep` would catch every thread's sleep, and on
    Linux the sleeps of Python's own subprocess code while a slow git runs (the test failed there on a busy machine). The module's own NAME `time` is replaced instead, by a stand-in
    that records `sleep` and passes everything else on; the real `time.sleep` is never touched."""
    slept: list[float] = []

    class OnlyTheCodeUnderTest:
        def __getattr__(self, name):
            return getattr(time, name)

        @staticmethod
        def sleep(seconds):
            slept.append(seconds)

    monkeypatch.setattr(service, "time", OnlyTheCodeUnderTest())
    return slept


def refuse_writes(monkeypatch, *, times: int | None = None) -> dict[str, int]:
    """Make the database refuse the ending write `times` times (None: always), as a full or failing disk would. The error text holds a path on purpose: no answer may carry it."""
    real = service.TaskCommits._set
    calls = {"n": 0}

    def broken(self, aid, **values):
        calls["n"] += 1
        if times is None or calls["n"] <= times:
            raise OperationalError("UPDATE task_applies SET ...", {}, Exception(f"disk I/O error at {SECRET}"))
        return real(self, aid, **values)

    monkeypatch.setattr(service.TaskCommits, "_set", broken)
    return calls


def made_then_lost(root):
    def lost(g, staged, look, *, message, branch):
        git(root, "branch", branch)  # the branch call did its work, and the answer never came back
        raise CommitFailed("git did not finish making the branch.", started_ref=True)

    return lost


# ---- what the person is told -----------------------------------------------------------------------------------------------------------------------


def test_a_refused_ending_write_tells_the_person_the_branch_was_made_and_which_commit(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    refuse_writes(monkeypatch)
    with pytest.raises(RecordNotSaved) as caught:
        commit(lab)
    words, name = str(caught.value), branch_name(lab.rid, lab.aid)
    assert branches(root) == [name], "the branch really was made"
    assert f"'{name}' was made" in words and git(root, "rev-parse", name)[:12] in words
    assert "Reload the page" in words and "still applied" in words
    assert SECRET not in words and "disk I/O" not in words and not leaks(root, {"detail": words}), "nothing of the failure's own text, no path"


def test_the_words_when_git_did_not_finish_say_the_branch_may_exist(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    monkeypatch.setattr(service, "make_commit", made_then_lost(root))
    refuse_writes(monkeypatch)
    with pytest.raises(RecordNotSaved) as caught:
        commit(lab)
    words, name = str(caught.value), branch_name(lab.rid, lab.aid)
    assert f"'{name}' may exist" in words and "was made" not in words and "Reload the page" in words
    assert SECRET not in words


def test_the_words_when_no_branch_was_made_say_the_repository_was_not_touched(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    monkeypatch.setattr(service, "make_commit", lambda *a, **k: (_ for _ in ()).throw(CommitFailed("git said no.")))
    refuse_writes(monkeypatch)
    with pytest.raises(RecordNotSaved) as caught:
        commit(lab)
    assert "No branch was made" in str(caught.value) and "not touched" in str(caught.value) and "(commit " not in str(caught.value)
    assert branches(root) == [] and SECRET not in str(caught.value)


def test_a_refusal_after_the_claim_whose_record_cannot_be_restored_says_so_too(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    monkeypatch.setattr(service.TaskCommits, "_make", lambda *a, **k: (_ for _ in ()).throw(CommitRefused(["A file changed since Apply wrote it."])))
    refuse_writes(monkeypatch)
    with pytest.raises(RecordNotSaved, match="No branch was made"):
        commit(lab)
    assert branches(root) == []


def test_an_unexpected_error_whose_record_cannot_be_saved_says_the_branch_may_exist(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    monkeypatch.setattr(service, "make_commit", lambda *a, **k: (_ for _ in ()).throw(RuntimeError(f"secret detail at {root}")))
    refuse_writes(monkeypatch)
    with pytest.raises(RecordNotSaved, match="may exist") as caught:
        commit(lab)
    assert "secret detail" not in str(caught.value) and not leaks(root, {"detail": str(caught.value)})


# ---- trying again -----------------------------------------------------------------------------------------------------------------------------


def test_a_short_failure_costs_nothing_the_write_is_tried_again(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    calls = refuse_writes(monkeypatch, times=1)
    view = commit(lab)
    assert calls["n"] == 2 and view["commit"]["state"] == "committed" and row(lab).commit_state == "committed"
    assert row(lab).commit_branch == branch_name(lab.rid, lab.aid) and row(lab).commit_id == git(root, "rev-parse", branch_name(lab.rid, lab.aid))


def test_the_ending_write_is_tried_exactly_three_times_and_then_given_up(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    calls = refuse_writes(monkeypatch)
    with pytest.raises(RecordNotSaved):
        commit(lab)
    assert calls["n"] == 1 + len(service.SAVE_PAUSES) == 3


def test_the_tries_wait_between_them_for_the_time_the_constant_says(make, root, tmp_path, monkeypatch, busy_neighbour):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    monkeypatch.setattr(service, "SAVE_PAUSES", (0.25, 0.75))
    slept = record_sleeps(monkeypatch)
    refuse_writes(monkeypatch)
    with pytest.raises(RecordNotSaved):
        commit(lab)
    assert slept == [0.25, 0.75]


def test_the_real_waiting_is_short_enough_to_hold_a_request_and_long_enough_to_matter():
    assert len(REAL_PAUSES) == 2 and all(p > 0 for p in REAL_PAUSES) and 0.5 <= sum(REAL_PAUSES) <= 5  # on top of the database's own 5 s wait for a lock, for each try


def test_a_success_waits_for_nothing(make, root, tmp_path, monkeypatch, busy_neighbour):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    monkeypatch.setattr(service, "SAVE_PAUSES", (0.25, 0.75))
    slept = record_sleeps(monkeypatch)
    assert commit(lab)["commit"]["state"] == "committed" and slept == []


# ---- the record heals when the database comes back ------------------------------------------------------------------------------------------


def test_the_stuck_row_is_written_the_next_time_the_page_asks_and_then_keep_and_undo_work(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    name = branch_name(lab.rid, lab.aid)
    refuse_writes(monkeypatch, times=3)  # the whole ending write fails, and the database is fine again afterwards
    with pytest.raises(RecordNotSaved):
        commit(lab)
    assert row(lab).commit_state == "committing", "this is the state the review found: the write did not happen"
    stuck_since = row(lab).updated_at
    shown = preview(lab)  # the page reloads
    assert shown["commit"]["state"] == "committed" and shown["commit"]["branch"] == name and "already put on" in shown["reasons"][0]
    stored = row(lab)
    assert (stored.commit_state, stored.commit_branch, stored.commit_error) == ("committed", name, "")
    assert stored.commit_id == git(root, "rev-parse", name) and stored.committed_at, "the commit's own id and time, not the time of the healing"
    assert stored.committed_at < stored.updated_at and stored.updated_at > stuck_since, "the row itself is stamped when the heal writes it, later than the commit and than the claim"
    assert keep(lab)["status"] == "kept"  # and nothing is refused as "being made right now" any more


def test_the_stuck_row_of_a_commit_that_made_no_branch_is_put_back_so_a_retry_works(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    real = service.make_commit
    monkeypatch.setattr(service, "make_commit", lambda *a, **k: (_ for _ in ()).throw(CommitFailed("git said no.")))
    refuse_writes(monkeypatch, times=3)
    with pytest.raises(RecordNotSaved):
        commit(lab)
    assert row(lab).commit_state == "committing"
    shown = preview(lab)
    assert shown["commit"]["state"] == "" and shown["commit"]["error"] == "git said no." and shown["allowed"] is True
    monkeypatch.setattr(service, "make_commit", real)
    assert commit(lab)["commit"]["state"] == "committed"


def test_a_row_that_became_something_else_in_the_meantime_is_not_written_over(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    refuse_writes(monkeypatch, times=3)
    with pytest.raises(RecordNotSaved):
        commit(lab)
    set_row(lab, commit_state="interrupted", commit_error="the restart's own words")  # what a restart did meanwhile
    preview(lab)
    assert (row(lab).commit_state, row(lab).commit_error) == ("interrupted", "the restart's own words")
    assert commits(lab).unsaved.waiting() == [], "and it is not kept for ever"


def test_a_row_of_another_branch_is_not_written_over(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    refuse_writes(monkeypatch, times=3)
    with pytest.raises(RecordNotSaved):
        commit(lab)
    set_row(lab, commit_branch="skillforge/some-other-branch")
    preview(lab)
    assert (row(lab).commit_state, row(lab).commit_branch) == ("committing", "skillforge/some-other-branch")


def test_while_the_database_still_refuses_the_page_reads_normally_and_the_record_is_kept_for_the_next_time(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    refuse_writes(monkeypatch, times=3)
    with pytest.raises(RecordNotSaved):
        commit(lab)
    real = service.TaskCommits._write_pending
    monkeypatch.setattr(service.TaskCommits, "_write_pending", lambda self, *a, **k: (_ for _ in ()).throw(OperationalError("UPDATE", {}, Exception(SECRET))))
    shown = preview(lab)  # does not raise
    assert shown["commit"]["state"] == "committing" and len(commits(lab).unsaved.waiting()) == 1
    monkeypatch.setattr(service.TaskCommits, "_write_pending", real)
    assert preview(lab)["commit"]["state"] == "committed" and commits(lab).unsaved.waiting() == []


def test_a_commit_asked_for_again_while_the_record_is_kept_is_settled_first_and_refused_in_words(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    refuse_writes(monkeypatch, times=3)
    with pytest.raises(RecordNotSaved):
        commit(lab)
    shown = {"digest": row(lab).digest, "branch": branch_name(lab.rid, lab.aid), "subject": "again"}
    with pytest.raises(service.WrongState, match="already put on"):
        commits(lab).commit(lab.rid, confirm_commit=True, **shown)
    assert branches(root) == [branch_name(lab.rid, lab.aid)] and row(lab).commit_state == "committed"


def test_nothing_is_kept_when_the_write_worked(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    commit(lab)
    assert commits(lab).unsaved.waiting() == []


def test_every_request_finds_what_an_earlier_one_could_not_write(make, root, tmp_path, monkeypatch):
    """The builder makes a new `TaskCommits` for every request, so what is kept must live on the builder: this was found by the first version of these tests, which kept it on the object."""
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    assert lab.env.builder.task_commits is not lab.env.builder.task_commits, "a new object each time"
    assert lab.env.builder.task_commits.unsaved is lab.env.builder.task_commits.unsaved is lab.env.builder.unsaved_commits
    refuse_writes(monkeypatch)
    with pytest.raises(RecordNotSaved):
        commit(lab)
    assert [aid for aid, _, _ in lab.env.builder.unsaved_commits.waiting()] == [lab.aid]
    assert [aid for aid, _, _ in lab.env.builder.task_commits.unsaved.waiting()] == [lab.aid]


def test_undo_stays_refused_while_the_record_is_stuck_and_works_after_it_heals(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    refuse_writes(monkeypatch, times=3)
    with pytest.raises(RecordNotSaved):
        commit(lab)
    with pytest.raises(service.WrongState, match="being made"):
        undo(lab)  # the row still says so, and the page is told to reload: this is the honest state of a refused write
    preview(lab)
    assert undo(lab)["status"] == "undone"


# ---- what is never in an answer ----------------------------------------------------------------------------------------------------------------


def test_the_log_names_the_branch_and_the_commit_and_the_answer_does_not_carry_the_failure(make, root, tmp_path, monkeypatch, caplog):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    refuse_writes(monkeypatch)
    with caplog.at_level("ERROR", logger=service.log.name), pytest.raises(RecordNotSaved) as caught:
        commit(lab)
    name = branch_name(lab.rid, lab.aid)
    assert any(name in r.getMessage() and git(root, "rev-parse", name) in r.getMessage() for r in caplog.records), "whoever runs the server can find the branch and its commit"
    assert json.dumps({"detail": str(caught.value)}).find(SECRET) == -1
