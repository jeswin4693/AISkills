"""Slice AZ, task 2: the names, the message and the reading of the applied files (`conductor/commit.py`, docs/branch-commit.md).

None of this starts git. The branch name and the message are made by code from two ids and a list of counts, so no word a person or a model wrote can reach them except the subject, which is
checked here. Reading the files is the step that proves the folder still holds exactly what Apply wrote, and that the backup Apply kept still holds the original it was made from.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_apply_plan import plan, proposal, put
from test_runner_actions import link_to

from skillforge.conductor import apply as ap
from skillforge.conductor import commit as commit_module
from skillforge.conductor.commit import (
    BRANCH_PREFIX,
    SUBJECT_MAX,
    CommitRefused,
    Staged,
    branch_name,
    check_subject,
    default_subject,
    message_of,
    read_files,
)

RUN = "a" * 32
APPLY = "b" * 32


def test_names():
    assert BRANCH_PREFIX == "skillforge/"
    assert branch_name(RUN, APPLY) == "skillforge/aaaaaaaa-bbbbbbbb"
    assert default_subject(RUN) == "SkillForge: apply task run aaaaaaaa"


def test_the_subject_rules():
    assert SUBJECT_MAX == 100
    assert check_subject("  Add a trigger  ") == "Add a trigger"
    assert check_subject("x" * 100) == "x" * 100
    assert check_subject("Änderung für Größe — 变更") == "Änderung für Größe — 变更"
    for bad in ("", "   ", "x" * 101, "a\nb", "a\rb", "a\x00b", "a‮b", "a​b", "a\x1bb", "a b", None, 5, b"text"):
        with pytest.raises(CommitRefused) as seen:
            check_subject(bad)
        assert seen.value.problems and all(isinstance(p, str) and p for p in seen.value.problems)


def planned(path: str, *, new: bool, added: int, removed: int) -> ap.PlannedFile:
    return ap.PlannedFile(path, new, None if new else b"x\n", b"y\n", "" if new else ap.sha256_hex(b"x\n"), ap.sha256_hex(b"y\n"), added, removed)


def test_the_message_is_made_by_code_and_exact():
    files = [planned("src/util.py", new=False, added=1, removed=1), planned("src/new.py", new=True, added=3, removed=0)]
    assert message_of("Add it", RUN, APPLY, files) == (
        "Add it\n\n"
        "Made by SkillForge from task run aaaaaaaa, apply bbbbbbbb.\n\n"
        "Files:\n  src/util.py (+1 -1)\n  src/new.py (new file, +3 -0)\n\n"
        "Made without the project's hooks and not signed. Nothing was run or tested.\n"
    )


# ---- reading the files ----------------------------------------------------------------------------------------------------------------------


def applied(tmp_path: Path, names: tuple[str, ...] = ("a.py", "b.py", "c.py"), *, with_new: bool = False):
    """A project whose edits were really written by `write_all`: returns (root, backup, files)."""
    root = tmp_path / "proj"
    root.mkdir()
    backup = tmp_path / "data" / "applies" / "a1b2c3"
    made = []
    for n in names:
        put(root, n, f"{n} = 1\n".encode())
        made.append(proposal(root, n, f"{n} = 2\n"))
    if with_new:
        made.append(proposal(root, "pkg/new.py", "n = 1\nm = 2\n"))
    files = plan(root, made)
    ap.write_all(root, files, ap.missing_dirs(root, files), backup)
    return root, backup, files


def test_read_files_returns_what_apply_wrote_and_the_originals(tmp_path):
    root, backup, files = applied(tmp_path, ("src/util.py",), with_new=True)
    staged, problems = read_files(root, files, backup)
    assert problems == []
    assert [s.path for s in staged] == ["pkg/new.py", "src/util.py"]  # path order, as the apply holds them
    new, old = staged
    assert isinstance(new, Staged) and new.new is True and new.original is None and new.after == b"n = 1\nm = 2\n"
    assert old.new is False and old.original == b"src/util.py = 1\n" and old.after == b"src/util.py = 2\n"
    assert (old.added, old.removed) == (files[1].added, files[1].removed)
    assert (new.added, new.removed) == (files[0].added, files[0].removed)


def test_every_problem_is_listed_naming_its_file(tmp_path):
    root, backup, files = applied(tmp_path)
    (root / "a.py").write_bytes(b"a person edited this after Apply\n")  # changed by hand
    (root / "b.py").unlink()  # deleted
    (backup / "2").write_bytes(b"not the original\n")  # a damaged backup: c.py is file number 2 in path order
    staged, problems = read_files(root, files, backup)
    assert len(problems) == 3
    assert [p.split("'")[1] for p in problems] == ["a.py", "b.py", "c.py"]  # path order, each starting with the name in single quotes
    assert all(p.startswith("'") for p in problems)
    assert staged == [] or all(s.path not in ("a.py", "b.py", "c.py") for s in staged)


def test_a_missing_backup_is_a_problem_and_a_new_file_needs_none(tmp_path):
    root, backup, files = applied(tmp_path, ("a.py",), with_new=True)
    (backup / "0").unlink()
    _, problems = read_files(root, files, backup)
    assert [p.split("'")[1] for p in problems] == ["a.py"]  # pkg/new.py has no backup and no problem


def test_a_file_that_is_not_what_apply_wrote_is_never_staged(tmp_path):
    root, backup, files = applied(tmp_path, ("a.py", "b.py"))
    (root / "a.py").write_bytes(files[1].before or b"")  # put back by hand: not what Apply wrote either
    staged, problems = read_files(root, files, backup)
    assert [p.split("'")[1] for p in problems] == ["a.py"]
    assert [s.path for s in staged] == ["b.py"]  # the good file is still read, so the page can say what is wrong with the rest


def test_a_file_that_changes_between_the_check_and_the_read_is_a_problem(tmp_path, monkeypatch):
    root, backup, files = applied(tmp_path, ("a.py", "b.py"))
    real = commit_module._state

    def racing(where, f):
        answer = real(where, f)  # the check sees exactly what Apply wrote ...
        if f.path == "a.py":
            (where / f.path).write_bytes(b"changed in that instant\n")  # ... and the file changes before it is read
        return answer

    monkeypatch.setattr(commit_module, "_state", racing)
    staged, problems = read_files(root, files, backup)
    assert [p.split("'")[1] for p in problems] == ["a.py"] and "changed while it was being read" in problems[0]
    assert [s.path for s in staged] == ["b.py"]  # the other file is still read


def test_a_link_in_a_files_path_is_a_problem(tmp_path):
    root, backup, files = applied(tmp_path, ("pkg/m.py",))
    elsewhere = tmp_path / "elsewhere"
    (root / "pkg").rename(elsewhere)  # the folder moves away, with the very bytes Apply wrote, and a shortcut takes its place
    if not link_to(elsewhere, root / "pkg"):
        pytest.skip("this machine cannot make a folder link")
    staged, problems = read_files(root, files, backup)
    assert staged == []
    assert [p.split("'")[1] for p in problems] == ["pkg/m.py"]


def test_a_file_name_cannot_forge_a_line_of_the_message():
    evil = planned("a.py\nSigned-off-by: someone", new=False, added=1, removed=1)
    with pytest.raises(CommitRefused):
        message_of("Add it", RUN, APPLY, [evil])
    with pytest.raises(CommitRefused):
        message_of("Add it", RUN, APPLY, [planned("a\u202e.py", new=False, added=1, removed=1)])
    with pytest.raises(CommitRefused):  # the subject is checked again here, so a message can never hold a bad one
        message_of("two\nlines", RUN, APPLY, [planned("a.py", new=False, added=1, removed=1)])
