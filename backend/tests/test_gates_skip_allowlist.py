"""Slice CP: a skip for a reason the project does not know makes a gate "unclear" (docs/run-every-gate.md, "Skips").

Before this slice the gates tool printed skip reasons but a NEW unexplained skip (a missing tool, a broken import, a forgotten fixture) still left a gate "passed". `scripts/gates_skips.py` holds the one
list of reasons the project knows, each with a short why; `gates_core.judge` says "unclear" when a skipped test gives a reason outside it. Only fakes here: no gate is run.
"""

from __future__ import annotations

import gateskit
import pytest

core = gateskit.load("gates_core")
skips = gateskit.load("gates_skips")
gates = gateskit.load("gates")

KNOWN = "Windows has no execute bit"
UNKNOWN = "node is not installed here"


def counts_of(reasons, passed=10):
    return core.read_junit(gateskit.junit_with_skips(list(reasons), passed=passed))


# ---- the list --------------------------------------------------------------------------------------------------------------------------------------


def test_every_skip_reason_of_the_last_real_backend_run_is_known():
    reasons = [reason for reason, _ in gateskit.REAL_BACKEND_SKIP_REASONS]
    assert len(reasons) == 16
    assert skips.unknown(gateskit.REAL_BACKEND_SKIP_REASONS) == []


@pytest.mark.parametrize("reason", [
    "node is not installed here", "git is not on this machine", "git-lfs is not installed on this machine, so there is no trusted LFS filter to test",
    "pre-pull the image first: docker pull python:3.13-slim", "no java grammar here: could not get the grammar (URLError: no network)", "grammar pack not installed",
    "this git does not take GIT_DIR from the environment here: a pass would prove nothing", "unconditional skip", "no reason given", "could not import 'yaml': No module named 'yaml'",
    "needs the internet", "Windows has no execute bit, and more",  # not the whole sentence a test gives
    "a Windows has no execute bit",  # a sentence that only CONTAINS a known one is not it
])
def test_a_missing_tool_a_broken_import_or_a_forgotten_reason_is_not_on_the_list(reason):
    assert skips.unknown([(reason, 1)]) == [(reason, 1)]


def test_unknown_gives_back_only_the_unknown_ones_with_their_counts_most_common_first():
    found = skips.unknown([(KNOWN, 9), ("b new", 2), (UNKNOWN, 5), ("a new", 2)])
    assert found == [(UNKNOWN, 5), ("a new", 2), ("b new", 2)]


def test_every_entry_has_a_pattern_that_works_a_sample_it_matches_and_a_short_why():
    assert skips.KNOWN_SKIPS
    patterns = [entry.pattern for entry in skips.KNOWN_SKIPS]
    assert len(set(patterns)) == len(patterns), "the same pattern is listed twice"
    for entry in skips.KNOWN_SKIPS:
        assert entry.why.strip() and entry.why.endswith(".") and len(entry.why) <= 200, entry.pattern
        assert skips.is_known(entry.sample, entry.gates[0] if entry.gates else ""), (entry.pattern, entry.sample)  # every entry carries one real sentence it must match: a pattern that matches nothing is caught


def test_an_entry_must_match_the_whole_reason():
    assert skips.is_known(KNOWN) and not skips.is_known("a " + KNOWN) and not skips.is_known(KNOWN + " here")


def test_the_link_wordings_of_this_repository_are_one_family_and_need_the_word_link_or_junction():
    for words in ("this account cannot create symbolic links", "this computer cannot make a folder link", "this machine cannot make a folder link or junction (the rest was checked)",
                  "this file system cannot make a hard link", "this machine will not make a symbolic link", "this account may create neither a symbolic link nor a junction",
                  "this machine can make neither a symbolic link nor a junction", "this account cannot create a junction", "this system will not make a hard link", "no junction on this system"):
        assert skips.is_known(words), words
    assert not skips.is_known("this account cannot make a coffee")


def test_the_reason_the_grammar_tests_give_is_not_on_the_list_on_purpose():
    # Decision of slice CP: a grammar the tests need but could not load (no internet on a fresh machine) hides about 18 language tests, so the gate says "unclear", not "passed".
    import grammarkit

    assert not skips.is_known(grammarkit.explain("java", "could not get the grammar (URLError: no network)"))


# ---- reading the report keeps EVERY reason (the table used to show five and hide the rest) -----------------------------------------------------------------


def test_a_report_with_more_than_five_reasons_keeps_every_one():
    reasons = [(f"reason {i}", 1 + i) for i in range(12)]
    counts = counts_of(reasons)
    assert len(counts.skip_reasons) == 12 and counts.skip_reasons[0] == ("reason 11", 12)
    assert counts.skipped == sum(n for _, n in reasons)


def test_a_new_reason_with_one_test_is_not_lost_behind_five_common_known_ones():
    # The trap the old cap of five set: six known reasons with many tests each, and one new reason with a single test.
    known = [(reason, 40 - i) for i, (reason, _) in enumerate(gateskit.REAL_BACKEND_SKIP_REASONS[:6])]
    verdict = core.judge(0, counts_of(known + [(UNKNOWN, 1)]))
    assert verdict.state == core.UNCLEAR and UNKNOWN in verdict.detail


def test_more_than_the_bound_of_different_reasons_is_folded_into_one_unknown_bucket(monkeypatch):
    monkeypatch.setattr(core, "MAX_SKIP_REASONS", 3)
    counts = counts_of([(KNOWN, 5), ("r1", 4), ("r2", 3), ("r3", 2), ("r4", 1)])
    assert len(counts.skip_reasons) == 4 and counts.skip_reasons[-1] == (core.OTHER_SKIP_REASONS, 3)  # the three most common stay; the other two (2 + 1 tests) are one bucket
    assert core.OTHER_SKIP_REASONS in [reason for reason, _ in skips.unknown(counts.skip_reasons)]  # the bucket is never a known reason


# ---- the verdict -----------------------------------------------------------------------------------------------------------------------------------


def test_known_reasons_only_still_pass_and_show_the_numbers():
    verdict = core.judge(0, counts_of(gateskit.REAL_BACKEND_SKIP_REASONS, passed=100))
    assert verdict.state == core.PASSED and verdict.detail == "100 passed, 51 skipped"


def test_a_skip_for_an_unknown_reason_makes_the_gate_unclear_and_names_the_reason_and_the_count():
    verdict = core.judge(0, counts_of([(KNOWN, 3), (UNKNOWN, 7)]))
    assert verdict.state == core.UNCLEAR
    assert UNKNOWN in verdict.detail and "7 " in verdict.detail and "gates_skips.py" in verdict.detail


def test_several_unknown_reasons_name_the_most_common_one_and_say_how_many_more():
    verdict = core.judge(0, counts_of([("first new", 4), ("second new", 2), ("third new", 1)]))
    assert verdict.state == core.UNCLEAR and "first new" in verdict.detail and "2 other" in verdict.detail and "second new" not in verdict.detail


def test_a_failure_is_still_a_failure_before_any_skip_is_looked_at():
    counts = core.Counts(total=12, failed=1, skipped=1, skip_reasons=((UNKNOWN, 1),))
    assert core.judge(1, counts).state == core.FAILED


def test_the_live_rule_still_speaks_first_for_a_known_reason_of_the_live_gate():
    switch = "needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it"
    assert skips.is_known(switch)  # known for the backend run...
    verdict = core.judge(0, counts_of([(switch, 2)]), live=True)
    assert verdict.state == core.UNCLEAR and "did not run live" in verdict.detail  # ...but a live run that skipped for it did not run what it is for


def test_a_report_with_no_reasons_to_read_is_not_judged_by_the_list():
    # vitest and the Linux summary line give no reasons: they are not "unknown", they are not read (the limit is in docs/run-every-gate.md).
    assert core.judge(0, core.Counts(total=10, failed=0, skipped=3)).state == core.PASSED


# ---- through the gate, with a fake runner ------------------------------------------------------------------------------------------------------------------


def test_the_backend_gate_is_unclear_for_a_new_skip_and_the_run_exits_with_2(tmp_path):
    import test_gates_cli as cli

    report = gateskit.junit_with_skips([(KNOWN, 2), (UNKNOWN, 1)])
    results, _, _ = cli.run_all(tmp_path, cli.FakeRunner(backend__tests_log=cli.with_report("--junitxml=", report)))
    backend = next(r for r in results if r.id == "backend")
    assert backend.state == core.UNCLEAR and UNKNOWN in backend.detail
    assert list(backend.skip_notes) == [f"2 x {KNOWN}", f"1 x {UNKNOWN}"]  # the notes show every reason, not five
    assert core.exit_code_for(results) == 2
    assert "NOT GREEN: backend tests (unclear" in core.final_line(results, cli.COMMIT)


def test_the_live_gate_is_unclear_for_a_new_skip_too(tmp_path):
    import test_gates_cli as cli

    results, _, _ = cli.run_all(tmp_path, cli.FakeRunner(live__tests_log=cli.with_report("--junitxml=", gateskit.junit_with_skips([(UNKNOWN, 1)]))))
    live = next(r for r in results if r.id == "live")
    assert live.state == core.UNCLEAR and UNKNOWN in live.detail


def test_the_real_run_of_2026_12_21_passes_through_the_gate(tmp_path):
    import test_gates_cli as cli

    report = gateskit.junit_with_skips(list(gateskit.REAL_BACKEND_SKIP_REASONS), passed=200)
    results, _, _ = cli.run_all(tmp_path, cli.FakeRunner(backend__tests_log=cli.with_report("--junitxml=", report)))
    backend = next(r for r in results if r.id == "backend")
    assert backend.state == core.PASSED and len(backend.skip_notes) == 16


# ---- the Linux gate: a gate whose machine is built without a program on purpose (slice CP close-out, task 2) ---------------------------------------------------

LINUX_ONLY = ("node is not installed here", "git-lfs is not installed on this machine, so there is no trusted LFS filter to test")


def test_every_skip_reason_of_the_real_linux_run_is_known_to_the_linux_gate():
    assert len(gateskit.REAL_LINUX_SKIP_REASONS) == 15 and sum(number for _, number in gateskit.REAL_LINUX_SKIP_REASONS) == 130
    assert skips.unknown(gateskit.REAL_LINUX_SKIP_REASONS, "linux") == []


def test_the_two_programs_the_linux_image_leaves_out_are_unknown_to_every_other_gate():
    for gate in ("", "backend", "live", "web", "browser", "typecheck"):
        assert [reason for reason, _ in skips.unknown([(r, 1) for r in LINUX_ONLY], gate)] == sorted(LINUX_ONLY), gate
    assert skips.unknown([(r, 1) for r in LINUX_ONLY], "linux") == []


def test_the_real_linux_reasons_pass_the_linux_gate_and_the_same_node_skip_is_unclear_in_the_backend_gate():
    lines = [f"SKIPPED [{number}] tests/x.py:1: {reason}" for reason, number in gateskit.REAL_LINUX_SKIP_REASONS]
    log = "Linux tests of commit 65a9a39 on image : pytest -n 6\n=== short test summary info ===\n" + "\n".join(lines) + "\n130 skipped, 10631 passed in 288.75s (0:04:48)\n"
    counts = core.read_linux_counts(log)
    assert core.UNLISTED_SKIPS not in dict(counts.skip_reasons)
    assert core.judge(0, counts, gate="linux").state == core.PASSED
    assert core.judge(0, counts).state == core.UNCLEAR  # no gate named: the strict list
    backend = core.judge(0, counts_of([("node is not installed here", 2)]), gate="backend")
    assert backend.state == core.UNCLEAR and "node is not installed here" in backend.detail


def test_the_gate_names_itself_when_it_judges(tmp_path):
    import test_gates_cli as cli

    log = "Linux tests of commit 65a9a39 on image : pytest -n 6\n=== short test summary info ===\nSKIPPED [2] tests/a.py:3: node is not installed here\n2 skipped, 23 passed in 2.08s\n"
    linux = next(r for r in cli.run_all(tmp_path, cli.FakeRunner(linux__tests_log=cli.plain(text=log)))[0] if r.id == "linux")
    assert linux.state == core.PASSED
    report = gateskit.junit_with_skips([("node is not installed here", 2)], passed=10)
    backend = next(r for r in cli.run_all(tmp_path / "b", cli.FakeRunner(backend__tests_log=cli.with_report("--junitxml=", report)))[0] if r.id == "backend")
    assert backend.state == core.UNCLEAR


def test_the_real_call_that_exists_on_windows_only_is_a_fact_about_the_operating_system():
    assert skips.is_known("the real call exists on Windows only") and skips.is_known("the real call exists on Windows only", "backend")
