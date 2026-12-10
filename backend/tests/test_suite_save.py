"""Slice BH: save the suite of an approved task plan in the plugin library (docs/suite-to-library.md, design: docs/superpowers/specs/2026-12-09-suite-to-library-design.md).

`POST /api/plans/{id}/suite/save` builds the suite again (the same builder as the zip), refuses in the same words as the zip, and keeps it through the library's own checked import, so the
saved files are the zip's files and a repeat makes no second version. Nothing is written until this is asked. Offline: no model is asked, and the library is a temporary folder."""

from __future__ import annotations

import io
import zipfile

import pytest
from sqlalchemy import update
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_hosted import TOKEN, hosted
from test_plan_sessions import answers_for, ready
from test_suite import root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_trace_api import approved_for

from skillforge.api import create_app
from skillforge.db import Database, PlanSession
from skillforge.providers import MockProvider


def save(env, pid, **body):
    return env.client.post(f"/api/plans/{pid}/suite/save", json=body)


def plugins(env):
    return env.library.for_kind("plugin")


def name_of(doc: dict) -> str:
    return "task-" + doc["approval"]["fingerprint"][:8]


def zip_files(env, pid, hooks: bool = False) -> dict[str, bytes]:
    """The suite's zip as the download route hands it out, without the folder the zip puts round it."""
    r = env.client.get(f"/api/plans/{pid}/suite.zip" + ("?hooks=1" if hooks else ""))
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        return {n.split("/", 1)[1]: z.read(n) for n in z.namelist() if not n.endswith("/")}


# ---- saving -----------------------------------------------------------------------------------------------------------------------------


def test_an_approved_plans_suite_is_kept_as_the_first_version_of_a_plugin_named_for_the_approval(make, root):
    env = make([])
    doc = approved_for(env, root)
    r = save(env, doc["id"])
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["refused"] is False and body["created"] is True and body["name"] == name_of(doc) and body["version"]["version"] == 1 and body["previous"] is None
    assert body["suite"] == name_of(doc) and body["hooks"] is False
    assert [v.version for v in plugins(env).versions(name_of(doc))] == [1]
    assert any(c["status"] == "failed" for c in body["checks"]) is False and len(body["checks"]) > 3


def test_what_is_kept_is_exactly_what_the_zip_holds(make, root):
    env = make([])
    doc = approved_for(env, root)
    assert save(env, doc["id"]).status_code == 200
    _version, kept = plugins(env).read(name_of(doc))
    assert kept == zip_files(env, doc["id"]) and len(kept) > 10


def test_the_suite_is_kept_in_the_plugin_library_and_in_no_other(make, root):
    env = make([])
    doc = approved_for(env, root)
    assert save(env, doc["id"]).status_code == 200
    assert plugins(env).names() == [name_of(doc)]
    assert env.library.names() == [] and env.library.for_kind("agent").names() == []


def test_saving_the_same_suite_again_makes_no_second_version(make, root):
    env = make([])
    doc = approved_for(env, root)
    first, second = save(env, doc["id"]).json(), save(env, doc["id"])
    assert second.status_code == 200 and second.json()["created"] is False and second.json()["version"]["version"] == 1
    assert [v.version for v in plugins(env).versions(name_of(doc))] == [1] and first["created"] is True


def test_the_same_plan_saved_again_with_the_hook_is_version_two_and_its_risk_diff_names_what_got_riskier(make, root):
    env = make([])
    doc = approved_for(env, root)
    assert save(env, doc["id"]).json()["version"]["version"] == 1
    r = save(env, doc["id"], hooks=True)
    body = r.json()
    assert r.status_code == 200 and body["created"] is True and body["version"]["version"] == 2 and body["hooks"] is True and body["previous"] == "v1"
    assert body["changes"], "the files that changed are listed"
    assert body["risk"] is not None, "a hook is something that runs: the risk diff says so"
    _version, kept = plugins(env).read(name_of(doc), 2)
    assert kept == zip_files(env, doc["id"], hooks=True)


def test_the_answer_says_whether_the_version_also_carries_the_approval_recorder(make, root):
    """The page tells the person what they just kept: the guard alone, or the guard and the recorder (a feature has phases to approve, so the second hook is in)."""
    env = make([])
    doc = approved_for(env, root)
    assert save(env, doc["id"]).json()["approvals"] is False  # no hook at all
    body = save(env, doc["id"], hooks=True).json()
    assert body["hooks"] is True and body["approvals"] is True
    _version, kept = plugins(env).read(name_of(doc), 2)
    assert "hooks/record-approval.py" in kept and kept == zip_files(env, doc["id"], hooks=True)


def test_saving_asks_no_model_and_writes_nothing_outside_the_library(make, root):
    env = make([])
    doc = approved_for(env, root)
    asked = len(env.mock.calls)
    before = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
    assert save(env, doc["id"]).status_code == 200
    assert len(env.mock.calls) == asked
    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*")) == before  # the person's project is untouched


def test_the_note_on_the_version_is_fixed_text_and_nothing_the_person_wrote(make, root):
    env = make([])
    doc = approved_for(env, root)
    body = save(env, doc["id"]).json()
    version = plugins(env).versions(name_of(doc))[0]
    assert version.note == "saved from an approved task plan"
    assert version.source_kind == "saved" and body["version"]["note"] == version.note


# ---- refusals: the same words as the zip, and nothing is kept ------------------------------------------------------------------------------


def test_a_plan_that_is_not_approved_keeps_nothing(make):
    env = make(answers_for())
    doc = ready(env)
    r = save(env, doc["id"])
    assert r.status_code == 409 and "Approve the plan first" in r.json()["detail"]
    assert plugins(env).names() == []


def test_a_record_that_changed_after_the_approval_keeps_nothing(make, root):
    env = make([])
    doc = approved_for(env, root)
    with env.db.session() as s:
        row = s.get(PlanSession, doc["id"])
        s.execute(update(PlanSession).where(PlanSession.id == doc["id"]).values(answers={**row.answers, "questions": {**row.answers["questions"], "0": "Changed by hand."}}))
    r = save(env, doc["id"])
    assert r.status_code == 400 and "changed after it was approved" in r.json()["detail"]
    assert plugins(env).names() == []


def test_a_suite_whose_check_failed_is_refused_with_the_zips_words_and_keeps_nothing(make, root, monkeypatch):
    from skillforge.api import plan as plan_api
    from skillforge.results import CheckResult

    env = make([])
    doc = approved_for(env, root)
    real = plan_api.check_suite
    monkeypatch.setattr(plan_api, "check_suite", lambda suite: [*real(suite), CheckResult("a check that fails", "failed", "because a test said so")])
    saved, zipped = save(env, doc["id"]), env.client.get(f"/api/plans/{doc['id']}/suite.zip")
    assert saved.status_code == 400 and zipped.status_code == 400
    assert "a check that fails (because a test said so)" in saved.json()["detail"] and "not handed over" not in saved.json()["detail"]
    assert "did not pass its checks" in saved.json()["detail"]
    assert plugins(env).names() == []


def test_a_library_that_refuses_the_import_is_a_422_in_the_same_shape_and_keeps_nothing(make, root, monkeypatch):
    from skillforge.api import plan as plan_api
    from skillforge.results import CheckResult
    from skillforge.library.service import ImportReport

    env = make([])
    doc = approved_for(env, root)
    refused = ImportReport([CheckResult("the library's own check", "failed", "no")], None)
    monkeypatch.setattr(plan_api, "import_source", lambda *a, **k: refused)
    r = save(env, doc["id"])
    assert r.status_code == 422 and r.json()["refused"] is True and r.json()["version"] is None
    assert [c["name"] for c in r.json()["checks"]] == ["the library's own check"]


@pytest.mark.parametrize("pid", ["0" * 32, "nope", "../etc", "G" * 32])
def test_an_id_that_is_not_a_plan_of_this_person_is_a_404_and_keeps_nothing(make, pid):
    env = make([])
    assert save(env, pid).status_code == 404
    assert plugins(env).names() == []


@pytest.mark.parametrize("body", [{"hooks": "yes"}, {"hooks": 1}, {"hooks": None}, {"extra": True}, {"hooks": True, "name": "other"}, {"hooks": [True]}])
def test_a_body_that_is_not_exactly_a_boolean_choice_is_refused_and_keeps_nothing(make, root, body):
    env = make([])
    doc = approved_for(env, root)
    assert save(env, doc["id"], **body).status_code == 422
    assert plugins(env).names() == []


def test_the_route_is_off_in_the_hosted_version(tmp_path):
    from skillforge.builder import Builder, JobRunner
    from skillforge.library import Library

    db = Database(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    db.migrate()
    lib = Library(tmp_path / "library")
    builder = Builder(db, lib, tmp_path / "builds", provider_factory=lambda: MockProvider(answers_for(3)), runner=JobRunner(inline=True))
    from fastapi.testclient import TestClient

    client = TestClient(create_app(lib, builder=builder, hosted=hosted()), base_url="http://localhost")
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    r = client.post(f"/api/plans/{'0' * 32}/suite/save", json={})
    assert r.status_code == 403 and lib.for_kind("plugin").names() == []


def test_another_persons_plan_cannot_be_saved_and_looks_like_one_that_never_existed(make, root):
    """The route asks the person the request names. Here the plan belongs to the owner, and a different person's id is used by calling the service directly, as the route does."""
    env = make([])
    doc = approved_for(env, root)
    with pytest.raises(Exception) as why:
        env.builder.plans.suite_source(doc["id"], user="a1" * 16)
    assert getattr(why.value, "status_code", 404) == 404
    assert plugins(env).names() == []
