"""Slice CK, task 2: a stop looked at by the model service (`AIService.with_stop`, docs/stop-a-job.md).

The service raises `Cancelled` before each attempt (before the gate, so no slot of a person's allowance is taken), right after each attempt's usage row is written (a late answer is thrown away and still
counted), and in the wait between retries (the wait ends at once). Only fakes: no network, no real key.
"""

from __future__ import annotations

import threading
import time

import pytest
from test_ai_service import Answer, Fake, Recorder, boom, gen, service

from skillforge.ai.policy import Policy
from skillforge.ai.service import AIService, stoppable
from skillforge.ai.tasks import Task
from skillforge.cancelled import Cancelled


class PressesStop(Fake):
    """A provider whose call is the moment the person presses Stop: the event is set while the request is in flight."""

    def __init__(self, results, event, **kw):
        super().__init__(results, **kw)
        self.event = event

    def generate(self, schema, prompt, *, system=None, options=None):
        self.event.set()
        return super().generate(schema, prompt, system=system) if options is None else super().generate(schema, prompt, system=system, options=options)


def test_a_stop_set_before_the_first_attempt_calls_no_model_takes_no_gate_slot_and_writes_no_row():
    event, slots, rec = threading.Event(), [], Recorder()
    event.set()
    provider = Fake([gen()])
    svc = service(provider, recorder=rec, gate=lambda: slots.append(1)).with_stop(event)
    with pytest.raises(Cancelled):
        svc.generate(Task.DESIGN, Answer, "q")
    assert provider.calls == [] and slots == [] and rec.rows == [], "nothing was sent, no slot was taken, no row was written"
    assert svc.usage.calls == 0


def test_a_stop_set_during_a_call_throws_the_answer_away_but_keeps_the_row_and_the_count():
    event, rec = threading.Event(), Recorder()
    provider = PressesStop([gen()], event)
    svc = service(provider, recorder=rec).with_stop(event)
    with pytest.raises(Cancelled):
        svc.generate(Task.DESIGN, Answer, "q")
    assert len(provider.calls) == 1
    assert [r.status for r in rec.rows] == ["ok"], "the attempt went out and is a row: a person's allowance is counted from rows"
    assert svc.usage.calls == 1 and svc.usage.input_tokens == 11, "the late answer is thrown away but counted"


def test_a_stop_set_during_a_failing_call_ends_with_cancelled_and_is_not_retried():
    event, rec = threading.Event(), Recorder()
    provider = PressesStop([boom(), gen()], event)
    svc = service(provider, recorder=rec).with_stop(event)
    with pytest.raises(Cancelled):  # not a ProviderError, and not a second attempt
        svc.generate(Task.DESIGN, Answer, "q")
    assert len(provider.calls) == 1
    assert [r.status for r in rec.rows] == ["error"]


def test_a_stop_ends_a_backoff_wait_at_once():
    event = threading.Event()
    provider = Fake([boom("overloaded"), boom("overloaded"), gen()])
    svc = service(provider, sleep=time.sleep, rng=lambda: 0.0, policy=Policy(base_delay_s=20.0, jitter=0.0)).with_stop(event)  # a wait of 20 s before the second attempt (the default is 1.5 s): slack for a busy computer
    timer = threading.Timer(0.3, event.set)
    started = time.monotonic()
    timer.start()
    try:
        with pytest.raises(Cancelled):
            svc.generate(Task.DESIGN, Answer, "q")
    finally:
        timer.cancel()
    assert time.monotonic() - started < 10, "the wait ended when the stop came (0.3 s), not after its 20 s"  # 33 times the stop's own delay, and half of the wait it must not sit out
    assert len(provider.calls) == 1


def test_without_a_stop_signal_or_with_an_unset_one_nothing_changes():
    event = threading.Event()
    svc = service(Fake([gen()])).with_stop(event)
    value, calls = svc.generate(Task.DESIGN, Answer, "q")
    assert value.word == "ok" and calls == 1


def test_with_stop_shares_the_counters_and_later_copies_carry_the_stop():
    event = threading.Event()
    base = service(Fake([gen()]))
    stopping = base.with_stop(event)
    stopping.generate(Task.DESIGN, Answer, "q")
    assert base.usage.calls == 1, "one budget covers the service and its stoppable copy"
    assert stopping.with_recorder(Recorder()).stop is event
    assert base.stop is None


def test_stoppable_wraps_a_bare_provider_and_leaves_a_service_a_service():
    class Bare:
        name, model = "bare", "bare-1"

        def generate_structured(self, schema, prompt, *, system=None):
            return Answer(word="bare", count=2)

    event = threading.Event()
    wrapped = stoppable(Bare(), event)
    assert isinstance(wrapped, AIService) and wrapped.stop is event
    assert wrapped.generate(Task.DESIGN, Answer, "q")[0].word == "bare"
    base = service(Fake([gen()]))
    again = stoppable(base, event)
    assert again is not base and again.stop is event and again.usage.calls == base.usage.calls
