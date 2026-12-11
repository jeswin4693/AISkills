"""Slice BT: pressing Stop on a check (`builder/task_checks.py`, docs/stop-a-check.md).

What is pinned here: a stopped check is its own ending (`stopped`: no verdict, no report, never counted by the apply step), the signal reaches a check through ANOTHER service object (the API makes a
new one for every request), a stop is only for the person whose check it is, and a check that nobody is working on cannot be left "working" for ever.
"""

from __future__ import annotations

import pytest
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import OK, UT_OK, FakeRunner
from test_plan_api import root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_task_checks import checking, packages_lab, raw_check, working_check

from skillforge.builder import SessionNotFound, WrongState
from skillforge.sandbox import Cancelled
from skillforge.builder.task_applies import TaskApplies
from skillforge.builder.task_checks import STOPPED_WORDS
from skillforge.conductor.runner import RunState


def no_copy_left(lab) -> bool:
    work = lab.checks.work_root
    return not work.exists() or list(work.iterdir()) == []


def pressing_stop_in_the_first_call(box: dict, pressed: list[dict]):
    """A scripted sandbox whose first call is the moment the person presses Stop, through a NEW service object (as every API request would)."""

    def respond(image, folder, argv, limits):
        if not pressed:
            lab = box["lab"]
            cid = lab.checks.list(lab.rid)[0]["id"]
            pressed.append(lab.env.builder.task_checks.stop(lab.rid, cid))
        return UT_OK if "unittest" in argv else OK

    return FakeRunner(respond)


def test_a_stop_pressed_while_the_check_works_ends_it_as_stopped_and_reports_nothing(make, root):
    box: dict = {}
    pressed: list[dict] = []
    runner = pressing_stop_in_the_first_call(box, pressed)
    lab = box["lab"] = checking(make, root, runner)
    made = lab.checks.start(lab.rid, "python-unittest")
    shown = lab.checks.get(lab.rid, made["id"])
    assert pressed[0]["status"] == "working", "pressing Stop does not claim the check ended: its own job ends it"
    assert shown["status"] == "stopped"
    assert shown["outcome"] == "" and shown["result"] is None and shown["headline"] == "", "half a check is not a check: no verdict, no report, no sentence about the change"
    assert shown["error"] == STOPPED_WORDS
    assert shown["request"] == {"folder": "", "install": False}, "what it was asked for is still shown"
    assert len(runner.calls) == 1, "no sandbox call was started after the press"
    assert no_copy_left(lab)


def test_a_stopped_check_leaves_the_list_and_a_new_check_can_be_started(make, root):
    box: dict = {}
    pressed: list[dict] = []
    lab = box["lab"] = checking(make, root, pressing_stop_in_the_first_call(box, pressed))
    first = lab.checks.start(lab.rid, "python-unittest")["id"]
    second = lab.checks.start(lab.rid, "python-unittest")  # not refused as "a check is already going", and its stop does not carry over
    assert lab.checks.get(lab.rid, first)["status"] == "stopped"
    assert second["status"] == "done"
    assert len(lab.env.builder.check_stops) == 0, "a finished check leaves no signal behind"
    lab.checks.delete(lab.rid, first)  # a stopped check is deleted like any other that has ended


def test_a_stop_pressed_before_the_job_begins_runs_nothing(make, root, monkeypatch):
    lab = checking(make, root)
    monkeypatch.setattr(lab.checks.runner, "submit", lambda fn, *args: None)  # the job waits for a worker
    cid = lab.checks.start(lab.rid, "python-unittest")["id"]
    assert lab.checks.stop(lab.rid, cid)["status"] == "working"
    lab.checks._execute(cid)  # a worker is free now
    assert lab.checks.get(lab.rid, cid)["status"] == "stopped"
    assert lab.runner.calls == []
    assert no_copy_left(lab)


def test_a_stop_pressed_during_the_install_ends_the_check_as_stopped_and_starts_no_test_run(make, repo):
    lab = packages_lab(make, repo)
    given: list = []

    def install(kind, root, folder="", *, allow_network=True, stop=None):
        given.append(stop)
        cid = lab.checks.list(lab.rid)[0]["id"]
        lab.env.builder.task_checks.stop(lab.rid, cid)  # the press, as its own request, while the packages are being installed
        assert stop is not None and stop.is_set(), "the installer was handed the very signal the press set"
        raise Cancelled()  # what the install container's end looks like to the caller

    lab.installer.install = install  # type: ignore[method-assign]
    made = lab.checks.start(lab.rid, "python-unittest", folder="backend", install=True, confirm_packages_sent=True)
    shown = lab.checks.get(lab.rid, made["id"])
    assert shown["status"] == "stopped" and shown["result"] is None
    assert shown["request"] == {"folder": "backend", "install": True}, "what it was asked for is still said"
    assert lab.runner.calls == [], "no test was run after the install was stopped"
    assert no_copy_left(lab)


def test_a_stop_that_arrives_after_the_check_finished_does_not_turn_its_report_into_a_stop(make, root):
    lab = checking(make, root)
    done = lab.checks.start(lab.rid, "none")["id"]
    before = lab.checks.get(lab.rid, done)
    assert before["status"] == "done"
    lab.checks._stopped(done)  # what a press that lands just after the job ended would reach
    assert lab.checks.get(lab.rid, done) == before, "a finished check keeps its report"


# ---- what is refused -------------------------------------------------------------------------------------------------------------------------


def test_a_check_that_has_ended_cannot_be_stopped(make, root):
    lab = checking(make, root)
    ended = lab.checks.start(lab.rid, "none")["id"]
    with pytest.raises(WrongState):
        lab.checks.stop(lab.rid, ended)
    assert lab.checks.get(lab.rid, ended)["status"] == "done", "a refused stop changes nothing"


def test_a_stop_is_a_404_for_anybody_but_the_person_whose_check_it_is(make, root):
    lab = checking(make, root)
    cid = working_check(lab)
    for call in (lambda: lab.checks.stop(lab.rid, cid, user="f" * 32), lambda: lab.checks.stop(lab.rid, "0" * 32), lambda: lab.checks.stop("1" * 32, cid), lambda: lab.checks.stop(lab.rid, "../x")):
        with pytest.raises(SessionNotFound):
            call()
    assert lab.checks.get(lab.rid, cid)["status"] == "working", "nobody else's press touched it"


def test_a_working_check_that_nobody_is_working_on_is_ended_by_a_stop_instead_of_staying_working_for_ever(make, root):
    lab = checking(make, root)
    cid = working_check(lab)  # a row with no job behind it: a worker that died, or a start that could not hand its job over
    shown = lab.checks.stop(lab.rid, cid)
    assert shown["status"] == "stopped" and shown["error"] == STOPPED_WORDS
    lab.checks.delete(lab.rid, cid)  # and it can be deleted: it is not "still going"


# ---- never counted as a finding --------------------------------------------------------------------------------------------------------------


def test_the_apply_step_never_counts_a_stopped_check(make, root):
    digest = "d" * 16
    stopped_but_with_an_outcome = raw_check("1" * 32, status="stopped", outcome="nothing_found", proposals_digest=digest)  # a record this code never writes: it is still not a finding
    assert TaskApplies._check_of([stopped_but_with_an_outcome], RunState(), digest) is None
