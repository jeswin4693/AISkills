"""A branch and one commit from an apply (slice AZ, Task Conductor step C5, seventh part; docs/branch-commit.md).

This first half holds the parts that start no program: the branch's name, the commit message and the reading of the applied files.

* **The branch name and the message are made by code** from two ids and a list of counts. Nothing a model wrote and nothing from the project reaches them except the subject line, which a
  person may edit and which is checked here (one line, 1 to 100 characters, no control or invisible character). A file name is shown in the message only after it was refused if it holds
  anything that is not plain printable text, so a name cannot forge a line of the message.
* **Reading the files proves the folder still holds exactly what Apply wrote** and that the copy of each original Apply kept is still the original it was made from. A commit is made only from
  files read here, once: the bytes that are read are the bytes that are hashed and the bytes that are committed.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .apply import PlannedFile, _state, _target, sha256_hex

BRANCH_PREFIX = "skillforge/"
SUBJECT_MAX = 100  # characters; a longer line is cut off by most tools that show a history


class CommitRefused(Exception):
    """The commit cannot be made as asked. `problems` is every reason in plain words (a file is named in single quotes at the start of its own reason); the message is the first and a count."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        first = self.problems[0] if self.problems else "The commit cannot be made."
        more = len(self.problems) - 1
        super().__init__(first + (f" (and {more} more)" if more > 0 else ""))


# ---- names and the message --------------------------------------------------------------------------------------------------------------------


def branch_name(run_id: str, apply_id: str) -> str:
    """`skillforge/<first 8 of the run id>-<first 8 of the apply id>`: both ids are random hex this server made, so the name holds nothing a person or a model chose."""
    return f"{BRANCH_PREFIX}{run_id[:8]}-{apply_id[:8]}"


def default_subject(run_id: str) -> str:
    return f"SkillForge: apply task run {run_id[:8]}"


def check_subject(subject: object) -> str:
    """The subject line, trimmed, or `CommitRefused`. It must be text, hold 1 to `SUBJECT_MAX` characters, and hold no line break and no control, format or invisible character (a bidi control
    could make a line read differently from what it says, a zero-width character makes two subjects that look the same differ)."""
    if not isinstance(subject, str):
        raise CommitRefused(["The subject must be text."])
    text = subject.strip()
    if not text:
        raise CommitRefused(["Write a subject for the commit."])
    if len(text) > SUBJECT_MAX:
        raise CommitRefused([f"The subject may be at most {SUBJECT_MAX} characters (this one has {len(text)})."])
    # category C* is control, format (bidi marks, zero-width), surrogate, private-use and unassigned; Zl and Zp are the two Unicode line separators, which a plain `isprintable` check also refuses
    if any(unicodedata.category(c).startswith("C") or unicodedata.category(c) in ("Zl", "Zp") for c in text):
        raise CommitRefused(["The subject may not hold a line break or a control or invisible character."])
    return text


def message_of(subject: str, run_id: str, apply_id: str, files: Sequence[PlannedFile]) -> str:
    """The whole commit message, made here and nowhere else: the checked subject, where it came from, every file with its line counts, and what was not done. Files are listed in the order given."""
    lines = []
    for f in files:
        if not f.path.isprintable():  # a path reaches a line of text git keeps for good
            raise CommitRefused(["A file name holds a control or invisible character, so the commit message cannot be made."])
        lines.append(f"  {f.path} ({'new file, ' if f.new else ''}+{f.added} -{f.removed})")
    return (
        f"{check_subject(subject)}\n\n"
        f"Made by SkillForge from task run {run_id[:8]}, apply {apply_id[:8]}.\n\n"
        "Files:\n" + "\n".join(lines) + "\n\n"
        "Made without the project's hooks and not signed. Nothing was run or tested.\n"
    )


# ---- reading the applied files ----------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Staged:
    """One file of the commit, read once: the bytes the folder holds (which are what Apply wrote), and the bytes it held before (None for a new file)."""

    path: str
    new: bool
    after: bytes
    original: bytes | None
    added: int
    removed: int


def _read_one(root: Path, f: PlannedFile, index: int, backup: Path) -> tuple[Staged | None, str | None]:
    """One file, or the reason it cannot be committed. The state check also refuses a path that goes through a link."""
    if _state(root, f) != "applied":
        return None, f"'{f.path}' is not what Apply wrote any more (it was changed, moved or deleted since), so it cannot be committed."
    try:
        after = _target(root, f.path).read_bytes()
    except OSError:
        return None, f"'{f.path}' could not be read, so it cannot be committed."
    if sha256_hex(after) != f.after_sha:  # changed between the check and the read: the bytes held here must be the bytes Apply wrote
        return None, f"'{f.path}' changed while it was being read, so it cannot be committed."
    original: bytes | None = None
    if not f.new:
        try:
            original = (backup / str(index)).read_bytes()
        except OSError:
            return None, f"'{f.path}': the copy of the original that Apply kept is missing, so the commit cannot be checked against it."
        if sha256_hex(original) != f.before_sha:
            return None, f"'{f.path}': the copy of the original that Apply kept is damaged, so the commit cannot be checked against it."
    return Staged(f.path, f.new, after, original, f.added, f.removed), None


def read_files(root: Path, files: Sequence[PlannedFile], backup: Path) -> tuple[list[Staged], list[str]]:
    """Every file of the apply, read once: `(the files that are good, every problem)`, both in path order. A file is good only if the folder holds exactly what Apply wrote and, for an existing
    file, the backup `backup/<place in path order>` still has the bytes whose fingerprint was recorded as the original. Reads only: nothing is written and no program is started."""
    staged: list[Staged] = []
    problems: list[str] = []
    for i, f in enumerate(files):
        one, why = _read_one(root, f, i, backup)
        if one is not None:
            staged.append(one)
        elif why is not None:
            problems.append(why)
    return staged, problems
