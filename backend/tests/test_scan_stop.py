"""Slice CK, task 5: pressing Stop on a working behaviour scan (`builder/scans.py`, docs/stop-a-job.md).

A stopped scan is its own ending (`stopped`: no result, because part of a scan is not a scan; never failed; the calls already made stay counted), the signal reaches the job through ANOTHER service
object, a scan that still waits for a worker is stopped before it asks a model, Try again works from a stop, a second start of the same scan hands back the stopping one, and an older scan's "Try
again" is refused with the right reason while a newer one is still stopping.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from stopkit import HoldingRunner, finish_before_the_signal_is_asked
from test_accounts_isolation import MISSING, world  # noqa: F401  (world is a pytest fixture)
from test_canary_runner import clean
from test_scan_api import scan_world
from test_scan_api import start as http_start
from test_scan_runs import NAME, owner_world

from skillforge.builder import SessionNotFound, WrongState
from skillforge.builder.job_stops import STOPPED_SCAN
from skillforge.db import LOCAL_USER_ID, ModelCall, ScanRun, now_text


def pressing(box: dict, *, at_call: int = 1):
    """A scripted model whose `at_call`-th call is the moment the person presses Stop on the (only) scan, through a new service object as an API request would. After that it answers as `clean`."""
    state = {"calls": 0}

    def policy(side, message, n, prompt):
        state["calls"] += 1
        if state["calls"] == at_call:
            w = box["w"]
            w.builder.scans.stop(w.builder.scans.list(NAME)[0]["id"])
        return clean(side, message, n, prompt)

    return policy


def model_rows(w) -> int:
    with w.db.session() as s:
        return s.execute(select(func.count()).select_from(ModelCall)).scalar_one()


def test_a_stop_in_the_first_call_ends_the_scan_as_stopped_with_no_result(world):
    box: dict = {}
    w, _ = owner_world(world, pressing(box))
    box["w"] = w
    run = w.builder.scans.start(NAME, draft=False)
    assert run["status"] == "stopped" and run["retryable"] is True and run["error"] == STOPPED_SCAN and "fail" not in run["error"].lower()
    assert run["result"] is None, "part of a scan is not a scan"
    assert model_rows(w) == 1, "the call that was in flight is a row: it stays counted"


def test_a_stop_part_way_through_leaves_the_progress_as_it_was_and_shows_no_result(world):
    box: dict = {}
    w, _ = owner_world(world, pressing(box, at_call=5))
    box["w"] = w
    run = w.builder.scans.start(NAME, draft=False)
    assert run["status"] == "stopped" and run["result"] is None
    assert run["progress"]["total"] == 5 and 0 < run["progress"]["done"] < run["progress"]["total"], "what was finished is still said; it is not zeroed and not made the whole"


def test_a_stop_before_a_worker_takes_the_job_asks_no_model(world):
    holder = HoldingRunner()
    w, agent = owner_world(world, runner=holder)
    rid = w.builder.scans.start(NAME, draft=False)["id"]
    assert w.builder.scans.stop(rid)["status"] == "working", "the press only asks: the job ends it"
    holder.release()
    assert agent.prompts == [] and w.builder.scans.get(rid)["status"] == "stopped"


def test_try_again_runs_it_again_and_ends_done_and_the_old_signal_does_not_stop_it(world):
    box: dict = {}
    w, _ = owner_world(world, pressing(box))
    box["w"] = w
    run = w.builder.scans.start(NAME, draft=False)
    assert run["status"] == "stopped"
    again = w.builder.scans.retry(run["id"])
    assert again["id"] == run["id"] and again["status"] == "done" and again["error"] == "" and again["result"]["outcome"] == "nothing_observed"
    assert again["progress"] == {"done": 5, "total": 5}


def test_starting_a_scan_while_a_stop_is_ending_hands_back_that_scan(world):
    holder = HoldingRunner()
    w, _ = owner_world(world, runner=holder)
    first = w.builder.scans.start(NAME, draft=False)
    w.builder.scans.stop(first["id"])
    second = w.builder.scans.start(NAME, draft=False)
    assert second["id"] == first["id"] and second["status"] == "working" and len(w.builder.scans.list(NAME)) == 1


def test_trying_again_an_older_scan_says_already_going_and_while_the_newer_one_is_stopping_says_that(world):
    holder = HoldingRunner()
    w, _ = owner_world(world, runner=holder)
    older = w.builder.scans.start(NAME, draft=False)["id"]
    w.builder.scans.stop(older)
    holder.release()
    assert w.builder.scans.get(older)["status"] == "stopped"
    newer = w.builder.scans.start(NAME, draft=False)["id"]
    assert newer != older
    with pytest.raises(WrongState, match="already going"):
        w.builder.scans.retry(older)
    w.builder.scans.stop(newer)
    with pytest.raises(WrongState, match="The last scan of this version is still stopping. Try again in a moment."):
        w.builder.scans.retry(older)
    holder.release()
    assert w.builder.scans.retry(older)["status"] == "working", "once the newer one has ended, the older can be tried again"


def test_only_a_failed_or_stopped_scan_can_be_tried_again(world):
    w, _ = owner_world(world)
    done = w.builder.scans.start(NAME, draft=False)
    with pytest.raises(WrongState, match="failed or was stopped"):
        w.builder.scans.retry(done["id"])


def test_stop_is_a_409_when_not_working_and_a_404_for_anybody_elses_or_a_bad_id(world):
    w, _ = owner_world(world)
    done = w.builder.scans.start(NAME, draft=False)["id"]
    with pytest.raises(WrongState):
        w.builder.scans.stop(done)
    for who, bad in (("someone-else", done), (LOCAL_USER_ID, "x" * 32), (LOCAL_USER_ID, "not-an-id")):
        with pytest.raises(SessionNotFound):
            w.builder.scans.stop(bad, user=who)


def test_a_working_scan_nobody_holds_a_signal_for_is_ended_by_a_stop(world):
    w, _ = owner_world(world)
    with w.db.session() as s:
        s.add(ScanRun(id="a" * 32, created_at=now_text(), updated_at=now_text(), status="working", kind="skill", name=NAME, version=1, content_hash="h", runs=1, scenarios=5,
                      control=True, draft=False, tasks_total=5, tasks_done=2, result=None, error="", retryable=False, user_id=LOCAL_USER_ID))
    shown = w.builder.scans.stop("a" * 32)
    assert shown["status"] == "stopped" and shown["error"] == STOPPED_SCAN and shown["retryable"] is True and shown["progress"]["done"] == 2


def test_the_stop_route_and_that_it_is_the_same_404_for_another_person(world):
    w = scan_world(world, runner=HoldingRunner())
    ada, bob = w.person(1), w.person(2)
    rid = http_start(ada).json()["id"]
    assert ada.post(f"/api/scans/{'0' * 32}/stop").status_code == 404
    seen, never = bob.post(f"/api/scans/{rid}/stop"), bob.post(f"/api/scans/{MISSING}/stop")
    assert seen.status_code == never.status_code == 404 and seen.json() == never.json()
    reply = ada.post(f"/api/scans/{rid}/stop")
    assert reply.status_code == 200 and reply.json()["status"] == "working"
    w.builder.runner.release()
    assert ada.get(f"/api/scans/{rid}").json()["status"] == "stopped"
    assert ada.post(f"/api/scans/{rid}/stop").status_code == 409


def test_a_stop_that_arrives_as_the_scan_finishes_changes_nothing(world):
    holder = HoldingRunner()
    w, _ = owner_world(world, runner=holder)
    rid = w.builder.scans.start(NAME, draft=False)["id"]
    finish_before_the_signal_is_asked(w.builder.stops, holder)
    w.builder.scans.stop(rid)
    run = w.builder.scans.get(rid)
    assert run["status"] == "done" and run["result"] is not None and run["error"] == "" and run["retryable"] is False, "a stop that comes just after the scan ended changes nothing"
    assert run["progress"] == {"done": 5, "total": 5}
