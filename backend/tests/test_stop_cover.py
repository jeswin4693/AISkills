"""Slice BZ (docs/superpowers/specs/2026-12-15-plan-says-what-code-does-design.md): the plan says, for each of its nine "stops and asks" triggers, what CODE does about it.

The table (`process.COVER`) is only worth reading while it is true, so these tests tie it to the code from both sides: every claim that code acts names a test that shows it (and that test must still exist), and the two
"code does not look at this" claims break the moment the code starts to look.
"""

from __future__ import annotations

import re
import typing
from pathlib import Path

import pytest

from skillforge.conductor import process
from skillforge.conductor.actions import Action

BACKEND = Path(__file__).resolve().parents[1]
ACTS = {process.STOPS, process.PARTLY}
STATUSES = {process.STOPS, process.PARTLY, process.NOT_CHECKED, process.CANNOT}
DESTRUCTIVE = "A destructive action is about to happen (delete, overwrite, force)."
CLAIMS = re.compile(r"(?i)\b(safe|safely|secure|secured|guarantee\w*|prevent\w*|protect\w*)\b")


def test_every_stop_trigger_has_a_cover_row_and_no_row_is_left_over():
    assert set(process.COVER) == {text for text, _ in process.STOP_TRIGGERS}


def test_every_status_is_one_of_the_four_words_and_only_the_destructive_trigger_says_the_run_cannot_do_it():
    for text, row in process.COVER.items():
        assert row.run in STATUSES and row.suite in STATUSES, text
        assert row.suite != process.CANNOT, text
        assert (row.run == process.CANNOT) == (text == DESTRUCTIVE), text


def test_a_how_sentence_is_one_plain_line_that_cannot_break_a_table_or_claim_safety():
    for text, row in process.COVER.items():
        for how in (row.run_how, row.suite_how):
            assert how.strip() and len(how) <= 220, (text, how)
            assert not any(c in how for c in "|\n\r`"), (text, how)
            assert not CLAIMS.search(how), (text, how)


def test_a_claim_that_code_acts_names_the_test_that_shows_it_and_a_claim_that_it_does_not_names_none():
    for text, row in process.COVER.items():
        assert bool(row.run_tests) == (row.run in ACTS), (text, "in-app run")
        assert bool(row.suite_tests) == (row.suite in ACTS), (text, "suite")


def test_every_named_test_exists():
    for text, row in process.COVER.items():
        for name in (*row.run_tests, *row.suite_tests):
            path, _, test = name.partition("::")
            assert path.startswith("tests/") and test, (text, name)
            file = BACKEND / path
            assert file.is_file(), f"{name}: there is no file {path}"
            assert re.search(rf"^def {re.escape(test)}\(", file.read_text(encoding="utf-8"), re.M), (
                f"{name}: the test is gone or renamed. The plan's table (process.COVER) says code acts for '{text}' because of it: find the test that shows it now, or change the claim."
            )


@pytest.mark.parametrize("path", ["skillforge/conductor/runner.py", "skillforge/builder/task_runs.py", "skillforge/conductor/actions.py", "skillforge/conductor/loop_check.py"])
def test_the_in_app_run_never_reads_the_phases_or_the_stop_triggers(path):
    source = (BACKEND / path).read_text(encoding="utf-8")
    found = re.findall(r"phases|stop_trigger|STOP_TRIGGERS", source)
    assert not found, (
        f"{path} now mentions {sorted(set(found))}. The plan's table (process.COVER) and its phases note say the in-app run does not walk the phases or act on the stop triggers: "
        "if that changed, change them on purpose."
    )


def test_the_run_has_no_action_that_deletes_a_file():
    kinds = set(typing.get_args(Action.model_fields["action"].annotation))
    assert kinds == {"read_file", "list_folder", "propose_edit", "replace_text", "check_change", "ask", "finish"}, (
        "A new kind of action must be judged against the destructive trigger, which the plan's table says 'cannot happen' in the in-app run."
    )


def test_a_text_the_table_does_not_know_reads_not_checked_and_never_raises():
    rows = process.stop_cover(["Something new.", process.STOP_TRIGGERS[0][0]])
    assert [r["text"] for r in rows] == ["Something new.", process.STOP_TRIGGERS[0][0]]
    assert rows[0]["run"] == rows[0]["suite"] == process.NOT_CHECKED
    assert rows[0]["run_how"] and rows[0]["suite_how"]
    assert rows[1]["run"] == process.STOPS
    assert process.stop_cover([]) == []


@pytest.mark.parametrize("tier", [0, 1, 2, 3])
def test_the_cover_of_a_tier_has_one_row_for_each_of_its_triggers(tier):
    triggers = process.stop_triggers_for(tier)
    rows = process.stop_cover(triggers)
    assert [r["text"] for r in rows] == triggers
    assert all(set(r) == {"text", "run", "run_how", "suite", "suite_how"} for r in rows)


def test_the_phases_note_says_where_the_phases_are_walked_and_where_they_are_not():
    note = process.PHASES_NOTE
    assert "Claude Code suite" in note and "in-app run does not walk them" in note


# ---- found by the independent review of the slice: a sentence in the table that said more (or less) than the code does -------------------------------------------------------------------------


def _cover(starts_with: str) -> process.Cover:
    return next(c for t, c in process.COVER.items() if t.startswith(starts_with))


def test_the_suite_guard_sentences_name_every_condition_they_depend_on():
    """The guard lets everything through until the agent has made the task folder (the entry skill's first step), and there is ONE switch, the hook: a plan with phases to approve gets the recorder with it."""
    for start in ("An action would touch a file", "Any phase of a tier 3"):
        how = _cover(start).suite_how
        assert "hook turned on" in how and "task folder" in how, how
    phase = _cover("Any phase of a tier 3").suite_how
    assert "approval hook" not in phase and "last phase" in phase, phase  # nothing waits behind the last phase's end


def test_the_budget_script_in_a_suite_is_not_called_a_guard():
    """A script that exits 2 at 80% is only read if the agent runs it and tells it what it used: nothing runs it and nothing stops a tool."""
    c = _cover("The reading budget")
    assert c.suite == process.NOT_CHECKED and c.suite_tests == () and "Nothing runs it" in c.suite_how, c


def test_the_destructive_row_says_what_a_run_can_still_propose():
    how = _cover("A destructive action").run_how
    assert "propose" in how and "person applies" in how, how


def test_a_how_sentence_says_which_settings_it_depends_on():
    assert "checks on" in _cover("A new dependency").run_how
    assert "test command" in _cover("The same test fails twice").run_how
