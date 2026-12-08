"""Slice AZ, task 7: the preview and the commit of an applied change over HTTP (docs/branch-commit.md). The rules are in test_commit_*.py, the bookkeeping in test_task_commits.py; here is only the shell
round them: the two routes, the body and its status codes, that both are off in the hosted version, that each acts for the person the request names, that the new static path does not shadow the Apply
paths, and that no answer holds the person's folder path or one of git's variables.

Offline: real git in a temporary repository under a temporary home, a scripted model for the run, SQLite in a temp folder.
"""

from __future__ import annotations

import typing

import pytest
from gitkit import HAS_GIT, git
from sqlalchemy.exc import OperationalError
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_hosted import TOKEN
from test_plan_api import root  # noqa: F401  (a pytest fixture: a small repository)
from test_task_applies import manual
from test_task_checks_api import hosted_client
from test_task_commits import applied_lab, branches, row

from skillforge.api.task_runs import CommitBody
from skillforge.builder import task_commits as service
from skillforge.conductor.apply import ACK_CODES

needs_git = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
KEYS = {"run_id", "allowed", "reasons", "branch", "subject", "author", "files", "digest", "check", "apply_status", "commit", "local"}
GOOD_FINGERPRINT = "0" * 16


def url(lab) -> str:
    return f"/api/task-runs/{lab.rid}/apply/commit"


def body(shown: dict, **over) -> dict:
    """What a page sends: the fingerprint, branch and subject it was shown, and the tick."""
    return {"digest": shown["digest"], "confirm_commit": True, "branch": shown["branch"], "subject": shown["subject"], **over}


# ---- the body ------------------------------------------------------------------------------------------------------------------------------------


def test_the_acknowledge_list_matches_the_service_constant():
    assert set(typing.get_args(CommitBody.model_fields["acknowledge"].annotation)) == {"", *ACK_CODES}  # the route's list and the service's list cannot drift apart


def test_the_body_has_no_default_for_the_confirmation_or_what_was_read():
    for field in ("confirm_commit", "digest", "branch", "subject"):
        assert CommitBody.model_fields[field].is_required(), field  # a body that forgot one is a 422, never a quiet "no"


# ---- a whole preview and commit over HTTP ----------------------------------------------------------------------------------------------------------


@needs_git
def test_a_preview_and_a_commit_over_http(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    c = lab.env.client
    pre = c.get(url(lab))
    assert pre.status_code == 200 and set(pre.json()) == KEYS and pre.json()["allowed"] is True and pre.json()["reasons"] == []
    assert branches(root) == []  # a preview makes nothing
    done = c.post(url(lab), json=body(pre.json(), subject="Rename the parser"))
    assert done.status_code == 201 and done.json()["status"] == "applied" and done.json()["commit"]["state"] == "committed"
    assert branches(root) == [pre.json()["branch"]] and done.json()["commit"]["branch"] == pre.json()["branch"]
    again = c.get(url(lab)).json()
    assert again["allowed"] is False and again["commit"]["state"] == "committed" and "already put on" in again["reasons"][0]
    assert c.get(f"/api/task-runs/{lab.rid}/apply").json()["apply"]["commit"]["state"] == "committed"  # the Apply page's own view carries it too


@needs_git
@pytest.mark.parametrize(
    "bad",
    [
        {"confirm_commit": "true"}, {"confirm_commit": 1}, {"confirm_commit": None}, {"confirm_commit": "yes"}, {"__drop": "confirm_commit"},  # a real true or false, and a tick that cannot be forgotten
        {"digest": "abc"}, {"digest": "G" * 16}, {"digest": "A" * 16}, {"digest": "a" * 17}, {"digest": 5}, {"digest": None}, {"__drop": "digest"},
        {"digest": "a" * 16 + "\n"},  # `$` must not accept a line break
        {"branch": "b" * 121}, {"branch": 5}, {"branch": None}, {"__drop": "branch"},
        {"subject": "s" * 301}, {"subject": 5}, {"subject": None}, {"__drop": "subject"},
        {"acknowledge": "worse"}, {"acknowledge": 1}, {"acknowledge": None}, {"extra": 1},
    ],
)
def test_a_bad_body_is_a_422_and_nothing_happens(make, root, tmp_path, monkeypatch, bad):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    c = lab.env.client
    sent = body(c.get(url(lab)).json())
    if "__drop" in bad:
        sent.pop(bad["__drop"])
    else:
        sent.update(bad)
    assert c.post(url(lab), json=sent).status_code == 422, bad
    assert branches(root) == [] and (row(lab).commit_state, row(lab).commit_error) == ("", "")  # no branch, nothing recorded


# ---- refusals in words -----------------------------------------------------------------------------------------------------------------------------


@needs_git
def test_conflicts_are_409_bad_requests_400_each_with_words(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    c = lab.env.client
    shown = c.get(url(lab)).json()
    no_tick = c.post(url(lab), json=body(shown, confirm_commit=False))
    assert no_tick.status_code == 400 and "Confirm" in no_tick.json()["detail"] and "Nothing was done" in no_tick.json()["detail"]
    other = c.post(url(lab), json=body(shown, digest=GOOD_FINGERPRINT))
    assert other.status_code == 409 and "not the change" in other.json()["detail"]
    wrong_branch = c.post(url(lab), json=body(shown, branch="skillforge/other"))
    assert wrong_branch.status_code == 409 and "branch" in wrong_branch.json()["detail"]
    for subject in ("two\nlines", "x" * 101, "   "):  # a subject the schema allows but the commit does not
        refused = c.post(url(lab), json=body(shown, subject=subject))
        assert refused.status_code == 400 and "subject" in refused.json()["detail"].lower(), subject
    assert branches(root) == [] and row(lab).commit_state == ""


@needs_git
def test_a_refusal_after_the_claim_is_a_409_carrying_every_reason(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    c = lab.env.client
    shown = c.get(url(lab)).json()
    git(root, "branch", shown["branch"])  # a branch of that name appeared after the page looked...
    (root / "src" / "util.py").write_text("changed by hand after Apply\n", encoding="utf-8")  # ...and so did an edit of the file
    refused = c.post(url(lab), json=body(shown))
    detail = refused.json()["detail"]
    assert refused.status_code == 409 and "'src/util.py'" in detail and "already exists" in detail, detail  # both reasons, in one answer
    assert (row(lab).commit_state, row(lab).commit_error) == ("", "")  # and the record is as it was


@needs_git
def test_a_database_that_refuses_the_ending_write_is_a_500_with_true_words_and_a_reload_heals_it(make, root, tmp_path, monkeypatch):
    """Slice BA, task 5 (docs/superpowers/specs/2026-12-08-unsaved-record-design.md): git finished, the database refused to record it. A bare database error would tell the person nothing."""
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    c = lab.env.client
    shown = c.get(url(lab)).json()
    monkeypatch.setattr(service, "SAVE_PAUSES", (0.0, 0.0))
    real, calls = service.TaskCommits._set, {"n": 0}

    def broken(self, aid, **values):
        calls["n"] += 1
        if calls["n"] <= 3:  # all three tries of the one ending write, and the database is fine afterwards
            raise OperationalError("UPDATE task_applies", {}, Exception("disk I/O error at /private/place/secret.db"))
        return real(self, aid, **values)

    monkeypatch.setattr(service.TaskCommits, "_set", broken)
    refused = c.post(url(lab), json=body(shown))
    detail = refused.json()["detail"]
    assert refused.status_code == 500 and shown["branch"] in detail and "was made" in detail and "Reload the page" in detail, detail
    assert "disk I/O" not in detail and "secret.db" not in detail and str(root.parent) not in detail
    assert branches(root) == [shown["branch"]], "the branch really was made"
    reloaded = c.get(url(lab)).json()  # the page reloads: the kept ending is written
    assert reloaded["commit"]["state"] == "committed" and reloaded["commit"]["branch"] == shown["branch"] and reloaded["allowed"] is False
    assert c.get(f"/api/task-runs/{lab.rid}/apply").json()["apply"]["commit"]["state"] == "committed"


@needs_git
def test_a_check_that_found_a_problem_needs_its_own_code_over_http(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    manual(lab, "tests_regressed")  # the last check of THIS change found a problem
    c = lab.env.client
    pre = c.get(url(lab)).json()
    assert pre["check"]["outcome"] == "tests_regressed" and pre["check"]["needs_acknowledge"] is True
    plain = c.post(url(lab), json=body(pre))  # a tick for the commit is not enough
    assert plain.status_code == 400 and "tests_regressed" in plain.json()["detail"] and "Nothing was done" in plain.json()["detail"]
    wrong = c.post(url(lab), json=body(pre, acknowledge="syntax_errors"))  # nor is the name of some other problem
    assert wrong.status_code == 400 and branches(root) == []
    done = c.post(url(lab), json=body(pre, acknowledge="tests_regressed"))  # the second confirmation names this problem
    assert done.status_code == 201 and done.json()["commit"]["state"] == "committed"


# ---- the static paths ------------------------------------------------------------------------------------------------------------------------------


@needs_git
def test_the_commit_path_does_not_shadow_the_apply_paths(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    c = lab.env.client
    assert "branch" in c.get(url(lab)).json() and "branch" not in c.get(f"/api/task-runs/{lab.rid}/apply").json()  # two different previews
    assert c.post(f"/api/task-runs/{lab.rid}/apply/undo", json={"confirm_undo": True}).status_code == 200  # and Undo still answers on its own path


# ---- whose it is -----------------------------------------------------------------------------------------------------------------------------------


@needs_git
def test_every_route_acts_for_the_person_the_request_names(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    c = lab.env.client
    shown = c.get(url(lab)).json()
    with monkeypatch.context() as m:
        m.setattr("skillforge.api.task_runs.user_id", lambda request: "f" * 32)  # somebody else
        calls = [c.get(url(lab)), c.post(url(lab), json=body(shown))]
    unknown = "0" * 32
    calls += [c.get(f"/api/task-runs/{unknown}/apply/commit"), c.post(f"/api/task-runs/{unknown}/apply/commit", json=body(shown))]
    assert [r.status_code for r in calls] == [404] * 4
    assert {r.json()["detail"] for r in calls} == {"There is no such run."}  # another person's run answers exactly as one that never existed
    assert branches(root) == [] and row(lab).commit_state == ""


# ---- the folder's path and git's variables ---------------------------------------------------------------------------------------------------------


@needs_git
def test_no_answer_holds_the_folders_path_or_a_git_variable(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    c = lab.env.client
    shown = c.get(url(lab)).json()
    seen = [c.get(url(lab)).text, c.post(url(lab), json=body(shown, digest=GOOD_FINGERPRINT)).text, c.post(url(lab), json=body(shown, subject="two\nlines")).text]
    seen += [c.post(url(lab), json=body(shown)).text, c.get(url(lab)).text, c.post(url(lab), json=body(shown)).text]  # the commit, the preview after it, and a second try
    for text in seen:
        for where in (str(root), root.as_posix(), str(root).replace("\\", "\\\\"), str(root.parent), root.parent.as_posix()):
            assert where not in text
        assert "GIT_" not in text and "nohooks" not in text


# ---- hosted ------------------------------------------------------------------------------------------------------------------------------------------


def test_both_routes_are_off_in_the_hosted_version(tmp_path):
    client, builder, db = hosted_client(tmp_path)
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    rid = "0" * 32
    sent = {"digest": GOOD_FINGERPRINT, "confirm_commit": True, "branch": "skillforge/a-b", "subject": "s"}
    calls = [client.get(f"/api/task-runs/{rid}/apply/commit"), client.post(f"/api/task-runs/{rid}/apply/commit", json=sent)]
    assert [r.status_code for r in calls] == [403] * 2 and all("hosted" in r.json()["detail"] for r in calls)
    builder.runner.shutdown()
    db.close()


def test_a_hosted_server_with_nobody_signed_in_refuses_both_routes_too(tmp_path):
    client, builder, db = hosted_client(tmp_path)
    rid = "0" * 32
    sent = {"digest": GOOD_FINGERPRINT, "confirm_commit": True, "branch": "skillforge/a-b", "subject": "s"}
    assert client.get(f"/api/task-runs/{rid}/apply/commit").status_code == 401  # nobody signed in: the same wall as every other route
    assert client.post(f"/api/task-runs/{rid}/apply/commit", json=sent).status_code == 401
    builder.runner.shutdown()
    db.close()
