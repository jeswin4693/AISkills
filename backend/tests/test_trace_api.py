"""Slice BF: `POST /api/plans/{id}/trace`, the chain of an approved plan for a project folder (docs/trace-page.md).

The service itself is tested in `test_trace_view.py`; this file tests the ROUTE: its gates (approved, intact, hosted, another person's plan, the body), that it asks no model and writes
nothing, and that the answer never holds the person's folder path. A plan with a real repository is made through the API, as the page makes it, so the allowed list is not empty."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_hosted import TOKEN, hosted
from test_plan_sessions import answers_for, ready
from test_suite import TASK, root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_trace_chain import DESIGN, REQUIREMENTS, RESULTS, TASKS, TEST_FILE

from skillforge.api import create_app
from skillforge.db import Database, PlanSession
from skillforge.providers import MockProvider


def approved_for(env, root, **options) -> dict:
    """An approved plan made for the small repository, the way the page makes one: a plan with `no_ai`, the kind and the tier raised, then approved."""
    made = env.client.post("/api/plans", json={"task": TASK, "repo": str(root), "no_ai": True, "kind": "feature", "tier": 2, **options})
    assert made.status_code == 201, made.text
    doc = made.json()
    done = env.client.post(f"/api/plans/{doc['id']}/approve", json={"rev": doc["rev"]})
    assert done.status_code == 200, done.text
    return done.json()


def write_results(project, name: str) -> None:
    task = project / ".skillforge" / "tasks" / name
    task.mkdir(parents=True, exist_ok=True)
    (project / "tests").mkdir(exist_ok=True)
    (project / "tests" / "test_util.py").write_text(TEST_FILE, encoding="utf-8")
    (task / "test-results.md").write_text(RESULTS, encoding="utf-8")


def write_chain(project, name: str) -> None:
    task = project / ".skillforge" / "tasks" / name
    task.mkdir(parents=True, exist_ok=True)
    (project / "tests").mkdir(exist_ok=True)
    (project / "tests" / "test_util.py").write_text(TEST_FILE, encoding="utf-8")
    for file, text in {"01-requirements.md": REQUIREMENTS, "02-design.md": DESIGN, "03-tasks.md": TASKS, "test-results.md": RESULTS}.items():
        (task / file).write_text(text, encoding="utf-8")


def trace(env, pid, folder, **extra):
    return env.client.post(f"/api/plans/{pid}/trace", json={"folder": str(folder), **extra})


# ---- the happy path and what it must not do -------------------------------------------------------------------------------------------------


def test_an_approved_plan_and_the_folder_its_agent_worked_in_give_the_chain_as_the_checker_says_it(make, root):
    env = make([])
    doc = approved_for(env, root)
    name = "task-" + doc["approval"]["fingerprint"][:8]
    write_chain(root, name)
    r = trace(env, doc["id"], root)
    body = r.json()
    assert r.status_code == 200 and body["outcome"] == "complete" and body["suite"] == name and body["project"] == root.name
    assert [row["id"] for row in body["rows"]] == ["R1", "R2"] and body["checked"] == {"allowed_files": True, "repository": True}
    assert "not_checked" in body and body["counts"]["passed"] == 2


def test_the_trace_asks_no_model_and_writes_nothing(make, root):
    env = make([])
    doc = approved_for(env, root)
    write_chain(root, "task-" + doc["approval"]["fingerprint"][:8])
    asked = len(env.mock.calls)
    before = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
    assert trace(env, doc["id"], root).status_code == 200
    assert len(env.mock.calls) == asked and sorted(p.relative_to(root).as_posix() for p in root.rglob("*")) == before


def test_a_task_folder_that_is_not_there_yet_says_nothing_to_trace_with_a_200(make, root):
    env = make([])
    doc = approved_for(env, root)
    r = trace(env, doc["id"], root)
    assert r.status_code == 200 and r.json()["outcome"] == "not_started"


def test_the_answer_never_holds_the_path_of_the_folder(make, root):
    env = make([])
    doc = approved_for(env, root)
    write_chain(root, "task-" + doc["approval"]["fingerprint"][:8])
    for r in (trace(env, doc["id"], root), trace(env, doc["id"], root / "nowhere")):
        assert json.dumps(str(root))[1:-1] not in r.text and str(root) not in r.text and json.dumps(str(root.parent))[1:-1] not in r.text


# ---- the gates ----------------------------------------------------------------------------------------------------------------------------


def test_a_plan_that_is_not_approved_has_no_task_files_to_trace(make, root):
    env = make(answers_for())
    doc = ready(env)
    r = trace(env, doc["id"], root)
    assert r.status_code == 409 and "Approve the plan first" in r.json()["detail"]


def test_a_record_that_changed_after_the_approval_is_refused(make, root):
    env = make([])
    doc = approved_for(env, root)
    with env.db.session() as s:
        row = s.get(PlanSession, doc["id"])
        s.execute(update(PlanSession).where(PlanSession.id == doc["id"]).values(answers={**row.answers, "questions": {**row.answers["questions"], "0": "Changed by hand."}}))
    r = trace(env, doc["id"], root)
    assert r.status_code == 400 and "changed after it was approved" in r.json()["detail"]


def test_a_plan_of_tier_zero_has_nothing_to_trace_and_is_refused_in_words_that_are_true_for_it(make, root):
    env = make([])
    made = env.client.post("/api/plans", json={"task": "Fix a typo in the README of this project.", "repo": str(root), "no_ai": True, "kind": "docs"})
    doc = made.json()
    assert doc["plan"]["tier"]["tier"] == 0
    assert env.client.post(f"/api/plans/{doc['id']}/approve", json={"rev": doc["rev"]}).status_code == 200
    r = trace(env, doc["id"], root)
    assert r.status_code == 400 and "no requirements phase and no test phase" in r.json()["detail"] and "task files" not in r.json()["detail"]


def test_an_approved_plan_of_a_small_fix_gets_the_results_check(make, root):
    """Tier 1 has no requirements phase and a test phase: the route answers with the checker's results mode, the one `skillforge trace --results` runs."""
    env = make([])
    doc = approved_for(env, root, kind="bugfix", tier=None)
    assert doc["plan"]["tier"]["tier"] == 1
    name = "task-" + doc["approval"]["fingerprint"][:8]
    write_results(root, name)
    asked = len(env.mock.calls)
    r = trace(env, doc["id"], root)
    body = r.json()
    assert r.status_code == 200 and body["mode"] == "results" and body["outcome"] == "complete" and body["suite"] == name and body["rows"] == []
    assert [t["found"] for t in body["tests"]] == [True, True] and body["checked"] == {"repository": True} and "not_checked" in body
    assert len(env.mock.calls) == asked  # no model was asked
    assert json.dumps(str(root))[1:-1] not in r.text and str(root) not in r.text


@pytest.mark.parametrize("pid", ["0" * 32, "nope", "../etc", "G" * 32])
def test_an_id_that_is_not_a_plan_of_this_person_is_a_404(make, root, pid):
    assert trace(make([]), pid, root).status_code == 404


@pytest.mark.parametrize("folder", ["relative/folder", "\\\\server\\share", "https://github.com/acme/shop-api"])
def test_a_folder_that_cannot_be_read_is_a_400_with_words_and_no_path(make, root, folder):
    env = make([])
    doc = approved_for(env, root)
    r = env.client.post(f"/api/plans/{doc['id']}/trace", json={"folder": folder})
    assert r.status_code == 400 and r.json()["detail"] and folder not in r.text


def test_a_folder_that_is_a_file_or_missing_is_a_400(make, root):
    env = make([])
    doc = approved_for(env, root)
    assert trace(env, doc["id"], root / "src" / "util.py").status_code == 400 and trace(env, doc["id"], root / "gone").status_code == 400


@pytest.mark.parametrize("body", [{}, {"folder": ""}, {"folder": 5}, {"folder": "x" * 5000}, {"folder": "C:\\x", "suite": "task-ab12cd34"}, {"folder": "C:\\x", "allowed": ["a.py"]}])
def test_the_body_is_the_folder_and_nothing_else(make, root, body):
    env = make([])
    doc = approved_for(env, root)
    assert env.client.post(f"/api/plans/{doc['id']}/trace", json=body).status_code == 422


def test_the_route_is_a_post_only(make, root):
    env = make([])
    doc = approved_for(env, root)
    assert env.client.get(f"/api/plans/{doc['id']}/trace").status_code == 405


def test_the_route_is_off_in_the_hosted_version(tmp_path):
    from skillforge.builder import Builder, JobRunner
    from skillforge.library import Library

    db = Database(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    db.migrate()
    lib = Library(tmp_path / "library")
    builder = Builder(db, lib, tmp_path / "builds", provider_factory=lambda: MockProvider(answers_for(3)), runner=JobRunner(inline=True))
    client = TestClient(create_app(lib, builder=builder, hosted=hosted()), base_url="http://localhost")
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    r = client.post(f"/api/plans/{'0' * 32}/trace", json={"folder": str(tmp_path)})
    from skillforge.api.plan import TRACE_HOSTED_OFF

    assert r.status_code == 403
    # Its OWN words: the plan's refusal says a model would be used, and this route asks none.
    assert r.json()["detail"] == TRACE_HOSTED_OFF and "model" not in r.json()["detail"] and "skillforge trace" in r.json()["detail"]
