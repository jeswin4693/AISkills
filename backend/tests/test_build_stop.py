"""Slice CK, task 3: pressing Stop on a working build (`builder/service.py`, docs/stop-a-job.md).

What is pinned here: a stopped build is its own ending (`stopped`: nothing half-done kept, never failed, its model calls still counted), the signal reaches the job through ANOTHER service object
(the API makes a new one for every request), a job that waits for a worker can be stopped before it starts, Try again works from a stop and is not stopped by the old signal, and a stop is
only for the person whose build it is.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from stopkit import HoldingRunner, finish_before_the_signal_is_asked, pressing_factory
from test_builder import FULL, finished, make  # noqa: F401  (make is a pytest fixture)
from test_skill_build import draft, round_one, round_two

from skillforge.builder import SessionNotFound, WrongState
from skillforge.builder.job_stops import STOPPED_BUILD
from skillforge.db import LOCAL_USER_ID, BuildSession, Job, ModelCall


def press_in_the_first_call(env, *, at_call: int = 1, also=None) -> None:
    """From now on the builder's model is an `AIService` whose `at_call`-th call is the moment the person presses Stop on the (only) session."""

    def press() -> None:
        sid = env.builder.list()[0]["id"]
        if also is not None:
            also(sid)
        env.builder.stop(sid)

    env.builder.provider_factory = pressing_factory(env.mock, press, at_call=at_call)


def rows_of(env, sid: str) -> list[ModelCall]:
    with env.db.session() as s:
        return list(s.execute(select(ModelCall).where(ModelCall.session_id == sid)).scalars())


def test_a_stop_in_the_first_call_ends_the_reading_step_as_stopped_and_keeps_the_count(make):
    env = make([round_one(), round_one()])
    press_in_the_first_call(env)
    shown = env.start()
    assert shown["status"] == "stopped" and shown["retryable"] is True
    assert shown["error"] == STOPPED_BUILD and "fail" not in shown["error"].lower()
    assert shown["result"] is None and shown["questions"] == [], "the answer that came back after the press is thrown away"
    assert shown["job"]["status"] == "stopped" and shown["job"]["kind"] == "understand"
    assert [r.status for r in rows_of(env, shown["id"])] == ["ok"], "the call went out: it is a row, and a person's allowance is counted from rows"


def test_a_stop_in_a_build_call_removes_the_folder_and_keeps_the_approved_requirement(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    assert env.get(sid)["status"] == "awaiting_approval"
    spec = env.get(sid)["spec"]
    # a build that writes in several steps has files on disk when the press comes: one is made here, in the call, to stand for them
    press_in_the_first_call(env, also=lambda s: (env.builder.builds_root / s / "half-written").mkdir(parents=True))
    shown = env.post(sid, "approve").json()
    assert shown["status"] == "stopped" and shown["error"] == STOPPED_BUILD and shown["job"]["kind"] == "build"
    assert not (env.builder.builds_root / sid).exists(), "nothing a stopped build made is kept"
    assert shown["spec"] == spec and shown["result"] is None, "the requirement the person approved stays; there is no draft"


def test_a_stop_pressed_before_a_worker_takes_the_job_makes_no_model_call(make):
    env = make([round_one()])
    holder = env.builder.runner = HoldingRunner()
    sid = env.start()["id"]
    assert env.get(sid)["status"] == "working"
    assert env.builder.stop(sid)["status"] == "working", "the press only asks: the job ends it"
    holder.release()
    assert env.mock.calls == []
    assert env.get(sid)["status"] == "stopped" and env.get(sid)["job"]["status"] == "stopped"


def test_try_again_after_a_stop_runs_the_same_step_and_is_not_stopped_by_the_old_signal(make):
    env = make([round_two(), round_two()])
    press_in_the_first_call(env)
    sid = env.start(FULL)["id"]
    assert env.get(sid)["status"] == "stopped"
    retried = env.post(sid, "retry").json()
    assert retried["status"] == "awaiting_approval", "the second call answered and the checklist was complete"
    assert retried["error"] == "" and retried["retryable"] is False
    assert retried["job"]["kind"] == "understand" and retried["job"]["status"] == "succeeded", "the same step again, and it was not stopped"


def test_pressing_stop_twice_is_fine_and_after_the_end_it_is_a_409(make):
    env = make([round_one()])
    holder = env.builder.runner = HoldingRunner()
    sid = env.start()["id"]
    assert env.builder.stop(sid)["status"] == "working"
    assert env.builder.stop(sid)["status"] == "working"
    holder.release()
    assert env.get(sid)["status"] == "stopped"
    with pytest.raises(WrongState):
        env.builder.stop(sid)


def test_stop_is_a_409_for_a_session_that_waits_or_is_done_and_a_404_for_anybody_elses_or_a_bad_id(make):
    env = make([round_one(), round_two(), round_two(), draft()])  # in the order the calls are made: asking, approving, then the finished one's two
    asking = env.start()["id"]
    assert env.get(asking)["status"] == "awaiting_answers"
    approving = env.start(FULL)["id"]
    assert env.get(approving)["status"] == "awaiting_approval"
    done = finished(env)
    for sid in (asking, approving, done):
        with pytest.raises(WrongState):
            env.builder.stop(sid)
    for who, sid in (("someone-else", asking), (LOCAL_USER_ID, "x" * 32), (LOCAL_USER_ID, "not-an-id")):
        with pytest.raises(SessionNotFound):
            env.builder.stop(sid, user=who)
    assert env.get(asking)["status"] == "awaiting_answers", "nothing changed"


def test_a_working_session_nobody_holds_a_signal_for_is_ended_by_a_stop(make):
    env = make([round_one()])
    sid = env.start()["id"]
    with env.db.session() as s:
        s.get(BuildSession, sid).status = "working"  # a worker that died: the row says working and no job holds a signal
    shown = env.builder.stop(sid)
    assert shown["status"] == "stopped" and shown["error"] == STOPPED_BUILD and shown["job"]["status"] == "stopped"


def test_a_stopped_session_can_be_discarded_and_is_not_working_for_the_limits(make):
    env = make([round_one()])
    holder = env.builder.runner = HoldingRunner()
    sid = env.start()["id"]
    assert env.builder.working_for(LOCAL_USER_ID) == 1
    env.builder.stop(sid)
    holder.release()
    assert env.builder.working_for(LOCAL_USER_ID) == 0
    env.builder.discard(sid)
    with env.db.session() as s:
        assert s.get(BuildSession, sid) is None and s.execute(select(Job)).scalars().all() == []


def test_the_stop_route(make):
    env = make([round_one()])
    assert env.client.post(f"/api/builds/{'0' * 32}/stop").status_code == 404
    waiting = env.start()["id"]
    assert env.client.post(f"/api/builds/{waiting}/stop").status_code == 409
    holder = env.builder.runner = HoldingRunner()
    working = env.start()["id"]
    reply = env.client.post(f"/api/builds/{working}/stop")
    assert reply.status_code == 200 and reply.json()["status"] == "working"
    holder.release()
    assert env.get(working)["status"] == "stopped"


def test_a_stop_that_arrives_as_the_build_finishes_keeps_its_files_and_the_job_as_it_ended(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    assert env.get(sid)["status"] == "awaiting_approval"
    holder = env.builder.runner = HoldingRunner()
    env.post(sid, "approve")
    finish_before_the_signal_is_asked(env.builder.stops, holder)
    env.builder.stop(sid)
    shown = env.get(sid)
    assert shown["status"] == "done" and shown["job"]["status"] == "succeeded" and shown["error"] == "", "a stop that comes just after the build ended changes nothing"
    assert (env.builder.builds_root / sid).exists(), "a finished build keeps the files the person is about to read or save"
