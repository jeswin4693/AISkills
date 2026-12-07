"""Slice AX, task 1: planning an apply from a run's proposals (`conductor/apply.py`, docs/apply-change.md). Nothing here writes: planning only reads the folder and says, in words, every reason
the change could not be written as it was proposed.
"""

from __future__ import annotations

import dataclasses
import hashlib
import subprocess
from pathlib import Path

import pytest
from test_runner_actions import link_to

from skillforge.conductor import apply as ap
from skillforge.conductor.actions import MAX_PROPOSALS, Proposal, make_proposal


def put(root: Path, rel: str, data: bytes) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def proposal(root: Path, rel: str, new_text: str) -> Proposal:
    return make_proposal(root, rel, new_text)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def plan(root: Path, proposals: list[Proposal], allowed: list[str] | None = None) -> list[ap.PlannedFile]:
    return ap.plan_apply(root, proposals, allowed if allowed is not None else [p.path for p in proposals])


# ---- what a good plan is ---------------------------------------------------------------------------------------------------------------------


def test_a_good_change_is_planned_byte_for_byte(tmp_path):
    put(tmp_path, "lf.py", b"a = 1\nb = 2\n")
    put(tmp_path, "crlf.py", b"\xef\xbb\xbfx = 1\r\ny = 2\r\n")  # a byte-order mark and Windows line endings
    put(tmp_path, "nonl.txt", b"one\ntwo")  # no final newline
    made = [
        proposal(tmp_path, "lf.py", "a = 1\nb = 3\n"),
        proposal(tmp_path, "crlf.py", "x = 1\ny = 3\n"),
        proposal(tmp_path, "nonl.txt", "one\ntwo\nthree"),
        proposal(tmp_path, "pkg/new.py", "z = 1\n"),
    ]
    files = plan(tmp_path, made)
    assert [f.path for f in files] == ["crlf.py", "lf.py", "nonl.txt", "pkg/new.py"]  # path order
    by = {f.path: f for f in files}
    for p in made:
        assert by[p.path].after == p.text.encode("utf-8")  # exactly the proposed bytes, line endings and mark included
        assert by[p.path].after_sha == sha(p.text.encode("utf-8"))
    assert by["crlf.py"].after.startswith(b"\xef\xbb\xbf") and b"\r\n" in by["crlf.py"].after and b"\n" not in by["crlf.py"].after.replace(b"\r\n", b"")
    assert by["lf.py"].before == b"a = 1\nb = 2\n" and by["lf.py"].before_sha == sha(b"a = 1\nb = 2\n")
    new = by["pkg/new.py"]
    assert new.new is True and new.before is None and new.before_sha == ""
    record = by["lf.py"].as_record()
    assert set(record) == {"path", "new", "before_sha", "after_sha", "added", "removed"}
    assert not any(isinstance(v, bytes) for v in record.values())
    assert (record["added"], record["removed"]) == (1, 1)


def test_every_problem_is_listed_not_only_the_first(tmp_path):
    for name in ("a.py", "b.py", "c.py"):
        put(tmp_path, name, b"x = 1\n")
    made = [proposal(tmp_path, n, "x = 2\n") for n in ("a.py", "b.py", "c.py")]
    for name in ("a.py", "b.py", "c.py"):
        put(tmp_path, name, b"x = 99\n")  # all three moved on
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert len(caught.value.problems) == 3
    assert [p.split("'")[1] for p in caught.value.problems] == ["a.py", "b.py", "c.py"]  # in path order, each naming its file
    assert str(caught.value).endswith("(and 2 more)")


# ---- a file that is not as the run read it ---------------------------------------------------------------------------------------------------


def test_a_file_that_changed_since_the_run_read_it_is_refused(tmp_path):
    put(tmp_path, "a.py", b"x = 1\n")
    made = [proposal(tmp_path, "a.py", "x = 2\n")]
    put(tmp_path, "a.py", b"x = 1  # edited by a person\n")
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert "changed since the run read it" in str(caught.value)


def test_a_new_file_that_now_exists_is_refused(tmp_path):
    made = [proposal(tmp_path, "new.py", "x = 1\n")]
    put(tmp_path, "new.py", b"somebody made it\n")
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert "already exists" in str(caught.value)


def test_a_file_that_vanished_is_refused(tmp_path):
    put(tmp_path, "a.py", b"x = 1\n")
    made = [proposal(tmp_path, "a.py", "x = 2\n")]
    (tmp_path / "a.py").unlink()
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert "no longer exists" in str(caught.value)


def test_a_path_that_became_a_folder_is_refused(tmp_path):
    put(tmp_path, "a.py", b"x = 1\n")
    made = [proposal(tmp_path, "a.py", "x = 2\n")]
    (tmp_path / "a.py").unlink()
    (tmp_path / "a.py").mkdir()
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert "not a file" in str(caught.value)


# ---- a path the plan or the safety rules no longer allow -------------------------------------------------------------------------------------


def test_a_path_not_on_the_plans_list_is_refused_even_though_it_was_proposed(tmp_path):
    put(tmp_path, "a.py", b"x = 1\n")
    made = [proposal(tmp_path, "a.py", "x = 2\n")]
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made, allowed=["other.py"])  # the plan was reopened and now names another file
    assert "not one of the" in str(caught.value) and "a.py" in str(caught.value)


def test_a_secret_looking_name_listed_by_the_plan_is_still_refused(tmp_path):
    put(tmp_path, ".env", b"KEY=1\n")
    made = [Proposal(path=".env", diff="", added=1, removed=1, new=False, text="KEY=2\n", base=hashlib.sha256(b"KEY=1\n").hexdigest()[:16])]
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made, allowed=[".env"])
    assert "secret" in str(caught.value)
    assert (tmp_path / ".env").read_bytes() == b"KEY=1\n"


def test_a_link_in_the_path_is_refused(tmp_path):
    real = tmp_path / "real"
    put(tmp_path, "real/a.py", b"x = 1\n")
    made = [proposal(tmp_path, "real/a.py", "x = 2\n")]
    outside = tmp_path / "outside"
    outside.mkdir()
    put(outside, "a.py", b"x = 1\n")
    (tmp_path / "real" / "a.py").unlink()
    real.rmdir()
    if not link_to(outside, real):
        pytest.skip("this computer cannot make a folder link")
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert "link" in str(caught.value)
    assert (outside / "a.py").read_bytes() == b"x = 1\n"


# ---- a run that cannot be applied at all -----------------------------------------------------------------------------------------------------


def test_a_proposal_that_kept_no_text_is_refused_in_words(tmp_path):
    put(tmp_path, "a.py", b"x = 1\n")
    made = [dataclasses.replace(proposal(tmp_path, "a.py", "x = 2\n"), text="")]  # a run from before runs kept what they proposed
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert "did not keep" in str(caught.value)


def test_a_proposal_that_empties_a_file_is_planned_and_is_not_called_an_old_run(tmp_path):
    """An empty text is a real proposal when it empties a file (it has lines removed and a recorded base); "this run is from before runs kept it" is only said when lines were added and no text is
    held (review of slice AX, Important 3: running the plan again gives the same answer, so the old words sent a person in a loop)."""
    put(tmp_path, "pkg/__init__.py", b"x = 1\n")
    made = proposal(tmp_path, "pkg/__init__.py", "")
    assert made.text == "" and made.removed == 1 and made.added == 0 and made.base
    (planned,) = plan(tmp_path, [made])
    assert planned.after == b"" and planned.before == b"x = 1\n" and not planned.new and planned.removed == 1


def test_an_old_run_that_added_lines_but_kept_no_text_is_still_refused_whatever_the_file(tmp_path):
    made = dataclasses.replace(proposal(tmp_path, "pkg/new.py", "x = 1\n"), text="")  # a new file whose text a run from before slice AT did not keep
    assert made.added == 1
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, [made])
    assert "did not keep" in str(caught.value)


def test_a_proposal_whose_text_cannot_be_written_as_utf8_is_refused_in_words_not_with_a_crash(tmp_path):
    """A lone surrogate survives a model's JSON and a run's row, but no file can hold it (review of slice AX, Minor 2: the preview answered 500)."""
    put(tmp_path, "a.py", b"x = 1\n")
    made = dataclasses.replace(proposal(tmp_path, "a.py", "x = 2\n"), text="x = " + chr(0xD800) + "\n")
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, [made])
    assert "'a.py'" in str(caught.value) and "UTF-8" in str(caught.value)


def test_a_proposal_that_did_not_record_the_file_it_was_made_from_is_refused_in_words(tmp_path):
    put(tmp_path, "a.py", b"x = 1\n")
    made = [dataclasses.replace(proposal(tmp_path, "a.py", "x = 2\n"), base="")]  # a run from before proposals carried a fingerprint
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert "did not record" in str(caught.value)


def test_a_new_file_whose_folder_is_really_a_file_is_refused(tmp_path):
    made = [proposal(tmp_path, "pkg/new.py", "x = 1\n")]
    put(tmp_path, "pkg", b"not a folder\n")
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert "'pkg'" in str(caught.value) and "not a folder" in str(caught.value)
    assert (tmp_path / "pkg").read_bytes() == b"not a folder\n"


def test_more_than_twenty_files_is_refused(tmp_path):
    made = [proposal(tmp_path, f"n{i:02d}.py", "x = 1\n") for i in range(MAX_PROPOSALS + 1)]
    with pytest.raises(ap.ApplyRefused) as caught:
        plan(tmp_path, made)
    assert f"{MAX_PROPOSALS}" in str(caught.value)
    assert ap.MAX_FILES == MAX_PROPOSALS


def test_planning_changes_nothing_and_runs_no_process(tmp_path, monkeypatch):
    put(tmp_path, "a.py", b"x = 1\n")
    put(tmp_path, "keep.txt", b"keep\n")
    made = [proposal(tmp_path, "a.py", "x = 2\n"), proposal(tmp_path, "sub/new.py", "y = 1\n")]
    before = tree(tmp_path)

    def no_process(*args, **kwargs):
        raise AssertionError("planning started a process")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    plan(tmp_path, made)
    assert tree(tmp_path) == before
    assert not (tmp_path / "sub").exists()  # not even the folder a new file would need


def test_the_statuses_and_codes_are_the_ones_the_design_names():
    assert ap.LIVE == ("applying", "applied", "interrupted", "restore_failed")
    assert ap.HISTORY == ("undone", "failed", "kept")
    assert ap.ACK_CODES == ("patch_fails", "syntax_errors", "tests_regressed")
    assert ap.sha256_hex(b"abc") == hashlib.sha256(b"abc").hexdigest() and len(ap.sha256_hex(b"")) == 64


# ---- the folders a new file needs ------------------------------------------------------------------------------------------------------------


def test_missing_dirs_lists_only_what_new_files_need_shallowest_first(tmp_path):
    put(tmp_path, "a/old.py", b"x = 1\n")
    made = [
        proposal(tmp_path, "a/b/new.py", "x = 1\n"),
        proposal(tmp_path, "a/c/d/new2.py", "x = 1\n"),
        proposal(tmp_path, "a/old.py", "x = 2\n"),  # an existing file needs no folder
        proposal(tmp_path, "top.py", "x = 1\n"),  # a new file at the top needs none
    ]
    files = plan(tmp_path, made)
    assert ap.missing_dirs(tmp_path, files) == ["a/b", "a/c", "a/c/d"]
    (tmp_path / "a" / "b").mkdir()
    assert ap.missing_dirs(tmp_path, files) == ["a/c", "a/c/d"]  # an existing folder is not listed
