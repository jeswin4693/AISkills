"""Slice AQ: the suite with the enforcement hook over HTTP. The hook is added only when the request asks for it (`?hooks=1`): the person is asked first, because it runs on their machine.
Everything else about the routes is unchanged (test_suite_api.py). Offline: a mock model, SQLite in a temp folder."""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_plan_sessions import answers_for, ready
from test_suite_api import approved

from skillforge.conductor.suite import SuiteError
from skillforge.results import FAILED, CheckResult

HOOK_FILES = ["hooks/enforce-task-files.py", "hooks/hooks.json", "hooks/record-approval.py"]  # the plan these tests make is a feature (tier 2): it has phases to approve, so slice BN adds the recorder


def get(env, pid, what="suite", hooks: str | None = None):
    return env.client.get(f"/api/plans/{pid}/{what}", params={} if hooks is None else {"hooks": hooks})


def paths(body: dict) -> list[str]:
    return [f["path"] for f in body["files"]]


def test_without_the_parameter_the_suite_has_no_hook(make):
    env = make(answers_for())
    body = get(env, approved(env)["id"]).json()
    assert body["hooks"] is False and body["guard"] is None and body["recorder"] is None and not [p for p in paths(body) if p.startswith("hooks/")]


@pytest.mark.parametrize("value", ["0", "false", "no"])
def test_a_false_value_is_the_same_as_none(make, value):
    env = make(answers_for())
    pid = approved(env)["id"]
    assert get(env, pid, hooks=value).json() == get(env, pid).json()


@pytest.mark.parametrize("value", ["1", "true", "yes"])
def test_asking_for_the_hook_adds_the_guard_its_hooks_file_and_its_policy(make, value):
    env = make(answers_for())
    doc = approved(env)
    body = get(env, doc["id"], hooks=value).json()
    name = body["name"]
    assert body["hooks"] is True and body["guard"]["title"] and "shell" in body["guard"]["summary"]
    assert sorted(p for p in paths(body) if p.startswith("hooks/")) == HOOK_FILES and f"skills/{name}/files/task-policy.json" in paths(body)
    roles = {f["path"]: f["role"] for f in body["files"]}
    assert roles["hooks/hooks.json"] == roles["hooks/enforce-task-files.py"] == roles["hooks/record-approval.py"] == "hook" and roles[f"skills/{name}/files/task-policy.json"] == "data"
    assert body["recorder"]["title"] and "signature" in body["recorder"]["summary"]  # the page is told about the second hook, and what it is not
    assert [c for c in body["checks"] if c["status"] == FAILED] == [], [c for c in body["checks"] if c["status"] == FAILED]
    proof = next(c for c in body["checks"] if c["name"].startswith("the guard accepts the files"))
    assert proof["status"] == "passed"  # on the allowed files of a REAL plan made by the app, not only on a fixture
    assert next(c for c in body["checks"] if c["name"] == "Claude Code ran the guard")["status"] == "not run"


def test_the_policy_of_the_real_plan_lists_the_same_files_as_its_rules_file(make):
    env = make(answers_for())
    body = get(env, approved(env)["id"], hooks="1").json()
    name = body["name"]
    policy = json.loads(next(f for f in body["files"] if f["path"].endswith("task-policy.json"))["text"])
    rules = next(f for f in body["files"] if f["path"].endswith("files/rules.md"))["text"]
    assert policy["task"] == name and all(f"`{n}`" in rules for n in policy["allowed"])


def test_the_zip_with_the_hook_holds_exactly_the_files_of_the_preview_and_is_the_same_every_time(make):
    env = make(answers_for())
    doc = approved(env)
    body = get(env, doc["id"], hooks="1").json()
    r = get(env, doc["id"], "suite.zip", hooks="1")
    assert r.status_code == 200 and r.headers["content-disposition"] == f'attachment; filename="{body["name"]}.zip"'
    with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
        assert sorted(archive.namelist()) == sorted(f"{body['name']}/{p}" for p in paths(body))
        assert all(archive.read(f"{body['name']}/{f['path']}").decode("utf-8") == f["text"] for f in body["files"])
    assert get(env, doc["id"], "suite.zip", hooks="1").content == r.content
    assert get(env, doc["id"], "suite.zip").content != r.content  # and it is not the zip without the hook


def test_the_zip_is_only_a_suite_with_the_hook_when_the_request_says_so(make):
    env = make(answers_for())
    doc = approved(env)
    with zipfile.ZipFile(io.BytesIO(get(env, doc["id"], "suite.zip").content)) as archive:
        assert not [n for n in archive.namelist() if "/hooks/" in n]


@pytest.mark.parametrize("value", ["maybe", "2", "", "on off"])
def test_a_value_that_is_not_a_yes_or_a_no_is_refused(make, value):
    env = make(answers_for())
    assert get(env, approved(env)["id"], hooks=value).status_code == 422


@pytest.mark.parametrize("what", ["suite", "suite.zip"])
def test_a_plan_that_is_not_approved_makes_no_suite_with_the_hook_either(make, what):
    env = make(answers_for())
    r = get(env, ready(env)["id"], what, hooks="1")
    assert r.status_code == 409 and "Approve the plan first" in r.json()["detail"]


def test_a_suite_whose_proof_failed_is_not_handed_over_even_though_the_preview_still_shows_it(make, monkeypatch):
    env = make(answers_for())
    doc = approved(env)
    import skillforge.api.plan as api_plan

    monkeypatch.setattr(api_plan, "check_suite", lambda suite: [CheckResult("the guard accepts the files", FAILED, "it refused a file")])
    r = get(env, doc["id"], "suite.zip", hooks="1")
    assert r.status_code == 400 and "did not pass its checks" in r.json()["detail"] and "the guard accepts the files" in r.json()["detail"]
    assert get(env, doc["id"], hooks="1").status_code == 200


def test_a_plan_the_guard_cannot_hold_is_refused_in_words(make, monkeypatch):
    env = make(answers_for())
    doc = approved(env)
    import skillforge.api.plan as api_plan

    def too_many(*args, **kwargs):
        raise SuiteError("The plan lets the work change 5,001 files, and the guard can hold at most 5,000.")

    monkeypatch.setattr(api_plan, "build_suite", too_many)
    r = get(env, doc["id"], hooks="1")
    assert r.status_code == 400 and "5,000" in r.json()["detail"]
