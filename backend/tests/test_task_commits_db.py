"""Slice AZ, task 5: the commit columns of an apply, their migration and what a commit in progress blocks (`db/models.py::TaskApply`, migration 0018, `builder/task_applies.py`, docs/branch-commit.md).

A commit is a step AFTER an apply, so it is recorded on the apply's own row: `commit_state` is "" (none), `committing`, `committed` or `interrupted`. While it is `committing`, the apply cannot be undone or
kept, the run cannot be deleted, a check cannot start and the person's work is not erasable: the branch is being made and nothing may take the apply's record away under it.
"""

from __future__ import annotations

import json

import pytest
from gitkit import HAS_GIT, git, isolate_git
from sqlalchemy import inspect, select, text
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import OK, UT_OK, FakeRunner
from test_erase_person import block, erase, ew  # noqa: F401  (ew is a pytest fixture)
from test_plan_api import root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_task_applies import applies, live_apply
from test_task_applies_db import STAMP, a_run, downgrade, raw_apply
from test_task_applies_write import go, keep, undo
from test_task_checks import checking, database

from skillforge.builder import WrongState
from skillforge.builder.task_applies import apply_view, commit_view
from skillforge.db import Database, TaskApply, TaskCheck, TaskRun

BRANCH = "skillforge/aaaaaaaa-bbbbbbbb"
COLUMNS = {"commit_state", "commit_branch", "commit_id", "committed_at", "commit_error"}
BUSY = "A commit of this change is being made right now. Wait for it to end."


def only_apply(lab) -> TaskApply:
    with lab.env.db.session() as s:
        return s.execute(select(TaskApply).where(TaskApply.run_id == lab.rid)).scalars().one()


# ---- the migration ---------------------------------------------------------------------------------------------------------------------------


def test_migration_0018_adds_the_columns_and_keeps_rows(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    db.migrate("0017")
    run = a_run(db)
    with db.engine.begin() as c:  # plain SQL: the ORM would ask for the columns this migration adds
        c.execute(
            text("INSERT INTO task_applies (id, created_at, updated_at, user_id, run_id, status, files, dirs, digest, error) VALUES (:id, 'x', 'x', 'local', :run, 'applied', '[]', '[]', 'd', 'was applied')"),
            {"id": "a" * 32, "run": run},
        )
    with db.engine.connect() as c:
        assert not COLUMNS & {col["name"] for col in inspect(c).get_columns("task_applies")}
    db.migrate()
    with db.engine.connect() as c:
        assert COLUMNS <= {col["name"] for col in inspect(c).get_columns("task_applies")}
    with db.session() as s:
        row = s.get(TaskApply, "a" * 32)
        assert (row.status, row.error) == ("applied", "was applied")  # the row survived
        assert (row.commit_state, row.commit_branch, row.commit_id, row.committed_at, row.commit_error) == ("", "", "", "", "")  # an apply from before this slice has no commit
        assert s.get(TaskRun, run) is not None


def test_migration_0018_goes_back_down_and_keeps_the_table_and_its_rows(tmp_path):
    db = database(tmp_path)
    run = a_run(db)
    with db.session() as s:
        s.add(raw_apply(run, id="b" * 32, commit_state="committed", commit_branch=BRANCH, commit_id="f" * 40, committed_at=STAMP))
    downgrade(db, "0017")
    with db.engine.connect() as c:
        assert "task_applies" in inspect(c).get_table_names()
        assert not COLUMNS & {col["name"] for col in inspect(c).get_columns("task_applies")}
        assert c.execute(text("SELECT count(*) FROM task_applies WHERE id = :id"), {"id": "b" * 32}).scalar_one() == 1  # a plain DROP COLUMN, not a rebuild: no row is lost (see 0006)
        assert c.execute(text("SELECT count(*) FROM task_runs WHERE id = :id"), {"id": run}).scalar_one() == 1


# ---- a restart -------------------------------------------------------------------------------------------------------------------------------


def test_recovery_marks_a_committing_apply_interrupted(tmp_path):
    db = database(tmp_path)
    ids: dict[str, str] = {}
    for state in ("committing", "committed", "interrupted", ""):
        row = raw_apply(a_run(db), status="applied", commit_state=state, commit_branch=BRANCH if state else "", commit_error=f"was {state}" if state else "")
        ids[state] = row.id
        with db.session() as s:
            s.add(row)
    with db.session() as s:
        s.add(raw_apply(a_run(db), status="applying"))
    assert db.recover_interrupted() == 2  # the commit and the apply that was writing, and nothing else
    with db.session() as s:
        rows = {r.id: r for r in s.execute(select(TaskApply)).scalars()}
    hit = rows[ids["committing"]]
    assert hit.commit_state == "interrupted" and hit.status == "applied" and hit.updated_at != STAMP  # the apply itself is as it was: its way back is intact
    assert BRANCH in hit.commit_error and "may" in hit.commit_error  # the words name the branch and do not claim it was or was not made
    for state in ("committed", "interrupted", ""):
        other = rows[ids[state]]
        assert (other.commit_state, other.commit_error, other.updated_at) == (state, f"was {state}" if state else "", STAMP)
    assert db.recover_interrupted() == 0  # and only once


# ---- what a page reads -----------------------------------------------------------------------------------------------------------------------


def test_commit_view_is_none_only_when_there_is_nothing_to_say():
    assert commit_view(raw_apply("r" * 32)) is None
    full = commit_view(raw_apply("r" * 32, commit_state="committed", commit_branch=BRANCH, commit_id="0123456789abcdef" * 2 + "01234567", committed_at=STAMP))
    assert full == {"state": "committed", "branch": BRANCH, "commit_id": "0123456789ab", "committed_at": STAMP, "error": ""}  # twelve characters of the id, enough to find it
    only_error = commit_view(raw_apply("r" * 32, commit_error="git could not make the branch."))
    assert only_error is not None and only_error["state"] == "" and only_error["error"] == "git could not make the branch."


def test_apply_view_carries_the_commit_and_never_a_path():
    row = raw_apply("r" * 32, commit_state="committed", commit_branch=BRANCH, commit_id="f" * 40, committed_at=STAMP)
    view = apply_view(row)
    assert view["commit"]["branch"] == BRANCH and view["commit"]["state"] == "committed"
    assert "f" * 40 not in json.dumps(view)  # never the whole id
    assert apply_view(raw_apply("r" * 32))["commit"] is None
    for state in ("committing",):  # while the branch is being made nothing can be undone or kept
        busy = apply_view(raw_apply("r" * 32, status="applied", commit_state=state))
        assert busy["can_undo"] is False and busy["can_keep"] is False
    assert apply_view(raw_apply("r" * 32, status="applied", commit_state="committed"))["can_undo"] is True  # a committed change can still be undone or kept


# ---- what a commit in progress blocks --------------------------------------------------------------------------------------------------------


def test_working_for_counts_a_committing_apply(ew):  # noqa: F811
    w = ew()
    w.person(1)
    a = w.uid(1)
    with w.db.session() as s:
        s.add(raw_row_for(a))
        s.flush()
        s.add(raw_apply("a" * 32, id="1" * 32, user_id=a, status="applied"))
    assert w.builder.working_for(a) == 0
    for state, expected in (("committing", 1), ("committed", 0), ("interrupted", 0), ("", 0)):
        with w.db.session() as s:
            s.get(TaskApply, "1" * 32).commit_state = state
        assert w.builder.working_for(a) == expected, state
    with w.db.session() as s:  # an apply that is writing and a commit in progress are counted once each, never twice for one row
        s.get(TaskApply, "1" * 32).commit_state = "committing"
        s.get(TaskApply, "1" * 32).status = "applying"
    assert w.builder.working_for(a) == 1


def raw_row_for(user: str):
    from test_task_runs import raw_row

    return raw_row(id="a" * 32, status="done", user_id=user)


def test_a_check_cannot_start_while_a_commit_is_being_made(make, root):
    lab = checking(make, root, FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK))
    live_apply(lab, "applied", commit_state="committing", commit_branch=BRANCH)
    with pytest.raises(WrongState) as caught:
        lab.checks.start(lab.rid, "none")
    assert str(caught.value) == "A commit of this change is being made right now. Wait for it to end, then check it."
    with lab.env.db.session() as s:
        assert s.query(TaskCheck).count() == 0  # and no row of a check was made


def test_a_check_still_starts_after_a_commit_has_ended(make, root):
    lab = checking(make, root, FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK))
    live_apply(lab, "applied", commit_state="committed", commit_branch=BRANCH)
    assert lab.checks.start(lab.rid, "none")["id"]


def test_undo_and_keep_refuse_while_committing(make, root):
    lab = checking(make, root)
    live_apply(lab, "applied", commit_state="committing", commit_branch=BRANCH)
    for act in (undo, keep):
        with pytest.raises(WrongState) as caught:
            act(lab)
        assert str(caught.value) == BUSY
    row = only_apply(lab)
    assert (row.status, row.commit_state) == ("applied", "committing")  # nothing was ended or removed


def test_delete_of_the_run_is_refused_while_committing(make, root):
    lab = checking(make, root)
    live_apply(lab, "applied", commit_state="committing", commit_branch=BRANCH)
    with pytest.raises(WrongState):
        lab.runs.delete(lab.rid)
    with lab.env.db.session() as s:
        assert s.get(TaskRun, lab.rid) is not None and s.query(TaskApply).count() == 1


@pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
@pytest.mark.parametrize("act", ["undo", "keep"])
def test_undo_or_keep_after_a_commit_still_works_and_names_the_branch(make, root, tmp_path, monkeypatch, act):
    isolate_git(monkeypatch, tmp_path)
    lab = checking(make, root)
    git(root, "-c", "init.defaultBranch=main", "init", "-q")
    git(root, "add", "-A")
    git(root, "-c", "user.name=Setup", "-c", "user.email=setup@example.com", "commit", "-q", "-m", "first")
    git(root, "branch", BRANCH)  # the branch a commit step would have made
    before = git(root, "rev-parse", f"refs/heads/{BRANCH}")
    applied = go(lab)
    assert applied["status"] == "applied"
    with lab.env.db.session() as s:
        row = s.get(TaskApply, applied["id"])
        row.commit_state, row.commit_branch, row.commit_id, row.committed_at = "committed", BRANCH, before, STAMP
    view = undo(lab) if act == "undo" else keep(lab)
    assert view["status"] == ("undone" if act == "undo" else "kept")
    assert view["commit"]["state"] == "committed" and view["commit"]["branch"] == BRANCH  # the record still says where the commit is
    assert git(root, "rev-parse", f"refs/heads/{BRANCH}") == before  # and nothing deleted or moved the branch


def test_erase_of_a_person_still_works_with_committed_applies(ew):  # noqa: F811
    w = ew()
    w.person(1)
    a = w.uid(1)
    with w.db.session() as s:
        s.add(raw_row_for(a))
        s.flush()
        s.add(raw_apply("a" * 32, id="1" * 32, user_id=a, status="applied", commit_state="committed", commit_branch=BRANCH, commit_id="f" * 40, committed_at=STAMP))
    owner = w.owner()
    block(owner, a)
    assert erase(owner, a, "p1@example.com").status_code == 200
    with w.db.session() as s:
        assert s.execute(select(TaskApply)).first() is None
