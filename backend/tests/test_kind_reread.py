"""Slice CF (W3): the guess of the kind. The extraction prompt says how to choose when unsure, and a refusal needs two readings that agree.

A MockProvider stands in for the model (one reply per call, in order), so nothing here calls a hosted model. The real models were measured separately:
docs/kind-guess.md."""

from __future__ import annotations

import pytest

from skillforge.build.models import Extraction, Slot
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
