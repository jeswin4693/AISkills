"""Slice AX, task 5: apply, undo and keep through the service (`builder/task_applies.py`, docs/apply-change.md).

The writing itself is tested in test_apply_write.py; here is what the service adds around it: that nothing is written without the person's exact confirmation of exactly this change, that two
clicks write once, that a failed write leaves the folder as it was (or says exactly which files it did not put back), that undo never overwrites a later edit, that a run which still holds its way
back cannot be deleted, and that nobody else can see or touch it. A failed write is made with `os.replace` refusing, which is exactly what a file open in an editor does on Windows.
"""

from __future__ import annotations

import os
import subprocess
import threading
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_erase_person import block, erase, ew  # noqa: F401  (ew is a pytest fixture)
from test_plan_api import root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_runner_actions import link_to
from test_task_applies import applies, change_state, digest, live_apply, manual, proposals_of, set_run
from test_task_applies_db import raw_apply
from test_task_checks import checking, working_check
from test_task_runs import raw_row

from skillforge.builder import BadRequest, SessionNotFound, WrongState
from skillforge.builder import task_applies as service
from skillforge.conductor.actions import make_proposal
from skillforge.db import TaskApply, TaskCheck, TaskRun

APP = "from src.util import parse_config\n\n\ndef main():\n    return parse_config('y')\n"


def go(lab, **kw):
    given = kw.pop("digest", None)
    kw.setdefault("confirm_apply", True)
    return applies(lab).apply(lab.rid, digest=digest(lab) if given is None else given, **kw)


def undo(lab, **kw):
    kw.setdefault("confirm_undo", True)
    return applies(lab).undo(lab.rid, **kw)


def keep(lab, **kw):
    kw.setdefault("confirm_keep", True)
    return applies(lab).keep(lab.rid, **kw)


def rows(lab) -> list[TaskApply]:
    with lab.env.db.session() as s:
        return list(s.execute(select(TaskApply).where(TaskApply.run_id == lab.rid).order_by(TaskApply.created_at)).scalars())


def backups(lab) -> list[str]:
    folder = applies(lab).root
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def two_files(lab, root) -> None:
    """The run also proposes src/app.py (the plan allows it): the write is then src/app.py first and src/util.py second, in path order."""
    extra = make_proposal(root, "src/app.py", APP)
    change_state(lab, lambda st: st.proposals.__setitem__(extra.path, extra.as_dict()))


class Lock:
    """`os.replace` that refuses (as a file held by another program does) once it has been called more than `after` times, until `release()`."""

    def __init__(self, monkeypatch, after: int = 0) -> None:
        self.real, self.calls, self.after = os.replace, 0, after
        monkeypatch.setattr(os, "replace", self)

    def __call__(self, src, dst, *a, **k):
        self.calls += 1
        if self.after is not None and self.calls > self.after:
            raise PermissionError(13, "Permission denied")
        return self.real(src, dst, *a, **k)

    def release(self) -> None:
        self.after = None


# ---- apply -----------------------------------------------------------------------------------------------------------------------------------


def test_apply_writes_the_proposed_text_and_records_it(make, root):
    lab = checking(make, root)
    before, proposed = lab.tree(), proposals_of(lab)[0]
    view = go(lab)
    assert view["status"] == "applied" and view["live"] is True and view["can_undo"] and view["can_keep"] and view["error"] == ""
    assert (root / "src" / "util.py").read_bytes() == proposed.text.encode("utf-8")
    after = lab.tree()
    assert set(after) == set(before) and {p for p in after if after[p] != before[p]} == {"src/util.py"}  # nothing but the proposed file changed
    assert not list(root.rglob(".skillforge-apply-*"))  # and no temporary file is left behind
    (row,) = rows(lab)
    assert row.status == "applied" and row.digest == digest(lab) and row.dirs == []
    (record,) = row.files
    assert record["path"] == "src/util.py" and record["new"] is False and record["added"] == proposed.added and record["removed"] == proposed.removed
    assert len(record["before_sha"]) == len(record["after_sha"]) == 64
    assert backups(lab) == [row.id] and (applies(lab).root / row.id / "0").read_bytes() == before["src/util.py"]  # the original is kept aside, named by position, never by a path


def test_apply_of_two_files_writes_both_and_undo_restores_both(make, root):
    lab = checking(make, root)
    two_files(lab, root)
    before = lab.tree()
    view = go(lab)
    assert [f["path"] for f in view["files"]] == ["src/app.py", "src/util.py"]  # path order
    assert (root / "src" / "app.py").read_text(encoding="utf-8") == APP
    after = lab.tree()
    assert {p for p in after if after[p] != before[p]} == {"src/app.py", "src/util.py"}
    assert undo(lab)["status"] == "undone" and lab.tree() == before


def test_apply_needs_the_confirmation_the_fingerprint_and_the_acknowledgement(make, root):
    lab = checking(make, root)
    before, d = lab.tree(), digest(lab)
    for bad in (None, False, "yes", "true", 1, 0, []):
        with pytest.raises(BadRequest):
            applies(lab).apply(lab.rid, digest=d, confirm_apply=bad)  # only the boolean True is a confirmation
    for wrong in ("", "0" * 16, d[:-1], d[::-1], None):
        with pytest.raises(WrongState, match="not the change"):
            applies(lab).apply(lab.rid, digest=wrong, confirm_apply=True)  # the change the person saw is not the change the run holds
    assert lab.tree() == before and rows(lab) == [] and backups(lab) == []
    manual(lab, "tests_regressed")
    for ack in ("", "patch_fails", "yes", "nothing_found", "TESTS_REGRESSED"):
        with pytest.raises(BadRequest, match="tests_regressed"):
            go(lab, acknowledge=ack)
    assert lab.tree() == before and rows(lab) == []
    assert go(lab, acknowledge="tests_regressed")["status"] == "applied"  # with exactly its code, it goes through


@pytest.mark.parametrize("found", [None, "stale", "nothing_found", "not_run"])
def test_no_check_a_stale_check_and_a_clean_check_need_no_acknowledgement(make, root, found):
    lab = checking(make, root)
    if found:
        manual(lab, found)
    assert go(lab)["status"] == "applied"


@pytest.mark.parametrize("found", ["patch_fails", "syntax_errors"])
def test_each_worrying_outcome_needs_its_own_code(make, root, found):
    lab = checking(make, root)
    manual(lab, found)
    with pytest.raises(BadRequest, match=found):
        go(lab, acknowledge="tests_regressed")  # another code is not this one
    assert go(lab, acknowledge=found)["status"] == "applied"


def test_a_file_changed_since_the_run_read_it_is_refused_in_words_and_nothing_is_written(make, root):
    lab = checking(make, root)
    d = digest(lab)
    (root / "src" / "util.py").write_text("def parse_config(path):\n    return None  # a person's edit\n", encoding="utf-8")
    before = lab.tree()
    with pytest.raises(WrongState, match="changed since the run read it"):
        applies(lab).apply(lab.rid, digest=d, confirm_apply=True)
    assert lab.tree() == before and rows(lab) == [] and backups(lab) == []


def test_every_reason_is_in_the_refusal_and_at_most_ten_are_listed():
    reasons = [f"Reason {i}." for i in range(1, 13)]
    text = service.reasons_text(reasons)
    assert "Reason 1." in text and "Reason 10." in text and "Reason 11." not in text and "(and 2 more)" in text
    assert service.reasons_text(["Only one."]) .endswith("Only one.")


def test_the_refusal_names_every_reason_not_the_first(make, root):
    lab = checking(make, root)
    working_check(lab)
    live_apply(lab, "applied")
    with pytest.raises(WrongState) as caught:
        go(lab)
    assert "check" in str(caught.value) and "already applied" in str(caught.value)


# ---- two clicks, a live apply, a check ------------------------------------------------------------------------------------------------------


def test_two_applies_at_the_same_moment_write_once(make, root):
    lab = checking(make, root)
    d, gate, results = digest(lab), threading.Barrier(2), []

    def worker():
        gate.wait()
        try:
            results.append(("ok", applies(lab).apply(lab.rid, digest=d, confirm_apply=True)["status"]))
        except WrongState as exc:
            results.append(("refused", str(exc)))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(kind for kind, _ in results) == ["ok", "refused"], results
    assert [r.status for r in rows(lab)] == ["applied"] and len(backups(lab)) == 1


def test_a_second_apply_while_one_is_live_is_refused(make, root):
    lab = checking(make, root)
    go(lab)
    after = lab.tree()
    with pytest.raises(WrongState, match="already applied"):
        go(lab)
    assert lab.tree() == after and len(rows(lab)) == 1 and len(backups(lab)) == 1


def test_a_run_with_a_working_check_cannot_be_applied(make, root):
    lab = checking(make, root)
    working_check(lab)
    before = lab.tree()
    with pytest.raises(WrongState, match="check"):
        go(lab)
    assert lab.tree() == before and rows(lab) == []


def test_a_check_cannot_be_started_while_an_apply_is_writing(make, root):
    lab = checking(make, root)
    live_apply(lab, "applying")
    with pytest.raises(WrongState, match="being applied"):
        lab.checks.start(lab.rid, "none")
    with lab.env.db.session() as s:
        assert s.execute(select(TaskCheck)).first() is None  # no row was made


def test_a_check_can_be_started_once_the_change_is_applied(make, root):
    lab = checking(make, root)
    go(lab)
    assert lab.checks.start(lab.rid, "none")["status"] in ("working", "done")  # it will say the files are not as the run read them: that is its job, and a refusal would hide it


# ---- a write that fails ----------------------------------------------------------------------------------------------------------------------


def test_a_failed_write_is_failed_with_a_clean_restore_and_no_backup_left(make, root, monkeypatch):
    lab = checking(make, root)
    before = lab.tree()
    lock = Lock(monkeypatch, after=0)  # every replace is refused
    view = go(lab)
    assert view["status"] == "failed" and view["live"] is False and not view["can_undo"] and not view["can_keep"]
    assert "Nothing in your folder was changed" in view["error"]
    assert lab.tree() == before and backups(lab) == [] and not list(root.rglob(".skillforge-apply-*"))
    assert [r.status for r in rows(lab)] == ["failed"]
    lock.release()
    assert go(lab)["status"] == "applied"  # a failed apply holds nothing: the run can be applied when whatever held the file lets go


def test_a_failed_restore_is_restore_failed_with_the_backup_kept_and_undo_is_offered(make, root, monkeypatch):
    lab = checking(make, root)
    two_files(lab, root)
    before = lab.tree()
    lock = Lock(monkeypatch, after=1)  # src/app.py is written; then nothing can be replaced, not even the way back
    view = go(lab)
    assert view["status"] == "restore_failed" and view["live"] is True and view["can_undo"] and view["can_keep"]
    assert "src/app.py" in view["error"] and "backup" in view["error"].lower()
    (row,) = rows(lab)
    assert backups(lab) == [row.id] and (applies(lab).root / row.id / "0").read_bytes() == before["src/app.py"]  # the way back is kept
    assert (root / "src" / "app.py").read_text(encoding="utf-8") == APP and (root / "src" / "util.py").read_bytes() == before["src/util.py"]  # and the folder is reported as it is
    lock.release()
    assert undo(lab)["status"] == "undone"  # undo is offered, and when the file is free it puts everything back
    assert lab.tree() == before and backups(lab) == []


def test_a_new_apply_is_refused_while_restore_failed_exists(make, root):
    lab = checking(make, root)
    live_apply(lab, "restore_failed")
    with pytest.raises(WrongState, match="Restore the originals"):
        go(lab)


def test_an_unexpected_error_leaves_an_interrupted_apply_and_never_a_stuck_one(make, root, monkeypatch):
    lab = checking(make, root)

    def boom(*a, **k):
        raise RuntimeError("secret detail: C:/Users/somebody/project")

    before = lab.tree()
    monkeypatch.setattr(service, "write_all", boom)
    view = go(lab)
    assert view["status"] == "interrupted" and view["can_undo"] and "Restore the originals" in view["error"]
    assert "secret detail" not in view["error"] and "somebody" not in view["error"]  # recorded without its text: it could hold a path
    assert [r.status for r in rows(lab)] == ["interrupted"]  # never left as `applying`, which would hold the run until the server restarted
    assert undo(lab)["status"] == "undone"  # nothing was written, so every file is as it was and undo only closes the record
    assert lab.tree() == before


# ---- undo ------------------------------------------------------------------------------------------------------------------------------------


def test_undo_restores_the_original_bytes_and_the_run_can_be_applied_again(make, root):
    lab = checking(make, root)
    before = lab.tree()
    go(lab)
    view = undo(lab)
    assert view["status"] == "undone" and view["live"] is False and not view["can_undo"]
    assert lab.tree() == before and backups(lab) == []  # byte for byte, and the backup is no longer needed
    assert go(lab)["status"] == "applied"
    assert [r.status for r in rows(lab)] == ["undone", "applied"] and len(backups(lab)) == 1


def test_undo_refuses_after_an_edit_names_the_file_and_changes_nothing(make, root):
    lab = checking(make, root)
    go(lab)
    (root / "src" / "util.py").write_text("def parse_config(path):\n    return 42  # edited after the apply\n", encoding="utf-8")
    after = lab.tree()
    with pytest.raises(WrongState) as caught:
        undo(lab)
    assert "src/util.py" in str(caught.value) and "nothing was undone" in str(caught.value)
    assert lab.tree() == after and [r.status for r in rows(lab)] == ["applied"] and len(backups(lab)) == 1  # the edit is untouched and the way back is still kept


def test_undo_works_after_the_person_committed_the_change(make, root):
    """Committing leaves the file exactly as it was applied, so undo restores it: no git is needed or asked."""
    lab = checking(make, root)
    before = lab.tree()
    go(lab)
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")  # a folder that now has history
    assert undo(lab)["status"] == "undone"
    assert {p: b for p, b in lab.tree().items() if not p.startswith(".git/")} == before
    assert (root / ".git" / "HEAD").read_text(encoding="utf-8") == "ref: refs/heads/main\n"


def test_undo_of_an_interrupted_apply_is_the_restore(make, root):
    lab = checking(make, root)
    two_files(lab, root)
    before = lab.tree()
    view = go(lab)
    (root / "src" / "util.py").write_bytes(before["src/util.py"])  # the server stopped after the first file: the second is still as it was
    with lab.env.db.session() as s:
        s.get(TaskApply, view["id"]).status = "applying"
    assert lab.env.db.recover_interrupted() >= 1
    assert applies(lab).preview(lab.rid)["apply"]["status"] == "interrupted"
    assert undo(lab)["status"] == "undone"
    assert lab.tree() == before and backups(lab) == []


def test_undo_and_keep_need_the_confirmation(make, root):
    lab = checking(make, root)
    go(lab)
    for bad in (None, False, "yes", 1):
        with pytest.raises(BadRequest):
            applies(lab).undo(lab.rid, confirm_undo=bad)
        with pytest.raises(BadRequest):
            applies(lab).keep(lab.rid, confirm_keep=bad)
    assert [r.status for r in rows(lab)] == ["applied"]


def test_undo_and_keep_of_nothing_are_refused_in_words(make, root):
    lab = checking(make, root)
    for call in (undo, keep):
        with pytest.raises(WrongState, match="nothing"):
            call(lab)
    live_apply(lab, "applying")
    for call in (undo, keep):
        with pytest.raises(WrongState, match="writing"):
            call(lab)  # not while it is still writing


def test_undo_goes_back_even_when_the_plan_was_reopened(make, root):
    lab = checking(make, root)
    before = lab.tree()
    go(lab)
    assert lab.env.client.post(f"/api/plans/{lab.pid}/reopen").status_code == 200
    assert undo(lab)["status"] == "undone" and lab.tree() == before  # a way back is never conditional on the plan


def test_a_record_with_a_path_outside_the_folder_is_refused_and_nothing_is_touched(make, root, tmp_path):
    lab = checking(make, root)
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"not yours\n")
    bad = {"path": "../outside.txt", "new": True, "before_sha": "", "after_sha": "a" * 64, "added": 1, "removed": 0}
    with lab.env.db.session() as s:
        s.add(raw_apply(lab.rid, status="applied", files=[bad]))
    with pytest.raises(WrongState, match="damaged"):
        undo(lab)
    assert outside.read_bytes() == b"not yours\n"


def test_undo_refuses_a_file_reached_through_a_link_made_after_the_apply(make, root, tmp_path):
    lab = checking(make, root)
    go(lab)
    applied = (root / "src" / "util.py").read_bytes()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "util.py").write_bytes(applied)  # holds exactly what the apply wrote, so a hash alone would call it "applied"
    moved = root / "src_moved"
    (root / "src").rename(moved)
    if not link_to(outside, root / "src"):
        pytest.skip("this computer cannot make a folder link")
    with pytest.raises(WrongState):
        undo(lab)
    assert (outside / "util.py").read_bytes() == applied  # nothing was written through the link


# ---- keep, delete ----------------------------------------------------------------------------------------------------------------------------


def test_keep_drops_the_backup_and_the_run_can_then_be_deleted(make, root):
    lab = checking(make, root)
    go(lab)
    with pytest.raises(WrongState, match="Undo it, or choose Keep this change, first"):
        lab.runs.delete(lab.rid)
    applied = (root / "src" / "util.py").read_bytes()
    view = keep(lab)
    assert view["status"] == "kept" and view["live"] is False and not view["can_undo"] and not view["can_keep"]
    assert backups(lab) == [] and (root / "src" / "util.py").read_bytes() == applied  # the change stays, the backup goes
    lab.runs.delete(lab.rid)
    with lab.env.db.session() as s:
        assert s.get(TaskRun, lab.rid) is None and s.execute(select(TaskApply)).first() is None


def test_a_run_with_a_live_apply_cannot_be_deleted_and_one_with_only_history_can(make, root):
    lab = checking(make, root)
    for status in ("applying", "applied", "interrupted", "restore_failed", "undone", "failed", "kept"):
        run = uuid.uuid4().hex  # a run of its own for each status
        with lab.env.db.session() as s:
            s.add(raw_row(id=run, status="done"))
            s.flush()
            s.add(raw_apply(run, status=status))
        if status in ("applying", "applied", "interrupted", "restore_failed"):
            with pytest.raises(WrongState, match="Undo it, or choose Keep this change, first"):
                lab.runs.delete(run)
            with lab.env.db.session() as s:
                assert s.get(TaskRun, run) is not None and s.get(TaskApply, s.execute(select(TaskApply.id).where(TaskApply.run_id == run)).scalar_one()) is not None
        else:
            lab.runs.delete(run)  # history alone does not hold the run
            with lab.env.db.session() as s:
                assert s.get(TaskRun, run) is None


def test_deleting_a_run_leaves_no_apply_backup_folder(make, root):
    lab = checking(make, root)
    go(lab)
    undo(lab)
    lab.runs.delete(lab.rid)
    assert backups(lab) == []


def test_a_delete_and_an_apply_at_the_same_moment_have_exactly_one_winner(make, root, monkeypatch):
    """Review of slice AX, Important 2: Delete looked, found no live apply, and was about to delete when the other window's Apply claimed, wrote the folder, and lost its record to the delete (its
    backup was then swept at the next start). Delete now holds the same lock as an apply's claim, so the apply must WAIT for it and then find the run gone."""
    lab = checking(make, root)
    before = lab.tree()
    real, other = Session.delete, {}

    def delete(self, obj):
        if isinstance(obj, TaskRun) and "thread" not in other:  # Delete has made its three looks and is about to delete the run

            def apply_in_the_other_window():
                try:
                    other["view"] = go(lab)
                except Exception as exc:  # noqa: BLE001 - the test reads what it was
                    other["error"] = exc

            other["thread"] = threading.Thread(target=apply_in_the_other_window)
            other["thread"].start()
            other["thread"].join(0.5)
            other["waited"] = other["thread"].is_alive()  # it is waiting for the delete to finish, not writing
        return real(self, obj)

    monkeypatch.setattr(Session, "delete", delete)
    lab.runs.delete(lab.rid)
    other["thread"].join(10)
    assert other["waited"] is True
    assert "view" not in other and isinstance(other.get("error"), SessionNotFound)  # the apply found no run
    assert lab.tree() == before  # the folder was not touched
    assert rows(lab) == [] and backups(lab) == []  # and no record or backup was left behind


def test_a_run_deleted_right_after_a_failed_apply_ended_does_not_crash_the_answer(make, root, monkeypatch):
    """Review of slice AX, Important 2 (the other half): `failed` is not a live status, so the run can be deleted the moment the apply ends, and the answer, read from the database afterwards, was
    `apply_view(None)`: a 500 after the action had happened. The answer is now read in the same transaction that ended the apply."""
    lab = checking(make, root)
    Lock(monkeypatch)  # every replace is refused: the write fails and is put back
    dropped = service.TaskApplies._drop

    def drop_then_the_run_is_deleted(self, backup):
        found = dropped(self, backup)
        lab.runs.delete(lab.rid)  # the person's other window deletes the run right after the apply ended
        return found

    monkeypatch.setattr(service.TaskApplies, "_drop", drop_then_the_run_is_deleted)
    view = go(lab)
    assert view["status"] == "failed" and view["live"] is False


# ---- work, erase, sweep ----------------------------------------------------------------------------------------------------------------------


def test_working_for_counts_an_applying_row_and_erase_waits(ew):  # noqa: F811
    w = ew()
    w.person(1)
    a = w.uid(1)
    with w.db.session() as s:
        s.add(raw_row(id="a" * 32, status="done", user_id=a))
        s.flush()
        s.add(raw_apply("a" * 32, id="1" * 32, user_id=a, status="applied"))
    assert w.builder.working_for(a) == 0  # a change that is applied is not work
    with w.db.session() as s:
        s.get(TaskApply, "1" * 32).status = "applying"
    assert w.builder.working_for(a) == 1
    owner = w.owner()
    block(owner, a)
    refused = erase(owner, a, "p1@example.com")
    assert refused.status_code == 409 and "work running" in refused.json()["detail"]
    with w.db.session() as s:
        s.get(TaskApply, "1" * 32).status = "interrupted"
    assert erase(owner, a, "p1@example.com").status_code == 200


def test_erasing_a_person_removes_their_apply_rows_and_nobody_elses(ew):  # noqa: F811
    w = ew()
    w.person(1)
    w.person(2)
    a, b = w.uid(1), w.uid(2)
    with w.db.session() as s:
        s.add_all([raw_row(id="a" * 32, status="done", user_id=a), raw_row(id="b" * 32, status="done", user_id=b)])
        s.flush()
        s.add_all([raw_apply("a" * 32, user_id=a, status="applied"), raw_apply("b" * 32, user_id=b, status="applied")])
    owner = w.owner()
    block(owner, a)
    assert erase(owner, a, "p1@example.com").status_code == 200
    with w.db.session() as s:
        assert [x.user_id for x in s.execute(select(TaskApply)).scalars()] == [b]


def test_erasing_a_person_removes_an_apply_of_theirs_even_if_it_sits_on_somebody_elses_run(ew):  # noqa: F811
    """The database cascades an apply away with ITS RUN, so one owned by the erased person but attached to another person's run is only removed by the explicit delete."""
    w = ew()
    w.person(1)
    w.person(2)
    a, b = w.uid(1), w.uid(2)
    with w.db.session() as s:
        s.add_all([raw_row(id="a" * 32, status="done", user_id=a), raw_row(id="b" * 32, status="done", user_id=b)])
        s.flush()
        s.add_all([raw_apply("b" * 32, id="1" * 32, user_id=b, status="undone"), raw_apply("b" * 32, id="2" * 32, user_id=a, status="kept")])
    owner = w.owner()
    block(owner, a)
    assert erase(owner, a, "p1@example.com").status_code == 200
    with w.db.session() as s:
        assert [x.id for x in s.execute(select(TaskApply)).scalars()] == ["1" * 32]


def test_sweep_removes_a_backup_folder_no_live_row_owns_and_keeps_a_live_ones(make, root, tmp_path):
    lab = checking(make, root)
    service_ = applies(lab)
    base = service_.root
    base.mkdir(parents=True, exist_ok=True)
    live, history = live_apply(lab, "applied"), "9" * 32
    with lab.env.db.session() as s:
        s.add(raw_apply(lab.rid, id=history, status="undone"))
    for name in (live, "8" * 32, history):
        (base / name).mkdir()
        (base / name / "0").write_bytes(b"original\n")
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep\n", encoding="utf-8")
    link = base / ("7" * 32)
    linked = link_to(outside, link)
    assert service_.sweep() == 2  # the stray folder and the history row's leftover
    assert [p.name for p in base.iterdir() if p.name in (live, "8" * 32, history)] == [live]
    assert (base / live / "0").read_bytes() == b"original\n"
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep\n"  # a link is never followed
    if linked:
        assert link.exists()  # and never removed here: it is not something an apply makes


def test_sweep_with_no_folder_yet_is_zero(make, root):
    lab = checking(make, root)
    assert not applies(lab).root.exists() and applies(lab).sweep() == 0


# ---- no process, and whose it is ------------------------------------------------------------------------------------------------------------


def test_apply_and_undo_never_use_git_or_any_process(make, root, monkeypatch):
    lab = checking(make, root)

    def no_process(*args, **kwargs):
        raise AssertionError("a process was started")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    monkeypatch.setattr(os, "system", no_process)
    go(lab)
    undo(lab)
    go(lab)
    keep(lab)


def test_another_persons_run_is_a_404_for_apply_undo_and_keep(make, root):
    lab = checking(make, root)
    go(lab)
    before = lab.tree()
    other = "f" * 32
    for call in (
        lambda: applies(lab).apply(lab.rid, digest=digest(lab), confirm_apply=True, user=other),
        lambda: applies(lab).undo(lab.rid, confirm_undo=True, user=other),
        lambda: applies(lab).keep(lab.rid, confirm_keep=True, user=other),
    ):
        with pytest.raises(SessionNotFound):
            call()
    assert lab.tree() == before and [r.status for r in rows(lab)] == ["applied"]


# ---- two windows at once, and a folder that became another project ---------------------------------------------------------------------------------


def test_a_rival_apply_that_claims_between_the_look_and_the_claim_is_refused_and_nothing_is_written(make, root, monkeypatch):
    lab = checking(make, root)
    looked, before = service.TaskApplies._look, lab.tree()

    def look_then_the_other_window_claims(self, rid, user):
        found = looked(self, rid, user)  # this request has read a change that is allowed...
        live_apply(lab)  # ...and then the other window's apply lands first
        return found

    monkeypatch.setattr(service.TaskApplies, "_look", look_then_the_other_window_claims)  # on the class: the builder makes a new service object on every access
    with pytest.raises(WrongState) as caught:
        go(lab)
    assert "still holds its backup" in str(caught.value)  # refused by the claim's own look, in its own words
    assert lab.tree() == before and len(rows(lab)) == 1 and backups(lab) == []  # only the rival's row exists, and nothing was written or copied


def test_the_database_refuses_a_second_live_apply_even_when_the_code_does_not_see_one(make, root, monkeypatch):
    lab = checking(make, root)
    live_apply(lab)
    monkeypatch.setattr(service, "LIVE", ())  # blind: nothing counts as live to the code, so only the database's own unique rule is left
    before = lab.tree()
    with pytest.raises(WrongState) as caught:
        go(lab)
    assert str(caught.value) == "Another apply of this change is going. Reload the page."  # the database's refusal becomes words, never a crash
    assert lab.tree() == before and len(rows(lab)) == 1


def test_a_check_that_starts_between_the_look_and_the_claim_stops_the_apply(make, root, monkeypatch):
    lab = checking(make, root)
    looked, before = service.TaskApplies._look, lab.tree()

    def look_then_a_check_starts(self, rid, user):
        found = looked(self, rid, user)
        working_check(lab)  # a check of this change starts in the other window
        return found

    monkeypatch.setattr(service.TaskApplies, "_look", look_then_a_check_starts)
    with pytest.raises(WrongState) as caught:
        go(lab)
    assert "check of this change is still going" in str(caught.value)
    assert lab.tree() == before and rows(lab) == [] and backups(lab) == []


def test_undo_is_refused_when_the_folder_has_become_another_project(make, root):
    lab = checking(make, root)
    go(lab)
    applied = lab.tree()
    set_run(lab, repo_name="some-other-project")  # the run was made for another repository than the one the folder is now
    with pytest.raises(BadRequest) as caught:
        undo(lab)
    assert "some-other-project" in str(caught.value) and "not" in str(caught.value)
    assert lab.tree() == applied and [r.status for r in rows(lab)] == ["applied"] and len(backups(lab)) == 1  # nothing was put back, and the way back is kept
