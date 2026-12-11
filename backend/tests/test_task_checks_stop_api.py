"""Slice BT: the Stop route of a check, over HTTP (docs/stop-a-check.md). The rules are in test_task_checks_stop.py; here: the route, its status codes and words, that it acts only for the person
the request names, and that it is off in the hosted version like every other route of a check.
"""

from __future__ import annotations

from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import OK, UT_OK, FakeRunner
from test_plan_api import root  # noqa: F401  (a pytest fixture: a small repository)
from test_task_checks import checking, working_check
from test_task_checks_api import hosted_client

from test_hosted import TOKEN
from skillforge.builder.task_checks import STOPPED_WORDS


def test_pressing_stop_over_http_while_a_check_works_ends_it_as_stopped(make, root):
    box: dict = {}
    answers: list = []

    def respond(image, folder, argv, limits):
        if not answers:  # the first sandbox call: this is the moment of the press, as its own request
            lab = box["lab"]
            cid = lab.env.client.get(f"/api/task-runs/{lab.rid}/checks").json()[0]["id"]
            answers.append(lab.env.client.post(f"/api/task-runs/{lab.rid}/checks/{cid}/stop"))
        return UT_OK if "unittest" in argv else OK

    lab = box["lab"] = checking(make, root, FakeRunner(respond))
    c, rid = lab.env.client, lab.rid
    made = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "python-unittest"})
    assert answers[0].status_code == 200 and answers[0].json()["status"] == "working"
    shown = c.get(f"/api/task-runs/{rid}/checks/{made.json()['id']}").json()
    assert shown["status"] == "stopped" and shown["error"] == STOPPED_WORDS and shown["result"] is None and shown["headline"] == ""


def test_stopping_a_check_that_has_ended_is_a_409_in_words(make, root):
    lab = checking(make, root)
    c, rid = lab.env.client, lab.rid
    done = c.post(f"/api/task-runs/{rid}/checks", json={"tests": "none"}).json()["id"]
    r = c.post(f"/api/task-runs/{rid}/checks/{done}/stop")
    assert r.status_code == 409 and "nothing to stop" in r.json()["detail"]


def test_stopping_a_check_that_is_not_yours_or_does_not_exist_is_the_same_404(make, root, monkeypatch):
    lab = checking(make, root)
    c, rid = lab.env.client, lab.rid
    mine = working_check(lab)
    missing = c.post(f"/api/task-runs/{rid}/checks/{'0' * 32}/stop")
    assert missing.status_code == 404 and missing.json()["detail"] == "There is no such check."
    monkeypatch.setattr("skillforge.api.task_runs.user_id", lambda request: "f" * 32)  # somebody else
    theirs = c.post(f"/api/task-runs/{rid}/checks/{mine}/stop")
    assert theirs.status_code == 404 and theirs.json()["detail"] == "There is no such run."  # the very answer for a run that never existed
    monkeypatch.undo()
    assert c.get(f"/api/task-runs/{rid}/checks/{mine}").json()["status"] == "working", "nobody else's press touched it"


def test_the_stop_route_is_off_in_the_hosted_version(tmp_path):
    client, builder, db = hosted_client(tmp_path)
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    rid = "0" * 32
    r = client.post(f"/api/task-runs/{rid}/checks/{rid}/stop")
    assert r.status_code == 403 and "hosted" in r.json()["detail"]
    builder.runner.shutdown()
    db.close()
