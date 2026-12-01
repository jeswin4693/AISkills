"""Slice AS, task 4: runs of an approved plan over HTTP (docs/runner.md). The rules are in test_runner_*.py and the bookkeeping in test_task_runs.py; here: the routes, their bodies and
status codes, that every route is off in the hosted version, and that no answer holds the person's folder path.

Offline: a scripted model, a plan made and approved through the real plan routes, SQLite in a temp folder.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_hosted import TOKEN, hosted
from test_plan_api import root  # noqa: F401  (a pytest fixture: a small repository)
from test_task_runs import Lab, act, approved, ask, edit, finish, read

from skillforge.api import create_app
from skillforge.db import Database
from skillforge.providers import MockProvider


def start(lab: Lab, **body):
    return lab.env.client.post("/api/task-runs", json={"plan_id": lab.pid, "repo": str(lab.root), "confirm_contents_sent": True, **body})


# ---- a whole run over HTTP ---------------------------------------------------------------------------------------------------------------


def test_a_run_is_previewed_started_polled_answered_downloaded_listed_and_deleted(make, root):
    lab = Lab(make, root, read("src/util.py", 1, 3), ask("Which function?"), edit(), finish("Added the option."))
    c = lab.env.client
    pre = c.get("/api/task-runs/preview", params={"plan": lab.pid})
    assert pre.status_code == 200 and pre.json()["repo"] == "repo1" and pre.json()["reading_budget"] > 0 and "leaves this computer" in pre.json()["sends"]
    r = start(lab)
    assert r.status_code == 201 and r.json()["status"] == "paused" and r.json()["pause"]["kind"] == "question"
    rid, rev = r.json()["id"], r.json()["rev"]
    assert c.get(f"/api/task-runs/{rid}").json()["status"] == "paused"
    ans = c.post(f"/api/task-runs/{rid}/answer", json={"rev": rev, "text": "parse_config"})
    assert ans.status_code == 200 and ans.json()["status"] == "done" and ans.json()["answers"][0]["answer"] == "parse_config"
    patch = c.get(f"/api/task-runs/{rid}/patch")
    assert patch.status_code == 200 and patch.headers["content-type"].startswith("text/x-diff") and "attachment" in patch.headers["content-disposition"] and patch.headers["content-disposition"].endswith('.patch"')
    assert patch.content.startswith(b"diff --git a/src/util.py b/src/util.py\n")
    listed = c.get("/api/task-runs", params={"plan": lab.pid}).json()
    assert [x["id"] for x in listed] == [rid] and "steps" not in listed[0] and listed[0]["proposed"] == 1
    assert c.delete(f"/api/task-runs/{rid}").json() == {"deleted": True}
    assert c.get(f"/api/task-runs/{rid}").status_code == 404


def test_the_preview_route_is_not_read_as_a_run_id_and_needs_a_plan(make, root):
    lab = Lab(make, root)
    assert lab.env.client.get("/api/task-runs/preview").status_code == 422  # a missing plan, not "no such run"
    assert lab.env.client.get("/api/task-runs/preview", params={"plan": "0" * 32}).status_code == 404  # no such plan


# ---- refusals in words ---------------------------------------------------------------------------------------------------------------------


def test_a_start_without_the_consent_is_refused_in_words_and_nothing_starts(make, root):
    lab = Lab(make, root, finish())
    r = lab.env.client.post("/api/task-runs", json={"plan_id": lab.pid, "repo": str(root)})
    assert r.status_code == 400 and "contents" in r.json()["detail"]
    assert lab.env.client.get("/api/task-runs").json() == [] and lab.brain.prompts == []


def test_a_bad_body_is_refused_and_an_unknown_run_is_not_found(make, root):
    lab = Lab(make, root, finish())
    c = lab.env.client
    base = {"plan_id": lab.pid, "repo": str(root), "confirm_contents_sent": True}
    for bad in ({**base, "max_model_tokens": 5}, {**base, "max_model_tokens": 99_000_000}, {**base, "surprise": 1}, {"plan_id": lab.pid}):
        assert c.post("/api/task-runs", json=bad).status_code == 422
    unknown = "0" * 32
    assert c.post(f"/api/task-runs/{unknown}/answer", json={"rev": -1, "text": "x"}).status_code == 422
    assert c.post(f"/api/task-runs/{unknown}/answer", json={"rev": 0, "text": "x", "more": 1}).status_code == 422
    for call in (c.get(f"/api/task-runs/{unknown}"), c.post(f"/api/task-runs/{unknown}/answer", json={"rev": 0, "text": "x"}), c.post(f"/api/task-runs/{unknown}/continue", json={"rev": 0}),
                 c.post(f"/api/task-runs/{unknown}/stop", json={"rev": 0}), c.post(f"/api/task-runs/{unknown}/retry"), c.get(f"/api/task-runs/{unknown}/patch"), c.delete(f"/api/task-runs/{unknown}")):
        assert call.status_code == 404 and call.json()["detail"] == "There is no such run."


def test_a_stale_click_and_a_reopened_plan_are_a_409_with_words_and_the_run_stays_paused(make, root):
    lab = Lab(make, root, ask("Which function?"), finish())
    c = lab.env.client
    view = start(lab).json()
    stale = c.post(f"/api/task-runs/{view['id']}/answer", json={"rev": view["rev"] + 1, "text": "parse_config"})
    assert stale.status_code == 409 and "another window" in stale.json()["detail"]
    assert c.post(f"/api/task-runs/{view['id']}/continue", json={"rev": view["rev"]}).status_code == 409  # a question is not a budget
    assert c.post(f"/api/plans/{lab.pid}/reopen").status_code == 200
    reopened = c.post(f"/api/task-runs/{view['id']}/answer", json={"rev": view["rev"], "text": "parse_config"})
    assert reopened.status_code == 409 and "approved" in reopened.json()["detail"]
    assert c.get(f"/api/task-runs/{view['id']}").json()["status"] == "paused"
    assert c.post(f"/api/task-runs/{view['id']}/stop", json={"rev": view["rev"]}).json()["outcome"] == "stopped_by_person"


def test_a_run_of_an_open_plan_is_refused(make, root):
    lab = Lab(make, root)
    open_plan = lab.env.client.post("/api/plans", json={"task": "Add a --json option to parse_config in src/util.py.", "repo": str(root)}).json()["id"]
    r = lab.env.client.post("/api/task-runs", json={"plan_id": open_plan, "repo": str(root), "confirm_contents_sent": True})
    assert r.status_code == 409 and "Approve the plan first" in r.json()["detail"]


def test_a_run_with_no_edit_has_no_patch_and_says_so(make, root):
    lab = Lab(make, root, finish("Nothing to change."))
    view = start(lab).json()
    r = lab.env.client.get(f"/api/task-runs/{view['id']}/patch")
    assert r.status_code == 400 and "no edit" in r.json()["detail"]


def test_runs_are_listed_for_the_plan_asked_for_and_only_that_plan(make, root):
    lab = Lab(make, root, finish("one"), finish("two"))
    other = approved(lab.env, repo=str(root))
    mine = start(lab).json()
    theirs = lab.env.client.post("/api/task-runs", json={"plan_id": other["id"], "repo": str(root), "confirm_contents_sent": True}).json()
    c = lab.env.client
    assert [r["id"] for r in c.get("/api/task-runs", params={"plan": lab.pid}).json()] == [mine["id"]]
    assert [r["id"] for r in c.get("/api/task-runs", params={"plan": other["id"]}).json()] == [theirs["id"]]
    assert {r["id"] for r in c.get("/api/task-runs").json()} == {mine["id"], theirs["id"]}


def test_no_answer_holds_the_folders_path(make, root):
    lab = Lab(make, root, read("src/util.py", 1, 3), act("list_folder"), edit(), finish())
    c = lab.env.client
    view = start(lab).json()
    seen = [
        c.get("/api/task-runs/preview", params={"plan": lab.pid}).text, c.get(f"/api/task-runs/{view['id']}").text, c.get("/api/task-runs").text,
        c.get(f"/api/task-runs/{view['id']}/patch").text, start(lab).text,
    ]
    for text in seen:
        for where in (str(root), root.as_posix(), str(root).replace("\\", "\\\\")):
            assert where not in text


# ---- hosted ----------------------------------------------------------------------------------------------------------------------------------


def test_every_task_run_route_is_off_in_the_hosted_version(tmp_path):
    from skillforge.builder import Builder, JobRunner
    from skillforge.library import Library

    db = Database(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    db.migrate()
    lib = Library(tmp_path / "library")
    builder = Builder(db, lib, tmp_path / "builds", provider_factory=lambda: MockProvider([]), runner=JobRunner(inline=True))
    client = TestClient(create_app(lib, builder=builder, hosted=hosted()), base_url="http://localhost")
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    rid = "0" * 32
    calls = [
        client.get("/api/task-runs/preview", params={"plan": rid}), client.post("/api/task-runs", json={"plan_id": rid, "repo": "x", "confirm_contents_sent": True}),
        client.get("/api/task-runs"), client.get(f"/api/task-runs/{rid}"), client.post(f"/api/task-runs/{rid}/answer", json={"rev": 0, "text": "x"}),
        client.post(f"/api/task-runs/{rid}/continue", json={"rev": 0}), client.post(f"/api/task-runs/{rid}/stop", json={"rev": 0}), client.post(f"/api/task-runs/{rid}/retry"),
        client.get(f"/api/task-runs/{rid}/patch"), client.delete(f"/api/task-runs/{rid}"),
    ]
    assert [r.status_code for r in calls] == [403] * 10 and all("hosted" in r.json()["detail"] for r in calls)
    builder.runner.shutdown()
    db.close()


@pytest.mark.parametrize("method,path", [("get", "/api/task-runs"), ("get", "/api/task-runs/preview?plan=x")])
def test_a_hosted_server_with_nobody_signed_in_refuses_the_task_run_routes_too(method, path, tmp_path):
    from skillforge.builder import Builder, JobRunner
    from skillforge.library import Library

    db = Database(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    db.migrate()
    lib = Library(tmp_path / "library")
    builder = Builder(db, lib, tmp_path / "builds", provider_factory=lambda: MockProvider([]), runner=JobRunner(inline=True))
    client = TestClient(create_app(lib, builder=builder, hosted=hosted()), base_url="http://localhost")
    assert getattr(client, method)(path).status_code == 401  # nobody signed in: the same wall as every other route
    builder.runner.shutdown()
    db.close()
