"""Slice AP: the suite over HTTP. A suite is made only from an APPROVED plan whose record is intact; it is made again each time (nothing is stored), with the same bytes, and no model is
asked. Offline: a mock model, SQLite in a temp folder. The rendering itself is in test_suite.py."""

from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_hosted import TOKEN, hosted
from test_plan_api import broken
from test_plan_sessions import COMPLETE_Q, answers_for, approve, ready

from skillforge.api import create_app
from skillforge.builder import SessionNotFound
from skillforge.db import Database, PlanSession
from skillforge.providers import MockProvider
from skillforge.results import FAILED, CheckResult


def approved(env) -> dict:
    """A kept plan with its blocking questions answered and the plan approved: the approved plan as the page reads it."""
    doc = ready(env)
    r = approve(env, doc["id"], doc["rev"])
    assert r.status_code == 200, r.text
    return r.json()


def get(env, pid, what="suite"):
    return env.client.get(f"/api/plans/{pid}/{what}")


# ---- an approved plan ------------------------------------------------------------------------------------------


def test_an_approved_plan_makes_a_suite_named_from_its_fingerprint_with_every_check_that_ran(make):
    env = make(answers_for())
    doc = approved(env)
    r = get(env, doc["id"])
    body = r.json()
    assert r.status_code == 200 and body["name"] == "task-" + doc["approval"]["fingerprint"][:8]
    paths = [f["path"] for f in body["files"]]
    assert f"skills/{body['name']}/SKILL.md" in paths and ".claude-plugin/plugin.json" in paths and f"skills/{body['name']}/files/00-plan.md" in paths
    assert [c for c in body["checks"] if c["status"] == FAILED] == [] and any(c["status"] == "not run" for c in body["checks"])
    assert all({"path", "role", "size", "tokens", "text"} <= set(f) for f in body["files"]) and body["skills_tokens"] > 0
    assert [p["id"] for p in body["phases"]] == ["requirements", "design", "tasks", "implement", "test", "review", "report"]


def test_the_plan_file_in_the_suite_is_the_approved_text_with_the_persons_answers(make):
    env = make(answers_for())
    doc = approved(env)
    body = get(env, doc["id"]).json()
    plan_file = next(f for f in body["files"] if f["path"].endswith("files/00-plan.md"))
    assert plan_file["text"] == doc["plan"]["markdown"] and COMPLETE_Q["0"] in plan_file["text"] and "**APPROVED**" in plan_file["text"]


def test_the_suite_is_made_again_with_the_same_bytes_and_no_model_is_asked(make):
    env = make(answers_for())
    doc = approved(env)
    calls = len(env.mock.calls)
    first, second = get(env, doc["id"]).json(), get(env, doc["id"]).json()
    assert first == second and len(env.mock.calls) == calls
    env.builder.provider_factory = broken()  # not even a key is needed
    assert get(env, doc["id"]).status_code == 200 and get(env, doc["id"], "suite.zip").status_code == 200


# ---- the zip ----------------------------------------------------------------------------------------------------


def test_the_zip_holds_exactly_the_files_of_the_preview_under_a_folder_named_like_the_suite(make):
    env = make(answers_for())
    doc = approved(env)
    body = get(env, doc["id"]).json()
    r = get(env, doc["id"], "suite.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"] == f'attachment; filename="{body["name"]}.zip"'
    with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
        assert sorted(archive.namelist()) == sorted(f"{body['name']}/{f['path']}" for f in body["files"])
        assert all(archive.read(f"{body['name']}/{f['path']}").decode("utf-8") == f["text"] for f in body["files"])
    assert get(env, doc["id"], "suite.zip").content == r.content  # the same bytes every time


def test_a_suite_that_did_not_pass_its_checks_is_not_handed_over_as_a_zip(make, monkeypatch):
    env = make(answers_for())
    doc = approved(env)
    import skillforge.api.plan as api_plan

    monkeypatch.setattr(api_plan, "check_suite", lambda suite: [CheckResult("a check", FAILED, "it failed")])
    r = get(env, doc["id"], "suite.zip")
    assert r.status_code == 400 and "did not pass its checks" in r.json()["detail"] and "a check" in r.json()["detail"]
    assert get(env, doc["id"]).status_code == 200  # the preview still shows it, with the failed check, so the person can see why


# ---- only an approved plan with an intact record -----------------------------------------------------------------


@pytest.mark.parametrize("what", ["suite", "suite.zip"])
def test_a_plan_that_is_not_approved_makes_no_suite(make, what):
    env = make(answers_for())
    doc = ready(env)
    r = get(env, doc["id"], what)
    assert r.status_code == 409 and "Approve the plan first" in r.json()["detail"]


def test_reopening_an_approved_plan_takes_its_suite_away(make):
    env = make(answers_for())
    doc = approved(env)
    assert get(env, doc["id"]).status_code == 200
    assert env.client.post(f"/api/plans/{doc['id']}/reopen").status_code == 200
    assert get(env, doc["id"]).status_code == 409


@pytest.mark.parametrize("what", ["suite", "suite.zip"])
def test_a_record_that_changed_after_the_approval_makes_no_suite(make, what):
    env = make(answers_for())
    doc = approved(env)
    with env.db.session() as s:  # an answer changed in the database behind the app's back: the fingerprint no longer matches
        row = s.get(PlanSession, doc["id"])
        s.execute(update(PlanSession).where(PlanSession.id == doc["id"]).values(answers={**row.answers, "questions": {**row.answers["questions"], "0": "Changed by hand."}}))
    r = get(env, doc["id"], what)
    assert r.status_code == 400 and "changed after it was approved" in r.json()["detail"]


# ---- other people, other ids, hosted ---------------------------------------------------------------------------------


def test_another_persons_plan_makes_no_suite_and_looks_like_one_that_never_existed(make):
    env = make(answers_for())
    doc = approved(env)
    sessions = env.builder.plans
    with pytest.raises(SessionNotFound) as theirs:
        sessions.suite_source(doc["id"], user="a1" * 16)
    with pytest.raises(SessionNotFound) as never:
        sessions.suite_source("0" * 32, user="a1" * 16)
    assert str(theirs.value) == str(never.value) == "There is no such plan."


@pytest.mark.parametrize("pid", ["nope", "../etc", "0" * 31, "G" * 32])
def test_an_id_that_is_not_a_plan_id_makes_no_suite(make, pid):
    env = make(answers_for())
    assert get(env, pid).status_code == 404 and get(env, pid, "suite.zip").status_code == 404


def test_the_suite_routes_are_off_in_the_hosted_version(tmp_path):
    from skillforge.builder import Builder, JobRunner
    from skillforge.library import Library

    db = Database(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    db.migrate()
    lib = Library(tmp_path / "library")
    builder = Builder(db, lib, tmp_path / "builds", provider_factory=lambda: MockProvider(answers_for(3)), runner=JobRunner(inline=True))
    client = TestClient(create_app(lib, builder=builder, hosted=hosted()), base_url="http://localhost")
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    pid = "0" * 32
    calls = [client.get(f"/api/plans/{pid}/suite"), client.get(f"/api/plans/{pid}/suite.zip")]
    assert [r.status_code for r in calls] == [403, 403] and all("hosted" in r.json()["detail"] for r in calls)
    builder.runner.shutdown()
    db.close()
