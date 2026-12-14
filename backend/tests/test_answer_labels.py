"""An answer keeps the question it answers (second walk, finding W1).

The questions say: 'Say "none" if there are none.' A person who does so used to get a bare line `none` added to their words, with nothing to say which question it
answered. The model then either never backed that item (the build stopped after three rounds with "Still missing: constraints" although the person HAD answered) or
used the one `none` for another item as well (a requirement that said `Inputs: none` that nobody said). Now every answer is stored with the item it answers, code
(never the model) records a "none" answer for its own item, and a bare "none" never backs a different one. A label is written by code, so it is never the person's
words: a quote cannot rest on it, and it is not kept in the person's words that the requirement shows.
"""

from __future__ import annotations

import pytest
from test_builder import make  # noqa: F401  (make is a pytest fixture)
from test_skill_build import ANSWERS, FIRST, draft, round_one, round_two, slot

from skillforge.build.models import Extraction
from skillforge.build.pipeline import BuildError, apply_answers, build_skill, gather_spec, understand_round
from skillforge.build.requirements import Question, check_completeness, person_words, verify_extraction
from skillforge.providers import MockProvider

LATER = {slot_name: ANSWERS[slot_name] for slot_name in ("acceptance_criteria", "failure_behavior")}


def asked(*slots: str) -> list[Question]:
    return [Question(s, f"question about {s}") for s in slots]


def round_two_never_backing_constraints() -> Extraction:
    """What a model that reads a loose `none` gives back in round two: everything the person said, except the item that `none` answered."""
    return round_two().model_copy(update=dict(constraints=slot()))


# ---- the answer is stored with the question it answers ---------------------------------------------------------------------------------------------


def test_every_answer_is_stored_with_the_item_it_answers_and_a_blank_one_is_left_out():
    words = apply_answers(FIRST, asked("constraints", "acceptance_criteria", "failure_behavior"), {"constraints": "none", "acceptance_criteria": "  It works when X.  ", "failure_behavior": "  "})
    assert words == FIRST + "\n[answer to constraints] none\n[answer to acceptance_criteria] It works when X."


def test_no_answer_at_all_is_still_refused():
    with pytest.raises(BuildError, match="No answers were given"):
        apply_answers(FIRST, asked("constraints"), {"constraints": "   "})


def test_the_label_is_not_the_persons_words():
    words = apply_answers(FIRST, asked("constraints", "acceptance_criteria"), {"constraints": "none", "acceptance_criteria": "It works when X."})
    assert person_words(words) == FIRST + "\nnone\nIt works when X."
    assert person_words(person_words(words)) == person_words(words)  # nothing more to take away the second time
    assert person_words("a [answer to constraints] b") == "a [answer to constraints] b"  # a label is only a label at the start of a line
    assert person_words("[answer to colour] red") == "[answer to colour] red"  # and only for an item the checklist has


def test_a_quote_cannot_rest_on_a_label_and_the_requirement_keeps_only_the_persons_words():
    words = apply_answers(FIRST, asked("constraints"), {"constraints": "none"})
    ext = round_one().model_copy(update=dict(constraints=slot(["must stay in the repository"], "[answer to constraints]")))
    spec, notes = verify_extraction(ext, words, rounds=2)
    assert spec.constraints == [] and "constraints" not in spec.quotes and any("constraints" in n and "not in your words" in n for n in notes)
    assert spec.user_words == FIRST + "\nnone"  # the label is gone from what the requirement shows and stores


# ---- a bare "none" says nothing about which item it is for -------------------------------------------------------------------------------------------


def test_a_bare_none_backs_no_item_on_its_own():
    words = apply_answers(FIRST, asked("constraints"), {"constraints": "none"})
    ext = round_one().model_copy(update=dict(inputs=slot(["none"], "none")))  # the model used the constraints answer for the inputs as well
    spec, notes = verify_extraction(ext, words, rounds=2)
    assert spec.inputs == [] and "inputs" not in spec.quotes
    assert any("inputs" in n and "none" in n for n in notes)
    assert "inputs" in check_completeness(spec).missing


@pytest.mark.parametrize("quote", ["It takes no inputs", "no inputs"])
def test_a_none_that_says_what_it_is_about_is_kept(quote):
    words = f"{FIRST} It takes no inputs."
    spec, notes = verify_extraction(round_one().model_copy(update=dict(inputs=slot(["none"], quote))), words, rounds=1)
    assert spec.inputs == ["none"] and spec.quotes["inputs"] == quote and notes == []


# ---- code, not the model, records a "none" the person gave to its own question --------------------------------------------------------------------


@pytest.mark.parametrize("answer", ["none", "None.", "  NONE  ", "n/a", "nothing", "no"])
def test_a_none_answer_to_its_own_question_is_recorded_by_code_even_when_the_model_does_not_back_it(answer):
    words = apply_answers(FIRST, asked("constraints", "acceptance_criteria", "failure_behavior"), {"constraints": answer, **LATER})
    r = understand_round(MockProvider([round_two_never_backing_constraints()]), words, 2, 3)
    assert r.state == "complete"
    assert r.spec.constraints == ["none"] and r.spec.quotes["constraints"] == answer.strip()
    assert any("constraints" in n and "you answered" in n for n in r.notes)


def test_an_answer_to_the_inputs_question_is_settled_the_same_way():
    words = apply_answers(FIRST, asked("inputs"), {"inputs": "none"})
    ext = round_two().model_copy(update=dict(inputs=slot()))
    r = understand_round(MockProvider([ext]), words, 2, 3)
    assert r.spec.inputs == ["none"] and r.spec.quotes["inputs"] == "none"


def test_a_none_for_one_question_is_never_used_for_another():
    words = apply_answers(FIRST, asked("constraints", "acceptance_criteria", "failure_behavior"), {"constraints": "none", **LATER})
    ext = round_two().model_copy(update=dict(inputs=slot(["none"], "none"), constraints=slot()))  # the model attaches the loose none to the inputs
    r = understand_round(MockProvider([ext]), words, 2, 3)
    assert r.spec.constraints == ["none"]  # code gave it to the item it answered
    assert r.state == "questions" and [q.slot for q in r.questions] == ["inputs"]  # and the inputs are asked, not invented


def test_a_loose_none_nobody_labelled_is_not_settled():
    ext = round_two().model_copy(update=dict(constraints=slot(["none"], "none")))
    r = understand_round(MockProvider([ext]), f"{FIRST}\nnone\n{ANSWERS['acceptance_criteria']}\n{ANSWERS['failure_behavior']}", 2, 3)
    assert r.spec.constraints == [] and r.state == "questions" and [q.slot for q in r.questions] == ["constraints"]


@pytest.mark.parametrize("item", ["goal", "outputs", "acceptance_criteria", "failure_behavior"])
def test_a_none_answer_is_settled_only_for_the_two_questions_that_ask_for_it(item):
    words = apply_answers(FIRST, asked(item), {item: "none"})
    r = understand_round(MockProvider([round_two().model_copy(update={item: slot()})]), words, 2, 3)
    assert item not in r.spec.quotes and not getattr(r.spec, item)  # a skill has to say what it does, produce something, be testable: "none" is no answer there
    assert item in check_completeness(r.spec).missing


def test_a_long_answer_is_not_settled_by_code():
    words = apply_answers(FIRST, asked("constraints"), {"constraints": "none, except it must never edit files"})
    r = understand_round(MockProvider([round_one()]), words, 2, 3)  # the reading does not back it
    assert r.spec.constraints == [] and "constraints" not in r.spec.quotes  # only a plain none is code's to record; anything more is for the reading


def test_an_answer_that_is_more_than_a_none_is_left_to_the_reading():
    words = apply_answers(FIRST, asked("constraints"), {"constraints": "none, except it must never edit files"})
    r = understand_round(MockProvider([round_one().model_copy(update=dict(constraints=slot(["never edit files"], "it must never edit files")))]), words, 2, 3)
    assert r.spec.constraints == ["never edit files"]  # the model's reading stands; code only settles a plain none


def test_the_item_the_model_did_back_is_never_replaced_by_a_none_answer():
    words = f"{FIRST} It must never edit files.\n[answer to constraints] none"
    r = understand_round(MockProvider([round_two()]), words, 2, 3)
    assert r.spec.constraints == ["never edit files"] and r.spec.quotes["constraints"] == "It must never edit files"


# ---- the dead end of the walk, whole ------------------------------------------------------------------------------------------------------------------------


def ask_none(questions):
    return {q.slot: ("none" if q.slot == "constraints" else ANSWERS[q.slot]) for q in questions}


def test_the_build_no_longer_stops_after_three_rounds_when_the_person_answered_none(tmp_path):
    mock = MockProvider([round_one(), round_two_never_backing_constraints(), draft()])
    result = build_skill(FIRST, mock, ask=ask_none, approve=lambda spec: True, out_root=tmp_path / "out")
    assert result.status == "ok" and result.model_calls == 3  # two readings and the skill: there was no third round
    assert result.spec.constraints == ["none"] and result.spec.rounds == 2
    assert "[answer to" not in result.spec.user_words and "none" in result.spec.user_words


def test_gather_spec_asks_for_the_constraints_once():
    seen: list[list[str]] = []

    def ask(questions):
        seen.append([q.slot for q in questions])
        return ask_none(questions)

    spec, calls, _ = gather_spec(FIRST, MockProvider([round_one(), round_two_never_backing_constraints()]), ask, 3)
    assert seen == [["constraints", "acceptance_criteria", "failure_behavior"]] and calls == 2 and spec.constraints == ["none"]


# ---- the web builder keeps the same label (no new column: the words are the same text) -----------------------------------------------------------------


def test_the_web_builder_stores_the_labelled_answer_and_finishes_the_requirement(make):
    env = make([round_one(), round_two_never_backing_constraints()])
    sid = env.start(description=FIRST)["id"]
    answered = env.post(sid, "answers", answers={"constraints": "none", **LATER}).json()
    assert answered["status"] == "awaiting_approval" and answered["spec"]["constraints"] == ["none"]
    assert answered["spec"]["quotes"]["constraints"] == "none"
    assert "[answer to" not in answered["spec"]["user_words"]
    assert any("constraints" in n and "you answered" in n for n in answered["notes"])
