"""Slice AW, task 5: starting a run with checks, and asking what the project offers, over HTTP (`api/task_runs.py`, docs/check-loop.md).

The rules are in test_runner_checks.py and the bookkeeping in test_task_runs_checks.py. Here: the bodies and their status codes (a real true or false for every tick, nothing coaxed into consent), that both
routes are off in the hosted version, that they act for the person the request names, and that no answer holds the person's folder path.
"""

from __future__ import annotations

import json
import typing

import pytest
from fastapi.testclient import TestClient
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import FakeRunner
from test_hosted import TOKEN, hosted
from test_plan_api import root  # noqa: F401  (a pytest fixture: a small repository)
from test_task_runs import edit, finish
from test_task_runs_checks import CHECK, FAIL, ON, Down, Loop, thrash

from skillforge.api import create_app
from skillforge.api.task_runs import StartChecksBody
from skillforge.conductor.checks import TEST_CHOICES
from skillforge.conductor.runner import STOPPED_SAME_TEST
from skillforge.db import Database
from skillforge.providers import MockProvider

BODY = {"tests": "none", "confirm_test_output_sent": True}  # the least a start with checks may send


def start(lab: Loop, checks=BODY, **body):
    return lab.env.client.post("/api/task-runs", json={"plan_id": lab.pid, "repo": str(lab.root), "confirm_contents_sent": True, "checks": checks, **body})


def options(lab: Loop, **body):
    return lab.env.client.post("/api/task-runs/check-options", json={"plan_id": lab.pid, "repo": str(lab.root), **body})


# ---- a run with checks over HTTP --------------------------------------------------------------------------------------------------------------


def test_a_run_with_checks_is_started_polled_and_shows_its_checks(make, root):
    lab = Loop(make, root, thrash(), edit(), CHECK, finish("Done."))
    r = start(lab, {**BODY, "tests": "python-unittest"})
    assert r.status_code == 201, r.text
    view = r.json()
    assert view["status"] == "done" and view["check_plan"] == {"tests": "python-unittest", "label": "Python unittest (python -m unittest discover)", "folder": "", "install": False}
    assert view["checks"]["made"] == 1 and view["checks"]["items"][0]["newly_failing"] == [FAIL]
    again = lab.env.client.get(f"/api/task-runs/{view['id']}").json()
    assert again["check_plan"] == view["check_plan"] and again["checks"] == view["checks"]
    listed = lab.env.client.get("/api/task-runs").json()
    assert listed[0]["check_plan"] == view["check_plan"] and "checks" not in listed[0]


def test_the_same_test_twice_ends_the_run_over_http_with_the_outcome_the_page_reads(make, root):
    from test_task_runs_checks import SECOND

    lab = Loop(make, root, thrash(), edit(), CHECK, SECOND, CHECK, finish("never reached"))
    view = start(lab, {**BODY, "tests": "python-unittest"}).json()
    assert (view["status"], view["outcome"]) == ("stopped", STOPPED_SAME_TEST) and FAIL.rsplit(".", 1)[-1] in view["verdict"]


def test_a_run_started_without_checks_over_http_has_none(make, root):
    lab = Loop(make, root, None, finish(), finish())
    r = lab.env.client.post("/api/task-runs", json={"plan_id": lab.pid, "repo": str(root), "confirm_contents_sent": True})
    assert r.status_code == 201 and r.json()["check_plan"] is None and r.json()["checks"]["used"] == 0
    explicit = lab.env.client.post("/api/task-runs", json={"plan_id": lab.pid, "repo": str(root), "confirm_contents_sent": True, "checks": None})
    assert explicit.status_code == 201 and explicit.json()["check_plan"] is None  # `null` is the same as leaving it out (the first run had finished, so this is a second run)


# ---- the body ---------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"tests": "pytest", "confirm_test_output_sent": True},  # a test command the checks do not know
        {"tests": 5, "confirm_test_output_sent": True},
        {"confirm_test_output_sent": True},  # the command is chosen, not assumed
        {"tests": "none", "confirm_test_output_sent": "true"},  # a word is not consent
        {"tests": "none", "confirm_test_output_sent": 1},
        {"tests": "none", "confirm_test_output_sent": None},
        {"tests": "python-unittest", "install": "true", "confirm_test_output_sent": True},
        {"tests": "python-unittest", "install": 1, "confirm_test_output_sent": True},
        {"tests": "python-unittest", "confirm_packages_sent": "yes", "confirm_test_output_sent": True},
        {"tests": "none", "folder": "../x", "confirm_test_output_sent": True},
        {"tests": "none", "folder": "/abs", "confirm_test_output_sent": True},
        {"tests": "none", "folder": "a" * 201, "confirm_test_output_sent": True},
        {"tests": "none", "folder": 5, "confirm_test_output_sent": True},
        {"tests": "none", "confirm_test_output_sent": True, "surprise": 1},  # a field that is not listed is refused, not ignored
        "yes", 5, [], {},
    ],
)
def test_a_bad_checks_body_is_a_422_and_starts_nothing(make, root, bad):
    lab = Loop(make, root, None, finish())
    assert start(lab, bad).status_code == 422, bad
    assert lab.env.client.get("/api/task-runs").json() == [] and lab.brain.prompts == [] and lab.runner.calls == []


def test_the_body_lists_exactly_the_commands_the_checks_know_and_every_tick_starts_cleared():
    assert set(typing.get_args(StartChecksBody.model_fields["tests"].annotation)) == set(TEST_CHOICES)  # the route's list and the service's cannot drift apart
    body = StartChecksBody(tests="none")
    assert (body.folder, body.install, body.confirm_packages_sent, body.confirm_test_output_sent) == ("", False, False, False)
    assert StartChecksBody(tests="none", folder="backend/").folder == "backend"  # one plain form


def test_a_refusal_of_the_service_is_a_400_in_words_and_makes_no_run(make, root):
    lab = Loop(make, root, None, finish())
    no_consent = start(lab, {"tests": "none"})
    assert no_consent.status_code == 400 and "checks print" in no_consent.json()["detail"]
    not_offered = start(lab, {**BODY, "tests": "node-test"})
    assert not_offered.status_code == 400 and "no Node tests" in not_offered.json()["detail"]
    assert lab.env.client.get("/api/task-runs").json() == [] and lab.brain.prompts == [] and lab.runner.calls == []


def test_a_sandbox_that_is_not_ready_is_a_400_in_words(make, root):
    lab = Loop(make, root, Down(), finish())
    r = start(lab)
    assert r.status_code == 400 and "Docker is not running" in r.json()["detail"]
    assert lab.env.client.get("/api/task-runs").json() == []


# ---- what the project offers ------------------------------------------------------------------------------------------------------------------


def test_check_options_answers_what_the_project_offers_and_what_would_be_sent(make, root):
    lab = Loop(make, root, None)
    calls = len(lab.env.mock.calls)
    r = options(lab)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["sandbox"] == {"available": True, "reason": "fake"} and [t["id"] for t in got["tests"]] == ["python-unittest"]
    assert "leaves this computer" in got["sends_output"] and "registry" in got["sends_packages"] and got["limits"]["max_checks"] == 3
    assert len(lab.env.mock.calls) == calls and lab.runner.calls == []  # no model and no sandbox command


def test_check_options_refuses_a_bad_body_a_wrong_repository_and_an_unknown_plan(make, root, repo):
    lab = Loop(make, root, None)
    c = lab.env.client
    for bad in ({"plan_id": lab.pid}, {"repo": str(root)}, {"plan_id": lab.pid, "repo": str(root), "surprise": 1}, {"plan_id": "x" * 65, "repo": str(root)}, {"plan_id": lab.pid, "repo": "x" * 4097}):
        assert c.post("/api/task-runs/check-options", json=bad).status_code == 422, bad
    other = c.post("/api/task-runs/check-options", json={"plan_id": lab.pid, "repo": str(repo({"x.py": "x = 1\n"}))})
    assert other.status_code == 400 and 'made for "repo1", not "repo2"' in other.json()["detail"]
    assert c.post("/api/task-runs/check-options", json={"plan_id": "0" * 32, "repo": str(root)}).status_code == 404


def test_check_options_is_a_post_so_the_path_is_never_in_an_address_and_a_get_is_not_it(make, root):
    lab = Loop(make, root, None)
    r = lab.env.client.get("/api/task-runs/check-options")
    assert r.status_code in (404, 405) and "sends_output" not in r.text  # the run route reads it as a run id that does not exist: it is not this route
    assert lab.env.client.get("/api/task-runs/check-options", params={"plan": lab.pid, "repo": str(root)}).status_code in (404, 405)


# ---- whose it is ------------------------------------------------------------------------------------------------------------------------------


def test_another_persons_plan_is_a_404_identical_to_a_missing_one_for_both_routes(make, root, monkeypatch):
    lab = Loop(make, root, None, finish())
    c = lab.env.client
    missing = c.post("/api/task-runs/check-options", json={"plan_id": "0" * 32, "repo": str(root)})
    monkeypatch.setattr("skillforge.api.task_runs.user_id", lambda request: "f" * 32)  # somebody else
    theirs = options(lab)
    assert theirs.status_code == 404 and (theirs.status_code, theirs.json()) == (missing.status_code, missing.json())
    started = start(lab)
    assert started.status_code == 404 and started.json() == missing.json()
    monkeypatch.undo()
    assert c.get("/api/task-runs").json() == [] and options(lab).status_code == 200  # nothing was made, and the owner is untouched


# ---- the folder's path ------------------------------------------------------------------------------------------------------------------------


def test_no_answer_holds_the_folders_path_or_the_consent_flags(make, root):
    lab = Loop(make, root, None, edit(), CHECK, finish("Done."))
    c = lab.env.client
    started = start(lab).json()
    seen = [options(lab).text, json.dumps(started), c.get(f"/api/task-runs/{started['id']}").text, c.get("/api/task-runs").text]
    for text in seen:
        for where in (str(root), root.as_posix(), str(root).replace("\\", "\\\\")):
            assert where not in text
    for text in seen[1:]:
        assert "confirm_test_output_sent" not in text and "output_confirmed" not in text and "confirm_packages_sent" not in text  # what a person agreed to is kept, not shown back as a switch


# ---- hosted -----------------------------------------------------------------------------------------------------------------------------------


def test_both_new_routes_are_off_in_the_hosted_version(tmp_path):
    from skillforge.builder import Builder, JobRunner
    from skillforge.library import Library

    db = Database(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    db.migrate()
    lib = Library(tmp_path / "library")
    builder = Builder(db, lib, tmp_path / "builds", provider_factory=lambda: MockProvider([]), runner=JobRunner(inline=True), check_runner=FakeRunner())
    client = TestClient(create_app(lib, builder=builder, hosted=hosted()), base_url="http://localhost")
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    calls = [
        client.post("/api/task-runs/check-options", json={"plan_id": "0" * 32, "repo": "x"}),
        client.post("/api/task-runs", json={"plan_id": "0" * 32, "repo": "x", "confirm_contents_sent": True, "checks": ON}),
    ]
    assert [r.status_code for r in calls] == [403, 403] and all("hosted" in r.json()["detail"] for r in calls)
    builder.runner.shutdown()
    db.close()


def test_check_options_with_nobody_signed_in_to_a_hosted_server_is_refused(tmp_path):
    from skillforge.builder import Builder, JobRunner
    from skillforge.library import Library

    db = Database(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    db.migrate()
    lib = Library(tmp_path / "library")
    builder = Builder(db, lib, tmp_path / "builds", provider_factory=lambda: MockProvider([]), runner=JobRunner(inline=True))
    client = TestClient(create_app(lib, builder=builder, hosted=hosted()), base_url="http://localhost")
    assert client.post("/api/task-runs/check-options", json={"plan_id": "0" * 32, "repo": "x"}).status_code == 401  # the same wall as every other route
    builder.runner.shutdown()
    db.close()
