"""Slice BO, task 1: reading the JSON report of jest and vitest, strictly (`conductor/check_parse.py::parse_jest_json`, docs/js-test-runners.md).

The report is the LAST line a runner printed to standard output, made by running a PROJECT's code: a test can print lines of its own before it (measured in the real box: `process.stdout.write`
in a test puts its line first), and every name in it is the project's text. So only that last line is read, it must have exactly the shape both runners really print, a name is kept only when it is
plain, and anything else is "not parsed", never guessed at. The shapes here are the two runners' real ones, measured in the locked test box (see "the shapes the two runners really print" below).
"""

from __future__ import annotations

import json
import types
from typing import Any

import pytest

from skillforge.conductor import check_parse
from skillforge.conductor.check_parse import NAME_MAX, REPORT_DEPTH_MAX, REPORT_MAX, parse_jest_json, says_no_tests


def case(full: str, status: str = "passed") -> dict[str, Any]:
    return {"ancestorTitles": [], "fullName": full, "status": status, "title": full, "duration": 1, "failureMessages": []}


def suite(name: str, *cases: dict[str, Any], status: str | None = None, message: str = "") -> dict[str, Any]:
    found = status or ("failed" if any(c["status"] == "failed" for c in cases) else "passed")
    return {"name": name, "status": found, "message": message, "assertionResults": list(cases), "startTime": 1, "endTime": 2}


def report(*suites: dict[str, Any], **over: Any) -> str:
    cases = [c for s in suites for c in s["assertionResults"]]
    data: dict[str, Any] = {
        "numTotalTestSuites": len(suites),
        "numTotalTests": len(cases),
        "numFailedTests": sum(c["status"] == "failed" for c in cases),
        "numPassedTests": sum(c["status"] == "passed" for c in cases),
        "numPendingTests": sum(c["status"] in ("pending", "skipped") for c in cases),
        "numTodoTests": sum(c["status"] == "todo" for c in cases),
        "success": all(s["status"] == "passed" for s in suites),
        "startTime": 1,
        "testResults": list(suites),
    }
    data.update(over)
    return json.dumps(data, separators=(",", ":"))


UNREAD = (0, (), "", False, False)  # what a report that is not the runner's own gives: ran, failed, missing module, no tests, parsed


def unread(result) -> tuple:
    return (result.ran, result.failed, result.missing_module, result.no_tests, result.parsed)


# ---- what a good report says ------------------------------------------------------------------------------------------------------------------


def test_a_passing_report_is_parsed_with_its_count_and_no_failures():
    result = parse_jest_json(report(suite("/skill/sum.test.js", case("sum adds"), case("sum adds negatives"))))
    assert (result.ran, result.failed, result.parsed, result.no_tests, result.names_complete, result.missing_module) == (2, (), True, False, True, "")


def test_a_failing_test_is_named_by_its_file_and_its_full_name():
    result = parse_jest_json(report(suite("/skill/sum.test.js", case("sum adds"), case("sum is wrong", "failed"))))
    assert (result.ran, result.failed, result.names_complete, result.parsed) == (2, ("sum.test.js::sum is wrong",), True, True)


def test_the_boxs_own_prefix_is_removed_so_two_runs_name_a_test_alike_and_a_folder_is_kept():
    named = parse_jest_json(report(suite("/skill/web/src/a.test.ts", case("x", "failed"))))
    assert named.failed == ("web/src/a.test.ts::x",)


def test_a_path_that_is_not_under_the_boxs_prefix_is_kept_as_it_is():
    assert parse_jest_json(report(suite("/elsewhere/a.test.js", case("x", "failed")))).failed == ("/elsewhere/a.test.js::x",)


def test_failures_are_sorted_and_a_name_two_failures_share_is_listed_once_for_each():
    result = parse_jest_json(report(suite("/skill/b.test.js", case("t", "failed")), suite("/skill/a.test.js", case("dup", "failed"), case("dup", "failed"))))
    assert result.failed == ("a.test.js::dup", "a.test.js::dup", "b.test.js::t")
    assert result.names_complete is True


@pytest.mark.parametrize("status", ["pending", "skipped", "todo", "disabled", "focused"])
def test_a_test_that_did_not_run_is_counted_but_is_not_a_failure(status):
    result = parse_jest_json(report(suite("/skill/a.test.js", case("p"), case("q", status))))
    assert (result.ran, result.failed, result.names_complete) == (2, (), True)


def test_ran_is_the_runners_own_count_of_tests():
    result = parse_jest_json(report(suite("/skill/a.test.js", case("p"), case("q", "todo")), numTotalTests=2))
    assert result.ran == 2


def test_no_tests_is_said_only_when_the_runner_ran_none_and_no_file_failed():
    nothing = parse_jest_json(report(numTotalTests=0, numFailedTests=0, numPassedTests=0))
    assert (nothing.no_tests, nothing.parsed, nothing.ran, nothing.failed) == (True, True, 0, ())
    broken = parse_jest_json(report(suite("/skill/a.test.js", status="failed", message="Test suite failed to run"), numTotalTests=0))
    assert broken.no_tests is False  # a file that could not be loaded is not "no tests": it is a failure


# ---- a file that cannot be loaded ---------------------------------------------------------------------------------------------------------------


def test_a_file_that_failed_to_load_is_a_failure_named_for_the_file():
    result = parse_jest_json(report(suite("/skill/b.test.js", status="failed", message="Test suite failed to run\n\nCannot find module './nope' from 'b.test.js'")))
    assert result.failed == ("b.test.js (suite failed)",)
    assert result.names_complete is True and result.parsed is True


def test_a_failed_file_with_failing_tests_is_named_by_its_tests_only():
    result = parse_jest_json(report(suite("/skill/a.test.js", case("x", "failed"))))
    assert result.failed == ("a.test.js::x",)  # not also "a.test.js (suite failed)": the failure is already named


def test_a_file_that_failed_after_all_its_tests_passed_is_still_a_failure():
    result = parse_jest_json(report(suite("/skill/a.test.js", case("x"), status="failed", message="afterAll threw")))
    assert result.failed == ("a.test.js (suite failed)",)


def test_a_missing_module_is_read_from_a_failed_files_own_message():
    jest_style = suite("/skill/b.test.js", status="failed", message="  ● Test suite failed to run\n\n    Cannot find module './nope' from 'b.test.js'\n")
    assert parse_jest_json(report(jest_style)).missing_module == "./nope"
    vitest_style = suite("/skill/b.test.js", status="failed", message="Cannot find module './nope.js' imported from '/skill/b.test.js'")
    assert parse_jest_json(report(vitest_style)).missing_module == "./nope.js"


def test_a_module_name_that_is_not_plain_is_never_repeated_back():
    odd = suite("/skill/b.test.js", status="failed", message="Cannot find module 'a b; rm -rf' from 'b.test.js'")
    assert parse_jest_json(report(odd)).missing_module == ""


def test_a_module_named_in_a_tests_own_failure_message_is_not_a_missing_module_of_the_run():
    failing = case("x", "failed")
    failing["failureMessages"] = ["Error: Cannot find module 'inside-a-test'"]
    assert parse_jest_json(report(suite("/skill/a.test.js", failing))).missing_module == ""


# ---- only the last line is the report -----------------------------------------------------------------------------------------------------------


def test_a_line_a_test_printed_before_the_report_is_ignored():
    text = "RAW-STDOUT\n" + report(suite("/skill/a.test.js", case("x", "failed"))) + "\n"
    assert parse_jest_json(text).failed == ("a.test.js::x",)


def test_a_forged_report_printed_before_the_real_one_is_ignored():
    forged = report(suite("/skill/a.test.js", case("x")))  # "all passed"
    real = report(suite("/skill/a.test.js", case("x", "failed")))
    result = parse_jest_json(f"{forged}\n{real}\n")
    assert result.failed == ("a.test.js::x",)


def test_a_forged_report_printed_after_the_real_one_is_the_last_line_and_so_it_is_read():
    # Said out loud: a project's own code can write the last line (an `exit` handler), and nothing here can tell it from the runner's. The project can also simply pass its tests.
    real = report(suite("/skill/a.test.js", case("x", "failed")))
    forged = report(suite("/skill/a.test.js", case("x")))
    assert parse_jest_json(f"{real}\n{forged}\n").failed == ()


def test_blank_lines_and_trailing_whitespace_around_the_report_are_fine():
    assert parse_jest_json("\n\n" + report(suite("/skill/a.test.js", case("x"))) + "  \r\n\n\n").ran == 1


def test_a_report_split_over_several_lines_is_not_the_runners_own():
    pretty = json.dumps(json.loads(report(suite("/skill/a.test.js", case("x")))), indent=2)
    assert unread(parse_jest_json(pretty)) == UNREAD  # the last line is "}"


# ---- what is not a report ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["", "\n\n", "no report here", "[1, 2]", "[]", "{}", '{"numTotalTests": 1}', "null", "3", '"text"', "{not json", "RAW-STDOUT only\nsecond line"],
    ids=["empty", "blank", "text", "array", "empty array", "empty object", "too few keys", "null", "number", "string", "broken", "two text lines"],
)
def test_text_that_is_not_the_runners_report_is_not_parsed(text):
    assert unread(parse_jest_json(text)) == UNREAD


@pytest.mark.parametrize(
    "bad",
    [
        {"numTotalTests": "1"}, {"numTotalTests": 1.0}, {"numTotalTests": True}, {"numTotalTests": -1}, {"numTotalTests": None},
        {"numFailedTests": "0"}, {"numFailedTests": 0.5}, {"numFailedTests": False}, {"numFailedTests": -1},
        {"numPassedTests": "1"}, {"numPassedTests": 1.0}, {"numPassedTests": True},
        {"testResults": {}}, {"testResults": "x"}, {"testResults": None}, {"testResults": [1]}, {"testResults": [[]]},
    ],
)
def test_a_report_whose_counts_or_results_are_not_the_expected_kind_is_not_parsed(bad):
    base = json.loads(report(suite("/skill/a.test.js", case("x"))))
    base.update(bad)
    assert unread(parse_jest_json(json.dumps(base))) == UNREAD


def test_a_report_missing_one_of_the_three_counts_or_the_results_is_not_parsed():
    for key in ("numTotalTests", "numFailedTests", "numPassedTests", "testResults"):
        base = json.loads(report(suite("/skill/a.test.js", case("x"))))
        del base[key]
        assert unread(parse_jest_json(json.dumps(base))) == UNREAD, key


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.pop("name"), lambda s: s.update(name=5), lambda s: s.update(name=None), lambda s: s.pop("status"), lambda s: s.update(status="weird"), lambda s: s.update(status=1),
        lambda s: s.pop("assertionResults"), lambda s: s.update(assertionResults="x"), lambda s: s.update(assertionResults=[1]), lambda s: s.update(assertionResults={}),
        lambda s: s["assertionResults"][0].pop("fullName"), lambda s: s["assertionResults"][0].update(fullName=7), lambda s: s["assertionResults"][0].pop("status"),
        lambda s: s["assertionResults"][0].update(status="exploded"), lambda s: s["assertionResults"][0].update(status=None),
    ],
    ids=[
        "no name", "name number", "name null", "no status", "unknown status", "status number", "no assertions", "assertions text", "assertion not object", "assertions object",
        "no full name", "full name number", "no assertion status", "unknown assertion status", "assertion status null",
    ],
)
def test_a_result_that_is_not_in_the_runners_shape_makes_the_whole_report_unread(mutate):
    base = json.loads(report(suite("/skill/a.test.js", case("x"))))
    mutate(base["testResults"][0])
    assert unread(parse_jest_json(json.dumps(base))) == UNREAD


def test_a_message_that_is_not_text_is_not_a_reason_to_refuse_the_report_but_is_never_read():
    odd = suite("/skill/a.test.js", status="failed")
    odd["message"] = {"x": 1}
    result = parse_jest_json(report(odd))
    assert result.parsed is True and result.missing_module == ""


# ---- JSON that is hostile ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_a_report_with_a_json_constant_that_is_not_json_is_not_parsed(constant):
    text = report(suite("/skill/a.test.js", case("x"))).replace('"startTime":1,', f'"startTime":{constant},')
    assert unread(parse_jest_json(text)) == UNREAD


def test_a_number_too_large_to_be_a_finite_float_is_not_parsed():
    text = report(suite("/skill/a.test.js", case("x"))).replace('"startTime":1,', '"startTime":1e999,')
    assert unread(parse_jest_json(text)) == UNREAD


def test_a_huge_integer_is_not_parsed_and_does_not_raise():
    text = report(suite("/skill/a.test.js", case("x"))).replace('"startTime":1,', '"startTime":' + "9" * 5000 + ",")
    assert unread(parse_jest_json(text)) == UNREAD


def test_deeply_nested_json_is_not_parsed_and_does_not_raise():
    nested = "[" * 100_000 + "]" * 100_000
    text = report(suite("/skill/a.test.js", case("x"))).replace('"startTime":1,', f'"startTime":{nested},')
    assert unread(parse_jest_json(text)) == UNREAD


def test_json_nested_deeper_than_the_bound_but_not_deep_enough_to_exhaust_the_stack_is_not_parsed():
    nested = "[" * 200 + "]" * 200
    text = report(suite("/skill/a.test.js", case("x"))).replace('"startTime":1,', f'"startTime":{nested},')
    assert unread(parse_jest_json(text)) == UNREAD


def test_a_report_line_longer_than_any_the_sandbox_keeps_is_not_parsed():
    text = report(suite("/skill/a.test.js", case("x"))).replace('"startTime":1,', '"startTime":"' + "a" * 1_000_000 + '",')
    assert unread(parse_jest_json(text)) == UNREAD


def test_a_report_cut_off_in_the_middle_is_not_parsed():
    whole = report(suite("/skill/a.test.js", case("x", "failed")))
    assert unread(parse_jest_json(whole[: len(whole) // 2])) == UNREAD
    assert unread(parse_jest_json(whole[:-1])) == UNREAD  # even by one character


# ---- names ------------------------------------------------------------------------------------------------------------------------------------


def test_a_name_that_is_too_long_is_left_out_and_the_list_is_incomplete():
    long_name = "x" * (NAME_MAX + 1)
    result = parse_jest_json(report(suite("/skill/a.test.js", case(long_name, "failed"), case("short", "failed"))))
    assert result.failed == ("a.test.js::short",) and result.names_complete is False


def test_a_name_of_exactly_the_longest_size_is_kept():
    prefix = "a.test.js::"
    full = "y" * (NAME_MAX - len(prefix))
    result = parse_jest_json(report(suite("/skill/a.test.js", case(full, "failed"))))
    assert result.failed == (prefix + full,) and result.names_complete is True


@pytest.mark.parametrize("bad", ["two\nlines", "esc\x1b[31m", "bell\x07", "right‮left", "zero​width", "tab\tinside", "line sep", "lone\ud800"], ids=lambda s: ascii(s)[:12])
def test_a_name_that_is_not_plain_text_is_left_out_and_the_list_is_incomplete(bad):
    result = parse_jest_json(report(suite("/skill/a.test.js", case(bad, "failed"))))
    assert result.failed == () and result.names_complete is False


def test_a_file_name_that_is_not_plain_text_is_left_out_too():
    result = parse_jest_json(report(suite("/skill/we\nird.test.js", case("x", "failed"))))
    assert result.failed == () and result.names_complete is False


def test_text_in_other_alphabets_is_plain():
    result = parse_jest_json(report(suite("/skill/テスト.test.js", case("加算 adds", "failed"))))
    assert result.failed == ("テスト.test.js::加算 adds",) and result.names_complete is True


# ---- the list of names must add up -----------------------------------------------------------------------------------------------------------


def test_a_report_that_claims_more_failures_than_it_names_has_an_incomplete_list():
    result = parse_jest_json(report(suite("/skill/a.test.js", case("x", "failed")), numFailedTests=2))
    assert result.names_complete is False and len(result.failed) == 1  # a failure that could not be named must never be taken for one that failed before


def test_a_report_that_names_more_failures_than_it_claims_has_an_incomplete_list_too():
    result = parse_jest_json(report(suite("/skill/a.test.js", case("x", "failed"), case("y", "failed")), numFailedTests=1))
    assert result.names_complete is False


def test_a_report_that_claims_no_failure_but_names_one_is_incomplete():
    result = parse_jest_json(report(suite("/skill/a.test.js", case("x", "failed")), numFailedTests=0))
    assert result.names_complete is False


def test_the_count_of_failed_files_is_not_used_to_judge_the_list():
    # vitest counts a `describe` as a suite as well as the file (3 for two files), so the number of failed suites says nothing about how many names there should be
    result = parse_jest_json(report(suite("/skill/a.test.js", case("x", "failed")), numFailedTestSuites=7))
    assert result.names_complete is True


# ---- the shapes the two runners really print -----------------------------------------------------------------------------------------------------
# Measured in the locked test box (jest 29.7 and 30.5, vitest 3.2 and 4.1; see docs/js-test-runners.md): each runner prints, besides the fields the parser needs, a few of its own (jest: `snapshot`,
# `openHandles`, `wasInterrupted`, and per test `failureDetails`, `invocations`; vitest: `snapshot` and per test `meta`). They are added here so a test says "this is what a runner prints", and
# the parser is shown to ignore them. `tests/test_js_runners_live.py` runs the real runners in the real sandbox (opt-in) and checks the same readings against what they really print.

SNAPSHOT = {"added": 0, "didUpdate": False, "failure": False, "filesAdded": 0, "filesRemoved": 0, "filesUnmatched": 0, "filesUpdated": 0, "matched": 0, "total": 0, "unchecked": 0, "unmatched": 0, "updated": 0}


def real_case(runner: str, full: str, status: str = "passed") -> dict[str, Any]:
    made = case(full, status)
    made.update({"meta": {}} if runner == "vitest" else {"failureDetails": [], "invocations": 1, "location": None, "numPassingAsserts": 1, "retryReasons": []})
    return made


def real_report(runner: str, *suites: dict[str, Any], **over: Any) -> str:
    extra: dict[str, Any] = {"snapshot": SNAPSHOT, "numFailedTestSuites": sum(s["status"] == "failed" for s in suites), "numPassedTestSuites": sum(s["status"] == "passed" for s in suites)}
    if runner == "jest":
        extra.update({"openHandles": [], "wasInterrupted": False, "numRuntimeErrorTestSuites": 0})
    extra.update(over)
    return report(*suites, **extra)


@pytest.mark.parametrize("runner", ["jest", "vitest"])
def test_real_shape_a_passing_run(runner):
    text = real_report(runner, suite("/skill/sum.test.js", real_case(runner, "adds"), real_case(runner, "adds negatives")))
    result = parse_jest_json(text)
    assert (result.ran, result.failed, result.parsed, result.no_tests, result.names_complete, result.missing_module) == (2, (), True, False, True, "")


@pytest.mark.parametrize("runner", ["jest", "vitest"])
def test_real_shape_a_failing_test_is_named(runner):
    cases = [real_case(runner, "sum adds"), real_case(runner, "sum adds negatives"), real_case(runner, "sum is wrong on purpose", "failed")]
    result = parse_jest_json(real_report(runner, suite("/skill/sum.test.js", *cases)))
    assert (result.ran, result.failed, result.names_complete, result.parsed) == (3, ("sum.test.js::sum is wrong on purpose",), True, True)


@pytest.mark.parametrize(
    "runner, skipped, message, module",
    [
        ("jest", "pending", "  \u25cf Test suite failed to run\n\n    Cannot find module './does-not-exist' from 'b.test.js'\n\n    > 1 | const nothing = require('./does-not-exist');\n", "./does-not-exist"),
        ("vitest", "skipped", "Cannot find module './does-not-exist.js' imported from '/skill/b.test.js'", "./does-not-exist.js"),
    ],
)
def test_real_shape_a_raw_line_before_the_report_skipped_and_todo_tests_a_duplicate_title_and_a_file_that_cannot_load(runner, skipped, message, module):
    first = suite(
        "/skill/a.test.js",
        real_case(runner, "a prints"),
        real_case(runner, "a skipped one", skipped),
        real_case(runner, "a todo one", "todo"),
        real_case(runner, "a dup"),
        real_case(runner, "a dup", "failed"),
    )
    second = suite("/skill/b.test.js", status="failed", message=message)
    text = "RAW-STDOUT\n" + real_report(runner, first, second)  # the project's own line comes BEFORE the report (measured)
    result = parse_jest_json(text)
    assert result.ran == 5  # two passed, one failed, one skipped, one todo
    assert result.failed == ("a.test.js::a dup", "b.test.js (suite failed)")  # the second `dup` passed: only the failing one is named
    assert (result.names_complete, result.no_tests, result.parsed, result.missing_module) == (True, False, True, module)


def test_real_shape_vitest_no_test_files_is_a_report_of_none():
    result = parse_jest_json(real_report("vitest", success=False))
    assert (result.no_tests, result.parsed, result.ran, result.failed) == (True, True, 0, ())


def test_real_shape_jest_no_tests_found_prints_no_report_at_all():
    assert unread(parse_jest_json("")) == UNREAD  # measured: it says so on standard error only, so `checks` reads that line (test_checks_jest.py)


@pytest.mark.parametrize(
    "runner, message",
    [("jest", "  \u25cf Test suite failed to run\n\n    Your test suite must contain at least one test.\n"), ("vitest", "No test suite found in file /skill/sum.test.js")],
)
def test_real_shape_a_test_file_with_no_test_in_it_is_a_failed_file_not_no_tests(runner, message):
    result = parse_jest_json(real_report(runner, suite("/skill/sum.test.js", status="failed", message=message)))
    assert result.failed == ("sum.test.js (suite failed)",) and result.no_tests is False and result.ran == 0


def test_real_shape_a_config_that_cannot_load_prints_no_report():
    assert unread(parse_jest_json("")) == UNREAD  # measured, both runners: nothing on standard output, the reason is on standard error


@pytest.mark.parametrize("runner", ["jest", "vitest"])
def test_real_shape_a_report_cut_in_half_is_not_parsed(runner):
    text = real_report(runner, suite("/skill/sum.test.js", real_case(runner, "a"), real_case(runner, "b", "failed")))
    assert unread(parse_jest_json(text[: len(text) // 2])) == UNREAD


def test_a_report_with_a_raw_line_separator_inside_a_name_is_still_one_line():
    # JavaScript's JSON.stringify leaves U+2028 as it is inside a string; `splitlines` would cut the report in two there
    line = report(suite("/skill/a.test.js", case("odd\u2028name", "failed"), case("fine", "failed"))).replace("\\u2028", "\u2028")
    assert "\u2028" in line
    result = parse_jest_json(line)
    assert result.parsed is True and result.failed == ("a.test.js::fine",) and result.names_complete is False  # the odd name is not plain: it is left out, and said to be


# ---- the bounds, exactly --------------------------------------------------------------------------------------------------------------------------


def nested(levels: int) -> list:
    made: list = []
    for _ in range(levels - 1):
        made = [made]
    return made


def test_nesting_is_allowed_up_to_the_bound_and_refused_one_level_past_it():
    # the report's own object is level 1, so a chain of N lists inside it reaches level N + 1
    inside = parse_jest_json(report(suite("/skill/a.test.js", case("x")), extra=nested(REPORT_DEPTH_MAX - 1)))
    past = parse_jest_json(report(suite("/skill/a.test.js", case("x")), extra=nested(REPORT_DEPTH_MAX)))
    assert inside.parsed is True and past.parsed is False


def test_a_report_line_of_exactly_the_longest_size_is_read_and_one_character_more_is_not():
    suites = (suite("/skill/a.test.js", case("x")),)
    base = len(report(*suites, pad=""))
    exact, over = report(*suites, pad="x" * (REPORT_MAX - base)), report(*suites, pad="x" * (REPORT_MAX - base + 1))
    assert len(exact) == REPORT_MAX and len(over) == REPORT_MAX + 1
    assert parse_jest_json(exact).parsed is True and parse_jest_json(over).parsed is False


def test_a_decoder_that_gives_up_on_nesting_is_not_parsed_and_raises_nothing(monkeypatch):
    # on this Python even 100,000 levels decode; another build raises RecursionError sooner, so the way out is pinned with a decoder that does
    def gives_up(*_args: Any, **_kwargs: Any) -> Any:
        raise RecursionError("maximum recursion depth exceeded while decoding a JSON object")

    monkeypatch.setattr(check_parse, "json", types.SimpleNamespace(loads=gives_up))  # this module's name only: the real `json` is not touched
    assert unread(parse_jest_json(report(suite("/skill/a.test.js", case("x"))))) == UNREAD


def test_a_line_that_is_json_but_not_an_object_is_not_a_report():
    for line in ("[]", "[1, 2]", "3", '"text"', "null", "true"):
        assert unread(parse_jest_json(line)) == UNREAD


# ---- "no tests found", said on standard error ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "No tests found, exiting with code 1",
        "No test files found, exiting with code 1",
        "No tests found, exiting with code 1\n",
        "In /skill\n  3 files checked.\nNo tests found, exiting with code 1\nRun with `--passWithNoTests` to exit with code 0",
        "first line\r\nNo tests found, exiting with code 1\r\nlast line",
        "No tests found, exiting with code 1  \t",
    ],
)
def test_a_runner_saying_it_found_no_tests_on_a_line_of_its_own_is_recognised(text):
    assert says_no_tests(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "",
        "the log says No tests found, exiting with code 1 somewhere in a line",
        "xNo tests found, exiting with code 1",
        "No tests found, exiting with code 1 and then more words",
        "No tests found, exiting with code",
        "No tests found, exiting with code one",
        "no tests found, exiting with code 1",
        "Tests found, exiting with code 1",
        "No tests failed, exiting with code 1",
    ],
)
def test_anything_else_is_not_taken_for_it(text):
    assert says_no_tests(text) is False
