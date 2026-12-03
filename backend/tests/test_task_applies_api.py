"""Slice AX, task 6: preview, apply, undo and keep of a run's change over HTTP (docs/apply-change.md). The rules are in test_apply_plan.py and test_apply_write.py, the bookkeeping in
test_task_applies.py and test_task_applies_write.py; here is only the shell round them: the four routes, their bodies and status codes, that every one is off in the hosted version, that each acts for
the person the request names, that the static `/apply` paths are not read as a check id, and that no answer holds the person's folder path.

Offline: a scripted sandbox (no container is started), a scripted model for the run, SQLite in a temp folder.
"""

from __future__ import annotations

import typing

import pytest
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import OK, UT_OK, FakeRunner
from test_hosted import TOKEN
from test_plan_api import root  # noqa: F401  (a pytest fixture: a small repository)
from test_task_applies import change_state, digest, manual, proposals_of
from test_task_applies_write import backups, rows
from test_task_checks import checking, working_check
from test_task_checks_api import hosted_client

from skillforge.api.task_runs import ApplyBody, KeepBody, UndoBody
from skillforge.conductor.apply import ACK_CODES


def unittest_ok(image, folder, argv, limits):
    return UT_OK if "unittest" in argv else OK


def go_body(lab, **over) -> dict:
    return {"digest": digest(lab), "confirm_apply": True, **over}


# ---- the bodies' lists are the service's lists --------------------------------------------------------------------------------------------------


def test_the_acknowledge_list_matches_the_service_constant():
    assert set(typing.get_args(ApplyBody.model_fields["acknowledge"].annotation)) == {"", *ACK_CODES}  # the route's list and the service's list cannot drift apart


def test_the_bodies_have_no_default_for_a_confirmation():
    for body, field in ((ApplyBody, "confirm_apply"), (UndoBody, "confirm_undo"), (KeepBody, "confirm_keep")):
        assert body.model_fields[field].is_required(), field  # a body that forgot its tick is a 422, never a quiet "no"


# ---- a whole apply over HTTP ----------------------------------------------------------------------------------------------------------------------


def test_a_full_apply_undo_cycle_over_http(make, root):
    lab = checking(make, root, FakeRunner(unittest_ok))
    c, rid = lab.env.client, lab.rid
    before = lab.tree()
    pre = c.get(f"/api/task-runs/{rid}/apply")
    assert pre.status_code == 200 and pre.json()["allowed"] is True and pre.json()["digest"] == digest(lab) and pre.json()["apply"] is None
    assert [f["path"] for f in pre.json()["files"]] == ["src/util.py"] and lab.tree() == before  # a preview writes nothing
    done = c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab))
    assert done.status_code == 201 and done.json()["status"] == "applied" and done.json()["can_undo"] is True
    assert (root / "src" / "util.py").read_bytes() == proposals_of(lab)[0].text.encode("utf-8")
    shown = c.get(f"/api/task-runs/{rid}/apply").json()
    assert shown["apply"]["id"] == done.json()["id"] and shown["apply"]["status"] == "applied"
    back = c.post(f"/api/task-runs/{rid}/apply/undo", json={"confirm_undo": True})
    assert back.status_code == 200 and back.json()["status"] == "undone" and back.json()["live"] is False
    assert lab.tree() == before and backups(lab) == []  # the folder is exactly as it was, and the backup is gone
    again = c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab))  # a second apply after an undo is allowed
    assert again.status_code == 201
    kept = c.post(f"/api/task-runs/{rid}/apply/keep", json={"confirm_keep": True})
    assert kept.status_code == 200 and kept.json()["status"] == "kept" and backups(lab) == []
    assert [r.status for r in rows(lab)] == ["undone", "kept"]


# ---- the bodies --------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"confirm_apply": "true"}, {"confirm_apply": 1}, {"confirm_apply": None}, {"confirm_apply": "yes"}, {},  # a real true or false, and a tick that cannot be forgotten
        {"digest": "abc", "confirm_apply": True}, {"digest": "G" * 16, "confirm_apply": True}, {"digest": "A" * 16, "confirm_apply": True}, {"digest": "a" * 17, "confirm_apply": True},
        {"digest": 5, "confirm_apply": True}, {"digest": None, "confirm_apply": True}, {"confirm_apply": True}, {"digest": "a" * 16 + "\n", "confirm_apply": True},  # `$` must not accept a line break
        {"acknowledge": "worse", "confirm_apply": True}, {"acknowledge": 1, "confirm_apply": True}, {"acknowledge": None, "confirm_apply": True}, {"extra": 1, "confirm_apply": True},
    ],
)
def test_confirmations_must_be_real_booleans_and_the_digest_a_fingerprint(make, root, bad):
    lab = checking(make, root)
    c, rid = lab.env.client, lab.rid
    body = dict(bad)
    if "digest" not in body and "confirm_apply" in body and bad != {"confirm_apply": True}:
        body["digest"] = digest(lab)  # so only the field under test is wrong
    before = lab.tree()
    assert c.post(f"/api/task-runs/{rid}/apply", json=body).status_code == 422, bad
    assert lab.tree() == before and rows(lab) == []  # nothing was written, nothing recorded


@pytest.mark.parametrize("path,field", [("undo", "confirm_undo"), ("keep", "confirm_keep")])
def test_undo_and_keep_need_a_real_true_and_no_other_field(make, root, path, field):
    lab = checking(make, root)
    c, rid = lab.env.client, lab.rid
    c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab))
    for bad in ({field: "true"}, {field: 1}, {field: None}, {}, {field: True, "extra": 1}, {"confirm_apply": True}):
        assert c.post(f"/api/task-runs/{rid}/apply/{path}", json=bad).status_code == 422, bad
    assert [r.status for r in rows(lab)] == ["applied"]  # still applied: nothing a client sent as a word or a number was taken for consent


# ---- refusals in words --------------------------------------------------------------------------------------------------------------------------


def test_conflicts_are_409_bad_requests_400_each_with_words(make, root):
    lab = checking(make, root)
    c, rid = lab.env.client, lab.rid
    before = lab.tree()
    no_tick = c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab, confirm_apply=False))
    assert no_tick.status_code == 400 and "Confirm" in no_tick.json()["detail"] and "Nothing was written" in no_tick.json()["detail"]
    other = c.post(f"/api/task-runs/{rid}/apply", json={"digest": "0" * 16, "confirm_apply": True})
    assert other.status_code == 409 and "not the change" in other.json()["detail"] and lab.tree() == before
    nothing = c.post(f"/api/task-runs/{rid}/apply/undo", json={"confirm_undo": True})
    assert nothing.status_code == 409 and "nothing to undo" in nothing.json()["detail"]
    keep_nothing = c.post(f"/api/task-runs/{rid}/apply/keep", json={"confirm_keep": True})
    assert keep_nothing.status_code == 409 and "nothing to keep" in keep_nothing.json()["detail"]
    assert c.post(f"/api/task-runs/{rid}/apply/undo", json={"confirm_undo": False}).status_code == 400
    working_check(lab)
    going = c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab))
    assert going.status_code == 409 and "still going" in going.json()["detail"] and lab.tree() == before
    assert rows(lab) == []


def test_a_check_that_found_a_problem_needs_its_own_code_over_http(make, root):
    lab = checking(make, root, FakeRunner(unittest_ok))
    manual(lab, "tests_regressed")  # the last check of THIS change found a problem
    c, rid = lab.env.client, lab.rid
    before = lab.tree()
    pre = c.get(f"/api/task-runs/{rid}/apply").json()
    assert pre["check"]["outcome"] == "tests_regressed" and pre["check"]["needs_acknowledge"] is True
    plain = c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab))  # a tick for the write is not enough
    assert plain.status_code == 400 and "tests_regressed" in plain.json()["detail"] and "Nothing was written" in plain.json()["detail"]
    wrong = c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab, acknowledge="syntax_errors"))  # nor is the name of some other problem
    assert wrong.status_code == 400 and lab.tree() == before and rows(lab) == []
    done = c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab, acknowledge="tests_regressed"))  # the second confirmation names this problem
    assert done.status_code == 201 and done.json()["status"] == "applied"
    assert (root / "src" / "util.py").read_bytes() == proposals_of(lab)[0].text.encode("utf-8")


def test_a_second_apply_of_an_applied_change_is_a_409_and_deleting_the_run_is_refused(make, root):
    lab = checking(make, root)
    c, rid = lab.env.client, lab.rid
    assert c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab)).status_code == 201
    second = c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab))
    assert second.status_code == 409
    assert c.delete(f"/api/task-runs/{rid}").status_code == 409  # a run that holds its way back cannot be deleted under it
    assert [r.status for r in rows(lab)] == ["applied"]


def test_a_run_with_no_edit_has_nothing_to_apply(make, root):
    lab = checking(make, root)
    change_state(lab, lambda st: st.proposals.clear())
    c, rid = lab.env.client, lab.rid
    pre = c.get(f"/api/task-runs/{rid}/apply")
    assert pre.status_code == 200 and pre.json()["allowed"] is False and pre.json()["reasons"]  # a preview says why, in words
    refused = c.post(f"/api/task-runs/{rid}/apply", json={"digest": "0" * 16, "confirm_apply": True})
    assert refused.status_code == 409 and refused.json()["detail"]


# ---- the static paths --------------------------------------------------------------------------------------------------------------------------


def test_the_static_apply_paths_are_not_read_as_a_check_id(make, root):
    lab = checking(make, root, FakeRunner(unittest_ok))
    c, rid = lab.env.client, lab.rid
    made = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "python-unittest"})
    assert made.status_code == 201
    assert c.get(f"/api/task-runs/{rid}/apply").json()["run_id"] == rid  # a preview of an apply, not "no such check" nor "no such run"
    assert [x["id"] for x in c.get(f"/api/task-runs/{rid}/checks").json()] == [made.json()["id"]]  # and the checks are untouched
    unknown = "0" * 32
    missing = c.get(f"/api/task-runs/{unknown}/apply")
    assert missing.status_code == 404 and missing.json()["detail"] == "There is no such run."


# ---- whose it is -------------------------------------------------------------------------------------------------------------------------------


def test_every_route_acts_for_the_person_the_request_names(make, root, monkeypatch):
    lab = checking(make, root)
    c, rid = lab.env.client, lab.rid
    assert c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab)).status_code == 201
    after_apply = lab.tree()
    monkeypatch.setattr("skillforge.api.task_runs.user_id", lambda request: "f" * 32)  # somebody else
    calls = [
        c.get(f"/api/task-runs/{rid}/apply"), c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab)),
        c.post(f"/api/task-runs/{rid}/apply/undo", json={"confirm_undo": True}), c.post(f"/api/task-runs/{rid}/apply/keep", json={"confirm_keep": True}),
    ]
    assert [r.status_code for r in calls] == [404] * 4
    assert {r.json()["detail"] for r in calls} == {"There is no such run."}  # the very answer for a run that never existed
    monkeypatch.undo()
    assert lab.tree() == after_apply and [r.status for r in rows(lab)] == ["applied"]  # untouched: another person could neither undo nor keep it
    assert c.post(f"/api/task-runs/{rid}/apply/undo", json={"confirm_undo": True}).status_code == 200


# ---- the folder's path ---------------------------------------------------------------------------------------------------------------------


def test_no_answer_holds_the_folders_path(make, root):
    lab = checking(make, root, FakeRunner(unittest_ok))
    c, rid = lab.env.client, lab.rid
    seen = [c.get(f"/api/task-runs/{rid}/apply").text]
    applied = c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab))
    seen += [applied.text, c.get(f"/api/task-runs/{rid}/apply").text, c.post(f"/api/task-runs/{rid}/apply/undo", json={"confirm_undo": True}).text]
    seen += [c.post(f"/api/task-runs/{rid}/apply", json=go_body(lab)).text, c.post(f"/api/task-runs/{rid}/apply/keep", json={"confirm_keep": True}).text]
    refused = c.post(f"/api/task-runs/{rid}/apply/undo", json={"confirm_undo": True})
    seen += [refused.text, c.post(f"/api/task-runs/{rid}/apply", json={"digest": "0" * 16, "confirm_apply": True}).text]
    for text in seen:
        for where in (str(root), root.as_posix(), str(root).replace("\\", "\\\\"), str(root.parent), root.parent.as_posix()):
            assert where not in text


# ---- hosted ------------------------------------------------------------------------------------------------------------------------------------


def test_every_apply_route_is_off_in_the_hosted_version(tmp_path):
    client, builder, db = hosted_client(tmp_path)
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    rid = "0" * 32
    calls = [
        client.get(f"/api/task-runs/{rid}/apply"), client.post(f"/api/task-runs/{rid}/apply", json={"digest": "0" * 16, "confirm_apply": True}),
        client.post(f"/api/task-runs/{rid}/apply/undo", json={"confirm_undo": True}), client.post(f"/api/task-runs/{rid}/apply/keep", json={"confirm_keep": True}),
    ]
    assert [r.status_code for r in calls] == [403] * 4 and all("hosted" in r.json()["detail"] for r in calls)
    builder.runner.shutdown()
    db.close()


@pytest.mark.parametrize("method,path", [("get", "/api/task-runs/{r}/apply")])
def test_a_hosted_server_with_nobody_signed_in_refuses_the_apply_routes_too(method, path, tmp_path):
    client, builder, db = hosted_client(tmp_path)
    assert getattr(client, method)(path.format(r="0" * 32)).status_code == 401  # nobody signed in: the same wall as every other route
    for suffix, body in (("apply", {"digest": "0" * 16, "confirm_apply": True}), ("apply/undo", {"confirm_undo": True}), ("apply/keep", {"confirm_keep": True})):
        assert client.post(f"/api/task-runs/{'0' * 32}/{suffix}", json=body).status_code == 401
    builder.runner.shutdown()
    db.close()
