"""The permission suggestion of a task suite (slice BM, Task Conductor step C3, second part): settings rules Claude Code enforces by itself, made from an approved plan. Nothing is applied.

One data file in every suite, `skills/<task>/files/suggested-permissions.json`, valid Claude Code settings JSON with three lists, made by CODE from the same list of allowed files `rules.md`
shows and the hook enforces (so the three cannot disagree), with no model:
  allow   `Edit(/<file>)` for an allowed file that is not sensitive: the work the plan already approved stops asking;
  ask     the same rule for an allowed file the plan's own tier decision called sensitive: Claude Code asks on every change although the plan allows it, because **`ask` beats `allow`**;
  deny    a FIXED general net for secrets (`.env`, `.env.*`, `*.pem`, `*.key`, as a Read and as an Edit rule), not derived from the plan and said to be general.
A file the net would block is left out of allow and ask and SAID: a deny rule wins, so a rule for it would promise something that cannot happen.

Every one of these was tried in real Claude Code 2.1.325 before it was written (docs/permission-suggestions.md): the single-slash form means the project folder, an `Edit` rule covers every file
tool including creating a new file, `ask` beats `allow`, and each deny pattern blocks the root file and a file in a sub-folder. **It is a suggestion the person copies; the product never writes a
person's settings.** And it is not a security boundary: a deny rule governs Claude's own file tools and a plain `cat`, but a program Claude starts (a one-line `node` script) read a file the rule
denied. The page and the docs say that in those words.

A rule is only ever made from a PLAIN file name (the suite's one definition: ASCII letters, digits and `_ . @ + -` with `/` between parts), which cannot hold a character that changes what a
rule means (`* ? [ ] ! # \\`, a space or a bracket). The suite's allowed list is already filtered that way; this module checks again, because a rule is a permission.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from ..results import FAILED, NOT_RUN, PASSED, CheckResult
from . import sizing
from .enforce import rules_allowed
from .models import TaskPlan
from .suite_assets import token_plan as script

FILE_NAME = "suggested-permissions.json"
PROOF_CHECK = "the permission suggestion lists the files rules.md lists, once each, in rules of the one allowed shape"
NOT_RUN_CHECK = "Claude Code applied the permission suggestion"

# The general net for secrets. Each pattern was seen blocking the root file and a file in a sub-folder, as a Read and as an Edit rule, in real Claude Code (docs/permission-suggestions.md).
DENY_PATTERNS = ("**/.env", "**/.env.*", "**/*.pem", "**/*.key")
DENY_RULES = tuple(f"{tool}({pattern})" for pattern in DENY_PATTERNS for tool in ("Read", "Edit"))

_RULE = re.compile(r"Edit\(/(.+)\)")  # matched with fullmatch: `.` does not match a line break, and `$` would
_MAX_PROBLEMS = 5
_SHOWN = 80


def path_of(name: str) -> str:
    return f"skills/{name}/files/{FILE_NAME}"


def rule(name: str) -> str:
    """The one allowed shape. `/` first means the project folder (seen on Windows too); the name is plain, so nothing in it is a pattern."""
    return f"Edit(/{name})"


def _net_pattern(name: str) -> str | None:
    """The net's pattern that blocks `name`, or None. A part of the path counts, not only the last (a folder named `.env` holds files the pattern covers), and case is ignored: both
    err toward leaving a file out, which says too much and never too little."""
    for part in name.split("/"):
        low = part.lower()
        if low == ".env":
            return DENY_PATTERNS[0]
        if low.startswith(".env."):
            return DENY_PATTERNS[1]
        if low.endswith(".pem"):
            return DENY_PATTERNS[2]
        if low.endswith(".key"):
            return DENY_PATTERNS[3]
    return None


def denied_by_net(name: str) -> str | None:
    """Why the net blocks this file, or None."""
    pattern = _net_pattern(name)
    return None if pattern is None else f"the general net of secrets denies {pattern}, and a deny rule wins over an allow or ask rule"


@dataclass(frozen=True)
class Suggestion:
    allow_files: tuple[str, ...]
    ask_files: tuple[str, ...]
    dropped: tuple[tuple[str, str], ...]  # (file, why) for each allowed file the net blocks
    not_plain: int  # names this module refused to make a rule from (the suite's own list never holds one)

    @property
    def allow(self) -> tuple[str, ...]:
        return tuple(rule(n) for n in self.allow_files)

    @property
    def ask(self) -> tuple[str, ...]:
        return tuple(rule(n) for n in self.ask_files)

    @property
    def deny(self) -> tuple[str, ...]:
        return DENY_RULES

    def text(self) -> str:
        """The settings JSON, exactly what the file holds: nothing but the rules, the same bytes for the same input."""
        body = {"permissions": {"allow": list(self.allow), "ask": list(self.ask), "deny": list(self.deny)}}
        return json.dumps(body, indent=2, ensure_ascii=False) + "\n"


def suggest(listed: Iterable[str], sensitive: Collection[str] = ()) -> Suggestion:
    """The suggestion for these allowed files. `sensitive` names that are not in `listed` add nothing."""
    unique = set(listed)
    plain = sorted(n for n in unique if script.plain_name(n))
    allow: list[str] = []
    ask: list[str] = []
    dropped: list[tuple[str, str]] = []
    for name in plain:
        why = denied_by_net(name)
        if why is not None:
            dropped.append((name, why))
        elif name in sensitive:
            ask.append(name)
        else:
            allow.append(name)
    return Suggestion(tuple(allow), tuple(ask), tuple(dropped), len(unique) - len(plain))


def sensitive_names(plan: TaskPlan, listed: Iterable[str]) -> set[str]:
    """The allowed files the plan's own tier decision called sensitive: the signals named "sensitive code" (this includes a pattern the person gave, which is kept nowhere else) and
    `sizing.sensitive_reason` on every listed file. Only a name that is listed counts: a signal can never add a file to the list."""
    names = set(listed)
    found = {n for n in names if sizing.sensitive_reason(n)}
    for signal in plan.tier.signals:
        if signal.name == sizing.SENSITIVE_SIGNAL:
            first = signal.evidence.split(" ", 1)[0]  # the evidence starts with the path, and nothing after the first space is read
            if first in names:
                found.add(first)
    return found


# ---- the check -----------------------------------------------------------------------------------------------------------------------


def _fail(detail: str) -> CheckResult:
    return CheckResult(PROOF_CHECK, FAILED, detail)


def _shown(value: object) -> str:
    """A piece of the file as text for a sentence: escaped and cut, so a damaged file cannot put a line break or a long run into a message."""
    text = repr(value)
    return text if len(text) <= _SHOWN else text[: _SHOWN - 3] + "..."


def prove(files: Mapping[str, bytes], name: str) -> CheckResult:
    """Read the file the suite holds and check it against `rules.md`, the list the person was shown. Passed only if it ran and every rule is right; a file that cannot be read is a failed
    check in words, never a crash and never a pass."""
    path = path_of(name)
    raw = files.get(path)
    if raw is None:
        return _fail(f"{path} is missing")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return _fail(f"{FILE_NAME} is not valid JSON")
    if not isinstance(data, dict):
        return _fail(f"{FILE_NAME} is not a JSON object")
    if set(data) != {"permissions"}:
        return _fail(f"{FILE_NAME} does not have exactly the one key permissions")
    lists = data["permissions"]
    if not isinstance(lists, dict) or set(lists) != {"allow", "ask", "deny"}:
        return _fail("the permissions object does not have exactly allow, ask and deny")
    for key in ("allow", "ask", "deny"):
        if not isinstance(lists[key], list) or not all(isinstance(item, str) for item in lists[key]):
            return _fail(f"{key} must be a list of strings")
    expected = rules_allowed(files, name)
    if expected is None:
        return _fail("rules.md is missing, so the rules could not be compared with the list the person was shown")

    problems: list[str] = []
    named: list[str] = []
    for key in ("allow", "ask"):
        for item in lists[key]:
            match = _RULE.fullmatch(item)
            if match is None or not script.plain_name(match.group(1)):
                problems.append(f"{_shown(item)} is not of the form Edit(/<plain file name>)")
            else:
                named.append(match.group(1))
    for file, count in sorted(Counter(named).items()):
        if count > 1:
            problems.append(f"there are two rules for {file}")
    listed = set(expected)
    for file in sorted(set(named) - listed):
        problems.append(f"{file} has a rule but rules.md does not list it")
    for file in sorted(set(named)):
        if denied_by_net(file) is not None:
            problems.append(f"the net blocks {file}, so a rule for it cannot work")
    for file in expected:
        if file not in named and denied_by_net(file) is None:
            problems.append(f"there is no rule for {_shown(file)}, which rules.md lists")
    if lists["deny"] != list(DENY_RULES):
        problems.append("the deny list is not the fixed net of secrets")
    if problems:
        more = f" (and {len(problems) - _MAX_PROBLEMS} more)" if len(problems) > _MAX_PROBLEMS else ""
        return _fail("; ".join(problems[:_MAX_PROBLEMS]) + more)
    left = sum(1 for file in expected if denied_by_net(file) is not None)
    return CheckResult(
        PROOF_CHECK, PASSED,
        f"{len(lists['allow'])} allowed and {len(lists['ask'])} asked about, once each, every one in the shape Edit(/<plain file name>); {left} listed "
        f"{'file is' if left == 1 else 'files are'} left out because the general net blocks {'it' if left == 1 else 'them'}; the deny list is the fixed {len(DENY_RULES)} rules",
    )


def not_run() -> CheckResult:
    return CheckResult(
        NOT_RUN_CHECK, NOT_RUN,
        "the check above reads the file, it does not apply it: Claude Code was not started here. Try the rules in a scratch project (copy the file to `.claude/settings.local.json`, ask Claude to change "
        "a listed file, an unlisted file and a file of the net): docs/permission-suggestions.md says what was tried by hand and what a rule does not stop.",
    )
