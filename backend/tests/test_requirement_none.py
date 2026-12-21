"""Slice CN, task 1: ONE definition of "none" for the checklist (docs/superpowers/specs/2026-12-21-cleanup-after-cm-design.md).

Slice CM taught the person's own change a wide test (`is_none_word`: seven words, capitals and a closing full stop ignored). The checklist's own test was left narrower (three exact words,
no full stop), so a MODEL that answers the outputs `None.` passed completeness and a 14-character `not applicable` counted as an acceptance criterion. The checklist is code, and it must
judge the model's reading with the same rule as the person's change.

Tests named `control` pass before the fix on purpose: they hold what must NOT change (a real entry that only STARTS with a none word, the none a person may give for inputs and constraints).
"""

from __future__ import annotations

import pytest
from test_builder import FULL, make  # noqa: F401  (make is a pytest fixture)
from test_skill_build import draft, round_two, slot
from test_skill_requirements import WORDS, extraction, full_spec

from skillforge.build.pipeline import understand_round
from skillforge.build.requirements import CHANGE_RULES, SLOTS, check_completeness, verify_extraction
from skillforge.providers import MockProvider

# every way a person or a model writes "nothing" that the old three-word test did not know
NONE_SPELLINGS_NEW = [["None."], ["nil", "no"], ["not applicable"], ["none", "None."], ["  None.  "], ["N/A."], ["No"], ["not applicable", "nil"]]
# the ones the old test already knew (capitals ignored): they must stay missing
NONE_SPELLINGS_OLD = [["none"], ["NONE"], ["N/A"], ["nothing"], ["Nothing", "none"]]

# an entry that only STARTS with a none word says something, so it is a real entry
STARTS_WITH_NONE = ["none of the files are changed", "None, there are none.", "No file is written to disk"]


# ---- the outputs ---------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("outputs", NONE_SPELLINGS_NEW, ids=repr)
def test_outputs_that_are_only_none_words_are_missing_in_every_spelling(outputs):
    done = check_completeness(full_spec(outputs=outputs))
    assert done.missing == ["outputs"] and not done.complete


@pytest.mark.parametrize("outputs", NONE_SPELLINGS_OLD, ids=repr)
def test_control_outputs_in_the_spellings_the_old_test_knew_are_still_missing(outputs):
    assert check_completeness(full_spec(outputs=outputs)).missing == ["outputs"]


@pytest.mark.parametrize("entry", STARTS_WITH_NONE)
def test_control_an_output_that_only_starts_with_a_none_word_is_a_real_output(entry):
    assert check_completeness(full_spec(outputs=[entry])).complete


def test_control_one_real_output_beside_a_none_is_enough():
    assert check_completeness(full_spec(outputs=["none", "a report of duplicate groups"])).complete


# ---- the acceptance criteria ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("criteria", [["not applicable"], ["Not applicable."], ["not applicable", "Not applicable."], ["  NOT APPLICABLE  "]], ids=repr)
def test_acceptance_criteria_that_are_only_none_words_do_not_count_even_when_they_are_long(criteria):
    assert all(len(c.strip()) >= 10 for c in criteria)  # the point: length alone used to let "not applicable" through
    done = check_completeness(full_spec(acceptance_criteria=criteria))
    assert done.missing == ["acceptance_criteria"] and not done.complete


def test_a_none_beside_one_real_criterion_leaves_the_criterion_counting():
    assert check_completeness(full_spec(acceptance_criteria=["not applicable", "every duplicate pair is listed with its file and line"])).complete


@pytest.mark.parametrize("criterion", ["none of the files are changed on disk", "None, there are none.", "No file is written to disk"])
def test_control_a_criterion_that_only_starts_with_a_none_word_still_counts(criterion):
    assert check_completeness(full_spec(acceptance_criteria=[criterion])).complete


@pytest.mark.parametrize("short", ["none", "n/a", "nothing", "works"])
def test_control_a_criterion_under_ten_characters_still_does_not_count(short):
    assert check_completeness(full_spec(acceptance_criteria=[short])).missing == ["acceptance_criteria"]


# ---- the two items where "none" is an answer -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("answer", [["none"], ["None."], ["N/A"], ["nothing"], ["not applicable"]], ids=repr)
@pytest.mark.parametrize("name", ["inputs", "constraints"])
def test_control_none_stays_a_complete_answer_for_inputs_and_constraints(name, answer):
    assert check_completeness(full_spec(**{name: answer})).complete


def test_control_a_normal_spec_stays_complete():
    done = check_completeness(full_spec())
    assert done.complete and done.score == "6/6"


@pytest.mark.parametrize("name", [s for s in SLOTS if s not in ("outputs", "acceptance_criteria")])
def test_control_no_other_item_is_judged_by_the_none_rule(name):
    """Only the outputs and the criteria changed: an empty goal, inputs, constraints or failure behaviour is still missing for the old reason."""
    empty = "" if name in ("goal", "failure_behavior") else []
    assert check_completeness(full_spec(**{name: empty})).missing == [name]


# ---- a MODEL that answers "None." is asked again ------------------------------------------------------------------------------------------------


def test_a_reading_with_none_as_the_outputs_is_verified_but_the_checklist_names_the_outputs():
    """The quote is the person's own words, so `verify_extraction` keeps the item; the CHECKLIST is what must refuse it (the model never judges completeness)."""
    spec, notes = verify_extraction(extraction(outputs=slot(["None."], "suggests safe refactors")), WORDS, rounds=1)
    assert spec.outputs == ["None."] and notes == []  # kept: its quote is real
    assert check_completeness(spec).missing == ["outputs"]


@pytest.mark.parametrize("outputs", [["None."], ["nil", "no"], ["not applicable"]], ids=repr)
def test_a_round_whose_reading_says_none_for_the_outputs_asks_about_the_outputs(outputs):
    mock = MockProvider([extraction(outputs=slot(outputs, "suggests safe refactors"))])
    r = understand_round(mock, WORDS, 1, 3)
    assert r.state == "questions"
    assert [q.slot for q in r.questions] == ["outputs"]


def test_control_the_same_round_with_a_real_output_is_complete():
    r = understand_round(MockProvider([extraction()]), WORDS, 1, 3)
    assert r.state == "complete" and r.questions == []


def test_a_round_whose_reading_calls_the_only_criterion_not_applicable_asks_about_the_criteria():
    ext = extraction(acceptance_criteria=slot(["not applicable"], "every duplicate pair is listed with its file and line"))
    r = understand_round(MockProvider([ext]), WORDS, 1, 3)
    assert r.state == "questions"
    assert [q.slot for q in r.questions] == ["acceptance_criteria"]


def test_a_session_whose_first_reading_says_none_for_the_outputs_ends_up_asking_about_them(make):
    """End to end over HTTP: the person's words say everything, the model's reading says the outputs are `None.`, and the session asks about the outputs instead of waiting for approval."""
    wrong = round_two().model_copy(update=dict(outputs=slot(["None."], "suggests safe refactors")))
    env = make([wrong, round_two(), draft()])
    sid = env.start(FULL)["id"]

    asked = env.get(sid)
    assert asked["status"] == "awaiting_answers"
    assert [q["slot"] for q in asked["questions"]] == ["outputs"]

    answered = env.post(sid, "answers", answers={"outputs": "A list of safe refactor suggestions."})
    assert answered.status_code == 200, answered.text
    after = env.get(sid)
    assert after["status"] == "awaiting_approval" and after["questions"] == []
    assert after["spec"]["outputs"] != ["None."]


def test_control_a_session_whose_reading_has_real_outputs_goes_straight_to_approval(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    assert env.get(sid)["status"] == "awaiting_approval"


# ---- the wording of the refusal ------------------------------------------------------------------------------------------------------------------


def test_the_refusal_for_the_outputs_does_not_say_skill_because_an_agent_gets_it_too():
    rule = CHANGE_RULES["outputs"]
    assert "skill" not in rule.lower()
    assert '"none"' in rule and "produce" in rule.lower()


def test_control_every_item_still_has_a_refusal_sentence():
    assert set(CHANGE_RULES) == set(SLOTS)
    assert all(isinstance(rule, str) and rule.strip() for rule in CHANGE_RULES.values())
