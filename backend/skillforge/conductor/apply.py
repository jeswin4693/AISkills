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
import logging
import os
import stat
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .actions import MAX_PROPOSALS, Proposal, Refused, _digest, _load, check_edit, check_inside
from ..plain import what_failed

log = logging.getLogger(__name__)

MAX_FILES = MAX_PROPOSALS  # the most files one apply writes: a backup is then at most about 20 MB
LIVE = ("applying", "applied", "interrupted", "restore_failed")  # an apply that still holds the way back (at most one per run)
HISTORY = ("undone", "failed", "kept")  # an apply that is over
ACK_CODES = ("patch_fails", "syntax_errors", "tests_regressed")  # a check result that needs a second, deliberate confirmation (it does not block)
ATTEMPTS = 3  # tries at one file replace when the system answers "permission denied" (a lock that lasts an instant); a lock that stays is reported, never forced
PAUSE = 0.05  # seconds before the second try; the third waits twice as long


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
    if not p.text and p.added > 0:
        # lines were added and no text is held: a run from before runs kept the proposed text. An EMPTY text with nothing added is a real proposal (it empties an existing file; the runner never
        # proposes an empty NEW file), and an old run's existing file is refused below for having no recorded base: saying "from before runs kept it" about a real empty proposal sent a person in a loop (review of slice AX)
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
    try:
        after = p.text.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate survives a model's JSON and a run's row, and no file can hold it
        raise Refused(f"'{p.path}' holds a character that cannot be written to a file as UTF-8, so it cannot be applied. Make the change by hand.") from None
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


# ---- writing, all or nothing, and undoing -----------------------------------------------------------------------------------------------------


class ApplyFailed(Exception):
    """A write or a restore that did not work. `restored` says whether the folder is back as it was (True: nothing of it changed); `left` is every file that is NOT in its original state (empty
    when `restored`), and the message says so in words, and where the backup is kept."""

    def __init__(self, message: str, *, restored: bool, left: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.restored = restored
        self.left = list(left)


class UndoRefused(Exception):
    """Files that are neither what Apply wrote nor what they were before: a person edited them since. Nothing was changed."""

    def __init__(self, changed: Sequence[str]) -> None:
        self.changed = list(changed)
        shown = ", ".join(self.changed[:10]) + (f" and {len(self.changed) - 10} more" if len(self.changed) > 10 else "")
        super().__init__(
            f"These files were changed after the apply, so nothing was undone and your edits are untouched: {shown}. "
            "Put the files back by hand, or choose Keep this change."
        )


class _Step(Exception):
    """A step of a write that failed, in words."""


def _why(exc: OSError) -> str:
    log.warning("a step of an apply failed (%s)", type(exc).__name__)  # the person reads the system's own short reason; the class is here
    return exc.strerror or what_failed(exc)  # never the path: an OSError's own text can hold one


def _target(root: Path, rel: str) -> Path:
    return Path(root, *rel.split("/"))


def _sha_now(target: Path) -> str | None:
    """The fingerprint of the file as it is now, None when it is not there. Anything else that stops it being read raises OSError."""
    try:
        return sha256_hex(target.read_bytes())
    except FileNotFoundError:
        return None


def _state(root: Path, f: PlannedFile) -> str:
    """"applied" (the file holds what Apply wrote), "original" (it is as it was before, or a new file is still absent), or "changed" (anything else, including a file that cannot be read, and one
    that is now reached through a link: a folder swapped for a shortcut after the apply can hold the very bytes that were written, and putting the original back would write THROUGH the link)."""
    try:
        check_inside(root, f.path)
        now = _sha_now(_target(root, f.path))
    except (OSError, Refused):
        return "changed"
    if now == f.after_sha:
        return "applied"
    if (f.new and now is None) or (not f.new and now == f.before_sha):
        return "original"
    return "changed"


def _replace(src: Path, dst: Path) -> None:
    """`os.replace`, tried `ATTEMPTS` times when the system says "permission denied". On Windows a file that something (a virus scanner, a search indexer, an editor's save) holds for an instant
    is refused exactly like a read-only one; a moment later it is free. Any other error, and a lock that stays, is raised after the last try."""
    for attempt in range(ATTEMPTS):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(PAUSE * (attempt + 1))


def _put(target: Path, data: bytes, temp: Path, like: Path | None) -> None:
    """Write `data` as `target` without ever leaving it half written: a temporary file in the SAME folder (so the move cannot cross a drive), the original's permission bits (an executable script
    stays executable; Windows has none to copy), then one replace."""
    temp.write_bytes(data)
    if like is not None and os.name != "nt":
        os.chmod(temp, stat.S_IMODE(os.stat(like).st_mode))
    _replace(temp, target)


def _remove(paths: Sequence[Path]) -> None:
    for p in paths:
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass  # a temporary file that will not go is left; its name says what it is


def _remove_strays(root: Path, files: Sequence[PlannedFile], backup: Path) -> None:
    """Remove the temporary file THIS apply may have left beside each of its files (`.skillforge-apply-<apply id>-<n>.tmp`: a server that stopped between writing it and moving it leaves one, holding the
    proposed text). Only that exact name, and never through a link: a name that belongs to another apply, or to the person, is not touched."""
    for i, f in enumerate(files):
        try:
            check_inside(root, f.path)
        except (OSError, Refused):
            continue
        _remove([_target(root, f.path).with_name(f".skillforge-apply-{backup.name}-{i}.tmp")])


def _restore(root: Path, files: Sequence[PlannedFile], indexes: Sequence[int], made_dirs: Sequence[str], backup: Path) -> list[str]:
    """Put the originals back for `indexes`, and remove the folders that were made. A file is put back only when it still holds what Apply wrote, so a person's edit made a moment later is never
    overwritten or deleted, and nothing forces a file back: a file that is neither what Apply wrote nor what it was is somebody's (code cannot tell "the disk lost it" from "an editor saved over
    it", and the second is far more likely). A backup that does not match its hash is never used. Returns the paths that could not be put back, in path order."""
    left: set[str] = set()
    for i in sorted(indexes, reverse=True):
        f = files[i]
        target = _target(root, f.path)
        temp = target.with_name(f".skillforge-apply-{backup.name}-r{i}.tmp")
        try:
            state = _state(root, f)
            if state == "original":
                continue
            if state == "changed":
                left.add(f.path)
                continue
            if f.new:
                os.unlink(target)
                continue
            data = (backup / str(i)).read_bytes()
            if sha256_hex(data) != f.before_sha:
                left.add(f.path)
                continue
            _put(target, data, temp, target if target.is_file() else None)
        except OSError:
            left.add(f.path)
        finally:
            _remove([temp])
    for d in sorted(made_dirs, key=lambda d: (-d.count("/"), d)):
        try:
            os.rmdir(_target(root, d))  # only an empty folder goes: one that holds anything is somebody's
        except OSError:
            pass
    return [f.path for f in files if f.path in left]


def _names(paths: Sequence[str]) -> str:
    return ", ".join(paths[:10]) + (f" and {len(paths) - 10} more" if len(paths) > 10 else "")


def _read_back(root: Path, f: PlannedFile) -> str | None:
    try:
        return _sha_now(_target(root, f.path))
    except OSError:
        return None


def write_all(root: Path, files: Sequence[PlannedFile], dirs: Sequence[str], backup: Path) -> None:
    """Write every file, or leave the folder as it was. First a copy of each existing original goes to `backup/<n>` (n: the file's place in path order, never a name from the project), then the
    folders, then each file: its fingerprint is looked at again right before it is replaced (a person's edit since the plan stops the apply, and is never overwritten), a link that appeared in
    its path is refused, and it is written through a temporary file. Last, every file is read back. Any failure restores what was written and raises `ApplyFailed`; the backup is left for the
    caller to remove. Nothing here starts a process."""
    made: list[str] = []
    written: list[int] = []
    temps: list[Path] = []
    reason = ""
    try:
        try:
            backup.mkdir(parents=True, exist_ok=False)
            for i, f in enumerate(files):
                if f.before is not None:
                    (backup / str(i)).write_bytes(f.before)
        except OSError as exc:
            raise _Step(f"The backup of your files could not be made ({_why(exc)}).") from exc
        for d in dirs:
            folder = _target(root, d)
            if not os.path.lexists(folder):
                try:
                    os.mkdir(folder)
                except OSError as exc:
                    raise _Step(f"The folder '{d}' could not be made ({_why(exc)}).") from exc
                made.append(d)
        for i, f in enumerate(files):
            check_inside(root, f.path)  # a link made in its path since the plan is refused
            target = _target(root, f.path)
            try:
                now = _sha_now(target)
            except OSError as exc:
                raise _Step(f"'{f.path}' could not be read ({_why(exc)}).") from exc
            if now != (None if f.new else f.before_sha):
                raise _Step(f"'{f.path}' {'now exists' if f.new else 'was edited'} after the change was planned, so it was not written over.")
            temp = target.with_name(f".skillforge-apply-{backup.name}-{i}.tmp")
            temps.append(temp)
            try:
                _put(target, f.after, temp, None if f.new else target)
            except OSError as exc:
                raise _Step(f"'{f.path}' could not be replaced ({_why(exc)}). Is it open in another program, or read-only?") from exc
            written.append(i)
        for f in files:
            now = _read_back(root, f)
            if now != f.after_sha:
                # never forced back, whichever it is: the file is left as it is, named, and the way back is kept (the restore below leaves a file that is not what was written)
                what = "the file is not there: the disk did not keep it" if now is None else "something changed it after the write, so it is left as it is"
                raise _Step(f"'{f.path}' does not hold what was written ({what}).")
        return
    except _Step as exc:
        reason = str(exc)
    except Refused as exc:
        reason = str(exc)
    except OSError as exc:
        reason = f"A file could not be written ({_why(exc)})."
    _remove(temps)
    left = _restore(root, files, written, made, backup)
    if left:
        raise ApplyFailed(
            f"{reason} Some files could not be put back as they were: {_names(left)}. Your originals are kept in the backup: use Restore the originals once whatever holds those files lets go.",
            restored=False, left=left,
        )
    raise ApplyFailed(f"{reason} Nothing in your folder was changed.", restored=True)


def undo_all(root: Path, files: Sequence[PlannedFile], dirs: Sequence[str], backup: Path) -> None:
    """Put the originals back. Every file is classified FIRST: one that is neither what Apply wrote nor what it was (a person edited it) refuses the whole undo before anything changes, so no later
    edit is ever overwritten. A file already in its original state is left alone (that is how a half-written apply is recovered), a new file is deleted, and the folders Apply made go if empty."""
    states = [_state(root, f) for f in files]
    changed = [f.path for f, s in zip(files, states) if s == "changed"]
    if changed:
        raise UndoRefused(changed)
    left = _restore(root, files, [i for i, s in enumerate(states) if s == "applied"], dirs, backup)
    _remove_strays(root, files, backup)  # what a crashed write left beside the files (it holds the PROPOSED text)
    if left:
        raise ApplyFailed(
            f"Some files could not be put back as they were: {_names(left)}. Your originals are kept in the backup: try again once whatever holds those files lets go.",
            restored=False, left=left,
        )


_RECORD: dict[str, type] = {"path": str, "new": bool, "before_sha": str, "after_sha": str, "added": int, "removed": int}


def files_from_records(records: Any) -> list[PlannedFile]:
    """The files of a kept apply, from what the database holds (`PlannedFile.as_record`). Strict: a damaged record is a `ValueError`, never guessed at. The bytes are not kept (undo needs only the
    hashes; the originals come from the backup)."""
    if not isinstance(records, list):
        raise ValueError("The record of this apply is damaged: its files are not a list.")
    out: list[PlannedFile] = []
    for r in records:
        if not isinstance(r, dict) or set(r) != set(_RECORD):
            raise ValueError("The record of this apply is damaged: a file entry is not what was kept.")
        for key, kind in _RECORD.items():
            value = r[key]
            if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
                raise ValueError(f"The record of this apply is damaged: '{key}' of a file entry is not a {kind.__name__}.")
        out.append(PlannedFile(r["path"], r["new"], None, b"", r["before_sha"], r["after_sha"], r["added"], r["removed"]))
    return out
