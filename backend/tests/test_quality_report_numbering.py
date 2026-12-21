"""Slice CO review fix: the result page numbers the criteria of a spec the way the builder numbers them.

`builder/quality_report.py::requirement_coverage` falls back to the spec's criteria when a skill has no definition. It numbered them `AC1, AC2, ...` over EVERY entry,
but the builder (`build.architect.criteria_ids`) strips blanks and drops every "none" word before it numbers them, so a test written against the builder's `AC2` was
shown against another criterion on the page. After: the page asks `criteria_ids`, so the ids and the texts agree.
"""

from __future__ import annotations

import json

from test_builder import make  # noqa: F401  (make is a pytest fixture)
from test_case_editor import put_files
from test_evaluate import CASES, SKILL_MD, replier
from test_quality_report import report_of
from test_skill_requirements import full_spec

from skillforge.build.architect import criteria_ids
from skillforge.builder.quality_report import requirement_coverage

CRITERIA = ["N/A", "lists every file", "", "stops on a bad path"]  # a none word and a blank in front of and between the two real ones
ROWS = [("AC1", "lists every file"), ("AC2", "stops on a bad path")]


def test_the_fallback_numbering_of_a_spec_leaves_out_none_words_and_blanks_like_the_builder():
    """Fails before the fix: the rows were AC1 = N/A, AC2 = lists every file, AC3 = (blank), AC4 = stops on a bad path."""
    got = requirement_coverage({}, None, full_spec(acceptance_criteria=CRITERIA))
    assert got["source"] == "spec"
    assert [(r["id"], r["text"]) for r in got["criteria"]] == ROWS
    assert got["uncovered"] == ["AC1", "AC2"]


def test_the_page_and_the_builder_agree_on_every_id():
    spec = full_spec(acceptance_criteria=CRITERIA)
    page = {r["id"]: r["text"] for r in requirement_coverage({}, None, spec)["criteria"]}
    assert page == criteria_ids(spec)


def test_control_a_spec_of_real_criteria_is_numbered_in_order_as_before():
    spec = full_spec(acceptance_criteria=["first rule", "second rule"])
    assert [(r["id"], r["text"]) for r in requirement_coverage({}, None, spec)["criteria"]] == [("AC1", "first rule"), ("AC2", "second rule")]


def test_control_a_definition_still_wins_over_the_spec():
    """The fallback is only for a skill with no definition: nothing here asks the spec when a definition exists."""
    from test_quality import sdm_of

    sdm = sdm_of()
    got = requirement_coverage({}, sdm, full_spec(acceptance_criteria=CRITERIA))
    assert got["source"] == "definition" and [r["id"] for r in got["criteria"]] == list(sdm.acceptance_criteria)


def test_a_test_that_cites_the_builders_ac2_is_shown_against_the_second_real_criterion_on_the_page(make):
    """End to end over HTTP (a skill with a spec but no definition): the case cites AC2, which the builder means as `stops on a bad path`."""
    env = make(replier())
    spec = {"kind": "skill", "goal": "g", "acceptance_criteria": CRITERIA, "rounds": 1}
    tests = [dict(CASES[0].model_dump(), covers=["AC2"])]
    put_files(env, {"SKILL.md": SKILL_MD, "spec.json": json.dumps(spec), "tests/cases.json": json.dumps(tests)})
    req = report_of(env, "commit-writer").json()["requirements"]
    assert req["source"] == "spec"
    assert [(c["id"], c["text"], c["tests"]) for c in req["criteria"]] == [("AC1", "lists every file", []), ("AC2", "stops on a bad path", ["short change"])]
    assert req["uncovered"] == ["AC1"] and req["unknown_cites"] == []
