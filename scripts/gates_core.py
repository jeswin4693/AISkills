"""The decisions of the "run every gate" command (slice CC, docs/run-every-gate.md). Standard library only; it starts no program.

The rule this file exists for is the project's own: **a check is "passed" only if it ran and its result was read.** So there are four states, three of them not green, and every reader
here answers `None` ("I could not read it") instead of guessing. A tool's own report is read, not its printed wording, wherever the tool can write one.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

MAX_REPORT_BYTES = 50_000_000  # a report bigger than this is not read (it is "unclear"), so a runaway tool cannot fill the memory
TAIL_BYTES = 65_536  # the last part of a log: the line a reader wants is at the end, and a log can be many megabytes
MAX_SKIP_REASONS = 5
MAX_REASON_CHARS = 200


@dataclass(frozen=True)
class Counts:
    """What a test run reported. `failed` includes errors (and, for vitest, a test file that did not load); `skipped` includes tests a tool called pending or expected to fail."""

    total: int
    failed: int
    skipped: int
    skip_reasons: tuple[tuple[str, int], ...] = ()  # (the reason a test gave, how many), most common first
    claims_success: bool | None = None  # vitest's own `success` flag; None when a tool has none

    @property
    def passed(self) -> int:
        return max(0, self.total - self.failed - self.skipped)


# ---- reading a file the caller names ----------------------------------------------------------------------------------------------------------------


def read_capped(path: Path, limit: int = MAX_REPORT_BYTES) -> str | None:
    """The whole file as text (bytes that are not UTF-8 become U+FFFD), or None when it is missing, cannot be read or is over `limit` bytes."""
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return None
    if len(data) > limit:
        return None
    return data.decode("utf-8", "replace")


def read_tail(path: Path, nbytes: int = TAIL_BYTES) -> str:
    """The last `nbytes` bytes of the file as text, or "" when it is missing. The first line may be cut: readers use only the last lines."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            handle.seek(max(0, handle.tell() - nbytes))
            data = handle.read()
    except OSError:
        return ""
    return data.decode("utf-8", "replace")


# ---- the readers: each returns Counts, or None when the text is not what the tool writes --------------------------------------------------------------


def read_junit(text: str) -> Counts | None:
    """pytest's `--junitxml` file. Every `testsuite` under the root is added up; the skip reasons are the `message` of each `skipped` element."""
    try:
        root = ET.fromstring(text)
    except (ET.ParseError, ValueError):
        return None
    suites = [root] if root.tag == "testsuite" else [child for child in root if child.tag == "testsuite"]
    if not suites:
        return None
    total = failed = skipped = 0
    try:
        for suite in suites:
            total += int(suite.attrib["tests"])
            failed += int(suite.get("failures", "0")) + int(suite.get("errors", "0"))
            skipped += int(suite.get("skipped", "0"))
    except (KeyError, ValueError):
        return None
    reasons: Counter[str] = Counter()
    for case in root.iter("testcase"):
        for skip in case.findall("skipped"):
            reason = (skip.get("message") or (skip.text or "").strip() or "no reason given")[:MAX_REASON_CHARS]
            reasons[reason] += 1
    ranked = tuple(sorted(reasons.items(), key=lambda item: (-item[1], item[0]))[:MAX_SKIP_REASONS])
    return Counts(total=total, failed=failed, skipped=skipped, skip_reasons=ranked)


_VITEST_KEYS = ("numTotalTests", "numFailedTests", "numPendingTests", "numTodoTests", "numFailedTestSuites")


def read_vitest_json(text: str) -> Counts | None:
    """vitest's `--reporter=json` file. A test file that failed to load counts as a failure: its tests never ran."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    numbers = []
    for key in _VITEST_KEYS:
        value = data.get(key)
        if type(value) is not int or value < 0:  # a JSON `true` is an int in Python, and it is not a count
            return None
        numbers.append(value)
    total, failed_tests, pending, todo, failed_suites = numbers
    success = data.get("success")
    return Counts(total=total, failed=failed_tests + failed_suites, skipped=pending + todo, claims_success=success if isinstance(success, bool) else None)


_SUMMARY = re.compile(r"(?P<pairs>.+?) in (?P<seconds>\d+(?:\.\d+)?)s(?: \(\d+:\d{2}:\d{2}\))?")
_PAIR = re.compile(r"(\d+) ([a-z]+)")
_WORDS = {"passed": "passed", "xpassed": "passed", "failed": "failed", "error": "failed", "errors": "failed", "skipped": "skipped", "xfailed": "skipped",
          "warning": None, "warnings": None, "deselected": None}


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def read_pytest_summary(log_tail: str) -> Counts | None:
    """The last line pytest prints (`25 passed, 2 skipped in 59.33s`, with or without `=` signs and a `(0:03:20)`), for the Linux run, which has no report file.
    Only that line is read. A word it does not know, or a line that is not a summary, gives None."""
    line = _last_line(log_tail).strip("=").strip()
    match = _SUMMARY.fullmatch(line)
    if not match:
        return None
    pairs = match["pairs"]
    if pairs == "no tests ran":
        return Counts(total=0, failed=0, skipped=0)
    tally = {"passed": 0, "failed": 0, "skipped": 0}
    for part in pairs.split(", "):
        pair = _PAIR.fullmatch(part)
        if not pair or pair[2] not in _WORDS:
            return None
        kind = _WORDS[pair[2]]
        if kind:
            tally[kind] += int(pair[1])
    return Counts(total=sum(tally.values()), failed=tally["failed"], skipped=tally["skipped"])


_E2E_LAST = re.compile(r"(\d+) passed, (\d+) failed(?:: .*)?")


def read_e2e_final_line(log_tail: str) -> Counts | None:
    """The browser suite's last line: `<N> passed, <M> failed`, then `: <the names>` when something failed (`frontend/e2e/run.mjs`)."""
    match = _E2E_LAST.fullmatch(_last_line(log_tail))
    if not match:
        return None
    passed, failed = int(match[1]), int(match[2])
    return Counts(total=passed + failed, failed=failed, skipped=0)


_LINUX_COMMIT = re.compile(r"^Linux tests of commit (\w+) on ", re.MULTILINE)


def read_linux_commit(log_text: str) -> str | None:
    """The commit `scripts/linux-tests.ps1` says it tested. It is not always the first line: a first run prints a message about building its image before it."""
    match = _LINUX_COMMIT.search(log_text)
    return match[1] if match else None
