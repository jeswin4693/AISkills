"""Slice CF (W3): the guess of the kind. The extraction prompt says how to choose when unsure, and a refusal needs two readings that agree.

A MockProvider stands in for the model (one reply per call, in order), so nothing here calls a hosted model. The real models were measured separately:
docs/kind-guess.md."""

from __future__ import annotations

import pytest

from skillforge.ai.cache import FileCache
from skillforge.ai.service import AIService
from skillforge.build.models import Extraction, RequirementSpec, Slot
from skillforge.build.pipeline import understand_round
from skillforge.build.requirements import EXTRACT_SYSTEM, label_answer
from skillforge.providers import MockProvider
from skillforge.providers.base import ProviderError

WORDS = (
    "Check a code diff against a project's rules text and say, rule by rule, whether each rule is kept or broken. "
    "It receives the diff and the rules text. It returns a list with one line per rule. It must never edit files. "
    "It works when every broken rule quotes the changed line. If the diff or the rules text is missing it says which one."
)


def slot(values: list[str] | None = None, quote: str = "") -> Slot:
    return Slot(values=values or [], quote=quote)


def reading(kind: str, **changes: Slot) -> Extraction:
    """A full reading of WORDS (every item backed by a quote that really is in WORDS) with the model's guess of the kind. `changes` swaps an item."""
    base = dict(
        kind=kind,
        goal=slot(["Check a diff against the rules, rule by rule"], "Check a code diff against a project's rules text and say, rule by rule, whether each rule is kept or broken"),
        inputs=slot(["the diff", "the rules text"], "It receives the diff and the rules text"),
        outputs=slot(["a list with one line per rule"], "It returns a list with one line per rule"),
        constraints=slot(["never edit files"], "It must never edit files"),
        acceptance_criteria=slot(["every broken rule quotes the changed line"], "every broken rule quotes the changed line"),
        failure_behavior=slot(["say which input is missing"], "If the diff or the rules text is missing it says which one"),
    )
    base.update(changes)
    return Extraction(**base)


# ---- the prompt says how to choose ----------------------------------------------------------------------------------------------------------------


def kind_rule() -> str:
    lines = [line for line in EXTRACT_SYSTEM.splitlines() if line.startswith("- kind:")]
    assert len(lines) == 1, "the prompt has exactly one kind rule"
    return lines[0]


def test_the_kind_rule_says_to_choose_skill_unless_the_words_clearly_say_otherwise():
    rule = kind_rule()
    assert "choose skill" in rule and "unless the words clearly say another kind" in rule


def test_the_kind_rule_says_what_each_other_kind_looks_like():
    rule = kind_rule()
    for phrase in ("a prompt (one piece of text for one occasion", "a tool (a function with a strict schema", "an agent (owns a loop and a goal"):
        assert phrase in rule, phrase


def test_the_kind_rule_does_not_ask_for_reuse_to_be_stated():
    rule = kind_rule()
    assert "no reuse" not in rule  # the old wording: a skill description rarely says anything about reuse, and a weaker model read that as "a prompt"
    assert "even when it never says the work will be repeated" in rule


# ---- a refusal needs two readings that agree -------------------------------------------------------------------------------------------------------


def test_a_first_reading_of_skill_makes_one_call():
    mock = MockProvider([reading("skill"), reading("tool")])
    r = understand_round(mock, WORDS, 1, 3)
    assert r.state == "complete" and r.spec.kind == "skill"
    assert r.calls == 1 and len(mock.calls) == 1  # a second reading costs a call only when the first one would have refused


def test_a_first_reading_of_another_kind_overruled_by_a_second_reading_of_skill_builds_on():
    mock = MockProvider([reading("prompt"), reading("skill")])
    r = understand_round(mock, WORDS, 1, 3)
    assert r.state == "complete" and r.spec.kind == "skill"
    assert r.calls == 2 and len(mock.calls) == 2
    overruled = [n for n in r.notes if "the first reading took this for a prompt" in n]
    # the whole sentence: it must stand alone (the notes are shown after the build on the command line and in a fold on the web page, never "below" the requirement)
    assert overruled == ["round 1: the first reading took this for a prompt; a second reading took it for a skill, so it is built as a skill."]


def test_two_readings_that_both_say_another_kind_refuse():
    mock = MockProvider([reading("prompt"), reading("prompt")])
    r = understand_round(mock, WORDS, 1, 3)
    assert r.state == "blocked" and "This looks like a prompt, not a skill." in r.message
    assert r.calls == 2 and len(mock.calls) == 2


def test_two_readings_that_name_different_other_kinds_refuse_and_name_the_first():
    r = understand_round(MockProvider([reading("prompt"), reading("tool")]), WORDS, 1, 3)
    assert r.state == "blocked" and "This looks like a prompt, not a skill." in r.message and "tool" not in r.message


def test_the_agent_builder_never_reads_twice():
    mock = MockProvider([reading("agent"), reading("agent")])
    r = understand_round(mock, WORDS, 1, 3, skill_only=False)
    assert r.state == "complete" and r.calls == 1 and len(mock.calls) == 1


def test_the_second_reading_replaces_the_first_as_a_whole():
    only_inputs = reading("skill", goal=slot(), outputs=slot(), constraints=slot(), acceptance_criteria=slot(), failure_behavior=slot())
    r = understand_round(MockProvider([reading("prompt"), only_inputs]), WORDS, 1, 3)
    assert r.state == "questions" and r.spec.goal == "" and r.spec.inputs == ["the diff", "the rules text"]  # nothing of the first reading is merged in
    assert [q.slot for q in r.questions] == ["goal", "outputs", "constraints", "acceptance_criteria", "failure_behavior"]


def test_the_second_reading_is_verified_like_every_reading():
    invented = reading("skill", goal=slot(["Check a diff"], "a sentence the person never wrote"))
    r = understand_round(MockProvider([reading("prompt"), invented]), WORDS, 1, 3)
    assert r.state == "questions" and r.spec.goal == ""
    assert any("goal: the supporting quote is not in your words" in n for n in r.notes)


def test_items_from_an_earlier_round_are_still_kept_after_the_second_reading():
    earlier = RequirementSpec(goal="Check a diff", quotes={"goal": "Check a code diff against a project's rules text"})
    no_goal = reading("skill", goal=slot())
    r = understand_round(MockProvider([reading("prompt"), no_goal]), WORDS, 2, 3, previous=earlier)
    assert r.spec.goal == "Check a diff" and any("goal: kept from the previous round" in n for n in r.notes)


def test_a_failing_second_call_is_raised_and_not_turned_into_a_skill():
    mock = MockProvider([reading("prompt"), ProviderError("key was rejected")])
    with pytest.raises(ProviderError):
        understand_round(mock, WORDS, 1, 3)
    assert len(mock.calls) == 2


def test_a_refusal_in_a_later_round_reads_again():
    words = WORDS + chr(10) + label_answer("constraints", "none")
    mock = MockProvider([reading("tool"), reading("skill")])
    r = understand_round(mock, words, 2, 3)
    assert r.state == "complete" and r.calls == 2
    assert any(n.startswith("round 2: ") and "the first reading took this for a tool" in n for n in r.notes)


# ---- the second reading is a real second reading, also with the response cache on -------------------------------------------------------------------


def cached(mock: MockProvider, tmp_path):
    """The model service with the opt-in response cache (SKILLFORGE_LLM_CACHE=1): an identical request is answered from a file, with no call."""
    svc = AIService.single(mock)
    svc.cache = FileCache(tmp_path)
    return svc


def test_the_second_reading_is_not_answered_from_the_cache(tmp_path):
    mock = MockProvider([reading("prompt"), reading("skill")])
    r = understand_round(cached(mock, tmp_path), WORDS, 1, 3)  # both readings send the very same request: without `fresh` the second would be a copy of the first
    assert r.state == "complete" and r.calls == 2 and len(mock.calls) == 2


def test_the_first_reading_still_uses_the_cache(tmp_path):
    svc = cached(MockProvider([reading("skill")]), tmp_path)
    assert understand_round(svc, WORDS, 1, 3).calls == 1
    again = understand_round(svc, WORDS, 1, 3)  # the model has no reply left: only the cache can answer
    assert again.state == "complete" and again.calls == 0


def test_an_overruling_reading_replaces_the_stale_refusal_in_the_cache(tmp_path):
    svc = cached(MockProvider([reading("prompt"), reading("skill")]), tmp_path)
    understand_round(svc, WORDS, 1, 3)
    retry = understand_round(svc, WORDS, 1, 3)  # the same words again: a cached "prompt" would be refused again for a week
    assert retry.state == "complete" and retry.calls == 0


def test_a_refusal_says_that_two_readings_agreed():
    r = understand_round(MockProvider([reading("prompt"), reading("prompt")]), WORDS, 1, 3)
    assert r.state == "blocked" and r.message.endswith(" Two readings of your words agreed.")
