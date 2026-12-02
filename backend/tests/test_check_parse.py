"""Slice AU, task 1: reading the output of a project's tests, strictly (`conductor/check_parse.py`, docs/check-the-change.md).

The output is a PROJECT's text, produced by running code nobody here wrote: it is cleaned and clipped before anyone sees it, a failing test is named only when its name is a plain dotted
name, and output that does not look like the runner's own is said to be unparsed, never guessed at.
"""

from __future__ import annotations

from skillforge.conductor.check_parse import OUTPUT_SHOWN, SuiteResult, clean_output, missing_module, parse_tap, parse_unittest

UNITTEST_FAILED = """\
F.E
======================================================================
FAIL: test_add (tests.test_a.A.test_add)
----------------------------------------------------------------------
Traceback (most recent call last):
AssertionError: 3 != 4

======================================================================
ERROR: test_b (tests.test_a.A.test_b)
----------------------------------------------------------------------
Traceback (most recent call last):
ValueError: boom

----------------------------------------------------------------------
Ran 3 tests in 0.002s

FAILED (failures=1, errors=1)
"""


# ---- clean_output --------------------------------------------------------------------------------------------------------------------------


def test_clean_output_removes_terminal_escapes():
    out = clean_output("a\x1b[31mred\x1b[0m\x07b\r\nc")
    assert "\x1b" not in out and "\x07" not in out
    assert "a" in out and "red" in out and "b\nc" in out


def test_clean_output_removes_invisible_direction_controls():
    # a right-to-left override can make a line read backwards on a page; a zero-width space can hide a word
    out = clean_output("ok ‮evil​ done")
    assert "‮" not in out and "​" not in out
    assert "ok" in out and "done" in out


def test_clean_output_keeps_line_feeds_and_tabs_and_turns_other_line_endings_into_them():
    assert clean_output("a\tb\r\nc\rd\ne") == "a\tb\nc\nd\ne"


def test_clean_output_keeps_the_end_and_says_it_cut():
    text = "x" * 6_000 + "END" * 1_000  # 9,000 characters; the end is what matters (a failure is reported last)
    out = clean_output(text)
    assert OUTPUT_SHOWN == 4_000
    assert len(out) <= OUTPUT_SHOWN + 3
    assert out.startswith("...")
    assert out[3:] == text[-OUTPUT_SHOWN:]  # exactly the last 4,000 characters, nothing else


def test_clean_output_leaves_short_text_alone():
    assert clean_output("short") == "short"
    assert clean_output("") == ""


# ---- unittest ------------------------------------------------------------------------------------------------------------------------------


def test_unittest_all_passing():
    r = parse_unittest("..\n----------------------------------------------------------------------\nRan 2 tests in 0.001s\n\nOK\n")
    assert r == SuiteResult(ran=2, failed=(), missing_module="", no_tests=False, parsed=True)


def test_unittest_names_the_failing_tests():
    r = parse_unittest(UNITTEST_FAILED)
    assert r.parsed and r.ran == 3
    assert r.failed == ("tests.test_a.A.test_add", "tests.test_a.A.test_b")  # the dotted name inside the parentheses, sorted


def test_unittest_a_failing_subtest_is_named_by_its_test_not_by_its_parameters():
    r = parse_unittest("FAIL: test_x (tests.test_a.A.test_x) (i=1)\nRan 1 test in 0.1s\n\nFAILED (failures=1)\n")
    assert r.failed == ("tests.test_a.A.test_x",)


def test_unittest_zero_tests_is_no_tests():
    r = parse_unittest("\n----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n")
    assert r.no_tests is True
    assert r.ran == 0 and r.failed == () and r.parsed


def test_unittest_import_error_is_a_missing_module_not_a_failure_of_a_test():
    out = (
        "E\n======================================================================\n"
        "ERROR: tests.test_a (unittest.loader._FailedTest.tests.test_a)\n"
        "----------------------------------------------------------------------\n"
        "Traceback (most recent call last):\n"
        "ModuleNotFoundError: No module named 'requests'\n\n"
        "----------------------------------------------------------------------\nRan 1 test in 0.000s\n\nFAILED (errors=1)\n"
    )
    r = parse_unittest(out)
    assert r.missing_module == "requests"


# ---- missing_module -----------------------------------------------------------------------------------------------------------------------


def test_a_missing_module_with_odd_characters_is_not_named():
    assert missing_module("ModuleNotFoundError: No module named 'a b; rm'") == ""
    assert missing_module("Error: Cannot find module '" + "x" * 300 + "'") == ""


def test_a_missing_dotted_or_scoped_module_is_named():
    assert missing_module("No module named 'yaml.constructor'") == "yaml.constructor"
    assert missing_module("Error: Cannot find module '@scope/pkg'") == "@scope/pkg"
    assert missing_module("nothing wrong here") == ""


# ---- TAP (node --test) --------------------------------------------------------------------------------------------------------------------


def test_tap_reads_counts_and_failing_names():
    out = "TAP version 13\nok 1 - adds\nnot ok 2 - subtracts\n# tests 2\n# pass 1\n# fail 1\n"
    r = parse_tap(out)
    assert r.parsed and r.ran == 2
    assert r.failed == ("subtracts",)


def test_tap_all_passing_and_zero_tests():
    ok = parse_tap("TAP version 13\nok 1 - a\n# tests 1\n# pass 1\n# fail 0\n")
    assert ok.ran == 1 and ok.failed == () and not ok.no_tests
    none = parse_tap("TAP version 13\n# tests 0\n# pass 0\n# fail 0\n")
    assert none.no_tests is True


def test_tap_nested_failures_are_named_too_and_a_name_with_control_characters_is_not():
    out = "TAP version 13\n    not ok 1 - inner\nnot ok 2 - outer\nnot ok 3 - bad\x1b[31mname\n# tests 3\n# pass 0\n# fail 3\n"
    r = parse_tap(out)
    assert r.failed == ("inner", "outer")


def test_tap_cannot_find_module():
    r = parse_tap("Error: Cannot find module 'left-pad'\n    at Module._resolveFilename\n")
    assert r.missing_module == "left-pad"


# ---- output that is not the runner's own --------------------------------------------------------------------------------------------------


def test_output_that_is_not_the_runners_is_not_parsed():
    for parse in (parse_unittest, parse_tap):
        r = parse("Segmentation fault")
        assert r.parsed is False
        assert r.failed == () and r.ran == 0 and r.missing_module == "" and r.no_tests is False


# ---- after the independent review: a failure must never be lost in the reading (I1) ------------------------------------------------------


def test_tap_keeps_two_failures_that_share_a_title():
    # node names a test by its title only and two files often share one: a set of names would call the second failure "the same one"
    r = parse_tap("TAP version 13\nnot ok 1 - adds\nnot ok 2 - adds\n# tests 2\n# fail 2\n")
    assert r.failed == ("adds", "adds")


def test_unittest_keeps_two_failing_subtests_of_one_test():
    r = parse_unittest("FAIL: test_x (tests.test_a.A.test_x) (i=1)\nFAIL: test_x (tests.test_a.A.test_x) (i=2)\nRan 1 test in 0.1s\n\nFAILED (failures=2)\n")
    assert r.failed == ("tests.test_a.A.test_x", "tests.test_a.A.test_x") and r.names_complete


def test_unittest_names_a_test_whose_id_has_a_letter_outside_ascii():
    r = parse_unittest("FAIL: test_é (tests.test_é.Calc.test_é)\nRan 1 test in 0.1s\n\nFAILED (failures=1)\n")
    assert r.failed == ("tests.test_é.Calc.test_é",) and r.names_complete


def test_unittest_says_when_it_could_not_name_every_failure():
    # the summary says three tests went wrong and only two lines could be read: the list of names must not be believed
    out = "FAIL: test_a (tests.t.A.test_a)\nERROR: test_b (tests.t.A.test_b)\nRan 5 tests in 0.1s\n\nFAILED (failures=1, errors=2)\n"
    r = parse_unittest(out)
    assert r.failed == ("tests.t.A.test_a", "tests.t.A.test_b") and r.names_complete is False
    # an unexpected success is a failure for the exit code and has no FAIL line, so it counts too
    r = parse_unittest("UNEXPECTED SUCCESS: test_c (tests.t.A.test_c)\nRan 1 test in 0.1s\n\nFAILED (unexpected successes=1)\n")
    assert r.failed == () and r.names_complete is False
    # skipped and expected failures are not failures
    r = parse_unittest("FAIL: test_a (tests.t.A.test_a)\nRan 3 tests in 0.1s\n\nFAILED (failures=1, skipped=1, expected failures=1)\n")
    assert r.names_complete is True


def test_unittest_without_a_failure_summary_is_complete():
    assert parse_unittest("..\nRan 2 tests in 0.001s\n\nOK\n").names_complete is True


def test_tap_says_when_a_failing_name_had_to_be_left_out():
    r = parse_tap("TAP version 13\nnot ok 1 - fine\nnot ok 2 - bad\x1b[31mname\nnot ok 3 - " + "x" * 300 + "\n# tests 3\n")
    assert r.failed == ("fine",) and r.names_complete is False
    assert parse_tap("TAP version 13\nnot ok 1 - fine\n# tests 1\n").names_complete is True
