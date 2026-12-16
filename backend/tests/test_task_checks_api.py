"""Slice AU, task 6: checks of a run's proposed change over HTTP (docs/check-the-change.md). The rules are in test_checks.py, the bookkeeping in test_task_checks.py; here: the five routes, their
bodies and status codes, that every route is off in the hosted version, that each one acts for the person the request names, and that no answer holds the person's folder path.

Offline: a scripted sandbox (no container is started), a scripted model for the run, SQLite in a temp folder.
"""

from __future__ import annotations

import typing

import pytest
from fastapi.testclient import TestClient
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import OK, UT_OK, FakeRunner
from test_hosted import TOKEN, hosted
from test_plan_api import root  # noqa: F401  (a pytest fixture: a small repository)
from test_task_checks import checking, packages_lab, working_check
from test_task_runs import Lab, finish

from skillforge.api import create_app
from skillforge.api.task_runs import StartCheckBody
from skillforge.conductor.checks import TEST_CHOICES
from skillforge.db import Database
from skillforge.providers import MockProvider


def unittest_ok(image, folder, argv, limits):
    return UT_OK if "unittest" in argv else OK


# ---- a whole check over HTTP --------------------------------------------------------------------------------------------------------------


def test_a_check_is_previewed_started_read_listed_and_deleted(make, root):
    lab = checking(make, root, FakeRunner(unittest_ok))
    c, rid = lab.env.client, lab.rid
    pre = c.get(f"/api/task-runs/{rid}/checks/preview")
    assert pre.status_code == 200 and pre.json()["files"] == ["src/util.py"] and [t["id"] for t in pre.json()["tests"]] == ["python-unittest"]
    assert pre.json()["sandbox"]["available"] is True and "Nothing leaves this computer" in pre.json()["sends"]
    made = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "python-unittest"})
    assert made.status_code == 201 and made.json()["status"] == "done" and made.json()["run_id"] == rid
    cid = made.json()["id"]
    assert [k["id"] for k in made.json()["result"]["checks"]] == ["same_files", "patch_applies", "compiles", "tests"]
    got = c.get(f"/api/task-runs/{rid}/checks/{cid}")
    assert got.status_code == 200 and got.json() == made.json()
    assert [x["id"] for x in c.get(f"/api/task-runs/{rid}/checks").json()] == [cid]
    assert c.delete(f"/api/task-runs/{rid}/checks/{cid}").json() == {"deleted": True}
    assert c.get(f"/api/task-runs/{rid}/checks/{cid}").status_code == 404
    assert c.get(f"/api/task-runs/{rid}/checks").json() == []


def test_the_preview_route_is_not_read_as_a_check_id(make, root):
    lab = checking(make, root)
    r = lab.env.client.get(f"/api/task-runs/{lab.rid}/checks/preview")
    assert r.status_code == 200 and r.json()["run_id"] == lab.rid  # a preview, not "no such check"
    unknown = "0" * 32
    missing_run = lab.env.client.get(f"/api/task-runs/{unknown}/checks/preview")
    assert missing_run.status_code == 404 and missing_run.json()["detail"] == "There is no such run."
    missing_check = lab.env.client.get(f"/api/task-runs/{lab.rid}/checks/{unknown}")
    assert missing_check.status_code == 404 and missing_check.json()["detail"] == "There is no such check."


# ---- the body ---------------------------------------------------------------------------------------------------------------------------------


def test_a_body_with_an_unknown_command_or_field_is_refused_and_nothing_starts(make, root):
    lab = checking(make, root)
    c = lab.env.client
    for bad in ({"tests": "pytest"}, {"tests": "none", "extra": 1}, {}, {"tests": 5}, {"tests": None}, {"tests": ["none"]}):
        assert c.post(f"/api/task-runs/{lab.rid}/checks", json=bad).status_code == 422, bad
    assert c.get(f"/api/task-runs/{lab.rid}/checks").json() == [] and lab.runner.calls == []


def test_the_body_lists_exactly_the_commands_the_checks_know():
    assert set(typing.get_args(StartCheckBody.model_fields["tests"].annotation)) == set(TEST_CHOICES)  # the route's list and the service's list cannot drift apart


# ---- slice AV: the folder, the install and the confirmation -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"tests": "none", "folder": "../x"}, {"tests": "none", "folder": "/abs"}, {"tests": "none", "folder": "a" * 201}, {"tests": "none", "folder": "back end"}, {"tests": "none", "folder": 5},
        {"tests": "python-unittest", "install": "yes"}, {"tests": "python-unittest", "install": 1}, {"tests": "python-unittest", "install": None},
        {"tests": "python-unittest", "confirm_packages_sent": "true"}, {"tests": "python-unittest", "confirm_packages_sent": 1}, {"tests": "none", "extra": 1},
    ],
)
def test_the_new_fields_are_checked_by_the_body_before_the_service_is_asked(make, repo, bad):
    lab = packages_lab(make, repo)
    c = lab.env.client
    assert c.post(f"/api/task-runs/{lab.rid}/checks", json=bad).status_code == 422, bad  # a real true or false, a plain folder: nothing is coaxed into one
    assert c.get(f"/api/task-runs/{lab.rid}/checks").json() == [] and lab.runner.calls == [] and lab.installer.calls == []


def test_the_new_fields_default_to_the_project_folder_and_no_install():
    body = StartCheckBody(tests="none")
    assert (body.folder, body.install, body.confirm_packages_sent) == ("", False, False)
    assert StartCheckBody(tests="none", folder="backend\\").folder == "backend"  # written in its one plain form, like the service reads it


def test_a_check_with_a_folder_and_an_install_is_previewed_started_and_read_over_http(make, repo):
    lab = packages_lab(make, repo)
    c, rid = lab.env.client, lab.rid
    pre = c.get(f"/api/task-runs/{rid}/checks/preview").json()
    assert {(t["folder"], t["id"]) for t in pre["tests"]} >= {("backend", "python-pytest"), ("backend", "python-unittest"), ("svc", "python-unittest")}
    assert all(set(t) == {"id", "folder", "label", "install", "selection"} for t in pre["tests"]) and "pypi.org" in pre["sends_packages"] and pre["limits"]["install_timeout_s"] == 300  # slice CB: `selection`
    made = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "python-unittest", "folder": "backend", "install": True, "confirm_packages_sent": True})
    assert made.status_code == 201 and made.json()["request"] == {"folder": "backend", "install": True}
    assert [k["id"] for k in made.json()["result"]["checks"]] == ["same_files", "packages", "patch_applies", "compiles", "tests"]
    assert c.get(f"/api/task-runs/{rid}/checks/{made.json()['id']}").json() == made.json()
    assert lab.installer.calls[0]["allow_network"] is True


def test_an_install_without_the_confirmation_is_a_400_in_words_and_sends_nothing(make, repo):
    lab = packages_lab(make, repo)
    c, rid = lab.env.client, lab.rid
    refused = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "python-unittest", "folder": "backend", "install": True})
    assert refused.status_code == 400 and "confirm" in refused.json()["detail"] and "names and versions" in refused.json()["detail"]
    none = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "none", "install": True})
    assert none.status_code == 400 and "Installing packages is for running tests" in none.json()["detail"]
    assert c.get(f"/api/task-runs/{rid}/checks").json() == [] and lab.installer.calls == [] and lab.runner.calls == []


# ---- refusals in words -------------------------------------------------------------------------------------------------------------------------


def test_a_conflict_is_409_and_a_bad_request_400_each_with_words(make, root):
    lab = checking(make, root)
    c, rid = lab.env.client, lab.rid
    working_check(lab)
    second = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "none"})
    assert second.status_code == 409 and "already going" in second.json()["detail"]
    node = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "node-test"})
    assert node.status_code == 400 and "no Node tests" in node.json()["detail"]
    going = next(x["id"] for x in c.get(f"/api/task-runs/{rid}/checks").json() if x["status"] == "working")
    stuck = c.delete(f"/api/task-runs/{rid}/checks/{going}")
    assert stuck.status_code == 409 and "still going" in stuck.json()["detail"]
    assert c.delete(f"/api/task-runs/{rid}").status_code == 409  # the run itself cannot be deleted under it


def test_a_run_with_no_edit_has_nothing_to_preview_or_check(make, root):
    lab = Lab(lambda brain: make(brain, check_runner=FakeRunner()), root, finish("Nothing to change."))
    rid = lab.start()["id"]
    c = lab.env.client
    for call in (c.get(f"/api/task-runs/{rid}/checks/preview"), c.post(f"/api/task-runs/{rid}/checks", json={"tests": "none"})):
        assert call.status_code == 400 and "proposed no edit" in call.json()["detail"]


# ---- whose it is -----------------------------------------------------------------------------------------------------------------------------


def test_every_route_acts_for_the_person_the_request_names(make, root, monkeypatch):
    lab = checking(make, root)
    c, rid = lab.env.client, lab.rid
    mine = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "none"}).json()["id"]
    monkeypatch.setattr("skillforge.api.task_runs.user_id", lambda request: "f" * 32)  # somebody else
    calls = [
        c.get(f"/api/task-runs/{rid}/checks/preview"), c.post(f"/api/task-runs/{rid}/checks", json={"tests": "none"}), c.get(f"/api/task-runs/{rid}/checks"),
        c.get(f"/api/task-runs/{rid}/checks/{mine}"), c.delete(f"/api/task-runs/{rid}/checks/{mine}"),
    ]
    assert [r.status_code for r in calls] == [404] * 5
    assert {r.json()["detail"] for r in calls} == {"There is no such run."}  # the very answer for a run that never existed
    monkeypatch.undo()
    assert c.get(f"/api/task-runs/{rid}/checks/{mine}").status_code == 200  # untouched


# ---- the folder's path ---------------------------------------------------------------------------------------------------------------------


def test_no_answer_holds_the_folders_path(make, root):
    lab = checking(make, root, FakeRunner(unittest_ok))
    c, rid = lab.env.client, lab.rid
    made = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "python-unittest"})
    seen = [c.get(f"/api/task-runs/{rid}/checks/preview").text, made.text, c.get(f"/api/task-runs/{rid}/checks").text, c.get(f"/api/task-runs/{rid}/checks/{made.json()['id']}").text]
    for text in seen:
        for where in (str(root), root.as_posix(), str(root).replace("\\", "\\\\"), str(root.parent), root.parent.as_posix()):
            assert where not in text


# ---- hosted ----------------------------------------------------------------------------------------------------------------------------------


def hosted_client(tmp_path):
    from skillforge.builder import Builder, JobRunner
    from skillforge.library import Library

    db = Database(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    db.migrate()
    lib = Library(tmp_path / "library")
    builder = Builder(db, lib, tmp_path / "builds", provider_factory=lambda: MockProvider([]), runner=JobRunner(inline=True), check_runner=FakeRunner())
    return TestClient(create_app(lib, builder=builder, hosted=hosted()), base_url="http://localhost"), builder, db


def test_every_check_route_is_off_in_the_hosted_version(tmp_path):
    client, builder, db = hosted_client(tmp_path)
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    rid = "0" * 32
    calls = [
        client.get(f"/api/task-runs/{rid}/checks/preview"), client.post(f"/api/task-runs/{rid}/checks", json={"tests": "none"}), client.get(f"/api/task-runs/{rid}/checks"),
        client.get(f"/api/task-runs/{rid}/checks/{rid}"), client.delete(f"/api/task-runs/{rid}/checks/{rid}"),
    ]
    assert [r.status_code for r in calls] == [403] * 5 and all("hosted" in r.json()["detail"] for r in calls)
    builder.runner.shutdown()
    db.close()


@pytest.mark.parametrize("method,path", [("get", "/api/task-runs/{r}/checks"), ("get", "/api/task-runs/{r}/checks/preview")])
def test_a_hosted_server_with_nobody_signed_in_refuses_the_check_routes_too(method, path, tmp_path):
    client, builder, db = hosted_client(tmp_path)
    assert getattr(client, method)(path.format(r="0" * 32)).status_code == 401  # nobody signed in: the same wall as every other route
    builder.runner.shutdown()
    db.close()
