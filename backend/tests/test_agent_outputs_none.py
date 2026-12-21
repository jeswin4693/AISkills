"""Slice CO review fix: the AGENT's question about what it reports back says that "none" is not an answer to it.

Slice CO added the sentence to the skill's outputs question (`requirements.QUESTIONS["outputs"]`, see test_none_everywhere.py). An agent has its own question list
(`agent.AGENT_QUESTIONS`) but its requirement goes through the SAME `check_completeness`, which refuses an outputs item that is only "none". Without the sentence a
person building an agent who answers "none" was told `Still missing: outputs` again and again, with no reason.
"""

from __future__ import annotations

from test_agent_build import WORDS, agent_extraction, slot
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_skill_requirements import full_spec

from skillforge.build.agent import AGENT_QUESTIONS
from skillforge.build.pipeline import understand_round
from skillforge.build.requirements import QUESTIONS, check_completeness, questions_for
from skillforge.providers import MockProvider

OWN_SENTENCE = 'An agent has to report something back, so "none" is not an answer to this question.'
LEAD = "What should it report back to the conversation (for example a summary, a list of findings, a proposed change)?"


def says_none_is_not_an_answer(text: str) -> bool:
    """The sentence of the design, whatever quote marks it uses around the word: `An agent has to report something back, so "none" is not an answer to this question.`"""
    plain = text.lower()
    for mark in "\"'\u201c\u201d\u2018\u2019":
        plain = plain.replace(mark, "")
    return "has to report something back" in plain and "none is not an answer" in plain


def test_the_agent_outputs_question_says_an_agent_has_to_report_something_back_so_none_is_not_an_answer():
    """Fails before the fix: the question is one sentence that never mentions none."""
    text = AGENT_QUESTIONS["outputs"]
    assert says_none_is_not_an_answer(text), f"the agent's outputs question does not say none is not an answer: {text}"
    assert text.endswith(OWN_SENTENCE)


def test_the_agent_outputs_question_keeps_its_own_first_sentence_and_its_examples():
    assert AGENT_QUESTIONS["outputs"].startswith(LEAD)


def test_the_agent_question_is_not_the_skills_question():
    """The agent keeps its own wording ("report back", not "produce"); the skill's question is not borrowed."""
    assert AGENT_QUESTIONS["outputs"] != QUESTIONS["outputs"]
    assert "skill" not in AGENT_QUESTIONS["outputs"].lower()


def test_control_the_two_agent_questions_that_accept_none_still_invite_it():
    for name in ("inputs", "constraints"):
        assert 'Say "none"' in AGENT_QUESTIONS[name] and not says_none_is_not_an_answer(AGENT_QUESTIONS[name])


def test_the_checklist_really_refuses_none_as_the_outputs_of_an_agent():
    """The reason the sentence is needed: the same checklist counts an agent's outputs of `none` as missing."""
    done = check_completeness(full_spec(kind="agent", outputs=["None."]))
    assert done.missing == ["outputs"] and not done.complete


def test_questions_for_the_missing_outputs_of_an_agent_carries_that_wording():
    asked = questions_for(["outputs"], AGENT_QUESTIONS)
    assert [q.slot for q in asked] == ["outputs"]
    assert says_none_is_not_an_answer(asked[0].text) and asked[0].text == AGENT_QUESTIONS["outputs"]


def test_the_question_a_round_asks_an_agent_builder_about_the_outputs_is_that_wording():
    mock = MockProvider([agent_extraction(outputs=slot(["None."], "returns a list of findings"))])
    r = understand_round(mock, WORDS, 1, 3, questions=AGENT_QUESTIONS, skill_only=False)
    assert r.state == "questions"
    assert [q.slot for q in r.questions] == ["outputs"]
    assert [q.text for q in r.questions] == [AGENT_QUESTIONS["outputs"]]
    assert says_none_is_not_an_answer(r.questions[0].text)


def test_a_person_building_an_agent_whose_outputs_were_read_as_none_is_told_why(make):
    """End to end over HTTP: the reading says the agent's outputs are `None.`, so the session asks about them, and the question the person sees says none is not an answer."""
    env = make([agent_extraction(outputs=slot(["None."], "returns a list of findings"))])
    started = env.start(WORDS, kind="agent")
    assert started["status"] == "awaiting_answers" and started["kind"] == "agent"
    assert [q["slot"] for q in started["questions"]] == ["outputs"]
    text = started["questions"][0]["text"]
    assert text == AGENT_QUESTIONS["outputs"] and says_none_is_not_an_answer(text), text
    assert "agent" in text  # in the agent's words, not the skill's
