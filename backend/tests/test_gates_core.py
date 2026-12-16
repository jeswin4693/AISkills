"""The decisions of the "run every gate" command: reading what each tool reported, judging a gate, the table, the last line and the exit code (slice CC, docs/run-every-gate.md).

`scripts/gates_core.py` starts no program. The rule it exists for is the project's own: a check is "passed" only if it ran and its result was read.
"""

from __future__ import annotations

import gateskit
import pytest

core = gateskit.load("gates_core")


# ---- Task 1: the readers ------------------------------------------------------------------------------------------------------------------------------


def test_junit_counts_tests_failures_errors_and_skips():
    counts = core.read_junit(gateskit.JUNIT_SKIPS)
    assert (counts.total, counts.failed, counts.skipped, counts.passed) == (10, 2, 3, 5)  # an error counts as failed


def test_junit_groups_skip_reasons_most_common_first():
    counts = core.read_junit(gateskit.JUNIT_SKIPS)
    assert counts.skip_reasons == (("needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it", 2), ("no docker here", 1))  # the rarer one was written first in the file


def test_junit_keeps_at_most_five_skip_reasons():
    cases = "".join(f'<testcase classname="t" name="n{i}"><skipped type="pytest.skip" message="reason {i}">x</skipped></testcase>' for i in range(9))
    xml = f'<testsuites><testsuite name="pytest" errors="0" failures="0" skipped="9" tests="9">{cases}</testsuite></testsuites>'
    assert len(core.read_junit(xml).skip_reasons) == 5


def test_junit_of_a_collection_error_counts_the_error_as_failed():
    counts = core.read_junit(gateskit.JUNIT_COLLECTION_ERROR)
    assert (counts.total, counts.failed) == (0, 1)


def test_junit_of_a_run_that_collected_nothing_is_zero_tests_not_none():
    assert core.read_junit(gateskit.JUNIT_NO_TESTS) == core.Counts(total=0, failed=0, skipped=0)


@pytest.mark.parametrize("text", ["", "not xml", "<foo/>", "<testsuites></testsuites>", '<testsuites><testsuite name="pytest" failures="x" tests="1"/></testsuites>', "<testsuites><testsuite/></testsuites>"])
def test_junit_that_is_not_xml_or_has_no_testsuite_or_no_count_is_none(text):
    assert core.read_junit(text) is None


def test_vitest_counts_a_suite_that_did_not_load_as_failed():
    counts = core.read_vitest_json(gateskit.vitest_json(total=28, failed=0, failed_suites=1))
    assert counts.failed == 1 and counts.total == 28


def test_vitest_counts_pending_and_todo_as_skipped_and_keeps_the_success_flag():
    counts = core.read_vitest_json(gateskit.vitest_json(total=30, pending=1, todo=1, success=False))
    assert (counts.total, counts.failed, counts.skipped, counts.claims_success) == (30, 0, 2, False)
    assert core.read_vitest_json(gateskit.VITEST_OK).claims_success is True
    assert core.read_vitest_json(gateskit.vitest_json(success=None)).claims_success is None


@pytest.mark.parametrize("text", ["", "not json", "[]", "{}", '{"numTotalTests": "28"}', '{"numTotalTests": true, "numFailedTests": 0, "numPendingTests": 0, "numTodoTests": 0, "numFailedTestSuites": 0}', "[" * 100_000])
def test_vitest_with_the_wrong_shape_is_none(text):
    assert core.read_vitest_json(text) is None


@pytest.mark.parametrize("line, expected", [
    ("25 passed in 2.08s", (25, 0, 0)),
    ("25 passed, 2 skipped in 59.33s", (27, 0, 2)),
    ("2 failed, 9000 passed, 49 skipped in 200.1s (0:03:20)", (9051, 2, 49)),
    ("= 1 failed, 2 passed, 1 error in 1.50s =", (4, 2, 0)),
    ("============ 5 passed, 3 warnings, 2 deselected in 0.5s ============", (5, 0, 0)),
    ("1 xfailed, 1 xpassed in 0.1s", (2, 0, 1)),
    ("no tests ran in 2.86s", (0, 0, 0)),
])
def test_pytest_summary_reads_every_shape_in_the_plan(line, expected):
    counts = core.read_pytest_summary("some output\nmore output\n" + line + "\n\n")
    assert (counts.total, counts.failed, counts.skipped) == expected


@pytest.mark.parametrize("tail", [
    "", "\n\n", ".........................                                                [100%]", "Installed 3 packages in 2.0s", "5 passed, 1 frobnicated in 2.0s",
    "bringing up nodes...", "5 passed in soon",
])
def test_pytest_summary_with_an_unknown_word_or_a_progress_line_is_none(tail):
    assert core.read_pytest_summary("x\n" + tail) is None


def test_pytest_summary_reads_only_the_last_line():
    assert core.read_pytest_summary("25 passed in 2.08s\n.....  [100%]\n") is None


def test_e2e_final_line_reads_passed_and_failed_and_ignores_the_names():
    assert core.read_e2e_final_line("steps...\n\n216 passed, 0 failed\n") == core.Counts(total=216, failed=0, skipped=0)
    counts = core.read_e2e_final_line("steps...\n\n214 passed, 2 failed: the page shows X; the page shows Y\n")
    assert (counts.total, counts.failed) == (216, 2)


@pytest.mark.parametrize("tail", ["", "216 passed", "all green", "passed, failed", "216 passed, 0 failed and more"])
def test_e2e_without_the_final_line_is_none(tail):
    assert core.read_e2e_final_line("steps\n" + tail) is None


def test_linux_commit_is_read_from_the_line_that_names_it_even_after_a_build_message():
    assert core.read_linux_commit(gateskit.LINUX_LOG_OK) == "65a9a39"
    assert core.read_linux_commit(gateskit.LINUX_LOG_AFTER_A_BUILD) == "65a9a39"
    assert core.read_linux_commit("25 passed in 2.08s\n") is None


def test_read_capped_refuses_a_file_over_the_limit_and_survives_bytes_that_are_not_utf8(tmp_path):
    bad = tmp_path / "bad.log"
    bad.write_bytes(b"ok \xff\xfe still readable")
    text = core.read_capped(bad)
    assert text is not None and text.startswith("ok ") and text.endswith("still readable")
    assert core.read_capped(bad, limit=5) is None
    assert core.read_capped(tmp_path / "missing.xml") is None


def test_a_log_with_bytes_that_are_not_utf8_gives_an_answer_not_a_crash(tmp_path):
    log = tmp_path / "x.log"
    log.write_bytes(b"\xff\xfe\x00junk\n" + b"25 passed in 2.08s\n")
    assert core.read_pytest_summary(core.read_tail(log)) == core.Counts(total=25, failed=0, skipped=0)
    log.write_bytes(b"\xff\xfe\x00junk only\n")
    assert core.read_pytest_summary(core.read_tail(log)) is None


def test_read_tail_returns_only_the_last_bytes(tmp_path):
    log = tmp_path / "t.log"
    log.write_text("a" * 100 + "END", encoding="utf-8")
    assert core.read_tail(log, 10) == "a" * 7 + "END"
    assert core.read_tail(tmp_path / "missing.log") == ""
