"""Slice CE, task 1: the model labels each question, the facts tell it how many test files there are, and one rule says what a file that holds tests is.
Offline: no model, no network. The settling itself is in test_settle.py."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from skillforge.conductor import intake
from skillforge.conductor.models import Gap, GapAsked, Mention, Reading, Settled, TaskReading
from skillforge.conductor.settle import files_holding_tests, holds_tests
from skillforge.graph.build import build_graph


def test_the_model_schema_requires_kind_and_about_and_keeps_no_default():
    schema = GapAsked.model_json_schema()
    assert {"kind", "about"} <= set(schema["required"])
    assert not any("default" in p for p in schema["properties"].values())
    assert schema["properties"]["kind"]["enum"] == ["where_is_code", "where_does_the_test_go", "other"]
    with pytest.raises(ValidationError):
        GapAsked(question="q", why="w", blocking=True)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        GapAsked(question="q", why="w", blocking=True, kind="somewhere_else", about="")  # type: ignore[arg-type]
    # the whole reading the model returns keeps the same promise: its questions carry the new fields
    assert "kind" in TaskReading.model_json_schema()["$defs"]["GapAsked"]["required"]


def test_an_old_stored_plan_without_the_new_fields_still_loads():
    gap = Gap.model_validate({"question": "q", "why": "w", "blocking": True, "source": "model"})
    assert (gap.kind, gap.about) == ("other", "")
    old = {
        "task_type": "feature", "summary": "s", "stated": [], "constraints": [], "out_of_scope": [], "declared_risks": [],
        "gaps": [{"question": "q", "why": "w", "blocking": True, "source": "model"}], "assumptions": [],
    }
    reading = Reading.model_validate(old)
    assert reading.settled == [] and reading.gaps[0].kind == "other"
    assert Settled(question="q", kind="where_is_code", answer="a").answer == "a"


@pytest.mark.parametrize("path, is_test, expected", [
    ("tests/test_a.py", True, True),
    ("src/a.test.ts", True, True),
    ("tests/__init__.py", True, False),
    ("tests/conftest.py", True, False),
    ("conftest.py", True, False),
    ("tests/fixtures/data.py", True, False),
    ("tests/Fixtures/data.py", True, False),
    ("tests/mocks/m.py", True, False),
    ("web/__mocks__/x.ts", True, False),
    ("tests/testing/h.py", True, False),
    ("src/a.py", False, False),
])
def test_holds_tests_leaves_out_scaffolding(path, is_test, expected):
    assert holds_tests(path, is_test) is expected


def test_the_test_files_of_a_graph_are_only_the_files_that_hold_tests(repo):
    root = repo({
        "src/a.py": "def a():\n    return 1\n",
        "tests/__init__.py": "",
        "tests/conftest.py": "import pytest\n",
        "tests/test_one.py": "from src.a import a\n\n\ndef test_a():\n    assert a() == 1\n",
    })
    g = build_graph(root, use_cache=False, with_history=False)
    assert files_holding_tests(g) == ["tests/test_one.py"]


def _facts(paths):
    return json.loads(intake.facts_for_model([], {"python": 3}, 3, paths))


def test_the_facts_give_the_model_the_test_file_count_and_at_most_ten_names():
    many = [f"tests/test_{i:02}.py" for i in range(12)]
    facts = _facts(many)
    assert facts["test_files"]["count"] == 12 and facts["test_files"]["paths"] == many[:10]
    assert _facts([])["test_files"] == {"count": 0, "paths": []}
    assert "test_files" not in json.loads(intake.facts_for_model([], None, None))  # older callers: the key is absent, not zero


def test_the_facts_name_the_mentions_and_the_test_files_and_nothing_from_inside_a_file():
    m = Mention(kind="symbol", text="remove_stock", target="inventory.py::remove_stock", file="inventory.py", line=12, candidates=1, ambiguous=False, source="prompt")
    text = intake.facts_for_model([m], {"python": 2}, 2, ["tests/test_inventory.py"])
    assert set(json.loads(text)) == {"files", "languages", "named_in_the_request", "test_files"}


def test_the_prompt_asks_one_thing_per_question_names_the_kinds_and_says_not_to_ask_where_the_test_goes_when_there_is_one_test_file():
    system = intake.INTAKE_SYSTEM
    for phrase in ("one thing", "offers choices", "where_is_code", "where_does_the_test_go", "one test file", "about"):
        assert phrase in system, phrase


def test_verify_reading_carries_the_kind_and_the_name_onto_the_stored_question():
    raw = TaskReading(
        task_type="feature", summary="s", stated=[], constraints=[], out_of_scope=[], declared_risks=[], named_targets=[],
        gaps=[
            GapAsked(question="Which file has `remove_stock`?", why="w", blocking=True, kind="where_is_code", about="remove_stock"),
            GapAsked(question="What should happen at zero?", why="w", blocking=False, kind="other", about=""),
        ],
        assumptions=[], files_to_create=[],
    )
    reading, _, _ = intake.verify_reading(raw, "Please add a test for remove_stock.")
    assert [(g.kind, g.about, g.source) for g in reading.gaps] == [("where_is_code", "remove_stock", "model"), ("other", "", "model")]
