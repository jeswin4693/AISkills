"""Helpers for the tests of the "run every gate" command (slice CC, docs/run-every-gate.md).

The command lives in `scripts/` (it is development tooling, not part of the product), so a test cannot import it as a package: `load(name)` puts `scripts/` on `sys.path` once and
imports the module by name. The samples below are what the real tools wrote when they were probed on 2026-12-16 (pytest 9 with xdist, vitest, the Linux script): the readers must accept
exactly these shapes, so a test uses them instead of a shape written from memory.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from types import ModuleType

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def load(name: str) -> ModuleType:
    """Import `scripts/<name>.py` as the module `<name>` (the scripts import each other by that name, as they do when run as `python scripts\\gates.py`)."""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    return importlib.import_module(name)


# pytest `--junitxml` of a run with failures, an error and three skips (the skip element is the shape of the real one, from a probe).
JUNIT_SKIPS = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest" errors="1" failures="1" skipped="3" tests="10" time="7.783" '
    'timestamp="2026-12-16T12:59:36.172844+05:30" hostname="HOST">'
    '<testcase classname="tests.test_a" name="test_one" time="0.001"><skipped type="pytest.skip" message="no docker here">C:\\x\\test_a.py:3: no docker here</skipped></testcase>'
    '<testcase classname="tests.test_a" name="test_two" time="0.001"><skipped type="pytest.skip" message="needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it">x</skipped></testcase>'
    '<testcase classname="tests.test_a" name="test_three" time="0.001"><skipped type="pytest.skip" message="needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it">x</skipped></testcase>'
    '<testcase classname="tests.test_b" name="test_four" time="0.1"><failure message="assert 1 == 2">trace</failure></testcase>'
    '<testcase classname="tests.test_b" name="test_five" time="0.1"><error message="fixture failed">trace</error></testcase>'
    "</testsuite></testsuites>"
)

# A run that passed: 3 tests, nothing skipped.
JUNIT_OK = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest" errors="0" failures="0" skipped="0" tests="3" time="1.0">'
    '<testcase classname="tests.t" name="a" time="0.1" /><testcase classname="tests.t" name="b" time="0.1" /><testcase classname="tests.t" name="c" time="0.1" />'
    "</testsuite></testsuites>"
)

# A file that could not be imported: pytest reports it as an error and no test ran (exit code 2).
JUNIT_COLLECTION_ERROR = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest" errors="1" failures="0" skipped="0" tests="0" time="0.5">'
    '<testcase classname="" name="tests.test_broken" time="0.0"><error message="collection failure">ImportError</error></testcase></testsuite></testsuites>'
)

# A run of nothing at all: the real file pytest writes when no test was collected.
JUNIT_NO_TESTS = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest" errors="0" failures="0" skipped="0" tests="0" time="1.003" '
    'timestamp="2026-12-16T12:59:23.777915+05:30" hostname="HOST" /></testsuites>'
)


def vitest_json(total: int = 28, passed: int | None = None, failed: int = 0, pending: int = 0, todo: int = 0, failed_suites: int = 0, success: bool | None = True) -> str:
    """The top-level numbers of vitest's `--reporter=json` file (the real ones, probed), with the long `testResults` list left out."""
    data = {
        "numTotalTestSuites": 8, "numPassedTestSuites": 8 - failed_suites, "numFailedTestSuites": failed_suites, "numPendingTestSuites": 0,
        "numTotalTests": total, "numPassedTests": total - failed - pending - todo if passed is None else passed, "numFailedTests": failed,
        "numPendingTests": pending, "numTodoTests": todo, "startTime": 1797406246293, "testResults": [],
    }
    if success is not None:
        data["success"] = success
    return json.dumps(data)


VITEST_OK = vitest_json()

# Every skip reason of the backend run of 2026-12-21 (the commit 2ab1cfe: 10,433 passed, 51 skipped), read from that run's JUnit file, one line each. The gate's table showed only the five most common of these 16
# (and so hid 12 skips), which is why the readers now keep every reason. Each one is a fact about this Windows machine or an opt-in switch, so the list of known reasons (scripts/gates_skips.py) must know all of them.
REAL_BACKEND_SKIP_REASONS = (
    ("needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it", 21),
    ("Windows file names cannot hold a trailing space, a tab, a quote, a backslash or a line break", 10),
    ("this account cannot create symbolic links", 3),
    ("this account cannot make a symbolic link", 3),
    ("this account cannot make symbolic links", 2),
    ("no Linux sandbox on this machine: Docker is in Windows-container mode; the sandbox needs Linux containers. WSL: WSL did not answer in time.", 2),
    ("Windows has no execute bit", 1),
    ("this machine cannot make a symbolic link", 1),
    ("a case-sensitive file system treats a different spelling as a different file", 1),
    ("this account may not create symbolic links", 1),
    ("this system does not allow a link to be made here", 1),
    ("libc is judged only on Linux, as npm does", 1),
    ("this account cannot make file links here; the real container run proves it", 1),
    ("this account may not create a link here", 1),
    ("this account cannot make a symbolic link (the test below makes the same decision with a pretend answer)", 1),
    ("this machine cannot create symbolic links", 1),
)


def junit_with_skips(reasons: list[tuple[str, int]], passed: int = 10) -> str:
    """The JUnit file of a run that passed `passed` tests and skipped each reason the given number of times (the shape pytest writes; a reason is put in the `message`, as pytest does)."""
    from xml.sax.saxutils import quoteattr

    cases = "".join(f'<testcase classname="tests.t" name="ok{i}" time="0.1" />' for i in range(passed))
    skipped = 0
    for index, (reason, number) in enumerate(reasons):
        for repeat in range(number):
            cases += f'<testcase classname="tests.t" name="s{index}_{repeat}" time="0.0"><skipped type="pytest.skip" message={quoteattr(reason)}>x</skipped></testcase>'
            skipped += 1
    return (f'<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest" errors="0" failures="0" skipped="{skipped}" tests="{passed + skipped}" time="1.0">'
            f"{cases}</testsuite></testsuites>")

# The first lines of `scripts/linux-tests.ps1` (the second shape adds what it prints while it builds its image for the first time) and the last line of the pytest inside the container.
LINUX_LOG_OK = (
    "Linux tests of commit 65a9a39 on aiskills-linux-tests:d9b1d9c15892a74f : pytest -n 6\n"
    "git version 2.47.3\nbringing up nodes...\nbringing up nodes...\n\n.........................                                                [100%]\n25 passed in 2.08s\n"
)
LINUX_LOG_AFTER_A_BUILD = "Building the image aiskills-linux-tests:abc (once; it downloads Python packages)...\n" + LINUX_LOG_OK


# Every skip reason of the Linux run of 2026-12-22 (commit 9d17681: 10,631 passed, 130 skipped, 2 xfailed, git 2.47.3), read from the `SKIPPED` lines of its log. 53 + 1 of the 130 skip because the Linux image
# has no Node and no git-lfs ON PURPOSE (the same tests run in the backend gate); the other 76 are facts about the operating system or an opt-in switch.
REAL_LINUX_SKIP_REASONS = (
    ("node is not installed here", 53),
    ("no Linux sandbox on this machine: Docker is not installed or not on PATH. WSL: WSL is not available on this machine (wsl.exe not found).", 42),
    ("needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it", 21),
    ("the 259-character limit is Windows's", 3),
    ("this machine lists no excluded port that refuses a bind (not Windows, no netsh, or an empty list)", 1),
    ("the real call exists on Windows only", 1),
    ("short names are a Windows thing", 1),
    ("no junction on this system", 1),
    ("needs a Windows drive path", 1),
    ("maps a Windows drive path", 1),
    ("letter case and slash direction are only not a difference on Windows", 1),
    ("git-lfs is not installed on this machine, so there is no trusted LFS filter to test", 1),
    ("a junction is a Windows folder link", 1),
    ("a backslash separates folders only on Windows; on Linux it is one odd folder name", 1),
    ("Windows file names ignore case and have streams", 1),
)
