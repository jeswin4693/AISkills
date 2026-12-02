"""Slice AU, task 2: the throwaway copy a check runs on (`conductor/check_copy.py`, docs/check-the-change.md).

The copy is what the sandbox is given, so it must hold nothing the runner itself would refuse to read: no secret-named file, no dependency folder, nothing reached through a link, no file with a
second name on disk. It is bounded, exact (bytes are copied as they are), and the person's folder is only ever read.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from test_runner_actions import link_to

from skillforge.conductor import check_copy
from skillforge.conductor.actions import Proposal, Refused, _load, make_proposal
from skillforge.conductor.check_copy import CheckRefused, make_copy, offered_test_commands, stale_files, survey, write_proposals


def put(root: Path, rel: str, data: bytes | str = b"x = 1\n") -> Path:
    """A file written as exact bytes (never `write_text`: on Windows that turns every line feed into CRLF and doubles what a size test counts)."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    return path


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# ---- what goes in --------------------------------------------------------------------------------------------------------------------------


def test_a_secret_named_file_is_not_copied(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    for rel in (".env", "id_rsa", "credentials.json", "keys/server.pem"):
        put(root, rel, "SECRET=1\n")
    put(root, "src/app.py")
    plan = make_copy(root, dest)
    assert set(tree(dest)) == {"src/app.py"}
    assert plan.skipped["secret_name"] == 4
    assert plan.files == 1


def test_an_example_env_file_is_copied_because_the_runner_reads_it_too(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, ".env.example", "KEY=\n")
    make_copy(root, dest)
    assert set(tree(dest)) == {".env.example"}


def test_dependency_folders_are_not_copied(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "node_modules/x/index.js")
    put(root, ".git/config")
    put(root, ".venv/a.py")
    put(root, "keep.py")
    plan = make_copy(root, dest)
    assert set(tree(dest)) == {"keep.py"}
    assert plan.skipped["dependency_folder"] == 3  # counted once per folder, not once per file inside


def test_a_link_to_outside_is_not_followed(tmp_path):
    root, dest, outside = tmp_path / "proj", tmp_path / "copy", tmp_path / "outside"
    put(outside, "private.txt", "not yours")
    put(root, "keep.py")
    if not link_to(outside, root / "jn"):
        pytest.skip("this machine cannot make a folder link or junction")
    plan = make_copy(root, dest)
    assert set(tree(dest)) == {"keep.py"}  # nothing from outside came in, and the link itself is not copied
    assert plan.skipped["link"] == 1


def test_a_hard_linked_file_is_not_copied(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    first = put(root, "a.py")
    try:
        os.link(first, root / "b.py")
    except OSError:
        pytest.skip("this machine cannot make a hard link")
    put(root, "plain.py")
    plan = make_copy(root, dest)
    assert set(tree(dest)) == {"plain.py"}  # a hard link may be a file from outside the folder: both names are left out
    assert plan.skipped["hard_link"] == 2


def test_a_file_over_one_million_bytes_is_skipped(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "big.bin", b"x" * 1_000_001)
    put(root, "ok.bin", b"x" * 1_000_000)
    plan = make_copy(root, dest)
    assert set(tree(dest)) == {"ok.bin"}
    assert plan.skipped["too_large"] == 1
    assert plan.bytes == 1_000_000


def test_every_skip_reason_is_always_present_in_the_counts(tmp_path):
    root = tmp_path / "proj"
    put(root, "a.py")
    assert set(survey(root).skipped) == {"dependency_folder", "secret_name", "link", "hard_link", "too_large", "unreadable"}
    assert all(v == 0 for v in survey(root).skipped.values())


# ---- the bounds ----------------------------------------------------------------------------------------------------------------------------


def test_too_many_files_is_refused_before_anything_is_copied(tmp_path, monkeypatch):
    monkeypatch.setattr(check_copy, "COPY_MAX_FILES", 3)
    root, dest = tmp_path / "proj", tmp_path / "copy"
    for n in range(4):
        put(root, f"f{n}.py")
    assert survey(root).refused
    with pytest.raises(CheckRefused) as refusal:
        make_copy(root, dest)
    assert "3" in str(refusal.value)
    assert not dest.exists()


def test_too_many_bytes_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(check_copy, "COPY_MAX_BYTES", 100)
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "a.bin", b"x" * 60)
    put(root, "b.bin", b"x" * 60)
    with pytest.raises(CheckRefused):
        make_copy(root, dest)
    assert not dest.exists()


def test_a_project_exactly_at_the_bounds_is_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(check_copy, "COPY_MAX_FILES", 2)
    monkeypatch.setattr(check_copy, "COPY_MAX_BYTES", 100)
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "a.bin", b"x" * 50)
    put(root, "b.bin", b"x" * 50)
    assert survey(root).refused == ""
    make_copy(root, dest)
    assert len(tree(dest)) == 2


# ---- exactness and the person's folder -----------------------------------------------------------------------------------------------------


def test_bytes_are_copied_exactly(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    data = b"\xef\xbb\xbfcaf\xc3\xa9\r\nline two\r\n\xff\xfe binary-ish"
    put(root, "weird.txt", data)
    make_copy(root, dest)
    assert (dest / "weird.txt").read_bytes() == data


def test_the_source_never_changes(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "src/util.py", "def f():\n    return 1\n")
    put(root, "keep.txt", "keep\n")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}
    make_copy(root, dest)
    proposal = make_proposal(root, "src/util.py", "def f():\n    return 2\n")
    write_proposals(dest, [proposal])
    after = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}
    assert before == after
    assert (dest / "src/util.py").read_text(encoding="utf-8") == "def f():\n    return 2\n"


def test_a_destination_that_exists_is_refused(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "a.py")
    dest.mkdir()
    with pytest.raises(ValueError):
        make_copy(root, dest)


# ---- is the copy still what the proposals were made from ------------------------------------------------------------------------------------


def test_stale_files_names_a_file_that_moved(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "src/a.py", "a = 1\n")
    put(root, "src/b.py", "b = 1\n")
    proposals = [make_proposal(root, "src/a.py", "a = 2\n"), make_proposal(root, "src/b.py", "b = 2\n")]
    make_copy(root, dest)
    assert stale_files(dest, proposals) == []
    (dest / "src/a.py").write_bytes(b"a = 99\n")  # the person edited it after the run read it
    assert stale_files(dest, proposals) == ["src/a.py"]


def test_a_new_file_that_now_exists_is_stale(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "keep.py")
    proposal = make_proposal(root, "src/new.py", "x = 1\n")
    assert proposal.new
    make_copy(root, dest)
    assert stale_files(dest, [proposal]) == []
    put(dest, "src/new.py", "")  # somebody made it, even empty
    assert stale_files(dest, [proposal]) == ["src/new.py"]


def test_a_proposal_that_kept_no_base_is_stale_never_trusted(tmp_path):
    # a run made before slice AT kept no fingerprint and no whole text: writing "" over the file would empty it
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "src/a.py", "a = 1\n")
    make_copy(root, dest)
    old = Proposal(path="src/a.py", diff="--- a/src/a.py\n", added=1, removed=1, new=False)
    assert stale_files(dest, [old]) == ["src/a.py"]


def test_a_file_that_cannot_be_read_is_stale(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "src/a.py", "a = 1\n")
    proposal = make_proposal(root, "src/a.py", "a = 2\n")
    make_copy(root, dest)
    (dest / "src/a.py").write_bytes(b"\x00\x01binary")
    assert stale_files(dest, [proposal]) == ["src/a.py"]


def test_write_proposals_round_trips_crlf_and_a_byte_order_mark(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "a.py", b"\xef\xbb\xbfa = 1\r\nb = 2\r\n")
    proposal = make_proposal(root, "a.py", "a = 1\nb = 3\n")  # a model writes line feeds; the file's own CRLF and BOM are put back
    make_copy(root, dest)
    write_proposals(dest, [proposal])
    assert (dest / "a.py").read_bytes() == proposal.text.encode("utf-8")
    assert (dest / "a.py").read_bytes() == b"\xef\xbb\xbfa = 1\r\nb = 3\r\n"
    assert _load(dest, "a.py")[1] == proposal.text


def test_write_proposals_makes_new_files_and_their_folders(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "keep.py")
    proposal = make_proposal(root, "pkg/sub/new.py", "x = 1\n")
    make_copy(root, dest)
    write_proposals(dest, [proposal])
    assert (dest / "pkg/sub/new.py").read_text(encoding="utf-8") == "x = 1\n"


def test_write_proposals_refuses_a_path_that_leaves_the_copy(tmp_path):
    dest = tmp_path / "copy"
    dest.mkdir()
    sneaky = Proposal(path="../escape.py", diff="", added=1, removed=0, new=True, text="x = 1\n", base="0" * 16)
    with pytest.raises(Exception):
        write_proposals(dest, [sneaky])
    assert not (tmp_path / "escape.py").exists()


def test_write_proposals_refuses_a_name_that_looks_like_a_secret(tmp_path):
    """The runner only proposes edits to files its plan allows, but the copy judges every name again: nothing secret-looking is ever written into the box's folder."""
    dest = tmp_path / "copy"
    dest.mkdir()
    secret = Proposal(path=".env", diff="", added=1, removed=0, new=True, text="KEY=1\n", base="0" * 16)
    with pytest.raises(Refused):
        write_proposals(dest, [secret])
    assert not (dest / ".env").exists()


def test_write_proposals_never_writes_through_a_link_inside_the_copy(tmp_path):
    dest, outside = tmp_path / "copy", tmp_path / "outside"
    dest.mkdir()
    outside.mkdir()
    if not link_to(outside, dest / "jn"):
        pytest.skip("this machine cannot make a folder link or junction")
    sneaky = Proposal(path="jn/escape.py", diff="", added=1, removed=0, new=True, text="x = 1\n", base="0" * 16)
    with pytest.raises(Refused):
        write_proposals(dest, [sneaky])
    assert not (outside / "escape.py").exists()  # the link was not followed


# ---- which test commands to offer ---------------------------------------------------------------------------------------------------------


def test_offered_test_commands(tmp_path):
    only_py, only_js, both, none = (tmp_path / n for n in ("py", "js", "both", "none"))
    put(only_py, "tests/test_a.py")
    put(only_js, "a.test.js")
    put(both, "pkg/b_test.py")
    put(both, "web/x.test.mjs")
    put(none, "src/app.py")
    assert offered_test_commands(only_py) == ["python-unittest"]
    assert offered_test_commands(only_js) == ["node-test"]
    assert offered_test_commands(both) == ["python-unittest", "node-test"]
    assert offered_test_commands(none) == []


def test_a_test_folder_of_scripts_offers_node_and_a_folder_of_dependencies_offers_nothing(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    put(a, "test/basic.js")
    put(b, "node_modules/pkg/a.test.js")
    put(b, ".venv/lib/test_x.py")
    assert offered_test_commands(a) == ["node-test"]
    assert offered_test_commands(b) == []
