"""Slice CO, item B4: an item made only of punctuation is not an answer (docs/superpowers/specs/2026-12-21-cleanup-after-cn-design.md).

`check_completeness` counted length only, so a goal of `..........` (ten full stops), a failure behaviour of `?????` or a criterion of twelve dashes counted as answered. After: the goal, the failure
behaviour and the one acceptance criterion that counts must each hold at least 3 letters or digits (`str.isalnum`, so every alphabet counts) in addition to their length. The refusal of a change
says so in words (`some of it must be letters or digits`), and nothing is saved.

Tests named `control` pass before the change on purpose: they hold what must not change (text in other alphabets, short real sentences, the old length rules, the other three items).
"""

from __future__ import annotations

import pytest
from test_builder import FULL, make  # noqa: F401  (make is a pytest fixture)
from test_requirement_change import WORDS, make_spec
from test_requirement_change_api import change, stored
from test_skill_build import draft, round_two, slot
from test_skill_requirements import WORDS as SKILL_WORDS
from test_skill_requirements import extraction, full_spec

from skillforge.build import requirements as req
from skillforge.build.pipeline import BuildError, understand_round
from skillforge.build.requirements import check_completeness
from skillforge.providers import MockProvider

CHINESE_GOAL = "把销售订单导出为表格文件"  # 12 characters, every one a letter by `isalnum`
ARABIC_GOAL = "تصدير أوامر المبيعات"  # 20 characters with two spaces
CHINESE_FAILURE = "停止并说明原因"  # 7 characters
CHINESE_CRITERION = "每一对重复项都列出文件和行号"  # 14 characters
REAL_CRITERION = "every duplicate pair is listed with its file and line"


def long_enough(text: str, minimum: int) -> str:
    """The test data itself must be long enough for the OLD rule, or a failure would say nothing about the new one."""
    assert len(text.strip()) >= minimum, f"test data {text!r} is shorter than {minimum}"
    return text


# ---- the goal -------------------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("goal", ["." * 10, "!" * 10, "..........!!!!!!!!!!", "- - - - - - -", "  ..........  ", "(...)(...)"], ids=repr)
def test_a_goal_made_only_of_punctuation_is_missing_however_long_it_is(goal):
    """Fails today: ten full stops are ten characters, and length was all that was counted."""
    long_enough(goal, 10)
    done = check_completeness(full_spec(goal=goal))
    assert done.missing == ["goal"] and not done.complete


@pytest.mark.parametrize("goal", ["a........b", "1.........2", "!!!!!!!!ab", "a.b......."], ids=repr)
def test_a_goal_with_only_two_letters_or_digits_among_punctuation_is_missing(goal):
    assert sum(c.isalnum() for c in goal) == 2 and len(goal) >= 10
    assert check_completeness(full_spec(goal=goal)).missing == ["goal"]


@pytest.mark.parametrize("goal", ["a.b.c.....", "a.b.c.d.e.f", "1.2.3.4.5.6", "..a..b..c.."], ids=repr)
def test_control_a_goal_with_three_letters_or_digits_among_punctuation_passes(goal):
    """Three is the line: `a.b.c.d.e.f` has six, `a.b.c.....` has exactly three. Passes today (length only) and must still pass."""
    assert sum(c.isalnum() for c in goal) >= 3 and len(goal) >= 10
    assert check_completeness(full_spec(goal=goal)).complete


@pytest.mark.parametrize("goal", [CHINESE_GOAL, ARABIC_GOAL, "Ελέγχει διπλότυπες συναρτήσεις", "Найти повторяющиеся функции", "1234567890", "Do it now."], ids=repr)
def test_control_a_goal_in_another_alphabet_or_in_digits_or_a_short_real_sentence_still_passes(goal):
    """`isalnum` counts letters of every alphabet, so only the rule that says `a-z` would break these. `Do it now.` is 10 characters with 7 letters: the old length rule is the only one it tests."""
    long_enough(goal, 10)
    assert check_completeness(full_spec(goal=goal)).complete


def test_control_a_goal_under_ten_characters_is_still_missing_even_when_it_is_all_letters():
    assert check_completeness(full_spec(goal="Do it now")).missing == ["goal"]  # nine characters
    assert check_completeness(full_spec(goal="")).missing == ["goal"]


# ---- the failure behaviour ------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("failure", ["?????", "!!!!!!!!", "-----", " ..... ", "?!?!?!"], ids=repr)
def test_a_failure_behavior_made_only_of_punctuation_is_missing(failure):
    """Fails today: five question marks are five characters."""
    long_enough(failure, 5)
    done = check_completeness(full_spec(failure_behavior=failure))
    assert done.missing == ["failure_behavior"] and not done.complete


@pytest.mark.parametrize("failure", ["?a?b?", "a????b", "1?2??"], ids=repr)
def test_a_failure_behavior_with_only_two_letters_or_digits_is_missing(failure):
    assert sum(c.isalnum() for c in failure) == 2 and len(failure) >= 5
    assert check_completeness(full_spec(failure_behavior=failure)).missing == ["failure_behavior"]


@pytest.mark.parametrize("failure", ["a?b?c", "Stop.", CHINESE_FAILURE, "توقف عن العمل", "12345"], ids=repr)
def test_control_a_failure_behavior_with_three_letters_or_digits_in_any_alphabet_still_passes(failure):
    long_enough(failure, 5)
    assert check_completeness(full_spec(failure_behavior=failure)).complete


def test_control_a_failure_behavior_under_five_characters_is_still_missing():
    assert check_completeness(full_spec(failure_behavior="stop")).missing == ["failure_behavior"]


# ---- the acceptance criteria -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("criteria", [["-" * 12], ["-" * 12, "!" * 11], ["............"], ["a.........b"], ["==========", "**********"]], ids=repr)
def test_a_criterion_made_only_of_punctuation_does_not_count(criteria):
    """Fails today: twelve dashes are twelve characters and are not a none word."""
    assert all(len(c.strip()) >= 10 for c in criteria)
    done = check_completeness(full_spec(acceptance_criteria=criteria))
    assert done.missing == ["acceptance_criteria"] and not done.complete


def test_a_real_criterion_beside_a_punctuation_only_one_leaves_the_criterion_counting():
    done = check_completeness(full_spec(acceptance_criteria=["-" * 12, REAL_CRITERION]))
    assert done.complete and done.missing == []


@pytest.mark.parametrize("criterion", ["a.b.c......", REAL_CRITERION, CHINESE_CRITERION, "تصدير كل أمر مبيعات", "1234567890"], ids=repr)
def test_control_a_criterion_with_three_letters_or_digits_in_any_alphabet_still_counts(criterion):
    long_enough(criterion, 10)
    assert check_completeness(full_spec(acceptance_criteria=[criterion])).complete


def test_control_a_criterion_under_ten_characters_and_a_none_word_still_do_not_count():
    assert check_completeness(full_spec(acceptance_criteria=["short one"])).missing == ["acceptance_criteria"]
    assert check_completeness(full_spec(acceptance_criteria=["not applicable"])).missing == ["acceptance_criteria"]


# ---- the checklist as a whole ---------------------------------------------------------------------------------------------------------------------------


def test_every_punctuation_only_item_is_named_and_in_the_checklists_order():
    done = check_completeness(full_spec(goal="." * 10, failure_behavior="?" * 5, acceptance_criteria=["-" * 12]))
    assert done.missing == ["goal", "acceptance_criteria", "failure_behavior"] and done.score == "3/6"


def test_control_a_normal_spec_stays_complete():
    done = check_completeness(full_spec())
    assert done.complete and done.score == "6/6"


# ---- a model that backs the goal with punctuation is asked again ------------------------------------------------------------------------------------------


def test_a_round_whose_reading_backs_the_goal_with_only_punctuation_asks_about_the_goal():
    """The quote is the person's own words (so `verify_extraction` keeps it); the CHECKLIST is what refuses it. Fails today: the round says `complete`."""
    words = SKILL_WORDS + " .........."
    mock = MockProvider([extraction(goal=slot([".........."], ".........."))])
    r = understand_round(mock, words, 1, 3)
    assert r.state == "questions"
    assert [q.slot for q in r.questions] == ["goal"]


def test_a_session_whose_reading_backs_the_goal_with_punctuation_asks_about_the_goal_over_http(make):
    wrong = round_two().model_copy(update=dict(goal=slot([".........."], "..........")))
    env = make([wrong, round_two(), draft()])
    sid = env.start(FULL + " ..........")["id"]
    asked = env.get(sid)
    assert asked["status"] == "awaiting_answers"
    assert [q["slot"] for q in asked["questions"]] == ["goal"]


# ---- the person's own change -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("slot_name, text", [("goal", "." * 10), ("failure_behavior", "?????"), ("acceptance_criteria", "-" * 12), ("acceptance_criteria", "- ............\n- !!!!!!!!!!!!")])
def test_a_change_that_is_only_punctuation_is_refused_in_words_that_say_letters_or_digits(slot_name, text):
    """Fails today: `apply_change` accepts it, because the checklist counted length only."""
    with pytest.raises(BuildError) as refused:
        req.apply_change(make_spec(), WORDS, slot_name, text)
    message = str(refused.value)
    assert slot_name.replace("_", " ") in message and "letters or digits" in message, message


@pytest.mark.parametrize("slot_name", ["goal", "failure_behavior", "acceptance_criteria"])
def test_the_refusal_sentence_of_each_of_the_three_items_names_letters_or_digits(slot_name):
    assert "letters or digits" in req.CHANGE_RULES[slot_name]


@pytest.mark.parametrize("slot_name, rule", [("goal", "10 characters"), ("failure_behavior", "5 characters"), ("acceptance_criteria", "10 characters")])
def test_control_the_refusal_sentences_still_say_the_length_they_always_said(slot_name, rule):
    assert rule in req.CHANGE_RULES[slot_name]


@pytest.mark.parametrize("slot_name, text", [("goal", "." * 10), ("failure_behavior", "?????"), ("acceptance_criteria", "-" * 12)])
def test_the_change_route_refuses_a_punctuation_only_text_in_words_and_saves_nothing(make, slot_name, text):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    before, calls = stored(env, sid), len(env.mock.calls)
    refused = change(env, sid, slot_name, text)
    assert refused.status_code == 400, refused.text
    assert "letters or digits" in refused.json()["detail"] and slot_name.replace("_", " ") in refused.json()["detail"]
    assert stored(env, sid) == before and env.get(sid)["edited"] == []
    assert len(env.mock.calls) == calls  # no model was asked


@pytest.mark.parametrize("slot_name, text", [
    ("goal", CHINESE_GOAL), ("goal", ARABIC_GOAL), ("goal", "Do it now."), ("goal", "a.b.c.d.e.f"),
    ("failure_behavior", CHINESE_FAILURE), ("failure_behavior", "a?b?c"),
    ("acceptance_criteria", CHINESE_CRITERION), ("acceptance_criteria", "- a.b.c......\n- ............"),
])
def test_control_a_change_with_words_in_it_is_still_accepted(slot_name, text):
    new_spec, new_words, _ = req.apply_change(make_spec(), WORDS, slot_name, text)
    assert req.check_completeness(new_spec).missing == [] and new_words.endswith(f"[change to {slot_name}] {text.strip()}")
