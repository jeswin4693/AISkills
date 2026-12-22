"""The skip reasons this project knows (slice CP, docs/run-every-gate.md, "Skips"). Standard library only; it starts no program.

A skipped test is not a failure, but a skip nobody expected can hide a missing tool, a broken import or a forgotten fixture while the gate still says "passed". So the gates tool keeps ONE list of
the reasons the project has looked at and accepted, each with a short why, and `gates_core.judge` calls a gate "unclear" when a skipped test gives a reason that is not on it.

To accept a new reason: add one line below (`exact(...)` for a sentence that never changes, `KnownSkip(...)` with a regular expression for a family of wordings) and say WHY it is fine. A reason is
matched as a whole (`re.fullmatch`), so a reworded or longer sentence is a new reason until it is added. Only a fact about the machine, the operating system or an opt-in switch belongs here:
a missing program (git, node), a missing package or an image that was not pulled does NOT, because then the tests that matter did not run.

One exception, and it is scoped: a gate whose machine is BUILT without a program on purpose may accept that program's reason for itself only (`gates=("linux",)`). The Linux test image has no Node and no
git-lfs (it is there for git on Linux); the tests that need them run in the backend gate, where the same reason is still "unclear". A scoped entry is never known to another gate.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class KnownSkip:
    pattern: str  # a regular expression that must match the WHOLE reason
    why: str  # one short sentence: why this skip is fine
    sample: str  # one real reason it matches (a test checks every entry, so a pattern that matches nothing is caught)
    gates: tuple[str, ...] = ()  # the gates (ids of scripts/gates.py) that accept it; empty: every gate


def exact(sentence: str, why: str, gates: tuple[str, ...] = ()) -> KnownSkip:
    return KnownSkip(re.escape(sentence), why, sentence, gates)


KNOWN_SKIPS: tuple[KnownSkip, ...] = (
    # ---- an opt-in switch or a missing Linux sandbox (the live gate has its own, stricter rule for these two: gates_core._LIVE_SKIP) ----
    exact("needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it", "An opt-in test of the real network: only the live gate sets the switch."),
    KnownSkip(r"no Linux sandbox on this machine: .*", "The sandbox needs Docker with Linux containers; without them its tests skip.", "no Linux sandbox on this machine: Docker is not running"),
    # ---- facts about Windows or this account ----
    KnownSkip(r"(this (account|machine|computer|system|file system) .*\b(links?|junctions?)\b.*|no junction on this system)",
              "Making a link needs a right some Windows accounts do not have; the tests that need one skip.", "this account cannot create symbolic links"),
    exact("Windows file names cannot hold a trailing space, a tab, a quote, a backslash or a line break", "A test of names only Linux allows."),
    exact("Windows has no execute bit", "A test of the Linux execute permission."),
    exact("a case-sensitive file system treats a different spelling as a different file", "A test of a Windows file name rule; Linux is another case."),
    exact("libc is judged only on Linux, as npm does", "npm judges the C library only on Linux."),
    exact("a path this long cannot be made here", "A Windows path limit stops the test from building its folder."),
    exact("a repository holds the temporary folder, so there is no plain folder to try", "The temporary folder sits inside a repository on this machine."),
    exact("this volume has short names turned off", "A test of Windows short names needs a volume that makes them."),
    KnownSkip(r"this machine reads long paths already .*", "The test shows a failure that only a machine without long-path support has.", "this machine reads long paths already (LongPathsEnabled), so the failure cannot be shown here"),
    exact("this machine has no IPv6", "A test of the IPv6 address needs a machine that has one."),
    exact("this machine cannot listen on ::1", "A test of the IPv6 address needs a machine that can listen on it."),
    KnownSkip(r"this machine lists no excluded port that refuses a bind .*", "The test needs a Windows port range that is held back.", "this machine lists no excluded port that refuses a bind (not Windows, no netsh, or an empty list)"),
    # ---- the same tests on Linux (the tool was built on Windows; these are for a run on Linux) ----
    exact("Windows file names ignore case and have streams", "A test of a Windows file name rule."),
    exact("a junction is a Windows folder link", "A junction exists only on Windows."),
    exact("maps a Windows drive path", "A test of a Windows drive letter."),
    exact("needs a Windows drive path", "A test of a Windows drive letter."),
    exact("short names are a Windows thing", "A test of Windows short names."),
    exact("the 259-character limit is Windows's", "A test of the Windows path limit."),
    exact("letter case and slash direction are only not a difference on Windows", "A test of a Windows file name rule."),
    exact("a backslash separates folders only on Windows; on Linux it is one odd folder name", "A test of the Windows folder separator."),
    exact("the real call exists on Windows only", "A test of a call that only Windows has."),
    # ---- a gate whose machine is built without a program on purpose: known to that gate only ----
    exact("node is not installed here", "The Linux test image has no Node on purpose; the same tests run in the backend gate, where this reason is still unclear.", gates=("linux",)),
    exact("git-lfs is not installed on this machine, so there is no trusted LFS filter to test", "The Linux test image has no git-lfs on purpose; the test runs in the backend gate, where this reason is still unclear.", gates=("linux",)),
)

_COMPILED = tuple((re.compile(entry.pattern), entry.gates) for entry in KNOWN_SKIPS)


def is_known(reason: str, gate: str = "") -> bool:
    """Whether `gate` (an id of scripts/gates.py; "" for none) accepts this reason: an entry with no `gates` is for every gate, a scoped entry only for the gates it names."""
    return any(pattern.fullmatch(reason) for pattern, gates in _COMPILED if not gates or gate in gates)


def unknown(reasons: Iterable[tuple[str, int]], gate: str = "") -> list[tuple[str, int]]:
    """The (reason, how many tests) pairs whose reason is not on the list for `gate`, the most common first and alphabetical among equals."""
    return sorted(((reason, number) for reason, number in reasons if not is_known(reason, gate)), key=lambda item: (-item[1], item[0]))
