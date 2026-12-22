"""The decisions of the "run every gate" command (slice CC, docs/run-every-gate.md). Standard library only; it starts no program.

The rule this file exists for is the project's own: **a check is "passed" only if it ran and its result was read.** So there are four states, three of them not green, and every reader
here answers `None` ("I could not read it") instead of guessing. A tool's own report is read, not its printed wording, wherever the tool can write one.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import gates_skips

MAX_REPORT_BYTES = 50_000_000  # a report bigger than this is not read (it is "unclear"), so a runaway tool cannot fill the memory
TAIL_BYTES = 65_536  # the last part of a log: the line a reader wants is at the end, and a log can be many megabytes
MAX_SKIP_REASONS = 200  # different skip reasons kept; every one is judged against the list of known reasons (gates_skips.py), so none may be dropped. The rest are one bucket, OTHER_SKIP_REASONS
OTHER_SKIP_REASONS = "(more different reasons than this report lists)"  # never a known reason, so a report with this many is "unclear"
MAX_REASON_CHARS = 200


@dataclass(frozen=True)
class Counts:
    """What a test run reported. `failed` includes errors (and, for vitest, a test file that did not load); `skipped` includes tests a tool called pending or expected to fail."""

    total: int
    failed: int
    skipped: int
    skip_reasons: tuple[tuple[str, int], ...] = ()  # (the reason a test gave, how many), most common first: EVERY reason a report lists (not the top few), because judge checks each one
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


def _rank_reasons(reasons: Counter[str]) -> tuple[tuple[str, int], ...]:
    """(reason, how many) pairs, the most common first and alphabetical among equals, at most MAX_SKIP_REASONS of them; the rest are one bucket (OTHER_SKIP_REASONS)."""
    ranked = sorted(reasons.items(), key=lambda item: (-item[1], item[0]))
    kept, rest = ranked[:MAX_SKIP_REASONS], ranked[MAX_SKIP_REASONS:]
    if rest:
        kept.append((OTHER_SKIP_REASONS, sum(number for _, number in rest)))
    return tuple(kept)


def read_junit(text: str) -> Counts | None:
    """pytest's `--junitxml` file. Every `testsuite` under the root is added up; the skip reasons are the `message` of each `skipped` element. The `skipped` elements must add up to the
    suites' own skipped count; when they do not, `UNLISTED_SKIPS` (never a known reason) takes the difference, so a skip nobody explained cannot pass."""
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
    if sum(reasons.values()) != skipped:
        reasons[UNLISTED_SKIPS] += abs(skipped - sum(reasons.values()))
    return Counts(total=total, failed=failed, skipped=skipped, skip_reasons=_rank_reasons(reasons))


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


UNLISTED_SKIPS = "(the skip reasons the report gives do not add up to the skipped count)"  # never a known reason, so a log with a missing SKIPPED line, or a JUnit file with a missing reason, is "unclear"
_SKIPPED_LINE = re.compile(r"^SKIPPED \[(\d+)\] \S+?(?::\d+)?: ([^\r\n]*)", re.MULTILINE)  # pytest's `-rs`: SKIPPED [3] tests/a.py:10: the reason (the line number is not always there)
_XFAILED = re.compile(r"(\d+) xfailed")


def read_linux_counts(log_text: str) -> Counts | None:
    """The counts of the Linux run (`read_pytest_summary` of its last line) with the reason of every skip, read from the `SKIPPED [n] file:line: reason` lines that `-rs` makes pytest print
    (`scripts/linux-tests.ps1` asks for it). The run has no report file, so these lines are all there is, and a gate must not call a run `passed` on skips it did not read: the numbers on those
    lines must add up to the skipped count of the summary line (an xfail is counted there but has no SKIPPED line); when they do not, `UNLISTED_SKIPS` is added, which is never a known reason.
    A reason is cut at MAX_REASON_CHARS, as in the JUnit reader. None when the last line is not a pytest summary."""
    counts = read_pytest_summary(log_text)
    if counts is None:
        return None
    reasons: Counter[str] = Counter()
    for number, reason in _SKIPPED_LINE.findall(log_text):
        reasons[(reason.strip() or "no reason given")[:MAX_REASON_CHARS]] += int(number)
    xfailed = _XFAILED.search(_last_line(log_text))
    expected = counts.skipped - (int(xfailed[1]) if xfailed else 0)
    listed = sum(reasons.values())
    if listed != expected:
        reasons[UNLISTED_SKIPS] += abs(expected - listed)
    return replace(counts, skip_reasons=_rank_reasons(reasons))


# ---- judging a gate -----------------------------------------------------------------------------------------------------------------------------------

PASSED, FAILED, NOT_RUN, UNCLEAR = "passed", "failed", "not run", "unclear"
_LIVE_SKIP = re.compile(r"SKILLFORGE_LIVE_NETWORK|sandbox|docker", re.IGNORECASE)  # a live test that skipped for one of these did not run what it is for


@dataclass(frozen=True)
class Verdict:
    state: str
    detail: str


def _numbers(counts: Counts) -> str:
    text = f"{counts.passed:,} passed"
    if counts.skipped:
        text += f", {counts.skipped:,} skipped"
    return text


def _unknown_skips_sentence(strangers: list[tuple[str, int]]) -> str:
    """What the gate says when tests were skipped for a reason the project has not accepted: the most common one is named, and how many more there are."""
    reason, number = strangers[0]
    hint = "If it is expected, add it to scripts/gates_skips.py."
    if len(strangers) == 1:
        return f'{number:,} skipped test(s) give a reason this project does not know: "{reason}". {hint}'
    total = sum(count for _, count in strangers)
    return f'{total:,} skipped test(s) give {len(strangers):,} reasons this project does not know; the most common is "{reason}" ({number:,}), and {len(strangers) - 1:,} other(s). {hint}'


def judge(exit_code: int | None, counts: Counts | None, *, timed_out: bool = False, expects_counts: bool = True, live: bool = False, gate: str = "") -> Verdict:
    """The state of one gate from how its tool ended (`exit_code`, None after a timeout) and what its report said. The first rule that fits wins, in this order, and only the last gives `passed`.
    `expects_counts=False` is for a tool that reports nothing but its exit code (the type check); `live=True` makes a skip that names the live switch or the sandbox a reason to doubt the run. `gate` is the id of the gate being judged: a reason that only that gate accepts (a scoped entry of gates_skips.py) is known to it and to no other.
    A skip whose reason is not on the project's list (gates_skips.py) is "unclear" in every gate whose report gives reasons (the pytest ones): a new unexplained skip must not hide in a pass."""
    if timed_out:
        return Verdict(FAILED, "timed out")
    if not expects_counts:
        return Verdict(PASSED if exit_code == 0 else FAILED, f"exit code {exit_code}")
    if counts is None:
        if exit_code == 0:
            return Verdict(UNCLEAR, "exit code 0 but no readable report")
        return Verdict(FAILED, f"exit code {exit_code} and no readable report")
    if counts.failed > 0:  # before the zero-test rule: a file that could not be imported is 0 tests and 1 error, and that is a failure
        if exit_code == 0:
            return Verdict(UNCLEAR, f"the report says {counts.failed:,} failed but the exit code was 0: they disagree")
        return Verdict(FAILED, f"{counts.failed:,} failed, {_numbers(counts)}")
    if exit_code != 0:
        return Verdict(UNCLEAR, f"exit code {exit_code} but the report shows no failure: they disagree")
    if counts.claims_success is False:
        return Verdict(UNCLEAR, "the report says the run did not succeed, though it lists no failed test")
    if counts.total == 0:
        return Verdict(UNCLEAR, "0 tests ran")
    if counts.passed == 0:
        return Verdict(UNCLEAR, f"every test was skipped ({counts.skipped:,})")
    if live:
        for reason, number in counts.skip_reasons:
            if _LIVE_SKIP.search(reason):
                return Verdict(UNCLEAR, f"{number:,} live test(s) skipped, so they did not run live: {reason}")
    strangers = gates_skips.unknown(counts.skip_reasons, gate)
    if strangers:
        return Verdict(UNCLEAR, _unknown_skips_sentence(strangers))
    return Verdict(PASSED, _numbers(counts))


# ---- the result of a gate, the table, the last line, the exit code -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class GateResult:
    id: str
    title: str
    state: str
    detail: str
    seconds: float
    selected: bool  # False: the gate is outside the chosen set (it never ran, and it does not change the exit code)
    partial: str = ""  # what a quick run left out of this gate, in words
    skip_notes: tuple[str, ...] = ()  # why tests were skipped, one line each
    log: str = ""  # the path of this gate's log


NOT_IN_ANY_MODE = "Not part of any mode: npm run e2e:phone (the hosted sign-in at phone size; the hosted version is out of scope)."
MAX_SKIP_NOTES_SHOWN = 3


def ascii_only(text: str) -> str:
    return text.encode("ascii", "replace").decode("ascii")  # the Windows console is cp1252: a name from a test must not crash a print


def clock(seconds: float) -> str:
    whole = int(round(seconds))
    return f"{whole // 60}:{whole % 60:02d}"


def header_line(commit: str, changed: int) -> str:
    if changed == 0:
        return f"Gates on commit {commit} (tree clean)"
    noun = "file" if changed == 1 else "files"
    return f"Gates on commit {commit} ({changed} changed {noun} not committed: the other gates read the files on disk, Linux git reads only the commit)"


def render_table(results: list[GateResult] | tuple[GateResult, ...]) -> str:
    """One row per gate: title, state (capitals for everything that is not `passed`), time, detail; the skip notes (at most three) under their row."""
    rows = []
    for item in results:
        state = item.state if item.state == PASSED else item.state.upper()
        took = clock(item.seconds) if item.state != NOT_RUN else "-"
        detail = item.detail + (f" ({item.partial})" if item.partial else "")
        rows.append(f" {item.title:<18} {state:<8} {took:>6}  {detail}")
        rows.extend(f"      skipped: {note}" for note in item.skip_notes[:MAX_SKIP_NOTES_SHOWN])
    return ascii_only("\n".join(rows))


def exit_code_for(results: list[GateResult] | tuple[GateResult, ...]) -> int:
    """0 only when every gate of the chosen set passed; 1 when one failed; 2 for anything else (not run, unclear, or nothing chosen at all)."""
    chosen = [item for item in results if item.selected]
    if not chosen:
        return 2
    if any(item.state == FAILED for item in chosen):
        return 1
    return 0 if all(item.state == PASSED for item in chosen) else 2


def final_line(results: list[GateResult] | tuple[GateResult, ...], commit: str) -> str:
    """The one sentence a person reads last. "ALL GATES" is said only when every gate, the opt-in one too, ran and passed and none was partial."""
    chosen = [item for item in results if item.selected]
    not_green = [item for item in chosen if item.state != PASSED]
    failed = [item for item in not_green if item.state == FAILED]
    if failed:
        line = "FAILED: " + ", ".join(item.title for item in failed) + "."
        others = [item for item in not_green if item.state != FAILED]
        if others:
            line += " Also not green: " + "; ".join(f"{item.title} ({item.state})" for item in others) + "."
    elif not_green:
        line = "NOT GREEN: " + "; ".join(f"{item.title} ({item.state}: {item.detail})" for item in not_green) + "."
    else:
        left_out = [item for item in results if not item.selected]
        partial = [item for item in chosen if item.partial]
        if not left_out and not partial:
            line = f"ALL GATES passed on commit {commit}."
        else:
            reasons = [f"{item.title} not run ({item.detail})" for item in left_out] + [f"{item.title} is partial ({item.partial})" for item in partial]
            line = f"Passed what was asked ({len(chosen)} of {len(results)} gates). This is NOT ALL GATES: " + "; ".join(reasons) + "."
    return ascii_only(f"{line} {NOT_IN_ANY_MODE}")


def summary_dict(results: list[GateResult] | tuple[GateResult, ...], commit: str, changed: int, exit_code: int, final: str) -> dict:
    """What `summary.json` holds: everything the table shows, in a shape a script can read."""
    gates = [{**asdict(item), "skip_notes": list(item.skip_notes)} for item in results]
    return {"commit": commit, "changed": changed, "exit_code": exit_code, "final_line": final, "gates": gates}
