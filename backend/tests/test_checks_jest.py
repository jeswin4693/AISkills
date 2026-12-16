"""Slice BO, task 2: jest and vitest as test commands of "Check the change" (`conductor/checks.py`, docs/js-test-runners.md).

The sandbox is scripted here, with the two runners' REAL shapes (measured in the locked test box; runs in a real container are in `test_js_runners_live.py`). What is tested: the exact commands, that the report is read from standard output only (a line on standard error is never taken for it), that a missing module, "no tests"
and a cut-off report are said in their own words, that the output shown to a person is the runner's human report, and that every verdict is chosen by code from names, as pytest's are.
"""

from __future__ import annotations

import pytest
from test_check_parse_jest import case, report, suite
from test_checks import OK, FakeInstaller, FakeRunner, by_id, installed, project, propose

from skillforge.conductor.check_parse import SuiteResult
from skillforge.conductor.checks import COULD_NOT_RUN, FAILED, NODE_IMAGE, PASSED, SUITES, TEST_CHOICES, TEST_LIMITS, run_checks
from skillforge.sandbox import RunResult

JEST_ARGV = ("node", "/node_modules/jest/bin/jest.js", "--ci", "--json", "--runInBand", "--watchman=false", "--coverage=false", "--forceExit")
VITEST_SCRIPT = (
    "node /node_modules/vitest/vitest.mjs run --reporter=json --outputFile=/tmp/skillforge-vitest.json --no-color --no-file-parallelism --coverage.enabled=false --configLoader=runner \"$@\"; "
    "code=$?; cat /tmp/skillforge-vitest.json 2>/dev/null; exit $code"
)
VITEST_ARGV = ("sh", "-c", VITEST_SCRIPT, "sh")  # slice CB: the report goes to the box's scratch disk and is printed, so vitest 5 (which writes into the project otherwise) runs too
FILES = {"package.json": "{}\n", "src/sum.js": "module.exports = (a, b) => a + b;\n", "src/sum.test.js": "test('x', () => {});\n"}
EDIT = {"src/sum.js": "module.exports = (a, b) => a - b;\n"}
HUMAN = "FAIL ./src/sum.test.js\n  ● sum › adds\n\nTests:       1 failed, 1 passed, 2 total\n"


def passing() -> str:
    return report(suite("/skill/src/sum.test.js", case("sum adds"), case("sum subtracts")))


def failing(*names: str) -> str:
    return report(suite("/skill/src/sum.test.js", case("sum other"), *[case(n, "failed") for n in names]))


def run(exit_code: int, stdout: str = "", stderr: str = "", *, truncated: bool = False) -> RunResult:
    return RunResult(exit_code, stdout, stderr, False, truncated)


class Box(FakeRunner):
    """A scripted sandbox that answers each run of the test command with the next of `answers` (the run before the change, then the run after it); every other call (the compile check) is fine."""

    def __init__(self, *answers: RunResult) -> None:
        self.answers = list(answers)
        super().__init__(self._answer)

    def _answer(self, image, folder, argv, limits):
        if self.is_test(argv):
            return self.answers.pop(0)
        return OK

    @staticmethod
    def is_test(argv) -> bool:
        return any("jest.js" in part or "vitest.mjs" in part for part in argv)  # vitest's is inside the script of a `sh -c` (slice CB)

    def runs(self):
        return [c for c in self.calls if self.is_test(c[1])]


def check(tmp_path, tests: str, *answers: RunResult, installer=None):
    root = project(tmp_path, FILES)
    box = Box(*answers)
    got = installer if installer is not None else FakeInstaller(installed(kind="node", files=("package.json", "package-lock.json")))
    result = run_checks(root, propose(root, EDIT), tests, box, tmp_path / "work", installer=got)
    return result, box


# ---- the commands ----------------------------------------------------------------------------------------------------------------------------


def test_the_two_commands_are_in_the_fixed_list_with_exactly_these_arguments():
    assert SUITES["node-jest"].argv == JEST_ARGV and SUITES["node-vitest"].argv == VITEST_ARGV
    assert "node-jest" in TEST_CHOICES and "node-vitest" in TEST_CHOICES


def test_both_commands_run_in_the_node_image_and_need_the_node_packages():
    for name in ("node-jest", "node-vitest"):
        assert (SUITES[name].image, SUITES[name].kind, SUITES[name].json_report) == (NODE_IMAGE, "node", True), name


def test_the_older_commands_do_not_read_a_json_report():
    assert [SUITES[n].json_report for n in ("python-unittest", "python-pytest", "node-test")] == [False, False, False]


def test_each_command_has_a_label_that_names_the_runner_and_says_what_is_run():
    assert SUITES["node-jest"].label == "jest (jest --ci --json)"
    assert SUITES["node-vitest"].label == "vitest (vitest run --reporter=json)"


def test_the_commands_are_started_by_their_real_files_because_the_cache_copy_has_no_links():
    # `node_modules/.bin/jest` is a link, and the cache copier skips links (docs/install-packages.md): so `npx jest` would not exist in the box
    assert JEST_ARGV[1] == "/node_modules/jest/bin/jest.js" and "node /node_modules/vitest/vitest.mjs run " in VITEST_ARGV[2]


# ---- before and after, by name ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tests", ["node-jest", "node-vitest"])
def test_a_test_that_fails_only_after_the_change_is_found_by_name(tmp_path, tests):
    report_, box = check(tmp_path, tests, run(0, passing()), run(1, failing("sum adds"), HUMAN))
    got = by_id(report_)["tests"]
    assert got.status == FAILED
    assert report_.tests["newly_failing"] == ["src/sum.test.js::sum adds"] and report_.tests["compared_by"] == "names"
    assert report_.outcome == "tests_regressed"
    assert [c[1] for c in box.runs()] == [SUITES[tests].argv, SUITES[tests].argv]  # once before the change, once after


def test_a_test_that_failed_before_and_still_fails_is_not_counted_against_the_change(tmp_path):
    report_, _ = check(tmp_path, "node-jest", run(1, failing("sum adds"), HUMAN), run(1, failing("sum adds"), HUMAN))
    got = by_id(report_)["tests"]
    assert got.status == PASSED and "failed before it too" in got.detail
    assert report_.tests["newly_failing"] == []


def test_a_second_failing_test_is_found_beside_one_that_was_already_failing(tmp_path):
    report_, _ = check(tmp_path, "node-jest", run(1, failing("sum adds"), HUMAN), run(1, failing("sum adds", "sum subtracts"), HUMAN))
    assert by_id(report_)["tests"].status == FAILED
    assert report_.tests["newly_failing"] == ["src/sum.test.js::sum subtracts"]


def test_two_failures_that_share_a_name_are_counted_not_merged(tmp_path):
    report_, _ = check(tmp_path, "node-jest", run(1, failing("dup"), HUMAN), run(1, failing("dup", "dup"), HUMAN))
    assert report_.tests["newly_failing"] == ["src/sum.test.js::dup"]


def test_passing_before_and_after_is_a_pass_and_the_counts_come_from_the_reports(tmp_path):
    report_, _ = check(tmp_path, "node-vitest", run(0, passing()), run(0, passing()))
    assert by_id(report_)["tests"].status == PASSED
    assert (report_.tests["before"]["ran"], report_.tests["after"]["ran"], report_.tests["before"]["parsed"]) == (2, 2, True)


def test_a_change_that_makes_a_test_file_fail_to_load_is_found_as_a_missing_module(tmp_path):
    broken = report(suite("/skill/src/sum.test.js", status="failed", message="  ● Test suite failed to run\n\n    Cannot find module './nope' from 'src/sum.test.js'\n"))
    report_, _ = check(tmp_path, "node-jest", run(0, passing()), run(1, broken, HUMAN))
    got = by_id(report_)["tests"]
    assert got.status == FAILED and "cannot import './nope'" in got.detail and report_.tests["compared_by"] == "import"


def test_a_file_that_cannot_be_loaded_after_the_change_for_another_reason_is_a_new_failure_by_name(tmp_path):
    broken = report(suite("/skill/src/sum.test.js", status="failed", message="SyntaxError: Unexpected token"))
    report_, _ = check(tmp_path, "node-jest", run(0, passing()), run(1, broken, HUMAN))
    assert report_.tests["newly_failing"] == ["src/sum.test.js (suite failed)"]


# ---- standard output is the report; standard error is only shown ------------------------------------------------------------------------------


def test_a_line_a_test_wrote_before_the_report_does_not_stop_it_being_read(tmp_path):
    report_, _ = check(tmp_path, "node-jest", run(0, "RAW-STDOUT\n" + passing() + "\n"), run(0, "RAW-STDOUT\n" + passing() + "\n"))
    assert by_id(report_)["tests"].status == PASSED


def test_a_report_written_to_standard_error_is_never_read_as_the_report(tmp_path):
    # a passing run (exit 0) that printed nothing to standard output and a report-looking line to standard error: nothing shows that a test ran, whatever stderr says
    report_, _ = check(tmp_path, "node-jest", run(0, "", passing()), run(0, "", passing()))
    got = by_id(report_)["tests"]
    assert got.status == COULD_NOT_RUN and "printed nothing of the test runner's own" in got.detail
    assert report_.tests["before"]["parsed"] is False


def test_a_forged_all_passed_report_on_standard_error_cannot_hide_a_failing_run(tmp_path):
    report_, _ = check(tmp_path, "node-jest", run(0, passing()), run(1, failing("sum adds"), passing()))  # after: the real report on stdout, a forged one on stderr
    assert by_id(report_)["tests"].status == FAILED


def test_the_output_shown_is_the_human_report_when_there_is_one_not_the_json(tmp_path):
    report_, _ = check(tmp_path, "node-jest", run(0, passing()), run(1, failing("sum adds"), HUMAN))
    shown = by_id(report_)["tests"].output
    assert "Tests:       1 failed, 1 passed, 2 total" in shown and "numTotalTests" not in shown


def test_the_output_shown_is_standard_output_when_the_runner_printed_nothing_else(tmp_path):
    only = failing("sum adds")
    report_, _ = check(tmp_path, "node-vitest", run(0, passing()), run(1, only, ""))
    assert "numTotalTests" in by_id(report_)["tests"].output  # vitest's JSON mode prints nothing but the report: that is all there is to show


def test_the_output_shown_is_cleaned_of_terminal_escapes(tmp_path):
    report_, _ = check(tmp_path, "node-jest", run(0, passing()), run(1, failing("sum adds"), "\x1b[31mFAIL\x1b[0m ./src/sum.test.js\x07\n"))
    assert "\x1b" not in by_id(report_)["tests"].output and "\x07" not in by_id(report_)["tests"].output


# ---- the ways a run cannot be read ----------------------------------------------------------------------------------------------------------


def test_a_config_that_cannot_be_loaded_names_the_missing_package_from_standard_error(tmp_path):
    stderr = "Error: Cannot find module 'ts-node'\nRequire stack:\n- /skill/jest.config.ts\n"
    report_, _ = check(tmp_path, "node-jest", run(1, "", stderr))
    got = by_id(report_)["tests"]
    assert got.status == COULD_NOT_RUN and "ts-node" in got.detail and "even after the project's own list was installed" in got.detail


def test_a_missing_module_line_on_standard_error_is_not_blamed_on_the_change_when_there_is_a_real_report(tmp_path):
    # a test that handles a missing module on purpose (and prints it) fails after the change for its own reason: the report names the test, nothing says an import broke
    noisy = "Error: Cannot find module 'something-a-test-tried'\n" + HUMAN
    report_, _ = check(tmp_path, "node-jest", run(0, passing()), run(1, failing("sum adds"), noisy))
    assert by_id(report_)["tests"].status == FAILED and report_.tests["compared_by"] == "names"
    assert "something-a-test-tried" not in by_id(report_)["tests"].detail


def test_only_the_json_commands_say_the_report_was_cut_off():
    # the older runners never had a report as their last line, and their sentence is unchanged (tests/test_checks.py pins it)
    assert [SUITES[n].json_report for n in ("python-unittest", "python-pytest", "node-test")] == [False, False, False]


def test_no_tests_found_is_said_in_the_runners_name(tmp_path):
    for tests, stderr, said in (
        ("node-jest", "No tests found, exiting with code 1\nRun with `--passWithNoTests` to exit with code 0\n", "jest found no tests"),
        ("node-vitest", "No test files found, exiting with code 1\n", "vitest found no tests"),
    ):
        report_, _ = check(tmp_path / tests, tests, run(1, "", stderr))
        got = by_id(report_)["tests"]
        assert got.status == COULD_NOT_RUN and said in got.detail, tests


def test_a_line_that_only_looks_like_no_tests_found_in_the_middle_of_other_text_is_not_that(tmp_path):
    stderr = "some log: No tests found, exiting with code 1 (a test printed this)\n"
    report_, _ = check(tmp_path, "node-jest", run(1, "", stderr))
    assert "found no tests" not in by_id(report_)["tests"].detail
    assert "not the test runner's own" in by_id(report_)["tests"].detail


def test_no_tests_after_the_change_is_a_failure_when_tests_ran_before(tmp_path):
    report_, _ = check(tmp_path, "node-jest", run(0, passing()), run(1, "", "No tests found, exiting with code 1\n"))
    got = by_id(report_)["tests"]
    assert got.status == FAILED and "No tests were found after the change, but 2 ran before it." in got.detail


def test_output_that_is_not_a_report_and_a_failing_exit_is_not_the_runners_own(tmp_path):
    report_, _ = check(tmp_path, "node-vitest", run(1, "just some text\n", ""))
    got = by_id(report_)["tests"]
    assert got.status == COULD_NOT_RUN and "not the test runner's own (exit code 1)" in got.detail


def test_a_report_cut_off_by_the_sandbox_is_said_to_be_cut_off_not_to_be_foreign(tmp_path):
    whole = failing("sum adds")
    cut = whole[: len(whole) // 2]
    report_, _ = check(tmp_path, "node-jest", run(1, cut, "", truncated=True))
    got = by_id(report_)["tests"]
    assert got.status == COULD_NOT_RUN
    assert f"longer than the {TEST_LIMITS.max_output_bytes:,} bytes" in got.detail and "not the test runner's own" not in got.detail


def test_a_long_human_report_that_was_cut_does_not_matter_when_the_json_is_whole(tmp_path):
    report_, _ = check(tmp_path, "node-jest", run(0, passing(), "x" * 10, truncated=True), run(0, passing(), "x" * 10, truncated=True))
    assert by_id(report_)["tests"].status == PASSED


# ---- what the tests are given ---------------------------------------------------------------------------------------------------------------


def test_the_packages_are_given_to_the_runner_read_only_at_node_modules(tmp_path):
    _, box = check(tmp_path, "node-jest", run(0, passing()), run(0, passing()))
    extras = [e for c, e in zip(box.calls, box.extras) if box.is_test(c[1])]
    assert len(extras) == 2
    for extra in extras:
        assert [m.target for m in extra["mounts"]] == ["/node_modules"] and all(not m.writable for m in extra["mounts"])


def test_the_runner_is_asked_with_the_tests_time_and_memory_limits(tmp_path):
    _, box = check(tmp_path, "node-jest", run(0, passing()), run(0, passing()))
    assert {c[2] for c in box.runs()} == {TEST_LIMITS}


def test_a_suite_result_has_the_fields_the_loop_reads():
    # `SuiteResult` is what `_Ran` keeps: the reader returns the same type as every other
    assert isinstance(SUITES["node-jest"].parse(passing()), SuiteResult)
