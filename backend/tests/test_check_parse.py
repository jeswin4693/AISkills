"""Slice AU, task 1: reading the output of a project's tests, strictly (`conductor/check_parse.py`, docs/check-the-change.md).

The output is a PROJECT's text, produced by running code nobody here wrote: it is cleaned and clipped before anyone sees it, a failing test is named only when its name is a plain dotted
name, and output that does not look like the runner's own is said to be unparsed, never guessed at.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from skillforge.conductor.check_parse import OUTPUT_SHOWN, SuiteResult, clean_output, missing_module, parse_pytest, parse_tap, parse_unittest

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


# ---- pytest (slice AV): real outputs from `python -m pytest -p no:cacheprovider --color=no -rfE -o addopts=` in the sandbox (tests/fixtures/pytest/) ----------------------------------------

FIXTURES = Path(__file__).parent / "fixtures" / "pytest"


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")


def test_pytest_pass():
    result = parse_pytest(fixture("pass"))
    assert (result.ran, result.failed, result.parsed, result.no_tests, result.names_complete, result.missing_module) == (2, (), True, False, True, "")


def test_pytest_failures_are_named_from_the_short_summary_only():
    result = parse_pytest(fixture("fail"))
    # the closing line says 2 failed, 2 passed; a test printed "FAILED fake.py::forged - x" under "Captured stdout", before the summary header, and it is not a failure
    assert (result.ran, result.parsed, result.names_complete) == (4, True, True)
    assert result.failed == ("test_x.py::test_bad", "test_x.py::test_p[2]")  # the name stops at " - ", brackets are kept


def test_pytest_a_setup_error_is_named_and_counted():
    result = parse_pytest(fixture("error"))
    assert (result.ran, result.failed, result.names_complete) == (2, ("test_x.py::test_uses",), True)


def test_pytest_a_collection_error_has_a_bare_name_and_a_missing_module():
    result = parse_pytest(fixture("collection"))
    assert (result.ran, result.failed, result.names_complete, result.no_tests) == (1, ("test_x.py",), True, False)  # "ERROR test_x.py" has no " - message", and "1 error" is singular
    assert result.missing_module == "not_installed_mod"


def test_pytest_a_syntax_error_is_a_collection_error_without_a_missing_module():
    result = parse_pytest(fixture("syntax"))
    assert (result.failed, result.missing_module, result.parsed) == (("test_x.py",), "", True)


def test_pytest_skipped_xfailed_and_xpassed_are_not_failures():
    result = parse_pytest(fixture("skips"))
    assert (result.ran, result.failed, result.names_complete) == (4, (), True)  # passed, skipped, xfailed and xpassed all ran


def test_pytest_no_tests_ran():
    result = parse_pytest(fixture("notests"))
    assert (result.no_tests, result.parsed, result.ran, result.failed) == (True, True, 0, ())


def test_pytest_closing_line_that_claims_more_failures_than_names_is_incomplete():
    text = fixture("fail").replace("2 failed, 2 passed", "3 failed, 2 passed")
    result = parse_pytest(text)
    assert result.names_complete is False and len(result.failed) == 2  # a failure that could not be named must never be taken for one that failed before


def test_pytest_names_without_a_closing_claim_of_that_size_are_incomplete_the_other_way_too():
    text = fixture("fail").replace("2 failed, 2 passed", "1 failed, 3 passed")
    assert parse_pytest(text).names_complete is False


def test_pytest_the_last_closing_line_wins():
    forged = "======================== 9 failed in 0.1s ========================\n"  # printed by a test, before pytest's own closing line
    result = parse_pytest(forged + fixture("pass"))
    assert (result.ran, result.failed, result.names_complete) == (2, (), True)


def test_pytest_a_forged_header_and_failure_line_cannot_make_a_wrong_list_look_complete():
    forged = "=== short test summary info ===\nFAILED fake.py::early - x\n"  # a passing run, and a test that printed what a failure looks like
    result = parse_pytest(forged + fixture("pass"))
    assert result.names_complete is False  # the closing line says nothing failed, so one name is one too many: names are not trusted


def test_pytest_names_are_read_after_the_last_header_when_a_test_printed_a_header_of_its_own():
    text = (
        "=== short test summary info ===\nFAILED fake.py::early - x\n"  # printed by a test, under "Captured stdout"
        "=== FAILURES ===\n"
        "=== short test summary info ===\nFAILED test_x.py::test_real - assert 1 == 2\n"  # pytest's own
        "=== 1 failed, 1 passed in 0.1s ===\n"
    )
    result = parse_pytest(text)
    assert result.failed == ("test_x.py::test_real",) and result.names_complete is True


def test_pytest_a_failure_line_with_no_header_above_the_closing_line_is_never_a_name():
    passed = parse_pytest("FAILED fake.py::forged - x\n=== 2 passed in 0.1s ===\n")
    assert (passed.ran, passed.failed, passed.names_complete) == (2, (), True)
    claimed = parse_pytest("FAILED fake.py::forged - x\n=== 1 failed in 0.1s ===\n")  # a failure is claimed, but nothing names it: the list is incomplete, and the forged line is not it
    assert (claimed.failed, claimed.names_complete) == ((), False)


def test_pytest_a_name_with_spaces_and_a_message_with_a_dash():
    text = fixture("fail").replace("FAILED test_x.py::test_bad - assert 1 == 2", "FAILED test_x.py::test_bad[a b] - boom - more")
    assert "test_x.py::test_bad[a b]" in parse_pytest(text).failed


def with_failure(line: str) -> str:
    """The `fail` fixture with its first failure line replaced by `line` (two failures are claimed, so the second one is still named)."""
    return fixture("fail").replace("FAILED test_x.py::test_bad - assert 1 == 2", line)


@pytest.mark.parametrize(
    "line, name",
    [
        ("FAILED t.py::test_p[a - b] - boom", "t.py::test_p[a - b]"),  # a parameter's own text holds the separator: the id is read whole, not cut at it
        ("FAILED t.py::test_p[a - b]", "t.py::test_p[a - b]"),  # with no message at all
        ("FAILED t.py::test_p[[1] - x] - boom", "t.py::test_p[[1] - x]"),  # brackets inside brackets
        ("FAILED t.py::test_p[a - b - c] - boom - more", "t.py::test_p[a - b - c]"),
        ("FAILED t.py::test_p - assert [1] == [2", "t.py::test_p"),  # a bracket in the MESSAGE is not part of the name
        ("ERROR t.py - ImportError: x", "t.py"),  # a collection error has no `::`
    ],
)
def test_pytest_a_name_is_read_whole_up_to_the_separator_that_is_outside_its_brackets(line: str, name: str):
    result = parse_pytest(with_failure(line))
    assert name in result.failed and result.names_complete is True


def test_pytest_two_tests_whose_parameters_start_alike_keep_two_names():
    # cut at the first ` - ` both would be `t.py::test_p[a`: a failure that was already there would hide a new one, and a comparison by name could not tell them apart
    first = parse_pytest(with_failure("FAILED t.py::test_p[a - b] - boom")).failed
    second = parse_pytest(with_failure("FAILED t.py::test_p[a - c] - boom")).failed
    assert set(first) != set(second)


@pytest.mark.parametrize(
    "line",
    [
        "FAILED t.py::test_p[a - b - boom", "FAILED t.py::test_p[a]] - boom", "FAILED t.py::test_p[a]b - c] - boom", "FAILED t.py::test_p]a[ - b - boom", "FAILED t.py::test_p[[a] - b - boom",
        "FAILED t.py::test_p][[] - boom",  # a close first, then two opens and a close: the count comes back to zero and the name ends with `]`, so only the early refusal of a close with nothing open sees it
        "FAILED t.py::test_p[[a]",  # no message, ends with `]`, but one bracket was never closed: only the final count sees it
    ],
)
def test_pytest_a_name_whose_brackets_do_not_make_sense_is_left_out_not_cut_short(line: str):
    result = parse_pytest(with_failure(line))
    assert result.names_complete is False  # said to be incomplete, so a comparison is not made from names that may be cut
    assert not any(kept.startswith("t.py::test_p") for kept in result.failed)


@pytest.mark.parametrize("closing", ["2 failed, 2 passed in 0.82s", "=== 2 failed, 2 passed in 61.20s (0:01:01) ===", "2 failed, 2 passed, 3 warnings in 0.8s"])
def test_pytest_closing_line_shapes(closing: str):
    text = fixture("fail").replace("========================= 2 failed, 2 passed in 0.82s ==========================", closing)
    result = parse_pytest(text)
    assert (result.parsed, result.ran, result.names_complete) == (True, 4, True)  # warnings are not tests


def test_pytest_plural_errors():
    text = fixture("error").replace("1 passed, 1 error in 0.79s", "1 passed, 2 errors in 0.79s")
    result = parse_pytest(text)
    assert result.ran == 3 and result.names_complete is False  # two errors claimed, one name found


def test_pytest_windows_line_endings_read_the_same():
    assert parse_pytest(fixture("fail").replace("\n", "\r\n")) == parse_pytest(fixture("fail"))


@pytest.mark.parametrize("text", ["", "hello", "Ran 2 tests in 0.001s\n\nOK\n", "FAILED a::b - x\n", "=== short test summary info ===\nFAILED a::b\n", "TAP version 13\n# tests 2\n"])
def test_pytest_output_that_is_not_pytests_is_not_parsed(text: str):
    result = parse_pytest(text)
    assert result.parsed is False and result.ran == 0 and result.no_tests is False


def test_pytest_hostile_names_are_left_out_and_make_the_list_incomplete():
    long_name = "t.py::" + "x" * 300
    for name in (long_name, "t.py::a\x1b[31mred", "t.py::a‮b", "t.py::a\tb"):
        text = fixture("fail").replace("FAILED test_x.py::test_bad - assert 1 == 2", f"FAILED {name} - boom")
        result = parse_pytest(text)
        assert result.names_complete is False, name
        assert name not in result.failed, name


def test_pytest_a_closing_line_made_of_other_words_is_not_one():
    text = fixture("pass").replace("2 passed in 0.07s", "2 cats in 0.07s")
    assert parse_pytest(text).parsed is False
