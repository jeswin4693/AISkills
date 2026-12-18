"""Slice CK, task 1: the one `Cancelled` and the registry of stop signals for builds, suggestion runs and scans (docs/stop-a-job.md).

What is pinned here: `Cancelled` lives in a neutral module (the model service must be able to raise it without importing the sandbox) and the sandbox still hands out the same class;
a registry gives every job its OWN event, so an old job ending late can neither remove nor reuse the event of the job that came after it.
"""

from __future__ import annotations

import pytest

from skillforge import cancelled
from skillforge.builder.job_stops import STOPPED_BUILD, STOPPED_RUN, STOPPED_SCAN, JobStops, look
from skillforge.sandbox import Cancelled


def test_the_sandbox_re_exports_the_one_cancelled():
    assert Cancelled is cancelled.Cancelled
    assert issubclass(Cancelled, BaseException)
    assert not issubclass(Cancelled, Exception), "a BaseException on purpose: no `except Exception` may turn a stop into a made-up failure"


def test_begin_makes_an_unset_event_and_request_sets_it():
    stops = JobStops()
    event = stops.begin("a" * 32)
    assert not event.is_set()
    assert stops.request("a" * 32) is True
    assert event.is_set()


def test_request_with_no_job_holding_one_says_false():
    assert JobStops().request("a" * 32) is False


def test_asked_is_true_only_after_a_request():
    stops = JobStops()
    assert stops.asked("k") is False, "no job holds a signal"
    stops.begin("k")
    assert stops.asked("k") is False, "a signal nobody pressed"
    stops.request("k")
    assert stops.asked("k") is True


def test_a_new_begin_replaces_the_event_and_the_old_job_ending_late_removes_nothing():
    stops = JobStops()
    first = stops.begin("k")
    stops.request("k")
    second = stops.begin("k")  # a person pressed Try again while the first job was still ending
    assert second is not first and not second.is_set(), "the new job must not start already stopped"
    stops.end("k", first)  # the old job's `finally`
    assert len(stops) == 1, "the old job's end must not remove the new job's event"
    assert stops.request("k") is True and second.is_set()
    stops.end("k", second)
    assert len(stops) == 0


def test_look_raises_cancelled_only_when_set():
    import threading

    look(None)
    event = threading.Event()
    look(event)
    event.set()
    with pytest.raises(Cancelled):
        look(event)


def test_the_three_sentences_never_say_failed():
    for words in (STOPPED_BUILD, STOPPED_RUN, STOPPED_SCAN):
        assert words.startswith("You stopped this ")
        assert "fail" not in words.lower() and "did not finish" not in words.lower()
