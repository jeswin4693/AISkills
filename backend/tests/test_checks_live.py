"""Slice AU, task 7: the four checks run for real, in the locked Docker sandbox (docs/check-the-change.md). Skipped unless a Linux sandbox with the Python and Node images exists on this machine
(see docs/sandbox-wsl.md): they prove what the scripted tests of test_checks.py can only assume, namely what the real test runners print and what a read-only, network-less box does to a
project's tests.

Every project here is a few lines of standard-library code in a temp folder. Nothing is installed anywhere; nothing runs on the host.
"""

from __future__ import annotations

import pytest
from test_checks import by_id, project, propose

from skillforge.conductor.checks import SandboxCheckRunner, run_checks
from skillforge.sandbox import probe_sandbox


@pytest.fixture(scope="module")
def runner():
    sandbox = probe_sandbox()
    if not sandbox.available:
        pytest.skip(f"no Linux sandbox on this machine: {sandbox.reason}")
    return SandboxCheckRunner()


def check(tmp_path, runner, files, edits, tests):
    """Run the four checks for real on a project of `files` with the proposals `edits`; skip (with the command to run) when an image has not been pulled."""
    root = project(tmp_path, files)
    report = run_checks(root, propose(root, edits), tests, runner, tmp_path / "work" / "copy")
    for result in report.checks:
        if result.status == "could_not_run" and "is not on this machine yet" in result.detail:
            pytest.skip(result.detail)
    return report


CALC = {"calc.py": "def add(a, b):\n    return a + b\n"}
CALC_TEST = {
    "test_calc.py": "import unittest\n\nfrom calc import add\n\n\nclass Adds(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n",
}


# ---- Python ----------------------------------------------------------------------------------------------------------------------------------


def test_a_unittest_project_whose_edit_breaks_a_test_is_tests_regressed(tmp_path, runner):
    report = check(tmp_path, runner, {**CALC, **CALC_TEST}, {"calc.py": "def add(a, b):\n    return a - b\n"}, "python-unittest")
    checks = by_id(report)
    assert report.outcome == "tests_regressed", report.as_dict()
    assert checks["tests"].status == "failed" and checks["compiles"].status == "passed" and checks["patch_applies"].status == "passed"
    assert report.tests["before"]["ran"] == 1 and report.tests["before"]["failed"] == []
    assert any("test_add" in name for name in report.tests["newly_failing"]), report.tests
    assert "AssertionError" in checks["tests"].output  # the project's own failure is shown, as text


def test_a_unittest_project_whose_edit_keeps_the_tests_passing_finds_nothing(tmp_path, runner):
    report = check(tmp_path, runner, {**CALC, **CALC_TEST}, {"calc.py": "def add(a, b):\n    return b + a\n"}, "python-unittest")
    assert report.outcome == "nothing_found", report.as_dict()
    assert by_id(report)["tests"].status == "passed" and report.tests["after"]["ran"] == 1 and report.did_not_run == []


def test_a_unittest_project_that_needs_a_package_is_could_not_run_and_names_it(tmp_path, runner):
    needs = {"test_calc.py": "import unittest\n\nimport requests\n\n\nclass Adds(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(requests)\n"}
    report = check(tmp_path, runner, {**CALC, **needs}, {"calc.py": "def add(a, b):\n    return b + a\n"}, "python-unittest")
    tests = by_id(report)["tests"]
    assert tests.status == "could_not_run" and "requests" in tests.detail, tests
    assert report.outcome == "nothing_found"  # the patch applied and the file compiled: that much is known, and the headline will say what did not run
    assert any("requests" in line for line in report.did_not_run)


def test_a_python_syntax_error_is_syntax_errors(tmp_path, runner):
    report = check(tmp_path, runner, CALC, {"calc.py": "def add(a, b)\n    return a + b\n"}, "none")
    compiles = by_id(report)["compiles"]
    assert report.outcome == "syntax_errors" and compiles.status == "failed" and "calc.py" in compiles.detail
    assert "SyntaxError" in compiles.output


# ---- JavaScript ------------------------------------------------------------------------------------------------------------------------------


ADD_JS = {"add.js": "module.exports = (a, b) => a + b;\n"}
ADD_JS_TEST = {
    "add.test.js": "const test = require('node:test');\nconst assert = require('node:assert');\nconst add = require('./add.js');\n\ntest('adds', () => {\n  assert.strictEqual(add(1, 2), 3);\n});\n",
}


def test_a_javascript_syntax_error_is_syntax_errors(tmp_path, runner):
    report = check(tmp_path, runner, ADD_JS, {"add.js": "module.exports = (a, b) => {a + b;\n"}, "none")
    compiles = by_id(report)["compiles"]
    assert report.outcome == "syntax_errors" and compiles.status == "failed" and "add.js" in compiles.detail
    assert "SyntaxError" in compiles.output


def test_a_node_test_project_that_passes_before_and_after_finds_nothing(tmp_path, runner):
    report = check(tmp_path, runner, {**ADD_JS, **ADD_JS_TEST}, {"add.js": "module.exports = (a, b) => a + b; // the sum\n"}, "node-test")
    assert report.outcome == "nothing_found", report.as_dict()
    tests = by_id(report)["tests"]
    assert tests.status == "passed" and report.tests["before"]["ran"] == 1 and report.tests["after"]["ran"] == 1


def test_a_node_test_project_whose_edit_breaks_a_test_is_tests_regressed(tmp_path, runner):
    report = check(tmp_path, runner, {**ADD_JS, **ADD_JS_TEST}, {"add.js": "module.exports = (a, b) => a - b;\n"}, "node-test")
    assert report.outcome == "tests_regressed", report.as_dict()
    assert any("adds" in name for name in report.tests["newly_failing"]), report.tests


# ---- what the box does to a project's own tests ------------------------------------------------------------------------------------------------


def test_a_test_that_writes_into_its_own_folder_fails_visibly(tmp_path, runner):
    """The copy is mounted read-only: a test that writes next to itself fails, before and after the change alike, and the failure is shown rather than hidden."""
    writes = {"test_writes.py": "import unittest\n\n\nclass W(unittest.TestCase):\n    def test_write(self):\n        open('out.txt', 'w').write('x')\n"}
    report = check(tmp_path, runner, {**CALC, **writes}, {"calc.py": "def add(a, b):\n    return b + a\n"}, "python-unittest")
    tests = by_id(report)["tests"]
    assert report.tests["before"]["failed"], report.tests  # it failed on the unchanged copy: the test, not the change
    assert "Read-only file system" in tests.output or "Permission" in tests.output, tests.output
    assert report.outcome != "tests_regressed"  # failing before the change, it is not counted against the change


def test_a_test_cannot_reach_the_network(tmp_path, runner):
    net = {
        "test_net.py": (
            "import socket\nimport unittest\n\n\nclass N(unittest.TestCase):\n    def test_no_network(self):\n        with self.assertRaises(OSError):\n"
            "            socket.create_connection(('1.1.1.1', 53), timeout=3)\n"
        ),
    }
    report = check(tmp_path, runner, {**CALC, **net}, {"calc.py": "def add(a, b):\n    return b + a\n"}, "python-unittest")
    assert by_id(report)["tests"].status == "passed", report.as_dict()  # the test passes only because the connection was refused


def test_the_secret_file_never_reaches_the_container(tmp_path, runner):
    """The project holds .env: the copy leaves it out, so a test that insists it is absent passes, and the report counts it as left out."""
    secret = {
        ".env": "API_KEY=not-a-real-key\n",
        "test_env.py": "import os\nimport unittest\n\n\nclass E(unittest.TestCase):\n    def test_no_env_file(self):\n        self.assertFalse(os.path.exists('.env'))\n",
    }
    report = check(tmp_path, runner, {**CALC, **secret}, {"calc.py": "def add(a, b):\n    return b + a\n"}, "python-unittest")
    assert by_id(report)["tests"].status == "passed", report.as_dict()
    assert report.copy["skipped"]["secret_name"] == 1


# ---- the sandbox's own cut is said (slice BD) --------------------------------------------------------------------------------------------------


def test_a_run_that_prints_more_than_the_sandbox_keeps_says_its_output_was_cut(tmp_path, runner):
    """The real box keeps the START of what a command printed (`TEST_LIMITS.max_output_bytes`, 900,000 bytes of each stream since slice CB). A test that prints 1,200,000 bytes and then fails after the
    change is compared by exit code (the failure is listed at the END, which was cut), and the item that shows its output says the box is missing the end: the real sandbox sets the flag, not only a
    scripted one."""
    chatty = {
        "test_calc.py": (
            "import unittest\n\nfrom calc import add\n\n\nclass Adds(unittest.TestCase):\n    def test_add(self):\n        for _ in range(12000):\n            print('x' * 99)\n"
            "        self.assertEqual(add(1, 2), 3)\n"
        ),
    }
    report = check(tmp_path, runner, {**CALC, **chatty}, {"calc.py": "def add(a, b):\n    return a - b\n"}, "python-unittest")
    tests = by_id(report)["tests"]
    assert report.tests["after"]["truncated"] is True, report.as_dict()  # the box really cut it
    assert tests.status == "failed" and tests.output_cut is True and "x" * 50 in tests.output, report.as_dict()
    assert all(item.output_cut is False for item in report.checks if item.id != "tests")  # no other item shows the box's output


def test_a_quiet_run_is_not_said_to_be_cut(tmp_path, runner):
    report = check(tmp_path, runner, {**CALC, **CALC_TEST}, {"calc.py": "def add(a, b):\n    return a - b\n"}, "python-unittest")
    tests = by_id(report)["tests"]
    assert tests.status == "failed" and "AssertionError" in tests.output
    assert report.tests["after"]["truncated"] is False and tests.output_cut is False
