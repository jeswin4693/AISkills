"""Slice CB: the choice "Only the tests named for the changed files" from the web request to the check (docs/check-this-repo.md).

What is tested here: the preview says how many test files such a choice would run; a start is refused in words when the choice makes no sense; the choice is kept in the request record in the shape
older records already have (no `scope` means "all"); and the check that runs is given the named files only. How the files are chosen is in `test_check_scope.py`, how a run uses them in
`test_checks_scope.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from gitkit import HAS_GIT
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import OK, FakeRunner
from test_task_checks import FOLDERS, ScriptedInstaller, checking, no_check_was_made, raw_check, to_install, working_check

from skillforge.api.task_runs import StartCheckBody
from skillforge.builder import BadRequest
from skillforge.builder.task_checks import request_of
from skillforge.sandbox import RunResult

pytestmark = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")  # a started check asks the host's git whether the patch applies

PYTEST_PASS = RunResult(0, (Path(__file__).parent / "fixtures" / "pytest" / "pass.txt").read_text(encoding="utf-8"), "", False, False)
ASKED = {"install": True, "confirm_packages_sent": True}


def scope_lab(make, repo):
    """The small project with its tests (`FOLDERS`), pytest listed for the project folder and for `backend`, and a sandbox that answers every pytest run with a pass."""
    installer = ScriptedInstaller({("python", ""): to_install(pytest=True), ("python", "backend"): to_install(pytest=True)})
    return checking(make, repo(FOLDERS), FakeRunner(lambda i, f, argv, l: PYTEST_PASS if "pytest" in argv else OK), installer=installer)


# ---- the preview -----------------------------------------------------------------------------------------------------------------------------


def test_the_preview_says_which_test_files_a_selection_would_run_for_the_commands_that_take_names(make, repo):
    lab = scope_lab(make, repo)
    by = {(t["folder"], t["id"]): t for t in lab.checks.preview(lab.rid)["tests"]}
    assert by[("", "python-pytest")]["selection"] == {
        "named": ["tests/test_util.py"], "ran": 1, "of": 3, "new": 0, "outside": 0, "cut": 0, "unplain": 0, "unnamed": [],
    }  # the run proposed one edit, to src/util.py: the test file named for it, out of the three in the project
    assert by[("", "python-unittest")]["selection"] is None and by[("backend", "python-unittest")]["selection"] is None  # unittest takes no file names here
    assert by[("backend", "python-pytest")]["selection"]["ran"] == 0 and by[("backend", "python-pytest")]["selection"]["outside"] == 1  # the edit is not in `backend`


# ---- what a start refuses ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tests", "body", "says"),
    [
        ("none", {"scope": "changed"}, "running tests"),
        ("python-unittest", {"scope": "changed"}, "is not given file names"),
        ("python-pytest", {**ASKED, "scope": "some"}, "scope"),
        ("python-pytest", {**ASKED, "scope": None}, "scope"),
    ],
)
def test_a_selection_that_makes_no_sense_is_refused_in_words_and_makes_nothing(make, repo, tests, body, says):
    lab = scope_lab(make, repo)
    with pytest.raises(BadRequest, match=says):
        lab.checks.start(lab.rid, tests, **body)
    assert no_check_was_made(lab)


# ---- a started check -------------------------------------------------------------------------------------------------------------------------


def test_a_started_selection_gives_the_run_only_the_named_files_and_the_report_says_so(make, repo):
    lab = scope_lab(make, repo)
    made = lab.checks.start(lab.rid, "python-pytest", scope="changed", **ASKED)
    assert made["request"] == {"folder": "", "install": True, "scope": "changed"}
    assert [argv[-1] for _, argv, _ in lab.runner.test_calls()] == ["tests/test_util.py"] * 2  # before the change and after it
    shown = lab.checks.get(lab.rid, made["id"])
    assert shown["status"] == "done" and shown["request"] == {"folder": "", "install": True, "scope": "changed"}
    assert shown["result"]["tests"]["scope"] == "changed" and shown["result"]["tests"]["selection"]["ran"] == 1
    assert any("only 1 of 3 test files ran" in line for line in shown["result"]["did_not_run"]) and "only 1 of 3 test files ran" in shown["headline"]


def test_a_start_without_a_choice_or_with_all_is_stored_in_the_shape_it_always_had(make, repo):
    lab = scope_lab(make, repo)
    plain = lab.checks.start(lab.rid, "python-pytest", **ASKED)
    assert plain["request"] == {"folder": "", "install": True}
    [(_, argv, _)] = lab.runner.test_calls()[:1]
    assert argv[-1] != "tests/test_util.py" and "scope" not in plain["result"]["tests"]  # every test the command finds, and a report with no new keys
    every = lab.checks.start(lab.rid, "python-pytest", scope="all", **ASKED)
    assert every["request"] == {"folder": "", "install": True}


# ---- the record -------------------------------------------------------------------------------------------------------------------------------


def read(raw: dict) -> dict:
    return request_of(raw_check("r1", result={"request": raw}))


def test_a_stored_selection_is_read_back_and_anything_else_is_read_as_all():
    base = {"folder": "backend", "install": True, "confirmed": True}
    assert read({**base, "scope": "changed"}) == {**base, "scope": "changed"}
    for odd in ("all", "some", "CHANGED", 5, None, ["changed"], True):
        assert "scope" not in read({**base, "scope": odd}), odd  # a damaged word is not a choice somebody made
    assert read(base) == base  # a record from before this slice


def test_a_working_check_shows_a_selection_it_was_asked_for(make, repo):
    lab = scope_lab(make, repo)
    cid = working_check(lab, tests_choice="python-pytest", result={"request": {"folder": "", "install": False, "confirmed": False, "scope": "changed"}})
    assert lab.checks.get(lab.rid, cid)["request"] == {"folder": "", "install": False, "scope": "changed"}


# ---- over HTTP --------------------------------------------------------------------------------------------------------------------------------


def test_the_body_takes_all_or_changed_and_nothing_else():
    assert StartCheckBody(tests="none").scope == "all"
    assert StartCheckBody(tests="python-pytest", scope="changed").scope == "changed"
    for bad in ("some", "", None, 1, True, ["changed"]):
        with pytest.raises(ValueError):
            StartCheckBody(tests="python-pytest", scope=bad)


def test_a_selection_is_started_over_http_and_a_bad_word_is_a_422(make, repo):
    lab = scope_lab(make, repo)
    c, rid = lab.env.client, lab.rid
    assert c.post(f"/api/task-runs/{rid}/checks", json={"tests": "python-pytest", "scope": "some", **ASKED}).status_code == 422
    nonsense = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "python-unittest", "scope": "changed"})
    assert nonsense.status_code == 400 and "is not given file names" in nonsense.json()["detail"]
    assert c.get(f"/api/task-runs/{rid}/checks").json() == [] and lab.runner.calls == []
    made = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "python-pytest", "scope": "changed", **ASKED})
    assert made.status_code == 201 and made.json()["request"] == {"folder": "", "install": True, "scope": "changed"}
    assert c.get(f"/api/task-runs/{rid}/checks/{made.json()['id']}").json() == made.json()
