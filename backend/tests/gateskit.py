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

# The first lines of `scripts/linux-tests.ps1` (the second shape adds what it prints while it builds its image for the first time) and the last line of the pytest inside the container.
LINUX_LOG_OK = (
    "Linux tests of commit 65a9a39 on aiskills-linux-tests:d9b1d9c15892a74f : pytest -n 6\n"
    "git version 2.47.3\nbringing up nodes...\nbringing up nodes...\n\n.........................                                                [100%]\n25 passed in 2.08s\n"
)
LINUX_LOG_AFTER_A_BUILD = "Building the image aiskills-linux-tests:abc (once; it downloads Python packages)...\n" + LINUX_LOG_OK
