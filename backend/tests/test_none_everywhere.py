"""Slice CO, items B2 and B3: ONE definition of "none" everywhere, and the outputs question says "none" is not an answer (docs/superpowers/specs/2026-12-21-cleanup-after-cn-design.md).

Slice CN gave the checklist and the person's change one test, `requirements.is_none_word`. Two older lists were left behind:

- B2: `architect.criteria_ids` dropped only the exact word `none` before the architect model saw the criteria, and `quality.is_none_like` had a set of its own. After: both follow
  `is_none_word` (so `None.`, `N/A`, `not applicable`, `nil` go too), and `is_none_like` adds only the two phrases it alone knows (`no constraints`, `none stated`).
- B3: `NONE_WORDS` also knows `N.A.` and `n / a`, and the question about the outputs says that "none" is not an answer to it (a skill has to produce something).

Tests named `control` pass before the change on purpose: they hold what must not change (a real entry that only STARTS with a none word, the none a person may give for inputs and constraints).
"""

from __future__ import annotations

import json

import pytest
from test_builder import FULL, make  # noqa: F401  (make is a pytest fixture)
from test_quality import SPEC, sdm_of
from test_requirement_change import WORDS, make_spec
from test_requirement_change_api import change, stored
from test_skill_build import NOW, draft, round_two, slot
from test_skill_requirements import extraction, full_spec
from test_skill_requirements import WORDS as SKILL_WORDS

from skillforge.build import requirements as req
from skillforge.build.architect import criteria_ids, design
from skillforge.build.pipeline import BuildError, _assemble, understand_round
from skillforge.build.quality import is_none_like, requirement_lines
from skillforge.build.requirements import NONE_WORDS, QUESTIONS, check_completeness, is_none_word, label_answer, settle_none_answers
from skillforge.build.models import RequirementSpec
from skillforge.providers import MockProvider

REAL = "every duplicate pair is listed with its file and line"
SECOND_REAL = "a pair is never listed twice"

# every way of writing "nothing" that the old architect test (the exact word `none`) did not know, and the old `is_none_like` set did not know
NEW_SPELLINGS = ["None.", "N/A", "not applicable", "Not applicable.", "nil", "NONE!", "no", "nothing", "  None  ", "na"]
# the two phrases only `is_none_like` knows: a person writes them for the constraints or the error handling, never as the outputs of a skill
OWN_PHRASES = ["no constraints", "none stated"]
# an entry that only STARTS with a none word, or says something about one, is a real entry
REAL_STARTS_WITH_NONE = ["none of the files", "no connection to the file server", "None, there are none.", "none, except the cache", "not applicable to Windows", "no constraints on size"]


def criteria_in_the_design_prompt(spec: RequirementSpec) -> dict:
    """What the architect model is told: the `acceptance_criteria` of the requirement it receives, read from the prompt the provider really got."""
    mock = MockProvider([draft()])
    design(mock, spec)
    prompt = mock.calls[0]["prompt"]
    inner = prompt.split("<requirement>\n", 1)[1].split("\n</requirement>", 1)[0]
    return json.loads(inner)["acceptance_criteria"]


# ---- B2: the architect drops every criterion that is a none word ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("none", NEW_SPELLINGS, ids=repr)
def test_the_architect_prompt_holds_no_criterion_that_is_a_none_word_and_the_real_one_stays(none):
    """Fails today for every spelling but the exact `none`: the architect would be told `None.` or `N/A` is a criterion and asked to write a test for it."""
    spec = full_spec(acceptance_criteria=[none, REAL])
    assert criteria_in_the_design_prompt(spec) == {"AC1": REAL}


def test_the_ids_of_the_criteria_the_architect_sees_have_no_gap_where_a_none_was_left_out():
    spec = full_spec(acceptance_criteria=["None.", REAL, "N/A", SECOND_REAL, "nil"])
    assert criteria_in_the_design_prompt(spec) == {"AC1": REAL, "AC2": SECOND_REAL}


@pytest.mark.parametrize("none", NEW_SPELLINGS, ids=repr)
def test_criteria_ids_leaves_out_every_none_word(none):
    assert criteria_ids(full_spec(acceptance_criteria=[REAL, none])) == {"AC1": REAL}


def test_criteria_ids_of_only_none_words_is_empty():
    assert criteria_ids(full_spec(acceptance_criteria=["None.", "N/A", "not applicable"])) == {}


@pytest.mark.parametrize("criterion", REAL_STARTS_WITH_NONE)
def test_control_a_criterion_that_only_starts_with_a_none_word_is_still_a_criterion_for_the_architect(criterion):
    assert criteria_ids(full_spec(acceptance_criteria=[criterion])) == {"AC1": criterion}
    assert criteria_in_the_design_prompt(full_spec(acceptance_criteria=[criterion])) == {"AC1": criterion}


def test_control_a_spec_with_ordinary_criteria_is_numbered_as_before():
    assert criteria_ids(full_spec(acceptance_criteria=[REAL, SECOND_REAL])) == {"AC1": REAL, "AC2": SECOND_REAL}


def test_control_blank_entries_are_still_left_out_of_the_criteria():
    assert criteria_ids(full_spec(acceptance_criteria=["", "   ", REAL])) == {"AC1": REAL}


def test_the_built_definition_numbers_the_criteria_the_same_way_the_architect_was_told():
    """`_assemble` (the pipeline) and the architect prompt must agree on which criterion is AC1, or a test would cover the wrong one."""
    spec = full_spec(acceptance_criteria=["nil", REAL])
    sdm = _assemble(draft(), spec, MockProvider([]), NOW)
    assert sdm.acceptance_criteria == {"AC1": REAL} == criteria_in_the_design_prompt(spec)


# ---- B2: is_none_like is is_none_word plus its own two phrases ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("word", sorted(NONE_WORDS))
def test_every_word_of_none_words_is_none_like(word):
    """The drift guard: a word added to `NONE_WORDS` (the checklist's list) must never be left out of `is_none_like`. Fails today for `nil`."""
    assert is_none_like(word), f"{word!r} is in NONE_WORDS but is_none_like does not know it"


def test_is_none_like_is_true_whenever_is_none_word_is_true_in_every_spelling():
    """The rule itself, not a list of examples: every none word, with capitals, spaces and a closing mark the checklist ignores (` .,!;:`), is none-like too."""
    wrong = []
    for word in sorted(NONE_WORDS):
        for form in (word, word.upper(), word.title(), f"  {word}  ", f"{word}.", f"{word}!", f"{word},", f"{word};", f"{word}:", f"{word.upper()}!", f" {word} . "):
            if is_none_word(form) and not is_none_like(form):
                wrong.append(form)
    assert not wrong, f"is_none_word says none but is_none_like does not: {wrong}"


@pytest.mark.parametrize("text", ["None.", "N/A", "not applicable", "nil", "NONE!", "  Nothing  ", "no", "na", "N.A."])
def test_is_none_like_is_true_for_the_none_words_in_their_usual_spellings(text):
    """Fails today for `nil`, `NONE!` and `N.A.`."""
    assert is_none_like(text)


@pytest.mark.parametrize("text", ["no constraints", "none stated", "No constraints.", "None stated.", "NONE STATED!", "no   constraints", "  No Constraints  ", "none stated,"])
def test_is_none_like_still_knows_its_two_own_phrases_with_the_same_ignoring_of_case_spacing_and_closing_marks(text):
    """Fails today only where a closing mark other than a full stop is used (`!`, `,`)."""
    assert is_none_like(text)


@pytest.mark.parametrize("text", REAL_STARTS_WITH_NONE + ["", "   ", "...", "none of them", "a nil value is returned"])
def test_is_none_like_is_false_for_a_real_sentence_and_for_nothing_at_all(text):
    assert not is_none_like(text)


def test_the_two_own_phrases_are_not_none_words_of_the_checklist():
    """`no constraints` is an answer to the question about the constraints, but as the outputs of a skill it says something odd, so the checklist's list does not hold it: the extra phrases stay in `is_none_like` only."""
    assert not is_none_word("no constraints") and not is_none_word("none stated")
    assert is_none_like("no constraints") and is_none_like("none stated")


def test_the_lines_carried_into_skill_md_leave_out_every_none_like_entry():
    """`requirement_lines` is where `is_none_like` is used: a `nil` constraint or a `NONE!` failure behaviour must not become a rule or a failure line."""
    spec = SPEC.model_copy(update=dict(constraints=["nil", "NONE!", "not applicable", "Keep it fast"], failure_behavior="nil"))
    sdm = sdm_of(does_not=["nil"], error_handling=["N/A", "Say so."]).model_copy(update=dict(acceptance_criteria={"AC1": "nil", "AC2": REAL}))
    lines = requirement_lines(sdm, spec)
    assert lines.rules == ["Keep it fast"]
    assert lines.done_when == ["Every duplicate pair is listed with its file and line"]
    assert lines.donts == []
    assert lines.failure == ["Say so."]


# ---- B3: more ways to write "none" -------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["N.A.", "n / a", "  N.A  ", "n.a", "N.A", "N / A", "N  /  A", "n / a.", "N.A.,"])
def test_is_none_word_knows_n_dot_a_and_n_slash_a_with_spaces(text):
    """Fails today for all of them (only `n/a` without spaces was a none word)."""
    assert is_none_word(text)


@pytest.mark.parametrize("text", ["n.a. report", "n / a report", "n.a.b", "N.A.T.O.", "na report", "n/a values are skipped", "a n.a."])
def test_a_text_that_only_starts_with_one_of_the_new_spellings_is_not_a_none_word(text):
    assert not is_none_word(text)


@pytest.mark.parametrize("outputs", [["N.A."], ["n / a"], ["N.A.", "n / a"], ["  N.A  "], ["N.A.", "nil"]], ids=repr)
def test_outputs_that_are_only_the_new_spellings_are_missing(outputs):
    done = check_completeness(full_spec(outputs=outputs))
    assert done.missing == ["outputs"] and not done.complete


def test_control_one_real_output_beside_an_n_dot_a_is_enough():
    assert check_completeness(full_spec(outputs=["N.A.", "a report of duplicate groups"])).complete


@pytest.mark.parametrize("name", ["inputs", "constraints"])
@pytest.mark.parametrize("answer", [["N.A."], ["n / a"]], ids=repr)
def test_control_the_new_spellings_stay_a_complete_answer_for_inputs_and_constraints(name, answer):
    assert check_completeness(full_spec(**{name: answer})).complete


@pytest.mark.parametrize("slot_name", ["inputs", "constraints"])
@pytest.mark.parametrize("typed", ["N.A.", "n / a"])
def test_a_none_answer_to_the_question_about_inputs_or_constraints_is_recorded_as_none_by_code_in_the_new_spellings(slot_name, typed):
    """`settle_none_answers` judges the answer with `is_none_word`, so it follows the new spellings. Fails today: the answer is left to the model's reading."""
    spec = RequirementSpec()
    notes =settle_none_answers(spec, f"{SKILL_WORDS}\n{label_answer(slot_name, typed)}")
    assert getattr(spec, slot_name) == ["none"] and spec.quotes[slot_name] == typed
    assert len(notes) == 1 and slot_name in notes[0]


@pytest.mark.parametrize("outputs", [["N.A."], ["n / a"]], ids=repr)
def test_a_round_whose_reading_says_n_dot_a_for_the_outputs_asks_about_the_outputs(outputs):
    mock = MockProvider([extraction(outputs=slot(outputs, "suggests safe refactors"))])
    r = understand_round(mock, SKILL_WORDS, 1, 3)
    assert r.state == "questions"
    assert [q.slot for q in r.questions] == ["outputs"]


# ---- B3: a change that says "none" in the new spellings ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("typed", ["N.A.", "n / a", "N.A.\nn / a"])
def test_a_change_of_the_outputs_to_a_new_spelling_of_none_is_refused_in_words(typed):
    with pytest.raises(BuildError, match="needs a real answer"):
        req.apply_change(make_spec(), WORDS, "outputs", typed)


@pytest.mark.parametrize("typed", ["N.A.", "n / a"])
def test_a_change_of_the_goal_to_a_new_spelling_of_none_is_refused_as_a_none_not_only_as_too_short(typed):
    """Today it is refused only because four characters are too short; the reading must call it a none first (`read_change` raises before the checklist is asked), as it does for `none`."""
    with pytest.raises(BuildError, match="needs a real answer"):
        req.apply_change(make_spec(), WORDS, "goal", typed)


@pytest.mark.parametrize("slot_name", ["inputs", "constraints"])
@pytest.mark.parametrize("typed", ["N.A.", "n / a"])
def test_a_change_of_the_inputs_or_the_constraints_to_a_new_spelling_of_none_is_recorded_as_none_and_is_its_own_quote(slot_name, typed):
    new_spec, new_words, _ = req.apply_change(make_spec(), WORDS, slot_name, typed)
    assert getattr(new_spec, slot_name) == ["none"] and new_spec.quotes[slot_name] == typed
    assert new_words.endswith(f"\n[change to {slot_name}] {typed}")


@pytest.mark.parametrize("typed", ["N.A.", "n / a"])
def test_the_change_route_refuses_the_new_spellings_of_none_for_the_outputs_and_saves_nothing(make, typed):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    before = stored(env, sid)
    refused = change(env, sid, "outputs", typed)
    assert refused.status_code == 400 and "needs a real answer" in refused.json()["detail"]
    assert stored(env, sid) == before and env.get(sid)["edited"] == []


# ---- B3: the question about the outputs says that none is not an answer ----------------------------------------------------------------------------


def says_none_is_not_an_answer(text: str) -> bool:
    """The sentence of the design, whatever quote marks it uses around the word: `A skill has to produce something, so "none" is not an answer to this question.`"""
    plain = text.lower()
    for mark in "\"'\u201c\u201d\u2018\u2019":
        plain = plain.replace(mark, "")
    return "has to produce something" in plain and "none is not an answer" in plain


def test_the_outputs_question_says_a_skill_has_to_produce_something_so_none_is_not_an_answer():
    """Fails today: the question is one sentence that never mentions none."""
    text = QUESTIONS["outputs"]
    assert says_none_is_not_an_answer(text), f"the outputs question does not say none is not an answer: {text}"


def test_the_outputs_question_keeps_its_own_sentence_and_its_examples():
    text = QUESTIONS["outputs"]
    assert text.startswith("What should the skill produce or do (for example a report, a list of changes, a decision)?")


@pytest.mark.parametrize("name", ["inputs", "constraints"])
def test_control_the_two_questions_that_accept_none_still_invite_it(name):
    assert 'Say "none"' in QUESTIONS[name] and not says_none_is_not_an_answer(QUESTIONS[name])


def test_the_question_a_round_asks_about_the_outputs_is_that_wording():
    mock = MockProvider([extraction(outputs=slot(["None."], "suggests safe refactors"))])
    r = understand_round(mock, SKILL_WORDS, 1, 3)
    assert [q.text for q in r.questions] == [QUESTIONS["outputs"]]
    assert says_none_is_not_an_answer(r.questions[0].text)


def test_a_person_whose_outputs_were_read_as_none_is_told_why_before_the_next_round(make):
    """End to end over HTTP: the reading says the outputs are `N.A.`, so the session asks about them, and the question the person sees says none is not an answer."""
    wrong = round_two().model_copy(update=dict(outputs=slot(["N.A."], "suggests safe refactors")))
    env = make([wrong, round_two(), draft()])
    sid = env.start(FULL)["id"]
    asked = env.get(sid)
    assert asked["status"] == "awaiting_answers"
    assert [q["slot"] for q in asked["questions"]] == ["outputs"]
    assert says_none_is_not_an_answer(asked["questions"][0]["text"]), asked["questions"][0]["text"]
