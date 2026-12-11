"""Does a workspace package's version satisfy a range? (slice BR, docs/yarn-pnpm-workspaces.md)

Yarn 1 answers a request `name@range` with the project's own workspace of that name when the workspace's version satisfies the range, and with the registry when it does not. A `yarn.lock` has
no entry for the first kind and has one for the second, so a converter that turns the file into npm's has to make the SAME decision, and nothing here may run a package manager on the project's
files. This is a small reader of node-semver's range grammar for that one question.

It is deliberately stricter than the real one, in one direction only: **anything it does not understand is "no"** (a tag such as `latest`, an address, a typo, a range longer than a plain range
may be, two hyphen ranges in one). A "no" costs a refusal in words further up; a wrong "yes" would write a lockfile that npm does not agree with. `tests/test_semver.py` holds the grammar as a
table and asks npm's own `semver` package about tens of thousands of random pairs: equal answers on every well-formed range, and never a "yes" where the real one says "no" on junk.

Nothing here reads a file or the network, and nothing repeats what a project wrote.
"""

from __future__ import annotations

import re
from functools import lru_cache

from .lock_convert import PLAIN_RANGE

MAX_SPEC = 200  # characters of a range (a plain range is at most about 100; `lock_convert.RANGE` allows 100 after its first character)

_ID = r"(?:0|[1-9][0-9]{0,8})"
_PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_PRE = rf"{_PRE_ID}(?:\.{_PRE_ID})*"
_BUILD = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
_VERSION = re.compile(rf"^({_ID})\.({_ID})\.({_ID})(?:-({_PRE}))?(?:\+{_BUILD})?\Z")
_X = r"(?:x|X|\*|" + _ID + r")"
_PARTIAL = re.compile(rf"^v?({_X})(?:\.({_X})(?:\.({_X})(?:-({_PRE}))?(?:\+{_BUILD})?)?)?\Z")  # only a `v` may come before the numbers: an `=` is an operator (`_OPERATOR` takes it), and a second one is not a range npm reads
_HYPHEN = re.compile(r"^(\S+) - (\S+)\Z")
_OPERATOR = re.compile(r"^(<=|>=|<|>|=|\^|~)?(.*)\Z", re.S)
_OPERATOR_SPACE = re.compile(r"(<=|>=|<|>|=|~|\^)\s+(?!=\s)")  # the space after an operator is dropped ONCE, as npm does: `> =1` is `>=1`, but in `> = 1` npm is left with `>= 1`, which it refuses, so it is not made `>=1` here
_ALLOWED = re.compile(r"^[A-Za-z0-9 .+*^~<>=|_-]*\Z")

Version = tuple[int, int, int, tuple[int | str, ...]]  # major, minor, patch, prerelease identifiers (numbers are numbers)
Comparator = tuple[str, Version]  # (operator, version); the operators are "<", "<=", ">", ">=", "="


def _identifiers(text: str | None) -> tuple[int | str, ...]:
    return tuple(int(part) if part.isdigit() else part for part in text.split(".")) if text else ()


def _parse_version(text: str) -> Version | None:
    """An exact version (`1.2.3`, `1.2.3-beta.1`, build metadata allowed and ignored), or None."""
    found = _VERSION.match(text) if isinstance(text, str) and len(text) <= MAX_SPEC else None
    if not found:
        return None
    return int(found.group(1)), int(found.group(2)), int(found.group(3)), _identifiers(found.group(4))


def _compare_identifiers(left: tuple[int | str, ...], right: tuple[int | str, ...]) -> int:
    """Semver's order of prerelease parts: a version WITHOUT any is greater; numbers are smaller than words; a shorter list that is a start of the other is smaller."""
    if not left and not right:
        return 0
    if not left:
        return 1
    if not right:
        return -1
    for a, b in zip(left, right):
        if a == b:
            continue
        if isinstance(a, int) and isinstance(b, int):
            return -1 if a < b else 1
        if isinstance(a, int):
            return -1
        if isinstance(b, int):
            return 1
        return -1 if a < b else 1
    return (len(left) > len(right)) - (len(left) < len(right))


def _compare(left: Version, right: Version) -> int:
    for a, b in zip(left[:3], right[:3]):
        if a != b:
            return -1 if a < b else 1
    return _compare_identifiers(left[3], right[3])


def _test(version: Version, comparator: Comparator) -> bool:
    operator, other = comparator
    order = _compare(version, other)
    return {"<": order < 0, "<=": order <= 0, ">": order > 0, ">=": order >= 0, "=": order == 0}[operator]


# ---- one range ---------------------------------------------------------------------------------------------------------------------------------

_Partial = tuple[str, str, str, str]  # major, minor, patch (each "x" when open or missing) and the prerelease text ("" when none)


def _partial(text: str) -> _Partial | None:
    found = _PARTIAL.match(text)
    if not found:
        return None
    major, minor, patch, pre = found.group(1), found.group(2) or "x", found.group(3) or "x", found.group(4) or ""
    major, minor, patch = (("x" if part in ("x", "X", "*") else part) for part in (major, minor, patch))
    if (major == "x" and (minor != "x" or patch != "x")) or (minor == "x" and patch != "x"):
        return None  # an open part followed by a closed one (`1.x.3`, `*.1`): npm reads it in a way this reader does not copy
    return major, minor, patch, pre


def _open(part: str) -> bool:
    return part == "x"


def _v(major: int | str, minor: int | str, patch: int | str, pre: str = "") -> Version:
    return int(major), int(minor), int(patch), _identifiers(pre)


def _caret(part: _Partial) -> list[Comparator] | None:
    major, minor, patch, pre = part
    if _open(major):
        return []
    if _open(minor):
        return [(">=", _v(major, 0, 0)), ("<", _v(int(major) + 1, 0, 0, "0"))]
    if _open(patch):
        upper = _v(major, int(minor) + 1, 0, "0") if major == "0" else _v(int(major) + 1, 0, 0, "0")
        return [(">=", _v(major, minor, 0)), ("<", upper)]
    if major == "0":
        upper = _v(major, minor, int(patch) + 1, "0") if minor == "0" else _v(major, int(minor) + 1, 0, "0")
    else:
        upper = _v(int(major) + 1, 0, 0, "0")
    return [(">=", _v(major, minor, patch, pre)), ("<", upper)]


def _tilde(part: _Partial) -> list[Comparator] | None:
    major, minor, patch, pre = part
    if _open(major):
        return []
    if _open(minor):
        return [(">=", _v(major, 0, 0)), ("<", _v(int(major) + 1, 0, 0, "0"))]
    if _open(patch):
        return [(">=", _v(major, minor, 0)), ("<", _v(major, int(minor) + 1, 0, "0"))]
    return [(">=", _v(major, minor, patch, pre)), ("<", _v(major, int(minor) + 1, 0, "0"))]


def _plain(operator: str, part: _Partial) -> list[Comparator] | None:
    """`>=1.2`, `1.x`, `<=1`, `=1.2.3`, `1.2.3`: the operator and a version that may be open."""
    major, minor, patch, pre = part
    anyx = _open(patch) or _open(minor) or _open(major)
    if operator == "=" and anyx:
        operator = ""
    if _open(major):
        return [("<", _v(0, 0, 0, "0"))] if operator in (">", "<") else []
    if operator and anyx:
        low_minor = 0 if _open(minor) else int(minor)
        major_n, minor_n, patch_n = int(major), low_minor, 0
        if operator == ">":
            operator = ">="
            if _open(minor):
                major_n, minor_n = major_n + 1, 0
            else:
                minor_n += 1
        elif operator == "<=":
            operator = "<"
            if _open(minor):
                major_n += 1
            else:
                minor_n += 1
        return [(operator, _v(major_n, minor_n, patch_n, "0" if operator == "<" else ""))]
    if _open(minor):
        return [(">=", _v(major, 0, 0)), ("<", _v(int(major) + 1, 0, 0, "0"))]
    if _open(patch):
        return [(">=", _v(major, minor, 0)), ("<", _v(major, int(minor) + 1, 0, "0"))]
    return [(operator or "=", _v(major, minor, patch, pre))]


def _hyphen(low: _Partial, high: _Partial) -> list[Comparator]:
    comparators: list[Comparator] = []
    major, minor, patch, pre = low
    if not _open(major):
        comparators.append((">=", _v(major, 0 if _open(minor) else minor, 0 if _open(patch) or _open(minor) else patch, pre if not (_open(patch) or _open(minor)) else "")))
    major, minor, patch, pre = high
    if _open(major):
        pass
    elif _open(minor):
        comparators.append(("<", _v(int(major) + 1, 0, 0, "0")))
    elif _open(patch):
        comparators.append(("<", _v(major, int(minor) + 1, 0, "0")))
    else:
        comparators.append(("<=", _v(major, minor, patch, pre)))
    return comparators


def _comparators(range_set: str) -> list[Comparator] | None:
    """The comparators one set of a range (the part between `||`) stands for, or None when this reader does not understand it."""
    text = _OPERATOR_SPACE.sub(r"\1", range_set.strip())
    if text == "":
        return []
    pieces = _HYPHEN.match(range_set.strip())
    if pieces:
        low, high = _partial(pieces.group(1)), _partial(pieces.group(2))
        return None if low is None or high is None else _hyphen(low, high)
    comparators: list[Comparator] = []
    for token in text.split():
        operator, rest = _OPERATOR.match(token).groups()  # type: ignore[union-attr] - the pattern matches every string
        part = _partial(rest)
        if part is None:
            return None
        made = _caret(part) if operator == "^" else _tilde(part) if operator == "~" else _plain(operator or "", part)
        if made is None:
            return None
        comparators.extend(made)
    return comparators


@lru_cache(maxsize=512)
def _parse_range(spec: str) -> tuple[tuple[Comparator, ...], ...] | None:
    """The alternatives of a range (each a tuple of comparators that must all hold), or None when it is not understood. `()` for a set that matches every version."""
    if len(spec) > MAX_SPEC or not _ALLOWED.match(spec):
        return None
    sets: list[tuple[Comparator, ...]] = []
    for part in re.split(r"\s*\|\|\s*", spec.strip()) if "||" in spec else [spec]:
        if "||" in part:
            return None
        found = _comparators(part)
        if found is None or (part.strip() == "" and "||" in spec):
            return None
        sets.append(tuple(found))
    if len(sets) > 1 and any(not each for each in sets):
        sets = [()]  # npm's `semver` does this too: one alternative that is `*` makes the whole range `*`, which no prerelease satisfies, whatever the other alternatives say
    return tuple(sets)


def satisfies(version: str, spec: str) -> bool:
    """Whether the exact `version` satisfies the range `spec` as npm's own `semver` says (prereleases only where the range names one of the same version). False for anything not understood."""
    parsed = _parse_version(version) if isinstance(version, str) else None
    if parsed is None or not isinstance(spec, str):
        return False
    alternatives = _parse_range(spec)
    if alternatives is None:
        return False
    for comparators in alternatives:
        if not all(_test(parsed, comparator) for comparator in comparators):
            continue
        if parsed[3] and not any(other[3] and other[:3] == parsed[:3] for _, other in comparators):
            continue  # a prerelease is matched only by a range that asks for a prerelease of the very same version
        return True
    return False


def workspace_range(spec: str, version: str) -> str | None:
    """What pnpm's `workspace:` specifier stands for, written as the plain range npm is given for a package of exactly this `version`: `workspace:*` is the version, `workspace:^` and
    `workspace:~` are the version with that sign, and `workspace:<range>` is the range itself, if the package satisfies it. None for everything else: an alias (`workspace:other@*`), a path
    (`workspace:../b`), a range the package does not satisfy, a package with no exact version, and any spec that is not a `workspace:` one."""
    if not isinstance(spec, str) or not spec.startswith("workspace:"):
        return None
    parsed = _parse_version(version) if isinstance(version, str) else None
    if parsed is None:
        return None
    exact = version.split("+")[0]
    rest = spec[len("workspace:") :]
    if rest == "*":
        return exact
    if rest in ("^", "~"):
        return rest + exact
    if PLAIN_RANGE.match(rest) and satisfies(version, rest):
        return rest
    return None
