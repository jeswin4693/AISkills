"""A rule that is cut, or left out, says so: slice BX, item 3 of the audit of documented limits (docs/superpowers/plans/2026-12-14-limits-audit.md).

Before this slice a rule longer than 500 characters lost its end with no sign, in the plan and in the ledger the agent reads (4 of this repository's own 28 rules,
one of them 1,044 characters), and rules after the 200th were dropped without a word.
"""

from __future__ import annotations

from skillforge.conductor import make_plan, rules

CODE = {"a.py": "def f():\n    return 1\n"}


def plan_for(repo, claude_md):
    return make_plan("Change f in a.py to return 2.", repo=repo({**CODE, "CLAUDE.md": claude_md}), task_type="feature")


# ---- the text of one rule ----------------------------------------------------------------------------


def test_a_rule_longer_than_the_limit_ends_with_a_mark_that_says_it_was_cut():
    found = rules.parse_rules("- " + "x" * (rules.MAX_TEXT + 1) + "\n", "CLAUDE.md")
    assert found[0].text == "x" * rules.MAX_TEXT + rules.CUT_MARK


def test_a_rule_of_exactly_the_limit_is_not_marked():
    found = rules.parse_rules("- " + "x" * rules.MAX_TEXT + "\n", "CLAUDE.md")
    assert found[0].text == "x" * rules.MAX_TEXT


def test_the_mark_does_not_follow_a_space_left_by_the_cut():
    found = rules.parse_rules("- " + "word " * 200 + "\n", "CLAUDE.md")
    assert found[0].text.endswith("word" + rules.CUT_MARK) and "  " not in found[0].text


# ---- what the plan says -------------------------------------------------------------------------------


def test_the_notes_of_a_plan_name_a_cut_rule_with_its_file_and_line(repo):
    plan = plan_for(repo, "# Rules\n\n- Short rule.\n- " + "long " * 200 + "\n")
    assert any("R2" in n and "CLAUDE.md line 4" in n and "500 characters" in n and "cut" in n for n in plan.notes)


def test_the_rule_in_the_plan_carries_the_mark_too(repo):
    plan = plan_for(repo, "# Rules\n\n- Short rule.\n- " + "long " * 200 + "\n")
    texts = {r.id: r.text for r in plan.rules}
    assert texts["R2"].endswith(rules.CUT_MARK) and texts["R1"] == "Short rule."


def test_a_plan_whose_rules_all_fit_has_no_note_about_cuts(repo):
    plan = plan_for(repo, "# Rules\n\n- Short rule.\n- Another short one.\n")
    assert not [n for n in plan.notes if "rule" in n and "cut" in n]


def test_a_note_for_several_cut_rules_counts_them_and_lists_the_first_ones(repo):
    many = "".join(f"- {'long ' * 200}\n" for _ in range(9))
    plan = plan_for(repo, many)
    note = next(n for n in plan.notes if "rule" in n and "cut" in n)
    assert note.startswith("9 rules") and "R1 (CLAUDE.md line 1)" in note and "R6" in note and "R7" not in note and "and 3 more" in note


# ---- rules beyond the limit ----------------------------------------------------------------------------


def test_rules_beyond_the_limit_are_counted_and_the_notes_say_so(repo):
    items = "".join(f"- Rule number {i}.\n" for i in range(rules.MAX_RULES + 5))
    found, used, notes = rules.load_rules_with_notes(repo({"CLAUDE.md": items}))
    assert len(found) == rules.MAX_RULES and used == ["CLAUDE.md"]
    assert notes == [f"Your rule files hold {rules.MAX_RULES + 5} rules; only the first {rules.MAX_RULES} were read, so 5 were left out."]


def test_exactly_as_many_rules_as_the_limit_is_not_a_cut(repo):
    items = "".join(f"- Rule number {i}.\n" for i in range(rules.MAX_RULES))
    found, _, notes = rules.load_rules_with_notes(repo({"CLAUDE.md": items}))
    assert len(found) == rules.MAX_RULES and notes == []  # all of them were read: nothing was left out, so nothing is said


def test_the_notes_of_a_plan_say_that_rules_were_left_out(repo):
    items = "".join(f"- Rule number {i}.\n" for i in range(rules.MAX_RULES + 1))
    plan = plan_for(repo, items)
    assert "Your rule files hold 201 rules; only the first 200 were read, so 1 was left out." in plan.notes


def test_load_rules_keeps_its_two_item_answer(repo):
    assert len(rules.load_rules(repo(CODE))) == 2
