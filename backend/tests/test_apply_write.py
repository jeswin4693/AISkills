"""Slice AX, task 2: writing an apply all or nothing, and undoing it exactly (`conductor/apply.py`, docs/apply-change.md).

Every test works in a folder under `tmp_path` and a backup folder beside it. Failures are made by replacing `os.replace` (what a Windows file that is open in an editor does is exactly
this: a PermissionError), so the restore, the read-back and the undo are exercised without a real locked file.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from test_apply_plan import plan, proposal, put, tree
from test_runner_actions import link_to

from skillforge.conductor import apply as ap


def project(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "proj"
    root.mkdir()
    return root, tmp_path / "data" / "applies" / "a1b2c3"


def three(tmp_path: Path):
    """A project with two existing files and a new file in a new folder, planned. Path order: a.py, b.py, sub/deep/new.py."""
    root, backup = project(tmp_path)
    put(root, "a.py", b"a = 1\n")
    put(root, "b.py", b"\xef\xbb\xbfb = 1\r\nc = 2\r\n")
    made = [proposal(root, "a.py", "a = 2\n"), proposal(root, "b.py", "b = 2\nc = 2\n"), proposal(root, "sub/deep/new.py", "n = 1\n")]
    files = plan(root, made)
    return root, backup, files, ap.missing_dirs(root, files)


def failing_replace(monkeypatch, *, on: set[int] | None = None, after: int | None = None):
    """`os.replace` that raises a PermissionError on the n-th call (`on`) or on every call after the n-th (`after`), and otherwise does the real thing."""
    real = os.replace
    calls = {"n": 0}

    def replace(src, dst, *a, **k):
        calls["n"] += 1
        if (on is not None and calls["n"] in on) or (after is not None and calls["n"] > after):
            raise PermissionError(13, "Permission denied")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", replace)
    return calls


# ---- writing ---------------------------------------------------------------------------------------------------------------------------------


def test_write_all_writes_exact_bytes_and_keeps_every_original_aside(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    ap.write_all(root, files, dirs, backup)
    for f in files:
        assert (root / f.path).read_bytes() == f.after
    assert (backup / "0").read_bytes() == b"a = 1\n"  # named by the file's place in path order, never by its path
    assert (backup / "1").read_bytes() == b"\xef\xbb\xbfb = 1\r\nc = 2\r\n"
    assert not (backup / "2").exists()  # a new file has no original
    assert (root / "sub" / "deep").is_dir()
    assert not list(root.rglob("*.tmp")) and not list(root.rglob(".skillforge-apply-*"))


@pytest.mark.skipif(os.name == "nt", reason="Windows has no execute bit")
def test_an_executable_file_stays_executable(tmp_path):
    root, backup = project(tmp_path)
    put(root, "run.sh", b"echo 1\n")
    os.chmod(root / "run.sh", 0o755)
    files = plan(root, [proposal(root, "run.sh", "echo 2\n")])
    ap.write_all(root, files, [], backup)
    assert (root / "run.sh").read_bytes() == b"echo 2\n"
    assert os.stat(root / "run.sh").st_mode & 0o777 == 0o755


def test_a_backup_folder_that_already_exists_is_a_failure_and_nothing_is_written(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    backup.mkdir(parents=True)
    before = tree(root)
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, dirs, backup)
    assert caught.value.restored is True and caught.value.left == []
    assert tree(root) == before and not (root / "sub").exists()


# ---- a write that fails ----------------------------------------------------------------------------------------------------------------------


def test_a_failure_in_the_second_file_restores_the_first_and_says_so(tmp_path, monkeypatch):
    root, backup, files, dirs = three(tmp_path)
    before = tree(root)
    failing_replace(monkeypatch, on=set(range(2, 2 + ap.ATTEMPTS)))  # the second file stays locked through every try (open in an editor, read-only)
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, dirs, backup)
    assert caught.value.restored is True and caught.value.left == []
    assert "nothing in your folder was changed" in str(caught.value).lower()
    assert tree(root) == before  # every file as it was, the new file and its folders gone
    assert not (root / "sub").exists()
    assert not list(root.rglob("*.tmp"))
    assert "b.py" in str(caught.value)  # it names the file that could not be written


def test_a_lock_that_lets_go_after_a_moment_is_waited_out_when_writing(tmp_path, monkeypatch):
    root, backup, files, dirs = three(tmp_path)
    failing_replace(monkeypatch, on={1})  # a virus scanner or an indexer holds the first file for an instant, then lets go
    ap.write_all(root, files, dirs, backup)
    for f in files:
        assert (root / f.path).read_bytes() == f.after


def test_a_lock_that_lets_go_after_a_moment_is_waited_out_when_undoing(tmp_path, monkeypatch):
    root, backup, files, dirs = three(tmp_path)
    before = tree(root)
    ap.write_all(root, files, dirs, backup)
    failing_replace(monkeypatch, on={1})
    ap.undo_all(root, files, dirs, backup)
    assert tree(root) == before


def test_when_the_restore_also_fails_it_says_exactly_which_files_are_not_original_and_keeps_the_backup(tmp_path, monkeypatch):
    root, backup, files, dirs = three(tmp_path)
    failing_replace(monkeypatch, after=1)  # the first file is written; then nothing can be replaced, not even the way back
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, dirs, backup)
    assert caught.value.restored is False and caught.value.left == ["a.py"]
    assert "a.py" in str(caught.value) and "backup" in str(caught.value).lower()
    assert (backup / "0").read_bytes() == b"a = 1\n"  # the way back is kept
    assert (root / "a.py").read_bytes() == files[0].after  # and the file is reported, not hidden


def test_a_file_edited_between_the_plan_and_its_write_stops_the_apply_and_keeps_the_edit(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    put(root, "b.py", b"b = 1  # a person's edit, a moment ago\n")
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, dirs, backup)
    assert caught.value.restored is True
    assert (root / "b.py").read_bytes() == b"b = 1  # a person's edit, a moment ago\n"  # never overwritten
    assert (root / "a.py").read_bytes() == b"a = 1\n"  # the one already written is put back


def test_a_new_file_that_appeared_between_the_plan_and_its_write_is_never_overwritten(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    (root / "sub" / "deep").mkdir(parents=True)
    put(root, "sub/deep/new.py", b"somebody made this\n")
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, dirs, backup)
    assert caught.value.restored is True
    assert (root / "sub" / "deep" / "new.py").read_bytes() == b"somebody made this\n"
    assert (root / "a.py").read_bytes() == b"a = 1\n"


def test_a_link_swapped_in_after_the_plan_is_refused_and_the_target_outside_is_untouched(tmp_path):
    root, backup = project(tmp_path)
    put(root, "real/a.py", b"a = 1\n")
    files = plan(root, [proposal(root, "real/a.py", "a = 2\n")])
    outside = tmp_path / "outside"
    put(outside, "a.py", b"a = 1\n")
    (root / "real" / "a.py").unlink()
    (root / "real").rmdir()
    if not link_to(outside, root / "real"):
        pytest.skip("this computer cannot make a folder link")
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, [], backup)
    assert caught.value.restored is True and "link" in str(caught.value)
    assert (outside / "a.py").read_bytes() == b"a = 1\n"


def test_the_read_back_catches_a_file_that_no_longer_holds_what_was_written_and_leaves_it_alone(tmp_path, monkeypatch):
    """Code cannot tell "the disk did not keep it" from "a person saved over it" (they look the same: other bytes), and the second is far more likely. So the restore never forces a file the
    read-back found wrong: it is left as found, named, and the originals stay in the backup (review of slice AX, Important 1)."""
    root, backup, files, dirs = three(tmp_path)
    before = tree(root)
    real = os.replace
    done = {"n": 0}

    def replace_then_other_bytes(src, dst, *a, **k):
        real(src, dst, *a, **k)
        done["n"] += 1
        if done["n"] == 1:
            Path(dst).write_bytes(b"other bytes")

    monkeypatch.setattr(os, "replace", replace_then_other_bytes)
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, dirs, backup)
    assert caught.value.restored is False and caught.value.left == ["a.py"]  # named as not put back, so the record says so and keeps the way back
    assert "left as it is" in str(caught.value) and "Nothing in your folder was changed" not in str(caught.value)  # never claims clean when it is not
    after = tree(root)
    assert after["a.py"] == b"other bytes"  # not overwritten with the original
    assert {p: b for p, b in after.items() if p != "a.py"} == {p: b for p, b in before.items() if p != "a.py"}  # everything else is put back, and the new folder is gone
    assert (backup / "0").read_bytes() == b"a = 1\n"  # the original of the file left alone is still kept


@pytest.mark.parametrize("edited", ["a.py", "sub/deep/new.py"])
def test_a_file_a_person_saved_after_it_was_written_is_not_overwritten_or_deleted_by_the_read_back(tmp_path, monkeypatch, edited):
    """The person's editor saves a file that was already written, after the last file is written and before the read-back looks. An existing file must not be put back over their text, and a new
    file must not be deleted (review of slice AX, Important 1)."""
    root, backup, files, dirs = three(tmp_path)  # path order: a.py, b.py, sub/deep/new.py
    real = os.replace

    def replace(src, dst, *a, **k):
        real(src, dst, *a, **k)
        if str(dst).endswith("new.py"):  # the last file is in place...
            (root / edited).write_bytes(b"mine = True\n")  # ...and the person saves another one a moment before the read-back

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, dirs, backup)
    assert caught.value.restored is False and caught.value.left == [edited]
    assert (root / edited).read_bytes() == b"mine = True\n"  # their text is still there
    assert backup.is_dir()  # the way back is kept for the caller


# ---- undo ------------------------------------------------------------------------------------------------------------------------------------


def test_undo_puts_originals_back_exactly_removes_new_files_and_their_folders(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    before = tree(root)
    ap.write_all(root, files, dirs, backup)
    assert tree(root) != before
    ap.undo_all(root, files, dirs, backup)
    assert tree(root) == before
    assert not (root / "sub").exists()


def test_undo_refuses_a_file_edited_since_and_changes_nothing(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    ap.write_all(root, files, dirs, backup)
    put(root, "b.py", b"b = 99  # edited after the apply\n")
    snapshot = tree(root)
    with pytest.raises(ap.UndoRefused) as caught:
        ap.undo_all(root, files, dirs, backup)
    assert caught.value.changed == ["b.py"] and "b.py" in str(caught.value)
    assert tree(root) == snapshot  # the other two are still applied: nothing was changed


def test_undo_accepts_a_half_written_apply(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    original = tree(root)
    ap.write_all(root, files, dirs, backup)
    put(root, "b.py", original["b.py"])  # the server stopped after the first file, so file 2 is still the original...
    (root / "sub" / "deep" / "new.py").unlink()  # ...and the new file was never made
    ap.undo_all(root, files, dirs, backup)
    assert tree(root) == original
    assert not (root / "sub").exists()


def test_undo_refuses_a_file_reached_through_a_link_made_after_the_apply_and_writes_nothing_through_it(tmp_path):
    """A hash alone would call the file below "applied" (the folder it sits in now holds exactly the bytes the apply wrote), and the undo would then write the original THROUGH the link."""
    root, backup = project(tmp_path)
    put(root, "real/a.py", b"a = 1\n")
    files = plan(root, [proposal(root, "real/a.py", "a = 2\n")])
    ap.write_all(root, files, [], backup)
    outside = tmp_path / "outside"
    put(outside, "a.py", files[0].after)
    (root / "real" / "a.py").unlink()
    (root / "real").rmdir()
    if not link_to(outside, root / "real"):
        pytest.skip("this computer cannot make a folder link")
    with pytest.raises(ap.UndoRefused) as caught:
        ap.undo_all(root, files, [], backup)
    assert caught.value.changed == ["real/a.py"]
    assert (outside / "a.py").read_bytes() == files[0].after  # nothing was written through the link


def test_undo_leaves_a_file_that_is_already_original_alone(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    ap.write_all(root, files, dirs, backup)
    put(root, "b.py", b"\xef\xbb\xbfb = 1\r\nc = 2\r\n")
    stamp = os.stat(root / "b.py").st_mtime_ns
    ap.undo_all(root, files, dirs, backup)
    assert os.stat(root / "b.py").st_mtime_ns == stamp


def test_undo_removes_the_temporary_file_a_crashed_write_left_and_only_this_applys(tmp_path):
    """A server that stops between writing a temporary file and moving it leaves `.skillforge-apply-<id>-<n>.tmp` holding the PROPOSED text in the person's folder. Restoring the originals must
    clear it (review of slice AX, Minor 1), but never a file another apply, or the person, made (their name is not this apply's)."""
    root, backup, files, dirs = three(tmp_path)
    original = tree(root)
    ap.write_all(root, files, dirs, backup)
    put(root, f".skillforge-apply-{backup.name}-1.tmp", b"half written\n")  # this apply's, beside b.py
    put(root, ".skillforge-apply-someone-else-1.tmp", b"not ours\n")
    ap.undo_all(root, files, dirs, backup)
    assert not (root / f".skillforge-apply-{backup.name}-1.tmp").exists()
    assert (root / ".skillforge-apply-someone-else-1.tmp").read_bytes() == b"not ours\n"
    assert {p: b for p, b in tree(root).items() if p != ".skillforge-apply-someone-else-1.tmp"} == original


def test_a_backup_that_does_not_match_its_hash_is_never_used_to_restore(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    ap.write_all(root, files, dirs, backup)
    (backup / "0").write_bytes(b"tampered\n")
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.undo_all(root, files, dirs, backup)
    assert caught.value.restored is False and caught.value.left == ["a.py"]
    assert (root / "a.py").read_bytes() == files[0].after  # not overwritten with bytes that are not the original


# ---- a person's own save during a failed write, and a disk that did not keep a file --------------------------------------------------------------


@pytest.mark.parametrize("edited", ["a.py", "sub/new.py"])
def test_a_file_a_person_saved_while_a_write_was_failing_is_never_overwritten_or_deleted_by_the_restore(tmp_path, monkeypatch, edited):
    root, backup = project(tmp_path)
    put(root, "a.py", b"a = 1\n")
    put(root, "z.py", b"z = 1\n")
    files = plan(root, [proposal(root, "a.py", "a = 2\n"), proposal(root, "sub/new.py", "n = 1\n"), proposal(root, "z.py", "z = 2\n")])  # path order: a.py, sub/new.py, z.py
    dirs = ap.missing_dirs(root, files)
    real, saved = os.replace, {"done": False}

    def replace(src, dst, *a, **k):
        if str(dst).endswith("z.py"):  # the third file stays locked through every try...
            if not saved["done"]:
                saved["done"] = True
                (root / edited).write_bytes(b"mine = True\n")  # ...and just before it fails, the person saves a file that was already written, in their editor
            raise PermissionError(13, "Permission denied")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, dirs, backup)
    assert caught.value.restored is False and caught.value.left == [edited]  # it is named as not put back
    assert (root / edited).read_bytes() == b"mine = True\n"  # neither overwritten with the original nor deleted as "a new file"
    assert (root / "z.py").read_bytes() == b"z = 1\n"
    if edited == "a.py":
        assert not (root / "sub").exists()  # the new file nobody touched is removed again, with the folder made for it
    else:
        assert (root / "a.py").read_bytes() == b"a = 1\n"  # the existing file nobody touched is put back as it was


def test_a_new_file_the_disk_did_not_keep_is_not_a_failed_restore(tmp_path, monkeypatch):
    root, backup, files, dirs = three(tmp_path)
    before = tree(root)
    real = os.replace

    def replace(src, dst, *a, **k):
        if str(dst).endswith("new.py"):
            os.unlink(src)  # reported as written, but nothing was kept
            return None
        return real(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(ap.ApplyFailed) as caught:
        ap.write_all(root, files, dirs, backup)
    assert "does not hold what was written" in str(caught.value)
    assert caught.value.restored is True and caught.value.left == []  # a file that is already absent has nothing to put back: that is not a failure of the restore
    assert tree(root) == before and not (root / "sub").exists()


# ---- the records the database keeps ----------------------------------------------------------------------------------------------------------


def test_files_from_records_round_trips_what_the_database_keeps_and_refuses_damage(tmp_path):
    root, _backup, files, _dirs = three(tmp_path)
    back = ap.files_from_records([f.as_record() for f in files])
    assert [(b.path, b.new, b.before_sha, b.after_sha, b.added, b.removed) for b in back] == [(f.path, f.new, f.before_sha, f.after_sha, f.added, f.removed) for f in files]
    assert all(b.before is None and b.after == b"" for b in back)
    one = files[0].as_record()
    damaged = (
        [{"path": "a.py"}], [{**one, "new": "yes"}], "not a list", [None],
        [{**one, "added": True}], [{**one, "removed": True}],  # in Python True is the number 1: a flag where a count belongs is damage
        [{**one, "extra": 1}], [{**one, "before_sha": 5}],
    )
    for bad in damaged:
        with pytest.raises(ValueError):
            ap.files_from_records(bad)  # type: ignore[arg-type]


def test_an_undo_from_records_alone_works_because_originals_come_from_the_backup(tmp_path):
    root, backup, files, dirs = three(tmp_path)
    before = tree(root)
    ap.write_all(root, files, dirs, backup)
    ap.undo_all(root, ap.files_from_records([f.as_record() for f in files]), dirs, backup)
    assert tree(root) == before


# ---- no git, no process ----------------------------------------------------------------------------------------------------------------------


def test_no_git_and_no_process_is_ever_used(tmp_path, monkeypatch):
    root, backup, files, dirs = three(tmp_path)

    def no_process(*args, **kwargs):
        raise AssertionError("a process was started")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    monkeypatch.setattr(os, "system", no_process)
    ap.write_all(root, files, dirs, backup)
    ap.undo_all(root, files, dirs, backup)
