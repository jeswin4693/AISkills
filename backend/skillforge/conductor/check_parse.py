"""Reading the output of a project's tests, strictly (slice AU, docs/check-the-change.md).

The text here was produced by running a PROJECT's code, which nobody here wrote and nobody has trusted: it can hold terminal escapes, text that reads backwards, a flood, or lines made to look
like a runner's own. So it is cleaned and clipped before anyone is shown it, a failing test is named only when its name is a plain one, and output that does not look like the runner's own is
reported as not parsed instead of being guessed at. Nothing here evaluates the text or puts it into a template.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

OUTPUT_SHOWN = 4_000  # the last this many characters of a run are shown: a runner prints what failed at the end
NAME_MAX = 200  # a longer test name is not kept
_DROPPED = frozenset({"Cc", "Cf", "Zl", "Zp", "Cs"})  # controls (ESC, BEL ...), format characters (right-to-left override, zero-width space), line and paragraph separators, lone surrogates


def clean_output(text: str, limit: int = OUTPUT_SHOWN) -> str:
    """Plain text the page can show: every line ending is a line feed, every control and invisible-format character is gone (except the line feed and the tab), and when it is longer
    than `limit` only the END is kept, after "..." to say so."""
    flat = text.replace("\r\n", "\n").replace("\r", "\n")
    kept = "".join(ch for ch in flat if ch in "\n\t" or unicodedata.category(ch) not in _DROPPED)
    return "..." + kept[-limit:] if len(kept) > limit else kept


@dataclass(frozen=True)
class SuiteResult:
    """What a test runner's output said. `parsed` is False when it did not look like the runner's own output at all (then nothing else in it is to be believed)."""

    ran: int  # how many tests the runner says it ran
    failed: tuple[str, ...]  # the plain names of the tests that failed or errored, sorted; a name that two failures share is listed once for each
    missing_module: str  # a plain module name the tests could not import, or ""
    no_tests: bool  # the runner found no tests to run
    parsed: bool
    names_complete: bool = True  # False when the runner reported failures whose names could not all be read: `failed` is then NOT the whole list and must not be compared as if it were


_MISSING = re.compile(r"(?:No module named|Cannot find (?:module|package)) '([^'\n]{1,200})'")
_MODULE_OK = re.compile(r"^[A-Za-z0-9_.@/-]{1,100}\Z")


def missing_module(output: str) -> str:
    """The module a run could not import (Python's `No module named 'x'`, Node's `Cannot find module 'x'`), only when it is a plain name: anything else is not repeated back."""
    for found in _MISSING.finditer(output):
        if _MODULE_OK.match(found.group(1)):
            return found.group(1)
    return ""


_RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
_UNITTEST_FAILED = re.compile(r"^(?:FAIL|ERROR): .*? \(([\w.]{1,%d})\)" % NAME_MAX, re.MULTILINE)  # the FIRST parenthesis: a failing subtest ends with its parameters in another; `\w` takes a letter of any alphabet
_UNITTEST_SUMMARY = re.compile(r"^FAILED \(([^)\n]*)\)", re.MULTILINE)
_UNITTEST_COUNTED = ("failures", "errors", "unexpected successes")  # whole keys: skipped and "expected failures" are not failures, and the second must not be taken for the first


def _claimed(summary: str) -> int:
    """How many failing tests the closing line of a unittest run says there were, e.g. `failures=2, errors=1, skipped=3` is 3."""
    total = 0
    for part in summary.split(","):
        key, _, value = part.strip().partition("=")
        if key in _UNITTEST_COUNTED and value.isdigit():
            total += int(value)
    return total


def parse_unittest(output: str) -> SuiteResult:
    """Python's `unittest` output: the `Ran N tests` line, and a `FAIL:` or `ERROR:` line for each test that went wrong. When the closing `FAILED (failures=2, errors=1)` line claims more failures than
    there are lines to name, the names are said to be incomplete: a failure that could not be named must never be taken for one that failed before."""
    ran = _RAN.search(output)
    count = int(ran.group(1)) if ran else 0
    found = _UNITTEST_FAILED.findall(output)
    summaries = _UNITTEST_SUMMARY.findall(output)
    claimed = _claimed(summaries[-1]) if summaries else None  # the last one: unittest prints it at the very end
    return SuiteResult(
        ran=count, failed=tuple(sorted(found)), missing_module=missing_module(output), no_tests=ran is not None and count == 0, parsed=ran is not None,
        names_complete=claimed is None or claimed == len(found),
    )


_TAP_TESTS = re.compile(r"^# tests (\d+)\s*$", re.MULTILINE)
_TAP_NOT_OK = re.compile(r"^[ \t]*not ok \d+ - (.+?)\s*$", re.MULTILINE)


def parse_tap(output: str) -> SuiteResult:
    """Node's `node --test --test-reporter=tap` output: `not ok N - name` for each failure (nested ones too) and the `# tests N` summary."""
    total = _TAP_TESTS.search(output)
    seen = _TAP_NOT_OK.findall(output)
    names = [name for name in seen if len(name) <= NAME_MAX and name.isprintable()]  # a list, not a set: node names a test by its title and two files often share one
    count = int(total.group(1)) if total else 0
    return SuiteResult(
        ran=count, failed=tuple(sorted(names)), missing_module=missing_module(output), no_tests=total is not None and count == 0, parsed=total is not None or "TAP version" in output,
        names_complete=len(names) == len(seen),
    )
