"""The rules the runner judges every action by (slice AS, Task Conductor step C5; docs/runner.md).

A model answers one structured `Action` at a time. This module is what CODE decides about each one, before anything happens: which path an action may name, what may be read, what may be
edited, and the diff that keeps an edit without applying it. Nothing here asks a model anything and nothing here ever writes to the person's folder: `make_proposal` reads the file and
makes text, `patch_text` joins that text.

A rule that says no does it with a `Refused`, whose message is written for the model that will be told it (and for the person who reads the run). A path that cannot be checked is refused too:
the rules fail closed. They are a safety net and not a guarantee. A secret in a file with an ordinary name can still be read, and the page says so before a run starts.

The two worst mistakes of the earlier slices were exactly these paths: one that escapes through a junction, and a long Windows path the check could not see. So every existing part of a path is
tested for being a link, every operating-system error is a refusal, and a name that Windows would quietly change (a trailing dot, a colon, a device name) is refused before it is looked at.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .tokens import estimate_tokens

READ_LINES = 400  # lines one read shows at most
READ_CHARS = 16_000  # characters one read shows at most
LIST_MAX = 200  # names one listing shows at most
FILE_MAX_BYTES = 1_000_000  # a larger file is not read
EDIT_MAX_CHARS = 60_000  # the most text one proposed edit may hold
MAX_PROPOSALS = 20  # files one run may propose an edit to
OLD_MAX_CHARS = 20_000  # the most text one replace_text may ask to replace
AFTER_MAX_CHARS = 400_000  # the most proposed text one file may hold (the whole file as it would be after the change)
PROPOSED_MAX_CHARS = 1_500_000  # the most proposed text all of a run's files together may hold: it is kept in the run's row so that the next replacement can build on it
MAX_PATH = 300  # characters of a path the model may name
NAME_SHOWN = 120  # a longer file name is not shown in a listing

# Folders of the tool, of installed packages and of keys: never read, never listed.
SKIPPED_DIRS = frozenset({".git", ".hg", ".svn", ".ssh", ".aws", ".gnupg", ".docker", ".kube", ".secrets", ".terraform", "node_modules", ".venv", "venv", "__pycache__", ".tox", ".mypy_cache", ".pytest_cache", ".next"})
_ENV_SAFE = frozenset({"example", "sample", "template", "dist"})  # `.env.example` holds no secret by design
_DATA_EXTENSIONS = frozenset({"json", "yml", "yaml", "toml", "txt", "ini", "cfg", "conf", "env", "properties", "xml", "csv", "bak", "old", "orig"})
_KEY_FILE = re.compile(r"(?i)^(\.npmrc|\.pypirc|\.netrc|\.pgpass|\.git-credentials|\.htpasswd|\.envrc|.*\.(pem|key|p12|pfx|jks|keystore|ppk|tfvars|tfstate|env))$")
_SECRET_DIRS = frozenset({"secret", "secrets", "credential", "credentials"})  # a data file inside a folder with one of these names
_PRIVATE_KEY = re.compile(r"(?i)^id_(rsa|dsa|ecdsa|ed25519)")
_SECRETISH = re.compile(r"(?i)^(credentials?|secrets?)(\.(.*))?$")
_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL", *(f"COM{n}" for n in range(1, 10)), *(f"LPT{n}" for n in range(1, 10))})  # a Windows device, not a file


class Refused(Exception):
    """An action the rules do not allow, or one that could not be done. The message is what the model is told, in words.

    `policy` says which: True when the action tried to go where the rules do not let it (outside the folder, through a link, to a secret, to a file the plan does not allow); False for a plain
    failure (no such file, a line past the end, a file that is not text). Only the first kind counts toward the three refusals that stop a run: three typos in a file name should not."""

    def __init__(self, message: str, *, policy: bool = True) -> None:
        super().__init__(message)
        self.policy = policy


class Action(BaseModel):
    """One step of the runner. Every field is required (the providers use strict schemas): a field the action does not use is an empty string or 0."""

    action: Literal["read_file", "list_folder", "propose_edit", "replace_text", "check_change", "ask", "finish"] = Field(
        description="read_file: show a file or some lines of it. list_folder: show the names in a folder. propose_edit: keep the WHOLE new text of one allowed file as a diff for the person (nothing is "
        "changed; for a small file or a new one). replace_text: change PART of one allowed file: old_text is the exact text to replace, which must occur exactly once in the file as it stands now "
        "(including your earlier changes to it), and text is what to put there (an empty string deletes it); this works for a file of up to 400,000 characters. check_change: only when the run says "
        "checks are on; it uses no other field. ask: pause and ask the person a question. finish: end the run with a summary."
    )
    path: str = Field(description="For read_file, list_folder and propose_edit: a path inside the project folder, written relative to it, like src/app.py. Otherwise an empty string.")
    first_line: int = Field(description="For read_file: the first line to show, counting from 1; 0 means the start. Otherwise 0.")
    last_line: int = Field(description="For read_file: the last line to show; 0 means as far as one read shows. Otherwise 0.")
    old_text: str = Field(description="For replace_text: the exact text to replace, copied from a read (same spaces, same indentation), occurring exactly once in the file. Otherwise an empty string.")
    text: str = Field(description="For propose_edit: the WHOLE new text of the file. For replace_text: the text to put in place of old_text. For ask: the question. For finish: a short summary of what was found and proposed. Otherwise an empty string.")


# ---- a path -----------------------------------------------------------------------------------------------------------------------------------


def plain_relative(raw: str, *, folder: bool = False) -> str:
    """A path inside the project folder in one plain form (`/` between parts, no `.`, no empty part). Anything else is refused: an absolute path, a drive, `..`, a control character, a
    name Windows would change or treat as a device. With `folder`, an empty path means the project folder itself."""
    if not isinstance(raw, str):
        raise Refused("A path must be text.", policy=False)
    text = raw.strip()
    if not text.isprintable():
        raise Refused("A path may not hold a line break or another control character.", policy=False)
    if len(text) > MAX_PATH:
        raise Refused(f"A path may be at most {MAX_PATH} characters.", policy=False)
    text = text.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise Refused("Give a path inside the project folder, written relative to it (for example src/app.py), not an absolute path.")
    if text.endswith("/") and not folder:
        raise Refused("That is a folder path. Name a file.", policy=False)
    parts = [p for p in text.split("/") if p not in ("", ".")]
    for p in parts:
        if p == "..":
            raise Refused("A path may not go up with '..'.")
        if ":" in p:
            raise Refused("A name may not hold ':'.")
        if p.endswith((".", " ")):
            raise Refused("A name may not end with a dot or a space.")
        if p.split(".")[0].upper() in _RESERVED:
            raise Refused(f"'{p}' is the name of a device on some systems, not a file.")
    if not parts and not folder:
        raise Refused("Name a file.", policy=False)
    return "/".join(parts)


def _is_link(path: str) -> bool:
    junction = getattr(os.path, "isjunction", None)  # Python 3.12 and later
    return os.path.islink(path) or bool(junction and junction(path))


def _within(child: str, parent: str) -> bool:
    c, p = os.path.normcase(child), os.path.normcase(parent)
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:  # another drive
        return False


def check_inside(root: Path, rel: str) -> Path:
    """The path of `rel` inside `root`, if it really is inside: no existing part of it is a link or a junction, and its real path stays in the folder. The file may not exist yet (an edit
    can name a new one). Any error from the operating system is a refusal, never a crash and never a pass."""
    parts = rel.split("/") if rel else []
    named = f"'{rel}'" if rel else "The project folder"  # `rel` is plain here (see plain_relative), so it is safe to show; the sentence says WHICH path
    try:
        base = os.path.realpath(root)
        walked = base
        for part in parts:
            walked = os.path.join(walked, part)
            if not os.path.lexists(walked):
                break  # nothing deeper exists, so nothing deeper can be a link
            if _is_link(walked):
                raise Refused(f"'{rel}' goes through a link (a shortcut to somewhere else). Links are never followed.")
        target = os.path.realpath(os.path.join(base, *parts)) if parts else base
        if not _within(target, base):
            raise Refused(f"{named} is outside the project folder.")
        real = os.path.relpath(target, base).replace("\\", "/")
    except (OSError, ValueError) as exc:
        raise Refused(f"{named} could not be checked, so it was not used.", policy=False) from exc
    if real != ".":
        check_name(real)  # what the path REALLY is: Windows spells a long name a second way (ENV~1 for .env), and the rule on names must judge the real one
    return Path(base, *parts)


def check_name(rel: str) -> None:
    """Refuse the folders of the tool and of installed packages, and a file whose name says it holds a key or a secret. A safety net: a secret in an ordinarily named file is not caught."""
    parts = rel.split("/")
    for part in parts:
        if part.lower() in SKIPPED_DIRS:
            raise Refused(f"'{part}' is a folder of the tool or of installed packages or keys, not of the project's own code, so it is not used.")
    name = parts[-1]
    low = name.lower()
    secret = False
    if low == ".env" or low.startswith(".env."):
        secret = low.rsplit(".", 1)[-1] not in _ENV_SAFE
    elif _KEY_FILE.match(name) or (_PRIVATE_KEY.match(name) and not low.endswith(".pub")):
        secret = True
    elif m := _SECRETISH.match(name):
        extension = (m.group(3) or "").lower().split(".")[0]  # `secrets.yaml.bak` is a yaml file
        secret = extension == "" or extension in _DATA_EXTENSIONS
    if not secret and any(part.lower() in _SECRET_DIRS for part in parts[:-1]):  # `secrets/prod.json`: a data file in a folder named for secrets
        extension = low.rsplit(".", 1)[-1] if "." in low else ""
        secret = extension == "" or extension in _DATA_EXTENSIONS
    if secret:
        raise Refused(f"'{name}' looks like a file that holds a key or a secret, so it is not read and not edited.")


# ---- reading -----------------------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Shown:
    """What one read showed: the numbered lines, the range, the file's length in lines, whether more was left, and the estimated tokens of the text."""

    text: str
    first: int
    last: int
    total: int
    cut: bool
    tokens: int


def _file_text(path: Path, rel: str) -> str:
    """The text of a file, or a refusal in words: too large, binary, not UTF-8, unreadable."""
    try:
        info = os.stat(path)
        if info.st_nlink > 1:  # a hard link looks like any file and no link check can see it; a second name on disk may be a file from outside the folder
            raise Refused(f"'{rel}' has more than one name on disk (a hard link), so it may be a file from outside the folder and is not read.")
        size = info.st_size
        if size > FILE_MAX_BYTES:
            raise Refused(f"'{rel}' is too large to read ({size:,} bytes; the most is {FILE_MAX_BYTES:,}).", policy=False)
        with open(path, "rb") as handle:
            data = handle.read(FILE_MAX_BYTES + 1)
    except OSError as exc:
        raise Refused(f"'{rel}' could not be read.", policy=False) from exc
    if b"\x00" in data[:8192]:
        raise Refused(f"'{rel}' is a binary file, not text.", policy=False)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refused(f"'{rel}' is not UTF-8 text.", policy=False) from exc


def _lines(text: str) -> list[str]:
    """The lines of a text as an editor or git counts them: split at a line feed only, and a carriage return left of it is part of the line break."""
    if not text:
        return []
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def _existing_file(root: Path, rel: str) -> tuple[str, Path]:
    clean = plain_relative(rel)
    check_name(clean)
    path = check_inside(root, clean)
    if not os.path.lexists(path):
        raise Refused(f"No such file: '{clean}'.", policy=False)
    if not os.path.isfile(path):
        raise Refused(f"'{clean}' is a folder, not a file. Use list_folder to see what it holds.", policy=False)
    return clean, path


def read_text(root: Path, rel: str, first: int = 0, last: int = 0) -> Shown:
    """Numbered lines of a file, `first` to `last` counting from 1 (0 means the start, and as far as one read shows). At most `READ_LINES` lines and `READ_CHARS` characters; `cut` says
    there was more in the range that was asked for."""
    clean, path = _existing_file(root, rel)
    lines = _lines(_file_text(path, clean))
    if lines and lines[0].startswith("\ufeff"):
        lines[0] = lines[0][1:]  # a byte-order mark is not text: it is not shown, and an edit keeps it (see make_proposal)
    total = len(lines)
    start = first if first > 0 else 1
    if last > 0 and last < start:
        raise Refused(f"last_line ({last}) is before first_line ({start}).", policy=False)
    if total and start > total:
        raise Refused(f"'{clean}' has only {total} lines.", policy=False)
    want_end = min(last if last > 0 else total, total)
    end = min(want_end, start + READ_LINES - 1)
    rows: list[str] = []
    size = 0
    for number in range(start, end + 1):
        row = f"{number:>5} | {lines[number - 1]}"
        if len(row) > READ_CHARS:
            row = row[:READ_CHARS] + "…"
        if rows and size + len(row) + 1 > READ_CHARS:
            break  # at least one line is always shown
        rows.append(row)
        size += len(row) + 1
    shown_last = start + len(rows) - 1 if rows else 0
    text = "\n".join(rows)
    return Shown(text, start if rows else 0, shown_last, total, shown_last < want_end, estimate_tokens(text))


def list_folder(root: Path, rel: str) -> str:
    """The names in a folder, one a line, folders first and ending with `/`. Names that are never read, links, and names a model should not be shown (a line break, a control character, very long)
    are left out; the last of those is counted. At most `LIST_MAX` names, then how many more there were."""
    clean = plain_relative(rel, folder=True)
    if clean:
        check_name(clean)
    path = check_inside(root, clean)
    if not os.path.isdir(path):
        raise Refused(f"No such folder: '{clean or '.'}'.", policy=False)
    try:
        entries = list(os.scandir(path))
    except OSError as exc:
        raise Refused("That folder could not be read.", policy=False) from exc
    shown: list[tuple[bool, str]] = []
    hidden = 0
    for entry in entries:
        try:
            if entry.is_symlink() or bool(getattr(entry, "is_junction", lambda: False)()):
                continue
            is_dir = entry.is_dir(follow_symlinks=False)
        except OSError:
            continue
        if not entry.name.isprintable() or len(entry.name) > NAME_SHOWN:
            hidden += 1
            continue
        try:
            check_name(entry.name)
        except Refused:
            continue
        shown.append((not is_dir, entry.name + ("/" if is_dir else "")))
    names = [name for _, name in sorted(shown, key=lambda item: (item[0], item[1].lower()))]
    out = names[:LIST_MAX]
    if len(names) > LIST_MAX:
        out.append(f"... {len(names) - LIST_MAX} more")
    if hidden:
        out.append(f"({hidden} name(s) not shown: they hold a control character or are very long)")
    return "\n".join(out)


# ---- an edit ------------------------------------------------------------------------------------------------------------------------------------


def check_edit(root: Path, rel: str, allowed: Sequence[str]) -> str:
    """The plain path of an edit the plan allows. It must be one of `allowed` exactly: the list the plan's rules show and the hook enforces, compared with no case folding. A plan that names no
    file allows no edit. A listed secret or a listed path through a link is refused anyway."""
    clean = plain_relative(rel)
    if not allowed:
        raise Refused("The approved plan names no file the work may change, so no edit is allowed. If the plan should allow one, the person has to reopen it.")
    if clean not in frozenset(allowed):
        raise Refused(f"'{clean}' is not one of the {len(allowed)} files the plan allows changing. Only a file on the plan's list of allowed files can be changed.")
    check_name(clean)
    check_inside(root, clean)
    return clean


@dataclass(frozen=True)
class Proposal:
    """An edit kept as a diff and never applied. `diff` starts at its `---` line and holds three lines of context, which are lines of the file."""

    path: str
    diff: str
    added: int
    removed: int
    new: bool
    text: str = ""  # the whole proposed text of the file (kept in the run's row, never returned by a view)
    base: str = ""  # a fingerprint of the file as it was on disk when this was proposed: a later change refuses to build on it when the file has moved on

    def as_dict(self) -> dict:
        return {"path": self.path, "diff": self.diff, "added": self.added, "removed": self.removed, "new": self.new, "text": self.text, "base": self.base}


def _keep_ends(text: str) -> list[str]:
    return re.findall(r"[^\n]*\n|[^\n]+", text)  # git's lines: split at a line feed only


def _load(root: Path, rel: str) -> tuple[str, str | None]:
    """The plain path of a file an edit names and its text as it is now (None when it does not exist yet). The file is only read."""
    clean = plain_relative(rel)
    check_name(clean)
    path = check_inside(root, clean)
    before: str | None = None
    if os.path.lexists(path):
        if not os.path.isfile(path):
            raise Refused(f"'{clean}' is not a file.", policy=False)
        before = _file_text(path, clean)
    return clean, before


def make_proposal(root: Path, rel: str, new_text: str) -> Proposal:
    """The diff from the file as it is to `new_text`, in the file's own line endings. A file that does not exist yet is a new file. Text that changes nothing, an empty new file, text over
    `EDIT_MAX_CHARS` and a file that is not text are refused. The file is only read."""
    if len(new_text) > EDIT_MAX_CHARS:
        raise Refused(
            f"The new text is too large ({len(new_text):,} characters; the most is {EDIT_MAX_CHARS:,}). For a larger file, change only the part you need with replace_text.", policy=False,
        )
    clean, before = _load(root, rel)
    return _build(clean, before, new_text)


def _build(clean: str, before: str | None, new_text: str, *, keep_endings: bool = False) -> Proposal:
    """The proposal that turns `before` (the file as it is, or None for a new file) into `new_text`: the file's own line endings and byte-order mark put back, nothing-to-propose refused,
    and the diff and its counts made. `text` keeps the whole proposed text so that a later replacement can build on it. `keep_endings` says `new_text` already has the right ending on every
    line (a replacement is spliced into the file's own text), so they are left as they are; a whole new text from a model is all line feeds and gets the file's CRLF."""
    after = new_text if keep_endings else new_text.replace("\r\n", "\n").replace("\r", "\n")
    if not keep_endings and before is not None and "\r\n" in before:
        after = after.replace("\n", "\r\n")  # the file's own line endings, so a changed line is one changed line and not the whole file
    if before is not None and before.startswith("\ufeff") and not after.startswith("\ufeff"):
        after = "\ufeff" + after  # the file's own byte-order mark: the model was not shown it, so an edit must not lose it
    if before is None and after == "":
        raise Refused("An empty new file is not proposed.", policy=False)
    if after == before:
        raise Unchanged(f"The new text is identical to '{clean}' as it is, so there is nothing to propose.")
    rows: list[str] = []
    for line in difflib.unified_diff(_keep_ends(before or ""), _keep_ends(after), "/dev/null" if before is None else f"a/{clean}", f"b/{clean}", n=3):
        rows.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    body = rows[2:]
    added = sum(1 for r in body if r.startswith("+"))
    removed = sum(1 for r in body if r.startswith("-"))
    return Proposal(clean, "".join(rows), added, removed, before is None, after, _digest(before))


class Unchanged(Refused):
    """A change that leaves the file exactly as it is on disk. The runner reads it as "withdraw my earlier proposal for this file" when there is one."""

    def __init__(self, message: str) -> None:
        super().__init__(message, policy=False)


class Stale(Refused):
    """A change that cannot be built on the run's earlier proposal for the file, because the file changed on disk after that proposal was made."""

    def __init__(self, message: str) -> None:
        super().__init__(message, policy=False)


_BREAK = re.compile(r"\r\n|\n|\r")


def _digest(text: str | None) -> str:
    """A short fingerprint of a file's text, kept with a proposal so that a later change can tell the file moved on."""
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()[:16]


def _occurrences(text: str, needle: str) -> int:
    """How many times `needle` occurs in `text`, overlapping ones included (`str.count` skips them: `aa` in `aaa` is twice, and replacing the first of two would be a guess)."""
    count, start = 0, 0
    while (found := text.find(needle, start)) != -1:
        count += 1
        start = found + 1
    return count


def _flatten(text: str) -> tuple[str, list[int]]:
    """`text` with every line break as one line feed (as a read shows it), and, for each index of that, the index in `text` it came from (one more entry for the end). A text with no carriage
    return is its own flat form and needs no map (the list is empty)."""
    if "\r" not in text:
        return text, []
    flat: list[str] = []
    came_from: list[int] = []
    i, size = 0, len(text)
    while i < size:
        came_from.append(i)
        if text[i] == "\r":
            flat.append("\n")
            i += 2 if text[i + 1 : i + 2] == "\n" else 1
        else:
            flat.append(text[i])
            i += 1
    came_from.append(size)
    return "".join(flat), came_from


def _break_near(text: str, start: int, end: int) -> str:
    """The line ending to give text written in place of `text[start:end]`: the first line break inside it, else the first after it, else the last before it, else a line feed."""
    found = _BREAK.search(text, start, end) or _BREAK.search(text, end)
    if found:
        return found.group(0)
    last = None
    for last in _BREAK.finditer(text, 0, start):
        pass
    return last.group(0) if last else "\n"


def replace_in(root: Path, rel: str, current: str | None, old: str, new: str, current_base: str = "") -> Proposal:
    """Change PART of a file: replace `old` with `new`, where `old` must occur exactly once in the file as it stands (overlapping matches count). `current` is the text this run has already
    proposed for the file (so a second replacement builds on the first), or None for the file on disk; `current_base` is the fingerprint of the file that proposal was made from, and a file that
    changed on disk since is refused (`Stale`). The model writes and matches line feeds, as a read shows them; the change is spliced into the text at the matched place and takes the line ending of
    the line it replaces, so every other line keeps its own ending (a file with mixed endings, or a bare carriage return, is not rewritten). A file up to `AFTER_MAX_CHARS` can be changed this
    way. Nothing is written: the result is a diff against the file on disk."""
    clean, before = _load(root, rel)
    if current is None and before is None:
        raise Refused(f"'{clean}' does not exist yet: use propose_edit to create it.", policy=False)
    if current is not None and current_base and _digest(before) != current_base:
        raise Stale(f"'{clean}' changed on disk after your earlier proposal for it, so this change cannot be built on that proposal, which is dropped. Read the file again and make your changes again.")
    base = current if current is not None else (before or "")
    bom = chr(0xFEFF)
    text = base[1:] if base.startswith(bom) else base  # the byte-order mark is not part of the text a read showed; `_build` puts it back
    flat, came_from = _flatten(text)
    needle = old.replace("\r\n", "\n").replace("\r", "\n")
    replacement = new.replace("\r\n", "\n").replace("\r", "\n")
    if not needle:
        raise Refused("old_text is empty: give the exact text to replace.", policy=False)
    if len(needle) > OLD_MAX_CHARS:
        raise Refused(f"old_text is too long ({len(needle):,} characters; the most is {OLD_MAX_CHARS:,}). Replace a smaller piece.", policy=False)
    if len(replacement) > EDIT_MAX_CHARS:
        raise Refused(f"The replacement is too large ({len(replacement):,} characters; the most is {EDIT_MAX_CHARS:,}). Replace in smaller pieces.", policy=False)
    if len(text) > AFTER_MAX_CHARS:
        raise Refused(f"'{clean}' is too large to change by replacement ({len(text):,} characters; the most is {AFTER_MAX_CHARS:,}).", policy=False)
    found = _occurrences(flat, needle)
    if found == 0:
        raise Refused(
            f"old_text was not found in '{clean}' as it stands now (your earlier changes to it count). Copy it exactly from a read, with the same spaces and indentation.", policy=False,
        )
    if found > 1:
        raise Refused(f"old_text occurs {found} times in '{clean}'. Include more of the lines around it, so that it occurs once.", policy=False)
    at = flat.find(needle)
    start, end = (came_from[at], came_from[at + len(needle)]) if came_from else (at, at + len(needle))
    result = text[:start] + replacement.replace("\n", _break_near(text, start, end)) + text[end:]
    if len(result) > AFTER_MAX_CHARS:
        raise Refused(f"The file would be too large with this change ({len(result):,} characters; the most is {AFTER_MAX_CHARS:,}).", policy=False)
    return _build(clean, before, result, keep_endings=True)


def patch_text(proposals: Iterable[Proposal]) -> str:
    """All the diffs as one patch file in path order, for `git apply` or `patch -p1`."""
    out: list[str] = []
    for p in sorted(proposals, key=lambda p: p.path):
        out.append(f"diff --git a/{p.path} b/{p.path}\n")
        if p.new:
            out.append("new file mode 100644\n")
        out.append(p.diff)
    return "".join(out)
