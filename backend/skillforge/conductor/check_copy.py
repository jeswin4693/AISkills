"""The throwaway copy a check runs on (slice AU, docs/check-the-change.md).

A check puts a run's proposed edits into a COPY of the project and runs things in the sandbox on that copy; the person's folder is only read. The copy is what the box is handed, so it holds
nothing the runner itself would refuse to read: no file whose name says it holds a key or a secret (`check_name`, the same net), none of the folders of the tool or of installed packages, nothing
reached through a link or a junction (never followed), no file with a second name on disk (it may be a file from outside the folder) and no file over the runner's size limit. It is bounded
(5,000 files and 50 MB), and a project over the bound is refused in words BEFORE anything is copied.

`survey` and `make_copy` share one walker, so a preview can never disagree with the copy that follows it.
"""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..sandbox.docker import SAFE_SEGMENT
from .actions import FILE_MAX_BYTES, SKIPPED_DIRS, Proposal, Refused, _digest, _is_link, _load, check_inside, check_name, plain_relative

COPY_MAX_FILES = 5_000  # files a copy may hold (after leaving the skipped ones out)
COPY_MAX_BYTES = 50_000_000  # bytes a copy may hold
SEARCH_MAX = 50_000  # names looked at when deciding which test commands to offer: a bound, not a promise to find every test
OFFERS_MAX = 20  # test offers kept (one per command per folder): a long list is a page nobody reads, and the cut is by name, so it is the same every time. Twenty, because a folder of
# JavaScript tests can be offered three commands and a monorepo has several such folders; which of them the project can run is decided later, from its own package files
OFFER_DEPTH = 3  # how many folders down a folder with a project file may be to be offered as the place the tests start
SCOPED_COMMANDS = frozenset({"python-pytest", "node-vitest", "node-jest"})  # the test commands that take file names, so "only the tests named for the changed files" can be asked of them (slice CB)
SELECT_MAX = 200  # test files one selection passes on: a command line and a page both stay small, and the cut is by name, so it is the same every time
SELECT_CHARS = 12_000  # and the characters of their names (one more for each): a command line has a limit too (32,767 on Windows, where the box is started through wsl.exe), and long names under the count limit could pass it
SKIP_REASONS = ("dependency_folder", "secret_name", "link", "hard_link", "too_large", "unreadable")  # why a file was left out: every one is always counted, zero or not


class CheckRefused(Exception):
    """A check that cannot be made, said in words for the person (a project too large to copy, for one)."""


@dataclass(frozen=True)
class CopyPlan:
    """What a copy holds (or would hold): the files and bytes in it, how many were left out and why, and, when a bound was passed, a sentence that says so (otherwise "")."""

    files: int
    bytes: int
    skipped: dict[str, int]
    refused: str


def _scan(root: Path) -> tuple[CopyPlan, list[tuple[str, str, int]]]:
    """One walk of the project: the plan, and the (source path, relative path with `/`, size) of every file that goes in. It stops as soon as a bound is passed."""
    skipped: dict[str, int] = dict.fromkeys(SKIP_REASONS, 0)
    keep: list[tuple[str, str, int]] = []
    files = size = 0
    refused = ""
    pending: list[tuple[str, str]] = [(str(root), "")]
    while pending and not refused:
        folder, rel_folder = pending.pop()
        try:
            with os.scandir(folder) as scanned:
                entries = sorted(scanned, key=lambda e: e.name)
        except OSError:
            skipped["unreadable"] += 1
            continue
        subfolders: list[tuple[str, str]] = []
        for entry in entries:
            rel = f"{rel_folder}/{entry.name}" if rel_folder else entry.name
            try:
                if entry.name.lower() in SKIPPED_DIRS:  # a folder (or a `.git` file, which a worktree or a submodule has) of the tool or of installed packages
                    skipped["dependency_folder"] += 1
                    continue
                if _is_link(entry.path):
                    skipped["link"] += 1
                    continue
                if entry.is_dir(follow_symlinks=False):
                    subfolders.append((entry.path, rel))
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue  # a socket, a device: not a file of the project
                try:
                    check_name(rel)
                except Refused:
                    skipped["secret_name"] += 1
                    continue
                info = os.lstat(entry.path)  # not the entry's own `stat`: on Windows that one reports no second names at all
            except OSError:
                skipped["unreadable"] += 1
                continue
            if info.st_nlink > 1:
                skipped["hard_link"] += 1
                continue
            if info.st_size > FILE_MAX_BYTES:
                skipped["too_large"] += 1
                continue
            files += 1
            size += info.st_size
            if files > COPY_MAX_FILES:
                refused = f"The project has more than {COPY_MAX_FILES:,} files that a copy would hold, which is too many to check."
                break
            if size > COPY_MAX_BYTES:
                refused = f"The files a copy would hold are more than {COPY_MAX_BYTES:,} bytes, which is too much to check."
                break
            keep.append((entry.path, rel, info.st_size))
        pending.extend(reversed(subfolders))  # so the walk is depth first in name order
    return CopyPlan(files, size, skipped, refused), keep  # when a bound was passed, `files` and `bytes` are where the walk stopped: more than the bound, not the project's total


def survey(root: Path) -> CopyPlan:
    """What a copy of this folder would hold. Only reads."""
    return _scan(Path(root))[0]


def make_copy(root: Path, dest: Path) -> CopyPlan:
    """Copy the project into `dest`, which must not exist yet. A project over a bound raises `CheckRefused` before anything is copied. Only the data of a file is copied (bytes exactly as they
    are), never its permissions or times."""
    dest = Path(dest)
    if dest.exists():
        raise ValueError("The destination of a copy must not exist yet.")
    plan, keep = _scan(Path(root))
    if plan.refused:
        raise CheckRefused(plan.refused)
    dest.mkdir(parents=True)
    skipped = dict(plan.skipped)
    files = size = 0
    for source, rel, length in keep:
        target = dest.joinpath(*rel.split("/"))
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        except OSError:
            skipped["unreadable"] += 1
            continue
        files += 1
        size += length
    return CopyPlan(files, size, skipped, "")


def stale_files(copy_root: Path, proposals: Sequence[Proposal]) -> list[str]:
    """The paths whose file in the copy is not what its proposal was made from: edited since, a new file that exists now, unreadable, or a proposal that kept no fingerprint (a run made before
    slice AT did not keep the proposed text, and writing nothing over a file would empty it). Sorted."""
    stale: list[str] = []
    for p in proposals:
        try:
            if p.new:
                if os.path.lexists(check_inside(copy_root, plain_relative(p.path))):
                    stale.append(p.path)
                continue
            _, before = _load(copy_root, p.path)
        except Refused:
            stale.append(p.path)
            continue
        if not p.base or before is None or _digest(before) != p.base:
            stale.append(p.path)
    return sorted(stale)


def left_out_of_the_copy(root: Path, copy_root: Path, paths: Sequence[str]) -> list[str]:
    """Of the paths `stale_files` named, the ones that are in the project but not in the copy (slice BB task 3, from slice AU's review): the copy leaves out a file with a second name on disk, one over
    the size limit and one it could not read, and "changed since the run read it" is false of those. A file that is gone from the project too is not one of them. Sorted."""
    left: list[str] = []
    for path in paths:
        try:
            clean = plain_relative(path)
            in_copy = os.path.lexists(check_inside(copy_root, clean))
            in_project = os.path.lexists(check_inside(root, clean))
        except Refused:
            continue
        if in_project and not in_copy:
            left.append(path)
    return sorted(left)


def write_proposals(copy_root: Path, proposals: Sequence[Proposal]) -> None:
    """Put every proposal's whole proposed text (already in the file's own line endings and byte-order mark) into the copy, creating folders. Each path is judged again: inside the copy, no link,
    no secret-looking name (`check_inside` judges the path's real name, so a name that `check_name` would refuse is refused here without a second call: a test pins it)."""
    for p in proposals:
        clean = plain_relative(p.path)
        target = check_inside(copy_root, clean)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(p.text.encode("utf-8"))


@dataclass(frozen=True)
class TestOffer:
    """One way to run the tests: a test `command` (an id of `checks.SUITES`) started in `folder`, a plain path with `/` inside the project ("" is the project itself)."""

    __test__ = False  # not a test class, whatever pytest thinks of a name that starts with "Test"

    command: str
    folder: str


_PROJECT_FILES = frozenset({"package.json", "pytest.ini", "pyproject.toml", "setup.cfg", "pipfile"})


def _is_project_file(name: str) -> bool:
    """A file that says "a project starts in this folder": a requirements list (any `requirements*.txt`) or one of the project files above."""
    low = name.lower()
    return low in _PROJECT_FILES or (low.startswith("requirements") and low.endswith(".txt"))


def kind_of_test_file(name: str, in_test_folder: bool) -> str:
    """What a file name says about tests: `"python"` for `test*.py` and `*_test.py`, `"node"` for `*.test.js|mjs|cjs` or any script in a folder called `test`, and `""` for anything else. The one place
    these name rules live, so the tests a check OFFERS and the changed files a loop check lists as tests can never disagree. (Not called `test_kind`: a test module that imported it would have
    pytest collect it as a test.)"""
    if name.startswith("test") and name.endswith(".py") or name.endswith("_test.py"):
        return "python"
    if name.endswith((".test.js", ".test.mjs", ".test.cjs")) or (in_test_folder and name.endswith((".js", ".mjs", ".cjs"))):
        return "node"
    return ""


_JS_TEST_NAME = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?\Z")  # `a.test.ts`, `b.spec.jsx`, `c.test.mjs`: the case it is written in, and nothing after the extension
_JS_SCRIPT_NAME = re.compile(r"\.[cm]?[jt]sx?\Z")  # any JavaScript or TypeScript script


def is_js_runner_test(name: str, in_tests_folder: bool) -> bool:
    """Whether a file name is one `jest` or `vitest` looks for: `*.test.*` or `*.spec.*` in JavaScript or TypeScript (`js`, `jsx`, `ts`, `tsx`, and the `m` and `c` forms), or, for jest, any script
    inside a folder called `__tests__`. Names only, in the case they are written in. Kept apart from `kind_of_test_file` because `node --test` has its own, narrower names, and a file can be a test for
    both. (A file named just `test.js` or `spec.ts`, which jest also finds, is not recognised: a limit, written in docs/js-test-runners.md.)"""
    return bool(_JS_TEST_NAME.search(name)) or (in_tests_folder and bool(_JS_SCRIPT_NAME.search(name)))


def is_test_path(rel: str) -> bool:
    """Whether a `/`-separated path inside a project looks like a test file: its name by `kind_of_test_file` or by `is_js_runner_test`, and a `test` (or, for jest, `__tests__`) folder among the
    folders above it counts for scripts."""
    parts = rel.split("/")
    return kind_of_test_file(parts[-1], "test" in parts[:-1]) != "" or is_js_runner_test(parts[-1], "__tests__" in parts[:-1])


def offered_tests(root: Path) -> list[TestOffer]:
    """Where, and with what, the tests of this project folder (the project itself or its copy) can be run: `python-unittest` and `python-pytest` for a folder whose tree holds `test*.py` or
    `*_test.py` files, `node-test` for one that holds `*.test.js|mjs|cjs` files or scripts inside a `test` folder, and `node-jest` and `node-vitest` for one that holds `*.test.*` or `*.spec.*`
    JavaScript or TypeScript files or scripts inside a `__tests__` folder (`is_js_runner_test`). The folders offered are the project itself, and any folder up to three levels down
    that holds a project file (a requirements list, `package.json`, `pytest.ini`, `pyproject.toml` or `setup.cfg`) and whose name the sandbox accepts as a place to start in. Folders of installed
    packages and links are not looked into. The list is sorted by folder, then command, and cut at `OFFERS_MAX`, so it is the same for the same project whatever order its files were made in.
    Which of these can actually run (is `pytest` among the project's packages?) is for the caller to say: this only reads names."""
    base = Path(root)
    python_in: set[str] = set()  # every folder with a Python test file in it or anywhere below it ("" is the project itself)
    node_in: set[str] = set()
    js_in: set[str] = set()  # the same, for the names jest and vitest look for
    candidates: set[str] = {""}
    seen = 0
    for folder, dirs, names in os.walk(base, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in SKIPPED_DIRS and not _is_link(os.path.join(folder, d))]
        parts = Path(folder).relative_to(base).parts
        in_test_folder = "test" in parts
        in_tests_folder = "__tests__" in parts
        python = node = js = False
        for name in names:
            seen += 1
            kind = kind_of_test_file(name, in_test_folder)
            if kind == "python":
                python = True
            elif kind == "node":
                node = True
            if is_js_runner_test(name, in_tests_folder):
                js = True  # not an `elif`: `a.test.js` is a test for `node --test` and for jest and vitest
            if len(parts) <= OFFER_DEPTH and _is_project_file(name):
                candidates.add("/".join(parts))
        for found, into in ((python, python_in), (node, node_in), (js, js_in)):
            if found:
                into.update("/".join(parts[:n]) for n in range(len(parts) + 1))  # the folder and every folder above it: each of them has this test somewhere in its tree
        if seen > SEARCH_MAX:
            break
    offers = [
        TestOffer(command, folder)
        for folder in candidates
        if all(SAFE_SEGMENT.match(part) for part in folder.split("/") if part)
        for command, found in (("node-jest", js_in), ("node-test", node_in), ("node-vitest", js_in), ("python-pytest", python_in), ("python-unittest", python_in))
        if folder in found
    ]
    return sorted(offers, key=lambda o: (o.folder, o.command))[:OFFERS_MAX]


# ---- "only the tests named for the changed files" (slice CB, docs/check-this-repo.md) ----------------------------------------------------------


@dataclass(frozen=True)
class Selection:
    """Which test files a check runs when the person asks for "only the tests named for the changed files". `files` exist in the project and are named for a changed file (or are changed
    themselves), as paths from the folder the tests start in. `new` are changed test files that do not exist yet: the change makes them, so they can only run after it. `total` is every test
    file of the runner's kind in the folder. `outside` counts changed paths that are not in the folder (its tests cannot be named for them), `cut` the selected files left out by `SELECT_MAX`
    and `unplain` the ones whose names the check will not pass on to a command line. `unnamed` are the changed code files (in the folder) that no test file is named for: the report says so, because
    "these tests are named for what changed" must never be read as "every change has a test". `pulled` (vitest only) counts the test files that are NOT in `files` but that vitest runs as well,
    because it reads a name as a filter on a path, not as a path (measured: `Check.test.ts` also lists `PlanCheck.test.tsx`): a `.tsx` next to a `.ts` of the same name, or a file at the top of the
    folder whose name another file's path contains. Without it "only 1 of 52 test files ran" could be false."""

    files: tuple[str, ...]
    new: tuple[str, ...]
    total: int
    outside: int
    cut: int
    unplain: int
    unnamed: tuple[str, ...] = ()
    pulled: int = 0


_PLAIN_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*\Z")  # one name in a path: no space, no bracket, never a first dash or dot (a name that starts with a dash is read as an option)
_SCRIPT_END = re.compile(r"\.[cm]?[jt]sx?\Z")


def _plain_path(rel: str) -> bool:
    return all(_PLAIN_PART.match(part) for part in rel.split("/"))


def _is_test_of(python: bool, name: str, parts: Sequence[str]) -> bool:
    """Whether this file name is a test file for the runner's kind (the same names `offered_tests` looks for), given the folders above it."""
    return kind_of_test_file(name, "test" in parts) == "python" if python else is_js_runner_test(name, "__tests__" in parts)


def _named_for(python: bool, name: str):
    """A function from a test file's name to whether it is named for the file `name`, or None when `name` is not a file a test is named after. Python: `test_<stem>.py`, `test_<stem>_<more>.py`
    and `<stem>_test.py` (the `_` ends the name, so `test_checksum.py` is not for `checks.py`). JavaScript and TypeScript: `<stem>.test.<ext>` and `<stem>.spec.<ext>`. An `__init__` or
    `__main__` is named for nothing, and a style, data or document file is not code a test is named after."""
    if python:
        if not name.endswith(".py"):
            return None
        stem = name[:-3]
        if not stem or stem.startswith("__"):
            return None
        return lambda test: test in (f"test_{stem}.py", f"{stem}_test.py") or (test.startswith(f"test_{stem}_") and test.endswith(".py"))
    ending = _SCRIPT_END.search(name)
    if ending is None:
        return None
    stem = name[: ending.start()]
    if not stem or stem.endswith((".test", ".spec")):
        return None
    pattern = re.compile(rf"{re.escape(stem)}\.(?:test|spec)\.[cm]?[jt]sx?\Z")
    return lambda test: pattern.match(test) is not None


def _within(names: Sequence[str], count: int, chars: int) -> list[str]:
    """The first of `names` (sorted already) that fit in `count` names and `chars` characters (one more for each, the space between names): the same names every time, and never a command line
    that is too long to start (which would have been refused for the wrong reason)."""
    kept: list[str] = []
    used = 0
    for name in names:
        if len(kept) >= count or used + len(name) + 1 > chars:
            break
        kept.append(name)
        used += len(name) + 1
    return kept


def select_tests(command: str, root: Path, folder: str, changed: Iterable[str]) -> Selection:
    """The test files of `folder` (a plain sub-folder of `root`, "" for the project itself) that are named for the project paths in `changed`. It reads NAMES only: no file is opened, so a
    selection says "these tests are named for what changed", never "these tests cover it". Folders of installed packages and links are not looked into (the walk of `offered_tests`)."""
    if command not in SCOPED_COMMANDS:
        raise ValueError(f"No selection of tests exists for {command!r}.")
    python = command == "python-pytest"
    base = Path(root) / folder if folder else Path(root)
    found: set[str] = set()  # every test file of this kind in the folder, as a path from the folder
    seen = 0
    for here, dirs, names in os.walk(base, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in SKIPPED_DIRS and not _is_link(os.path.join(here, d))]
        parts = Path(here).relative_to(base).parts
        for name in names:
            seen += 1
            if _is_test_of(python, name, parts):
                found.add("/".join((*parts, name)))
        if seen > SEARCH_MAX:
            break
    prefix = f"{folder}/" if folder else ""
    chosen: set[str] = set()
    new: set[str] = set()
    outside = 0
    unnamed: set[str] = set()
    for path in changed:
        if not isinstance(path, str) or not path.startswith(prefix):
            outside += 1
            continue
        rel = path[len(prefix) :]
        *above, name = rel.split("/")
        if _is_test_of(python, name, above):
            (chosen if rel in found else new).add(rel)
            continue
        matches = _named_for(python, name)
        if matches is not None:
            hits = {test for test in found if matches(test.rsplit("/", 1)[-1])}
            chosen.update(hits)
            if not hits:
                unnamed.add(rel)
    plain = sorted(test for test in chosen if _plain_path(test))
    plain_new = sorted(test for test in new if _plain_path(test))
    files = _within(plain, SELECT_MAX, SELECT_CHARS)
    made = _within(plain_new, SELECT_MAX - len(files), SELECT_CHARS - sum(len(name) + 1 for name in files))  # the run after the change is given both lists: one budget for the two
    pulled = 0
    if command == "node-vitest" and (files or made):
        reads = re.compile("|".join(re.escape(name) for name in (*files, *made)))  # vitest keeps a file whose path CONTAINS a name
        given = set(files)
        pulled = sum(1 for test in found if test not in given and reads.search(test) is not None)
    return Selection(
        files=tuple(files), new=tuple(made), total=len(found), outside=outside, cut=(len(plain) - len(files)) + (len(plain_new) - len(made)),
        unplain=(len(chosen) - len(plain)) + (len(new) - len(plain_new)), unnamed=tuple(sorted(unnamed)), pulled=pulled,
    )
