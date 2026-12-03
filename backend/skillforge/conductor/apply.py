"""Applying a run's change to the person's folder (slice AX, Task Conductor step C5, sixth part; docs/apply-change.md).

A run keeps every edit it proposes as a diff and the WHOLE proposed text of each file. After a person has read the change and confirmed, this module is what puts those files on disk. It is
deliberately small and has no model, no network, no git and no process of any kind: a project's hooks, filters and settings are never asked anything, so nothing the model wrote can run here.

This first half only PLANS: it reads the folder as it is now and says, in words and for every file (not only the first), why the change could not be written as it was proposed. A plan
changes nothing. The second half (`write_all`, `undo_all`) writes all or nothing and undoes exactly.

The rules are the runner's own, asked again at apply time against the plan as it is now: a file must be on the approved plan's list, must not be a secret-looking name, must not be reached
through a link, and must be exactly as the run read it (a person's own edit since is never merged over or overwritten).
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .actions import MAX_PROPOSALS, Proposal, Refused, _digest, _load, check_edit

MAX_FILES = MAX_PROPOSALS  # the most files one apply writes: a backup is then at most about 20 MB
LIVE = ("applying", "applied", "interrupted", "restore_failed")  # an apply that still holds the way back (at most one per run)
HISTORY = ("undone", "failed", "kept")  # an apply that is over
ACK_CODES = ("patch_fails", "syntax_errors", "tests_regressed")  # a check result that needs a second, deliberate confirmation (it does not block)


def sha256_hex(data: bytes) -> str:
    """The full fingerprint of a file's bytes (64 hex characters)."""
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class PlannedFile:
    """One file of an apply, as it will be written. `before` is the file's bytes now (None for a new file) and `after` the exact bytes proposed; the hashes are full SHA-256."""

    path: str
    new: bool
    before: bytes | None
    after: bytes
    before_sha: str  # "" for a new file
    after_sha: str
    added: int
    removed: int

    def as_record(self) -> dict[str, Any]:
        """What is kept in the database: the hashes and the counts, never the bytes."""
        return {"path": self.path, "new": self.new, "before_sha": self.before_sha, "after_sha": self.after_sha, "added": self.added, "removed": self.removed}


class ApplyRefused(Exception):
    """The change cannot be written as it was proposed. `problems` is every reason, in path order, each starting with the file's name in single quotes; the message is the first and a count."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        first = self.problems[0] if self.problems else "The change cannot be applied."
        more = len(self.problems) - 1
        super().__init__(first + (f" (and {more} more)" if more > 0 else ""))


def _plan_one(root: Path, p: Proposal, allowed: Sequence[str]) -> PlannedFile:
    if not p.text:
        raise Refused(f"'{p.path}' did not keep the text of its proposal (this run is from before runs kept it), so it cannot be applied. Run the plan again.")
    check_edit(root, p.path, allowed)  # the path rules and the plan's own list, as when it was proposed
    text = _load(root, p.path)[1]  # also the file rules: UTF-8, a size, not binary, not hard-linked, a file and not a folder
    before: bytes | None
    if text is None:
        if not p.new:
            raise Refused(f"'{p.path}' no longer exists, so a change to it cannot be applied. Run the plan again, or make the change by hand.")
        parts = p.path.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            folder = os.path.join(root, *parts[:i])
            if os.path.lexists(folder) and not os.path.isdir(folder):
                raise Refused(f"'{p.path}' needs the folder '{'/'.join(parts[:i])}', but '{'/'.join(parts[:i])}' is not a folder (it is a file). Make the change by hand.")
        before = None
    else:
        if p.new:
            raise Refused(f"'{p.path}' already exists now (the run proposed it as a new file), so it is not overwritten. Run the plan again, or make the change by hand.")
        if not p.base:
            raise Refused(f"'{p.path}' did not record the file it was made from (this run is from before proposals carried one), so it cannot be applied safely. Run the plan again.")
        if _digest(text) != p.base:
            raise Refused(f"'{p.path}' changed since the run read it, so the proposed change is not applied over it. Run the plan again, or make the change by hand.")
        before = text.encode("utf-8")  # exact: `_load` only accepts text that is strict UTF-8
    after = p.text.encode("utf-8")
    return PlannedFile(p.path, before is None, before, after, "" if before is None else sha256_hex(before), sha256_hex(after), p.added, p.removed)


def plan_apply(root: Path, proposals: Sequence[Proposal], allowed: Sequence[str]) -> list[PlannedFile]:
    """The files of an apply, in path order, exactly as they would be written, or `ApplyRefused` listing EVERY problem. Reads the folder and nothing else: no file is written, no folder made."""
    ordered = sorted(proposals, key=lambda p: p.path)
    if not ordered:
        raise ApplyRefused(["This run proposed no edit, so there is nothing to apply."])
    if len(ordered) > MAX_FILES:
        raise ApplyRefused([f"This run proposed {len(ordered)} files, and at most {MAX_FILES} can be applied at once."])
    planned: list[PlannedFile] = []
    problems: list[str] = []
    for p in ordered:
        try:
            planned.append(_plan_one(root, p, allowed))
        except Refused as exc:
            problems.append(str(exc))
    if problems:
        raise ApplyRefused(problems)
    return planned


def missing_dirs(root: Path, files: Sequence[PlannedFile]) -> list[str]:
    """The folders (relative, `/`-separated, shallowest first) that the new files need and that do not exist yet."""
    wanted: set[str] = set()
    for f in files:
        if not f.new:
            continue
        parts = f.path.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            if not os.path.lexists(os.path.join(root, *parts[:i])):
                wanted.add("/".join(parts[:i]))
    return sorted(wanted, key=lambda d: (d.count("/"), d))
