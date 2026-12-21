"""Say it in the plan when the task names a file that no run could be allowed to change: a file that is not source code SkillForge reads.

The list of files a run may change (`suite.allowed_files`) is made from the repository graph, and the graph holds only source files in a language it reads. A task that
says "add a note under Usage in README.md" names a file that exists but can never be on that list, and until now the plan did not say so: the person found out when
the run was refused at the edit. This module only SAYS it. It never changes which files are allowed (that list is a safety list) and it asks no model.

A file name in a task is text somebody chose, so a name is said only when it is made of plain characters (the same definition the allowed list and the fixed scripts of a
suite use), names a regular file that really is at that exact path inside the repository, and is not on the allowed list already.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from pathlib import Path

from .suite_assets.token_plan import plain_name

MAX_SHOWN = 5  # names said one by one; the rest are counted
MAX_LOOKED_AT = 100  # names looked up on disk for one plan: a long answer cannot make the plan touch the disk without limit
_RUN = re.compile(r"[A-Za-z0-9_.@+/\\-]+")  # the longest run of plain path characters: a name is never cut out of the middle of one (`..\x.md` is not `x.md`)
_HAS_EXTENSION = re.compile(r".+\.[A-Za-z0-9]{1,8}")  # something before the last dot, and an extension of 1 to 8 letters or digits


def _candidates(text: str) -> list[str]:
    """The relative paths the text may name, in the order they are written, without repeats: forward slashes, no leading `./`, and only plain characters
    (so no absolute path, no `..` part, no space and no control character)."""
    found: list[str] = []
    seen: set[str] = set()  # a set, not a search of the list: a request is text anybody can make long (a list searched for each of 66,000 names took 34 seconds)
    for run in _RUN.finditer(text):
        rel = run.group(0).rstrip(".").replace("\\", "/")  # a full stop at the end of a sentence is not part of the name
        while rel.startswith("./"):
            rel = rel[2:]
        if rel not in seen and plain_name(rel) and _HAS_EXTENSION.fullmatch(rel.rsplit("/", 1)[-1]):
            seen.add(rel)
            found.append(rel)
            if len(found) == MAX_LOOKED_AT:  # the first 100 different names, in the order written: the rest is not looked at (docs/suite.md says so)
                break
    return found


def _is_that_file(root: Path, rel: str) -> bool:
    """Whether `rel` is a regular file at exactly that path inside `root` (already resolved). Resolved, the path must come out the same: a link that leads out of the folder,
    or to another place inside it, and a spelling that differs in case on a system that does not tell (Windows), are not "that file"."""
    try:
        candidate = root / rel
        return candidate.is_file() and candidate.resolve().relative_to(root).as_posix() == rel
    except (OSError, ValueError, RuntimeError):
        return False


def _sentence(names: list[str]) -> str:
    shown = names[:MAX_SHOWN]
    rest = len(names) - len(shown)
    if rest:
        who = ", ".join(shown) + f" and {rest} more"
    elif len(shown) > 1:
        who = ", ".join(shown[:-1]) + " and " + shown[-1]
    else:
        who = shown[0]
    many = len(names) > 1
    return f"{who} {'are' if many else 'is'} not source code that SkillForge reads, so the plan cannot allow a run to change {'them' if many else 'it'}: a run will be refused if it tries."


def statements(root: Path, in_graph: Collection[str], text: str, allowed: Collection[str] = ()) -> list[str]:
    """[] or one sentence for the plan's "What was NOT checked". `in_graph`: the files of the repository graph (a file there is source code SkillForge reads). `allowed`:
    paths the plan lists to create, which the allowed list does hold: the sentence must be true, so they are never called unallowed."""
    names: list[str] = []
    for rel in _candidates(text)[:MAX_LOOKED_AT]:
        if rel not in in_graph and rel not in allowed and _is_that_file(root, rel):
            names.append(rel)
    return [_sentence(names)] if names else []
