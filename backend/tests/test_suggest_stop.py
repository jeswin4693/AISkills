"""Slice CK, task 4: pressing Stop on a working suggestion run (`builder/suggestions.py`, docs/stop-a-job.md).

A stopped run is its own ending (`stopped`: no ideas kept, never failed), the signal reaches the job through ANOTHER service object, a run that still waits for a worker is stopped before it fetches
anything or asks a model, Try again works from a stop, and a second start of the same run while a stop is ending hands back that run (today's rule for a working run, left as it is).
"""

from __future__ import annotations

import pytest
from stopkit import HoldingRunner, finish_before_the_signal_is_asked, pressing_factory
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_repository_api import IDEAS, REVIEW, root  # noqa: F401  (root is a pytest fixture: a small repository)

from skillforge.builder import SessionNotFound, WrongState, suggestions as suggest_module
from skillforge.builder.job_stops import STOPPED_RUN
from skillforge.db import SuggestRun, now_text


def start(env, root) -> dict:
    r = env.client.post("/api/suggestions", json={"path": str(root)})
    assert r.status_code == 201, r.text
    return r.json()


def get(env, rid: str) -> dict:
    return env.client.get(f"/api/suggestions/{rid}").json()


def press_in_the_first_call(env) -> None:
    def press() -> None:
        env.builder.suggestions.stop(env.builder.suggestions.list()[0]["id"])

    env.builder.provider_factory = pressing_factory(env.mock, press)


def test_a_stop_in_the_first_call_ends_the_run_as_stopped_with_no_ideas(make, root):
    env = make([REVIEW, IDEAS])
    press_in_the_first_call(env)
    run = get(env, start(env, root)["id"])
    assert run["status"] == "stopped" and run["retryable"] is True and run["error"] == STOPPED_RUN
    assert run["result"] is None, "the answer that came back after the press is thrown away"
    assert len(env.mock.calls) == 1, "the second pass (the ideas) was never asked"


def test_a_stop_before_a_worker_takes_the_job_fetches_nothing_and_asks_no_model(make, root, monkeypatch):
    env = make([REVIEW, IDEAS])
    holder = env.builder.runner = HoldingRunner()
    rid = start(env, root)["id"]
    for name in ("resolve_repo", "build_graph"):  # the start already read the folder; from here on the job must not
        monkeypatch.setattr(suggest_module, name, lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"{name} was used by a stopped job")))
    assert env.builder.suggestions.stop(rid)["status"] == "working", "the press only asks: the job ends it"
    holder.release()
    assert env.mock.calls == []
    assert get(env, rid)["status"] == "stopped"


def test_try_again_runs_it_again_and_ends_done(make, root):
    env = make([REVIEW, REVIEW, IDEAS])
    press_in_the_first_call(env)
    rid = start(env, root)["id"]
    assert get(env, rid)["status"] == "stopped"
    retried = env.client.post(f"/api/suggestions/{rid}/retry")
    assert retried.status_code == 200
    run = get(env, rid)
    assert run["status"] == "done" and run["error"] == "" and run["result"] is not None, "the old signal did not stop the new job"


def test_starting_the_same_run_while_a_stop_is_ending_hands_back_that_run(make, root):
    env = make([REVIEW, IDEAS])
    holder = env.builder.runner = HoldingRunner()
    first = start(env, root)["id"]
    env.builder.suggestions.stop(first)
    again = start(env, root)
    assert again["id"] == first and again["status"] == "working"
    holder.release()
    assert get(env, first)["status"] == "stopped"
    assert [x["id"] for x in env.client.get("/api/suggestions").json()] == [first], "no second run was made"


def test_stop_is_a_409_when_not_working_and_a_404_for_anybody_elses_or_a_bad_id(make, root):
    env = make([REVIEW, IDEAS])
    rid = start(env, root)["id"]
    assert get(env, rid)["status"] == "done"
    with pytest.raises(WrongState):
        env.builder.suggestions.stop(rid)
    for who, bad in (("someone-else", rid), ("local", "x" * 32), ("local", "not-an-id")):
        with pytest.raises(SessionNotFound):
            env.builder.suggestions.stop(bad, user=who)


def test_a_working_run_nobody_holds_a_signal_for_is_ended_by_a_stop(make, root):
    env = make([])
    with env.db.session() as s:
        s.add(SuggestRun(id="a" * 32, created_at=now_text(), updated_at=now_text(), status="working", repo=str(root), repo_name=root.name, focus=None, with_ideas=True,
                         result=None, error="", retryable=False))
    shown = env.builder.suggestions.stop("a" * 32)
    assert shown["status"] == "stopped" and shown["error"] == STOPPED_RUN and shown["retryable"] is True


def test_a_run_that_is_not_stopped_or_failed_cannot_be_tried_again(make, root):
    env = make([REVIEW, IDEAS])
    rid = start(env, root)["id"]
    assert env.client.post(f"/api/suggestions/{rid}/retry").status_code == 409


def test_the_stop_route(make, root):
    env = make([REVIEW, IDEAS])
    assert env.client.post(f"/api/suggestions/{'0' * 32}/stop").status_code == 404
    done = start(env, root)["id"]
    assert env.client.post(f"/api/suggestions/{done}/stop").status_code == 409
    holder = env.builder.runner = HoldingRunner()
    env.mock._responses.extend([REVIEW, IDEAS])
    working = start(env, root)["id"]
    reply = env.client.post(f"/api/suggestions/{working}/stop")
    assert reply.status_code == 200 and reply.json()["status"] == "working"
    holder.release()
    assert get(env, working)["status"] == "stopped"


def test_a_stop_that_arrives_as_the_run_finishes_changes_nothing(make, root):
    """The review's one Important finding: the press read the row as `working`, the job ended `done` before the press asked for its signal, and the "worker died" fallback then wiped the finished result."""
    env = make([REVIEW, IDEAS])
    holder = env.builder.runner = HoldingRunner()
    rid = start(env, root)["id"]
    finish_before_the_signal_is_asked(env.builder.stops, holder)
    env.builder.suggestions.stop(rid)
    run = get(env, rid)
    assert run["status"] == "done" and run["result"] is not None and run["error"] == "" and run["retryable"] is False, "a stop that comes just after the job ended changes nothing"
    assert len(env.mock.calls) == 2, "both passes were asked: the job really finished"
