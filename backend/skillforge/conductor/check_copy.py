"""The throwaway copy a check runs on (slice AU, docs/check-the-change.md).

A check puts a run's proposed edits into a COPY of the project and runs things in the sandbox on that copy; the person's folder is only read. The copy is what the box is handed, so it holds
nothing the runner itself would refuse to read: no file whose name says it holds a key or a secret (`check_name`, the same net), none of the folders of the tool or of installed packages, nothing
reached through a link or a junction (never followed), no file with a second name on disk (it may be a file from outside the folder) and no file over the runner's size limit. It is bounded
(5,000 files and 50 MB), and a project over the bound is refused in words BEFORE anything is copied.

`survey` and `make_copy` share one walker, so a preview can never disagree with the copy that follows it.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .actions import FILE_MAX_BYTES, SKIPPED_DIRS, Proposal, Refused, _digest, _is_link, _load, check_inside, check_name, plain_relative

COPY_MAX_FILES = 5_000  # files a copy may hold (after leaving the skipped ones out)
COPY_MAX_BYTES = 50_000_000  # bytes a copy may hold
SEARCH_MAX = 50_000  # names looked at when deciding which test commands to offer: a bound, not a promise to find every test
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


def write_proposals(copy_root: Path, proposals: Sequence[Proposal]) -> None:
    """Put every proposal's whole proposed text (already in the file's own line endings and byte-order mark) into the copy, creating folders. Each path is judged again: inside the copy, no link,
    no secret-looking name (`check_inside` judges the path's real name, so a name that `check_name` would refuse is refused here without a second call: a test pins it)."""
    for p in proposals:
        clean = plain_relative(p.path)
        target = check_inside(copy_root, clean)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(p.text.encode("utf-8"))


def offered_test_commands(root: Path) -> list[str]:
    """Which test commands are worth offering for this project folder (the project itself or its copy): `python-unittest` when it holds `test*.py` or `*_test.py` files, `node-test` when it holds
    `*.test.js|mjs|cjs` files or scripts inside a `test` folder. Folders of installed packages and links are not looked into."""
    base = Path(root)
    python = node = False
    seen = 0
    for folder, dirs, names in os.walk(base, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in SKIPPED_DIRS and not _is_link(os.path.join(folder, d))]
        in_test_folder = "test" in Path(folder).relative_to(base).parts
        for name in names:
            seen += 1
            if name.startswith("test") and name.endswith(".py") or name.endswith("_test.py"):
                python = True
            elif name.endswith((".test.js", ".test.mjs", ".test.cjs")) or (in_test_folder and name.endswith((".js", ".mjs", ".cjs"))):
                node = True
        if (python and node) or seen > SEARCH_MAX:
            break
    return [*(["python-unittest"] if python else []), *(["node-test"] if node else [])]
