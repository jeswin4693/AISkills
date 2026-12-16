"""Reading the output of a project's tests, strictly (slice AU, docs/check-the-change.md).

The text here was produced by running a PROJECT's code, which nobody here wrote and nobody has trusted: it can hold terminal escapes, text that reads backwards, a flood, or lines made to look
like a runner's own. So it is cleaned and clipped before anyone is shown it, a failing test is named only when its name is a plain one, and output that does not look like the runner's own is
reported as not parsed instead of being guessed at. Nothing here evaluates the text or puts it into a template.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, TypeGuard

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


# ---- pytest (slice AV) --------------------------------------------------------------------------------------------------------------------------
# The command is `python -m pytest -p no:cacheprovider --color=no -rfE -o addopts=`. What it prints was settled by running it in the sandbox (docs/install-packages.md): the failures are listed
# under `=== short test summary info ===` as `FAILED path::name - message` and `ERROR path::name - message` (a collection error is just `ERROR path`), and a closing line counts every kind.

_PYTEST_HEADER = re.compile(r"^=+ short test summary info =+[ \t]*$", re.MULTILINE)
_PYTEST_CLOSING = re.compile(r"^(?:=+ )?(?P<body>[a-z0-9 ,]{1,200}?) in \d+(?:\.\d+)?s(?: \(\d+:\d\d:\d\d\))?(?: =+)?[ \t]*$", re.MULTILINE)
_PYTEST_COUNT = re.compile(r"(\d+) ([a-z]+)")
_PYTEST_RAN = frozenset({"passed", "failed", "error", "errors", "skipped", "xfailed", "xpassed"})  # what the runner ran: every one of these is a test (or a collection) that happened
_PYTEST_BAD = frozenset({"failed", "error", "errors"})  # what is listed by name in the short summary
_PYTEST_OTHER = frozenset({"deselected", "warning", "warnings", "rerun", "reruns"})  # on the line, but not tests
_PYTEST_LINE = re.compile(r"^(?:FAILED|ERROR) (.+)$", re.MULTILINE)


def _pytest_name(rest: str) -> str | None:
    """The test's name at the start of `rest` (a short-summary line after `FAILED `): everything up to the first ` - ` that is not inside `[...]`, because a parameter's own text may hold one
    (`test_p[a - b]`). Cut at the first ` - ` whatever its place, `test_p[a - b]` and `test_p[a - c]` would both be `test_p[a`, and a failure that was already there would hide a new one.
    None when the brackets do not balance or a name with brackets does not end at its closing one: a name that cannot be read whole is never cut short and guessed."""
    depth = 0
    end = len(rest)
    for index, char in enumerate(rest):
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth < 0:
                return None
        elif depth == 0 and rest.startswith(" - ", index):
            end = index
            break
    name = rest[:end]
    if depth != 0 or ("[" in name and not name.endswith("]")):
        return None
    return name


def _pytest_counts(body: str) -> tuple[int, int] | None:
    """(how many ran, how many went wrong) from the words of a closing line such as `1 failed, 2 passed, 3 warnings`, or None when a word is not one pytest uses (then it is not pytest's line)."""
    ran = bad = 0
    for index, part in enumerate(body.split(", ")):
        if index == 0 and part == "no tests ran":
            continue
        found = _PYTEST_COUNT.fullmatch(part)
        if found is None:
            return None
        count, word = int(found.group(1)), found.group(2)
        if word in _PYTEST_RAN:
            ran += count
        elif word not in _PYTEST_OTHER:
            return None
        if word in _PYTEST_BAD:
            bad += count
    return ran, bad


def parse_pytest(output: str) -> SuiteResult:
    """pytest's output. The LAST closing line gives the counts; failing tests are named only from the lines between the LAST `short test summary info` header before it and that closing line (what a
    test printed earlier, even a line that looks like a failure, is above the header). The names are said to be incomplete when their number is not what the closing line claims, when one had to
    be left out (too long, or not plain text), so a failure that could not be named is never taken for one that failed before."""
    text = output.replace("\r\n", "\n").replace("\r", "\n")
    closing = None
    for found in _PYTEST_CLOSING.finditer(text):
        counts = _pytest_counts(found.group("body"))
        if counts is not None:
            closing = (found, counts)
    if closing is None:
        return SuiteResult(ran=0, failed=(), missing_module=missing_module(text), no_tests=False, parsed=False)
    match, (ran, bad) = closing
    headers = [h for h in _PYTEST_HEADER.finditer(text) if h.end() <= match.start()]
    region = text[headers[-1].end():match.start()] if headers else ""
    seen = [_pytest_name(rest) for rest in _PYTEST_LINE.findall(region)]  # None: a line whose name cannot be read whole
    names = [name for name in seen if name is not None and len(name) <= NAME_MAX and name.isprintable()]
    return SuiteResult(
        ran=ran, failed=tuple(sorted(names)), missing_module=missing_module(text), no_tests=ran == 0, parsed=True, names_complete=len(seen) == len(names) == bad,
    )


# ---- jest and vitest (slice BO) -----------------------------------------------------------------------------------------------------------------
# The commands are `node /node_modules/jest/bin/jest.js --ci --json ...` and `node /node_modules/vitest/vitest.mjs run --reporter=json ...` (docs/js-test-runners.md). What they print was settled
# by running them in the real box: ONE line of JSON on standard output, the last thing printed there (a test can print lines of its own before it), in a shape the two runners share.

REPORT_MAX = 900_000  # characters of the report line; the sandbox keeps at most 900,000 bytes of what a test run printed (`checks.TEST_LIMITS`), so a longer line did not come from it
REPORT_DEPTH_MAX = 64  # nesting of containers; real reports stay under about 12
BOX_PREFIX = "/skill/"  # where the box mounts the project: removed from a file's name, so two runs name a test alike and no path of the box is shown
_RESULT_STATUSES = frozenset({"passed", "failed", "pending", "skipped", "todo", "disabled", "focused"})  # a test's, or a file's: jest says `pending` where vitest says `skipped`


def _no_constant(name: str) -> Any:
    raise ValueError(name)  # NaN and Infinity are not JSON


def _finite(text: str) -> float:
    """A number with a fraction or an exponent. Python reads `1e999` as infinity WITHOUT asking `parse_constant`, so it is refused here like NaN."""
    number = float(text)
    if not math.isfinite(number):
        raise ValueError(text)
    return number


def _too_deep(value: Any, limit: int = REPORT_DEPTH_MAX) -> bool:
    """Whether containers nest deeper than `limit`. Walks with a list, not by calling itself, so a deeply nested line cannot exhaust the stack."""
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > limit:
            return True
        children = node.values() if isinstance(node, dict) else node
        stack.extend((child, depth + 1) for child in children if isinstance(child, (dict, list)))
    return False


def _report_object(output: str) -> dict[str, Any] | None:
    """The last non-empty line of `output` as a JSON object, or None. Only the LAST line: a test may have printed lines (even a report-like one) before it. The split is on a line feed only, because
    JavaScript's `JSON.stringify` leaves U+2028 and U+2029 as they are, and `splitlines` would cut a report in two at one of them."""
    lines = [line for line in output.split("\n") if line.strip()]
    if not lines:
        return None
    line = lines[-1].strip()
    if len(line) > REPORT_MAX:
        return None
    try:
        value = json.loads(line, parse_constant=_no_constant, parse_float=_finite)
    except (ValueError, RecursionError):  # not JSON, a constant that is not JSON, an integer too long to read, or nested past what the parser allows
        return None
    return value if isinstance(value, dict) and not _too_deep(value) else None


_NO_TESTS_LINE = re.compile(r"^No tests? (?:files )?found, exiting with code \d+[ \t]*$", re.MULTILINE)


def says_no_tests(text: str) -> bool:
    """Whether a runner said, on a line of its own, that it found no tests: jest's `No tests found, exiting with code 1` (measured: it prints NO report then, only this, on standard error) and
    vitest's `No test files found, exiting with code 1`. A line only, never a phrase inside other text."""
    return _NO_TESTS_LINE.search(text.replace("\r\n", "\n")) is not None


def _count(value: object) -> TypeGuard[int]:
    return type(value) is int and value >= 0  # not a bool, not a float: `1.0` and `true` are not counts


def _plain_name(name: str) -> str | None:
    return name if len(name) <= NAME_MAX and name.isprintable() else None


def parse_jest_json(output: str) -> SuiteResult:
    """The JSON report of jest (`--json`) and vitest (`--reporter=json`), read from what the run printed to STANDARD OUTPUT: its last line. Every part that is used must have the shape both runners
    really print, else the report is not the runner's own and nothing in it is believed (`parsed` is False): three counts that are real integers, and for each file a name, a status and a list of
    tests, each with a full name and a status.

    A failing test is named `<file>::<full name>`; a file that failed with no failing test (it could not be loaded: a missing import, a syntax error, a hook that threw) is named
    `<file> (suite failed)`, or a change that broke an import would look like fewer tests. The names are said to be incomplete when the failing tests read are not as many as the report claims
    (`numFailedTests`) or one had to be left out (too long, or not plain text), so a failure that could not be named is never taken for one that failed before. The count of failed FILES is not
    used: vitest counts a `describe` block as a suite too. A missing module is read only from the message of a file that failed to load."""
    unread = SuiteResult(ran=0, failed=(), missing_module="", no_tests=False, parsed=False)
    data = _report_object(output)
    if data is None:
        return unread
    total, claimed, passed, results = data.get("numTotalTests"), data.get("numFailedTests"), data.get("numPassedTests"), data.get("testResults")
    if not (_count(total) and _count(claimed) and _count(passed) and isinstance(results, list)):
        return unread
    names: list[str | None] = []
    failed_tests = failed_files = 0
    messages: list[str] = []
    for file in results:
        if not isinstance(file, dict) or not isinstance(file.get("name"), str) or file.get("status") not in _RESULT_STATUSES or not isinstance(file.get("assertionResults"), list):
            return unread
        where = file["name"].removeprefix(BOX_PREFIX)
        failing = 0
        for test in file["assertionResults"]:
            if not isinstance(test, dict) or not isinstance(test.get("fullName"), str) or test.get("status") not in _RESULT_STATUSES:
                return unread
            if test["status"] == "failed":
                failing += 1
                names.append(_plain_name(f"{where}::{test['fullName']}"))
        failed_tests += failing
        if file["status"] == "failed" and failing == 0:
            failed_files += 1
            names.append(_plain_name(f"{where} (suite failed)"))
            if isinstance(file.get("message"), str):
                messages.append(file["message"])
    read = sorted(name for name in names if name is not None)
    return SuiteResult(
        ran=total, failed=tuple(read), missing_module=missing_module("\n".join(messages)), no_tests=total == 0 and failed_files == 0, parsed=True,
        names_complete=failed_tests == claimed and len(read) == len(names),
    )
