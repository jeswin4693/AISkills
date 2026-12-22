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


def test_junit_groups_skip_reasons_most_common_first_and_alphabetically_among_equals():
    def case(reason):
        return f'<testcase classname="t" name="n"><skipped type="pytest.skip" message="{reason}">x</skipped></testcase>'

    # The most common reason sorts LAST alphabetically, and the two single ones are written in the wrong alphabetical order: only sorting by count, then by name, gives this answer.
    cases = case("b single") + case("zebra common") * 3 + case("a single")
    counts = core.read_junit(f'<testsuites><testsuite name="pytest" errors="0" failures="0" skipped="5" tests="5">{cases}</testsuite></testsuites>')
    assert counts.skip_reasons == (("zebra common", 3), ("a single", 1), ("b single", 1))
    assert core.read_junit(gateskit.JUNIT_SKIPS).skip_reasons == (("needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it", 2), ("no docker here", 1))


def test_junit_keeps_every_skip_reason_up_to_a_bound_and_folds_the_rest_into_one_bucket():
    # Slice CP: the old bound of FIVE hid 12 of the 51 skips of a real run; a reason that is not looked at cannot be judged, so every reason is kept (up to 200 different ones).
    cases = "".join(f'<testcase classname="t" name="n{i}"><skipped type="pytest.skip" message="reason {i}">x</skipped></testcase>' for i in range(250))
    xml = f'<testsuites><testsuite name="pytest" errors="0" failures="0" skipped="250" tests="250">{cases}</testsuite></testsuites>'
    counts = core.read_junit(xml)
    assert len(counts.skip_reasons) == 201 and counts.skip_reasons[-1] == (core.OTHER_SKIP_REASONS, 50)
    assert sum(number for _, number in counts.skip_reasons) == 250  # no skipped test is lost on the way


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


# ---- the Linux log: the reasons of its skips (slice CP close-out, task 1) -----------------------------------------------------------------------------

KNOWN_A, KNOWN_B = "Windows has no execute bit", "this machine has no IPv6"  # two reasons that are on the list of known ones (scripts/gates_skips.py)


def linux_log(*skip_lines, summary):
    """What scripts/linux-tests.ps1 prints when pytest is asked for `-rs`: its first line, a block of SKIPPED lines, then the summary line."""
    block = "".join(line + "\n" for line in skip_lines)
    return "Linux tests of commit 65a9a39 on aiskills-linux-tests:x : pytest -n 6\ngit version 2.47.3\n.....  [100%]\n=== short test summary info ===\n" + block + summary + "\n"


def test_linux_skip_lines_give_each_reason_its_count_and_merge_one_reason_from_two_files():
    log = linux_log("SKIPPED [3] tests/a.py:10: reason one", "SKIPPED [1] tests/b.py:7: reason two", "SKIPPED [2] tests/c.py:5: reason one", summary="6 skipped, 10 passed in 5.00s")
    counts = core.read_linux_counts(log)
    assert counts.skip_reasons == (("reason one", 5), ("reason two", 1))
    assert (counts.total, counts.failed, counts.skipped) == (16, 0, 6)


def test_a_linux_log_with_no_skips_has_no_reasons_and_no_marker():
    assert core.read_linux_counts(gateskit.LINUX_LOG_OK) == core.Counts(total=25, failed=0, skipped=0)


def test_a_linux_log_whose_last_line_is_not_a_summary_is_none():
    assert core.read_linux_counts("SKIPPED [1] tests/a.py:3: why\n.....  [100%]\n") is None


def test_skip_lines_that_do_not_add_up_to_the_skipped_count_make_the_gate_unclear():
    log = linux_log(f"SKIPPED [3] tests/a.py:10: {KNOWN_A}", f"SKIPPED [1] tests/b.py:7: {KNOWN_B}", summary="5 skipped, 10 passed in 5.00s")
    counts = core.read_linux_counts(log)
    assert (core.UNLISTED_SKIPS, 1) in counts.skip_reasons
    verdict = core.judge(0, counts)
    assert verdict.state == core.UNCLEAR and core.UNLISTED_SKIPS in verdict.detail


@pytest.mark.parametrize("summary, difference", [("3 skipped, 10 passed in 5.00s", 1), ("2 skipped, 2 xfailed, 10 passed in 5.00s", 2)])
def test_more_skip_lines_than_the_skipped_count_make_the_gate_unclear_too(summary, difference):
    """The other direction of the test above (reviewer finding M4): 4 listed skips against a count of 3, or against 2 skips and 2 xfails (an xfail taken for a SKIPPED line), is a count that does not add up as well."""
    log = linux_log(f"SKIPPED [3] tests/a.py:10: {KNOWN_A}", f"SKIPPED [1] tests/b.py:7: {KNOWN_B}", summary=summary)
    counts = core.read_linux_counts(log)
    assert (core.UNLISTED_SKIPS, difference) in counts.skip_reasons
    verdict = core.judge(0, counts)
    assert verdict.state == core.UNCLEAR and core.UNLISTED_SKIPS in verdict.detail


def test_skip_lines_that_add_up_and_are_all_known_pass():
    log = linux_log(f"SKIPPED [3] tests/a.py:10: {KNOWN_A}", f"SKIPPED [1] tests/b.py:7: {KNOWN_B}", summary="4 skipped, 10 passed in 5.00s")
    counts = core.read_linux_counts(log)
    assert core.UNLISTED_SKIPS not in dict(counts.skip_reasons)
    assert core.judge(0, counts).state == core.PASSED


def test_xfailed_tests_have_no_skip_line_and_are_not_taken_for_a_missing_one():
    log = linux_log(f"SKIPPED [2] tests/a.py:10: {KNOWN_A}", summary="2 skipped, 2 xfailed, 10 passed in 5.00s")
    counts = core.read_linux_counts(log)
    assert counts.skip_reasons == ((KNOWN_A, 2),)
    assert core.judge(0, counts).state == core.PASSED


def test_a_skip_reason_nobody_listed_makes_the_linux_gate_unclear():
    log = linux_log("SKIPPED [2] tests/a.py:3: a reason nobody listed", summary="2 skipped, 10 passed in 5.00s")
    verdict = core.judge(0, core.read_linux_counts(log))
    assert verdict.state == core.UNCLEAR and "a reason nobody listed" in verdict.detail


def test_a_reason_with_colons_and_a_path_is_kept_whole_and_a_long_one_is_cut_at_the_limit():
    odd = "needs /usr/bin/x: not found: C:\\tools"
    log = linux_log(f"SKIPPED [1] tests/a.py:3: {odd}", f"SKIPPED [1] tests/b.py:4: {'x' * 300}", summary="2 skipped, 3 passed in 1.00s")
    counts = core.read_linux_counts(log)
    assert (odd, 1) in counts.skip_reasons
    assert ("x" * core.MAX_REASON_CHARS, 1) in counts.skip_reasons


def test_a_skip_line_without_a_line_number_is_read():
    log = linux_log("SKIPPED [1] tests/a.py: no line here", summary="1 skipped, 3 passed in 1.00s")
    assert core.read_linux_counts(log).skip_reasons == (("no line here", 1),)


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


# ---- Task 2: judging a gate, the table, the last line, the exit code ---------------------------------------------------------------------------------

C = core.Counts


def test_a_timeout_is_failed():
    verdict = core.judge(None, C(100, 0, 0), timed_out=True)  # even a report that looks fine cannot rescue a run that was stopped
    assert verdict.state == core.FAILED and "timed out" in verdict.detail


def test_exit_zero_with_no_report_is_unclear():
    assert core.judge(0, None).state == core.UNCLEAR


def test_exit_one_with_no_report_is_failed():
    verdict = core.judge(1, None)
    assert verdict.state == core.FAILED and "exit code 1" in verdict.detail


def test_failures_with_exit_zero_are_unclear_not_green():
    verdict = core.judge(0, C(10, 2, 0))
    assert verdict.state == core.UNCLEAR and "disagree" in verdict.detail


def test_failures_in_the_report_and_a_failing_exit_are_failed():
    verdict = core.judge(1, C(9051, 2, 49))
    assert verdict.state == core.FAILED and verdict.detail == "2 failed, 9,000 passed, 49 skipped"


def test_a_collection_error_is_failed_not_zero_tests():
    # Review focus 1: pytest could not import a file (exit 2, 0 tests, 1 error). The failure rule comes before the zero-test rule.
    verdict = core.judge(2, core.read_junit(gateskit.JUNIT_COLLECTION_ERROR))
    assert verdict.state == core.FAILED


def test_zero_tests_is_never_a_pass():
    verdict = core.judge(0, core.read_junit(gateskit.JUNIT_NO_TESTS))
    assert verdict.state == core.UNCLEAR and "0 tests" in verdict.detail


def test_all_skipped_is_never_a_pass():
    verdict = core.judge(0, C(5, 0, 5))
    assert verdict.state == core.UNCLEAR and "skipped" in verdict.detail


def test_failing_exit_with_no_failures_in_the_report_is_unclear():
    assert core.judge(1, C(10, 0, 0)).state == core.UNCLEAR  # the tool failed and the report shows nothing wrong: they disagree, so no color is claimed


def test_vitest_success_false_with_no_failures_is_unclear():
    assert core.judge(0, C(10, 0, 0, claims_success=False)).state == core.UNCLEAR
    assert core.judge(0, C(10, 0, 0, claims_success=True)).state == core.PASSED


def test_a_gate_without_counts_passes_on_exit_zero_only():
    assert core.judge(0, None, expects_counts=False).state == core.PASSED
    verdict = core.judge(1, None, expects_counts=False)
    assert verdict.state == core.FAILED and "exit code 1" in verdict.detail


@pytest.mark.parametrize("reason", ["needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it", "no Linux sandbox on this machine", "Docker is not running"])
def test_a_live_skip_that_names_the_switch_or_the_sandbox_is_unclear(reason):
    verdict = core.judge(0, C(10, 0, 1, skip_reasons=((reason, 1),)), live=True)
    assert verdict.state == core.UNCLEAR and reason in verdict.detail


def test_a_live_skip_for_another_reason_is_only_shown():
    assert core.judge(0, C(10, 0, 1, skip_reasons=(("Windows has no execute bit", 1),)), live=True).state == core.PASSED  # a reason the project knows (gates_skips.py) and that is not the switch or the sandbox


def test_the_same_skip_in_the_backend_gate_is_only_shown():
    counts = C(10, 0, 1, skip_reasons=(("needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it", 1),))
    assert core.judge(0, counts).state == core.PASSED


def test_passed_detail_has_thousands_separators_and_skipped_only_when_above_zero():
    assert core.judge(0, C(9439, 0, 48)).detail == "9,391 passed, 48 skipped"
    assert core.judge(0, C(1077, 0, 0)).detail == "1,077 passed"


def result(state=core.PASSED, *, selected=True, partial="", detail="ok", title="web typecheck", gate="typecheck", seconds=35.0, skip_notes=()):
    return core.GateResult(id=gate, title=title, state=state, detail=detail, seconds=seconds, selected=selected, partial=partial, skip_notes=skip_notes)


def test_exit_code_is_0_only_when_every_selected_gate_passed():
    assert core.exit_code_for([result(), result(gate="web", title="web unit tests")]) == 0


def test_exit_code_1_when_any_selected_gate_failed_even_if_another_is_unclear():
    assert core.exit_code_for([result(core.UNCLEAR), result(core.FAILED, gate="web")]) == 1


@pytest.mark.parametrize("state", [core.UNCLEAR, core.NOT_RUN])
def test_exit_code_2_for_unclear_or_not_run_selected_gates(state):
    assert core.exit_code_for([result(), result(state, gate="web")]) == 2


def test_a_gate_outside_the_set_does_not_change_the_exit_code():
    assert core.exit_code_for([result(), result(core.NOT_RUN, selected=False, gate="live")]) == 0


def test_an_empty_set_is_never_a_success():
    assert core.exit_code_for([]) == 2
    assert core.exit_code_for([result(core.NOT_RUN, selected=False)]) == 2


def all_six(**overrides):
    ids = [("typecheck", "web typecheck"), ("web", "web unit tests"), ("backend", "backend tests"), ("browser", "browser (Edge)"), ("linux", "Linux git"), ("live", "live tests")]
    return [result(gate=g, title=t, **overrides) for g, t in ids]


def test_ALL_GATES_appears_only_when_every_gate_ran_and_passed_with_nothing_partial():
    assert core.final_line(all_six(), "65a9a39").startswith("ALL GATES passed on commit 65a9a39.")
    quick = all_six()
    quick[2] = result(partial="real-git tests left out", gate="backend", title="backend tests")
    assert "ALL GATES" not in core.final_line(quick, "65a9a39").replace("NOT ALL GATES", "")  # a partial backend run is not the full check
    no_live = all_six()
    no_live[5] = result(core.NOT_RUN, selected=False, detail="you did not ask for --live", gate="live", title="live tests")
    line = core.final_line(no_live, "65a9a39")
    assert "ALL GATES" not in line.replace("NOT ALL GATES", "") and "NOT ALL GATES" in line and "live tests" in line and "you did not ask for --live" in line


def test_the_last_line_names_what_failed_and_what_did_not_run():
    rows = all_six()
    rows[2] = result(core.FAILED, detail="2 failed", gate="backend", title="backend tests")
    rows[4] = result(core.NOT_RUN, detail="uncommitted changes", gate="linux", title="Linux git")
    line = core.final_line(rows, "65a9a39")
    assert line.startswith("FAILED: backend tests") and "Linux git (not run)" in line
    only_unclear = all_six()
    only_unclear[3] = result(core.UNCLEAR, detail="no readable report", gate="browser", title="browser (Edge)")
    assert core.final_line(only_unclear, "65a9a39").startswith("NOT GREEN: browser (Edge) (unclear")


def test_the_last_line_always_says_what_is_not_part_of_any_mode():
    for rows in (all_six(), [result(core.FAILED)], [result(core.UNCLEAR)]):
        assert "Not part of any mode: npm run e2e:phone" in core.final_line(rows, "abc1234")


def test_the_table_uses_only_ascii_and_capitalises_every_state_but_passed():
    rows = [result(), result(core.FAILED, detail="3 failed: café", gate="web", title="web unit tests"), result(core.UNCLEAR, gate="backend", title="backend tests"),
            result(core.NOT_RUN, gate="linux", title="Linux git", detail="uncommitted changes", seconds=0.0)]
    table = core.render_table(rows)
    table.encode("ascii")
    assert "passed" in table and "FAILED" in table and "UNCLEAR" in table and "NOT RUN" in table
    assert "caf?" in table


def test_the_table_shows_time_partial_and_at_most_three_skip_notes():
    rows = [result(gate="backend", title="backend tests", seconds=401.0, partial="real-git tests left out", skip_notes=("note A", "note B", "note C", "note D"))]
    table = core.render_table(rows)
    assert "6:41" in table and "real-git tests left out" in table
    assert all(f"note {letter}" in table for letter in "ABC") and "note D" not in table


def test_header_line_says_the_linux_gate_reads_only_the_commit_when_the_tree_is_dirty():
    assert core.header_line("65a9a39", 0) == "Gates on commit 65a9a39 (tree clean)"
    dirty = core.header_line("65a9a39", 3)
    assert "3 changed files not committed" in dirty and "Linux git reads only the commit" in dirty
    assert "1 changed file not committed" in core.header_line("65a9a39", 1)


def test_summary_dict_round_trips_through_json():
    import json

    rows = [result(skip_notes=("2 x no docker",)), result(core.NOT_RUN, selected=False, gate="live", title="live tests", detail="you did not ask for --live")]
    summary = core.summary_dict(rows, "65a9a39", 2, 0, "the last line")
    again = json.loads(json.dumps(summary))
    assert again["commit"] == "65a9a39" and again["changed"] == 2 and again["exit_code"] == 0 and again["final_line"] == "the last line"
    assert [g["id"] for g in again["gates"]] == ["typecheck", "live"] and again["gates"][0]["skip_notes"] == ["2 x no docker"] and again["gates"][1]["selected"] is False


def _suite(skipped_attribute: int, *reasons: str, passed: int = 3) -> str:
    cases = "".join(f'<testcase classname="t" name="s{i}"><skipped type="pytest.skip" message="{reason}">x</skipped></testcase>' for i, reason in enumerate(reasons))
    cases += "".join(f'<testcase classname="t" name="p{i}"/>' for i in range(passed))
    return f'<testsuites><testsuite name="pytest" errors="0" failures="0" skipped="{skipped_attribute}" tests="{passed + skipped_attribute}">{cases}</testsuite></testsuites>'


def test_junit_whose_skipped_elements_do_not_add_up_to_its_skipped_count_has_a_bucket_for_the_difference():
    # Review (slice CP close-out): the suite says 3 skipped but only one `skipped` element gives a reason; the other two were never judged, so they must not pass unseen.
    counts = core.read_junit(_suite(3, "no docker here"))
    assert counts.skipped == 3 and counts.skip_reasons == ((core.UNLISTED_SKIPS, 2), ("no docker here", 1))
    more = core.read_junit(_suite(1, "no docker here", "no docker here"))  # more elements than the count says: also a disagreement
    assert more.skip_reasons == (("no docker here", 2), (core.UNLISTED_SKIPS, 1))


def test_junit_whose_skipped_elements_add_up_has_no_bucket():
    counts = core.read_junit(_suite(2, "no docker here", "no docker here"))
    assert counts.skip_reasons == (("no docker here", 2),)


def test_a_gate_whose_report_has_skips_nobody_explained_is_unclear_even_if_every_reason_it_does_give_is_listed():
    counts = core.read_junit(_suite(2, "needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it"))
    verdict = core.judge(0, counts)
    assert verdict.state == core.UNCLEAR and "do not add up" in verdict.detail
