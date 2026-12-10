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
from skillforge.conductor.check_copy import CheckRefused, TestOffer, left_out_of_the_copy, make_copy, offered_tests, stale_files, survey, write_proposals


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


def test_left_out_of_the_copy_names_only_files_the_project_has_and_the_copy_does_not(tmp_path):
    root, dest = tmp_path / "proj", tmp_path / "copy"
    put(root, "src/edited.py", "a = 1\n")
    put(root, "src/gone.py", "b = 1\n")
    put(root, "src/big.py", "c = 1\n")
    make_copy(root, dest)
    (dest / "src/edited.py").write_bytes(b"a = 99\n")  # in the copy, whatever it holds now
    (root / "src/gone.py").unlink()  # in the copy, gone from the project
    (dest / "src/big.py").unlink()  # in the project, not in the copy: what a left-out file looks like
    (dest / "src/gone.py").unlink()
    asked = ["src/gone.py", "src/edited.py", "src/big.py", "../outside.py", "src/missing-everywhere.py"]
    assert left_out_of_the_copy(root, dest, asked) == ["src/big.py"]  # not a path that is edited, gone, outside the project, or in neither place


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


PY, PYTEST, NODE = "python-unittest", "python-pytest", "node-test"


def offers(root: Path) -> list[tuple[str, str]]:
    """What `offered_tests` says, as (folder, command) pairs, in the order it gives them."""
    return [(o.folder, o.command) for o in offered_tests(root)]


# (moved from the old `offered_test_commands`: the same projects, now asked about the project's own folder)
def test_offered_test_commands(tmp_path):
    only_py, only_js, both, none = (tmp_path / n for n in ("py", "js", "both", "none"))
    put(only_py, "tests/test_a.py")
    put(only_js, "a.test.js")
    put(both, "pkg/b_test.py")
    put(both, "web/x.test.mjs")
    put(none, "src/app.py")
    assert offers(only_py) == [("", PYTEST), ("", PY)]
    assert offers(only_js) == [("", "node-jest"), ("", NODE), ("", "node-vitest")]  # `a.test.js` is a test for all three Node commands (names only: the project's packages decide later)
    assert offers(both) == [("", "node-jest"), ("", NODE), ("", "node-vitest"), ("", PYTEST), ("", PY)]
    assert offers(none) == []


def test_a_test_folder_of_scripts_offers_node_and_a_folder_of_dependencies_offers_nothing(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    put(a, "test/basic.js")
    put(b, "node_modules/pkg/a.test.js")
    put(b, "node_modules/pkg/package.json", "{}")
    put(b, ".venv/lib/test_x.py")
    assert offers(a) == [("", NODE)]
    assert offers(b) == []


# ---- slice AV: offered per folder ------------------------------------------------------------------------------------------------------------


def test_an_offer_is_not_collected_as_a_test_class_and_is_a_plain_value():
    assert TestOffer.__test__ is False  # pytest would otherwise try to collect a class whose name starts with "Test"
    assert TestOffer(command=PY, folder="backend") == TestOffer(PY, "backend") and hash(TestOffer(PY, "backend")) == hash(TestOffer(PY, "backend"))


def test_this_repositorys_layout_offers_the_backend_and_the_root(tmp_path):
    put(tmp_path, "backend/requirements.txt", "pytest\n")
    put(tmp_path, "backend/tests/test_x.py")
    put(tmp_path, "frontend/package.json", "{}")  # a marker, but no tests in its tree
    put(tmp_path, "docs/readme.md")
    # the root is offered too: its tree holds the tests (a root-level run discovers them from there)
    assert offers(tmp_path) == [("", PYTEST), ("", PY), ("backend", PYTEST), ("backend", PY)]


def test_tests_at_the_root_and_no_marker_offer_the_root_only(tmp_path):
    put(tmp_path, "test_a.py")
    put(tmp_path, "pkg/inner/test_b.py")  # no marker in pkg or pkg/inner: not a folder of its own
    assert offers(tmp_path) == [("", PYTEST), ("", PY)]


@pytest.mark.parametrize("marker", ["requirements.txt", "requirements-dev.txt", "package.json", "pytest.ini", "pyproject.toml", "setup.cfg"])
def test_each_kind_of_marker_makes_a_folder_a_candidate(tmp_path, marker):
    put(tmp_path, f"svc/{marker}", "")
    put(tmp_path, "svc/test_a.py")
    assert ("svc", PY) in offers(tmp_path)


def test_a_file_that_only_looks_like_a_marker_does_not(tmp_path):
    for name in ("requirements.md", "my-requirements.txt", "package.json.bak", "pyproject.toml.orig", "setup.py", "README.txt"):
        put(tmp_path, f"svc/{name}", "")
    put(tmp_path, "svc/test_a.py")
    assert offers(tmp_path) == [("", PYTEST), ("", PY)]


def test_a_folder_of_node_tests_is_offered_with_its_own_folder(tmp_path):
    put(tmp_path, "web/package.json", "{}")
    put(tmp_path, "web/test/basic.js")
    assert ("web", NODE) in offers(tmp_path)


def test_dependency_folders_and_links_and_deep_folders_are_not_offered(tmp_path):
    real, root = tmp_path / "real", tmp_path / "proj"
    put(root, "node_modules/pkg/package.json", "{}")
    put(root, "node_modules/pkg/a.test.js")
    put(root, ".venv/svc/requirements.txt", "")
    put(root, ".venv/svc/test_v.py")
    put(real, "package.json", "{}")
    put(real, "test_in_real.py")
    if not link_to(real, root / "lnk"):
        pytest.skip("this machine cannot make a folder link or junction")
    put(root, "a/b/c/d/requirements.txt", "")  # four levels down: its own folder is not offered ...
    put(root, "a/b/c/d/test_deep.py")
    put(root, "a/b/c/requirements.txt", "")  # ... three is
    put(root, "a/b/c/test_ok.py")
    got = offers(root)
    folders = {folder for folder, _ in got}
    assert folders == {"", "a/b/c"}  # the root (its tree holds tests), and the one three-deep folder; no dependency folder, no link, nothing four deep
    assert ("a/b/c", PY) in got and ("a/b/c", PYTEST) in got


def test_a_folder_name_the_sandbox_would_refuse_is_not_offered_as_a_folder(tmp_path):
    for name in ("my app", ".hidden", "a+b", "x" * 101):
        put(tmp_path, f"{name}/requirements.txt", "")
        put(tmp_path, f"{name}/test_a.py")
    put(tmp_path, "ok-name_1.2/requirements.txt", "")
    put(tmp_path, "ok-name_1.2/test_a.py")
    assert {folder for folder, _ in offers(tmp_path)} == {"", "ok-name_1.2"}


def test_more_than_twenty_offers_are_cut_in_a_way_that_does_not_depend_on_the_order_files_were_made(tmp_path):
    names = [f"p{n}" for n in range(10)]  # 10 folders and the root, two python commands each: 22 offers
    first, second = tmp_path / "first", tmp_path / "second"
    for name in names:
        put(first, f"{name}/requirements.txt", "")
        put(first, f"{name}/test_a.py")
    put(first, "test_root.py")
    put(second, "test_root.py")
    for name in reversed(names):
        put(second, f"{name}/test_a.py")
        put(second, f"{name}/requirements.txt", "")
    expected = [("", PYTEST), ("", PY), *[(n, c) for n in names[:9] for c in (PYTEST, PY)]]
    assert len(expected) == 20 == check_copy.OFFERS_MAX
    assert offers(first) == expected and offers(second) == expected  # sorted by folder, then command, then cut


def test_the_search_is_bounded_by_the_same_limit_as_before(tmp_path, monkeypatch):
    for n in range(10):
        put(tmp_path, f"filler{n}.txt", "")
    put(tmp_path, "sub/test_late.py")
    assert offers(tmp_path) == [("", PYTEST), ("", PY)]
    monkeypatch.setattr(check_copy, "SEARCH_MAX", 5)  # the root alone has more names than this, so the walk stops before it looks inside `sub`
    assert offers(tmp_path) == []


def test_offering_reads_the_folder_and_changes_nothing(tmp_path):
    put(tmp_path, "backend/requirements.txt", "")
    put(tmp_path, "backend/test_a.py")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}
    offered_tests(tmp_path)
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}
