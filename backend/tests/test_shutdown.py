"""Slice CQ, task 3: Ctrl+C ends `serve` promptly, even while a job is working.

Before: the job pool's threads were ordinary (non-daemon) threads, so Python waited for a working job (a build in a model call, a sandbox run: minutes) before it let the process end, and the
shutdown closed the database under it. Now the workers are daemon threads, `Builder.close(grace_s)` first sets every job's stop flag (slice CK) and waits a few seconds, and it closes the database
only if every job ended. A job that did not end is left to the start-up rule (`Database.recover_interrupted` marks every working row failed). Offline; the one child process is killed by the test.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from test_builder import Env

from skillforge.builder.jobs import JobRunner
from skillforge.builder.job_stops import JobStops
from skillforge.builder.task_checks import CheckStops

BACKEND = Path(__file__).resolve().parents[1]

CHILD = """
import time
from skillforge.builder.jobs import JobRunner

runner = JobRunner(workers=2)
runner.submit(time.sleep, 120)  # a job that is working when the server is stopped
time.sleep(0.5)
runner.shutdown()
print("shutdown returned", flush=True)
"""


def wait_until(condition, seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def test_a_process_with_a_working_job_ends_when_it_is_stopped():
    child = subprocess.Popen([sys.executable, "-c", CHILD], cwd=BACKEND, env={**__import__("os").environ, "PYTHONPATH": str(BACKEND)}, stdout=subprocess.PIPE, text=True)
    try:
        out, _ = child.communicate(timeout=20)  # the old pool waited for the whole 120 s
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate()
        pytest.fail("the process did not end while a job was working: Python waited for the job's thread")
    assert child.returncode == 0 and "shutdown returned" in out


def test_shutdown_says_whether_every_worker_ended():
    runner = JobRunner(workers=2)
    assert runner.shutdown(wait_s=2) is True  # nobody was working: the idle workers end as soon as they see the marker
    busy = JobRunner(workers=1)
    release = threading.Event()
    busy.submit(release.wait, 10)
    assert wait_until(lambda: not busy._queue.qsize() and busy._threads[0].is_alive())
    assert busy.shutdown(wait_s=0.1) is False  # one worker is still in its job
    release.set()
    assert busy.shutdown(wait_s=5) is True


def test_jobs_that_were_only_waiting_never_start_after_the_shutdown():
    runner = JobRunner(workers=1)
    gate, ran = threading.Event(), []
    runner.submit(lambda: (gate.wait(10), ran.append("first")))
    runner.submit(lambda: ran.append("second"))
    runner.submit(lambda: ran.append("third"))
    time.sleep(0.2)  # the first one is working, the other two wait
    runner.shutdown()
    gate.set()
    assert runner.shutdown(wait_s=5) is True
    assert ran == ["first"]
    runner.submit(lambda: ran.append("late"))  # after the shutdown nothing is started
    time.sleep(0.1)
    assert ran == ["first"]


def test_a_job_handed_in_after_the_shutdown_is_never_started_even_when_a_worker_slot_is_free():
    runner = JobRunner(workers=2)
    ran: list[str] = []
    runner.submit(lambda: ran.append("early"))
    assert wait_until(lambda: ran == ["early"])
    assert runner.shutdown(wait_s=2) is True
    runner.submit(lambda: ran.append("late"))  # a second worker could still be made: the closed pool must not make it
    time.sleep(0.2)
    assert ran == ["early"] and len(runner._threads) == 1


def test_a_job_that_raises_does_not_end_its_worker_and_is_logged(caplog):
    runner = JobRunner(workers=1)
    ran: list[str] = []

    def bad() -> None:
        raise RuntimeError("not recorded by the job")

    with caplog.at_level("ERROR"):
        runner.submit(bad)
        runner.submit(lambda: ran.append("next"))
        assert wait_until(lambda: ran == ["next"])
    assert "a background job raised an error it did not record" in caplog.text
    assert runner.shutdown(wait_s=2) is True


def test_request_all_sets_the_flag_of_every_job_that_is_working():
    stops = JobStops()
    a, b = stops.begin("a"), stops.begin("b")
    assert stops.request_all() == 2 and a.is_set() and b.is_set()
    stops.end("a", a)
    assert JobStops().request_all() == 0
    checks = CheckStops()
    one, two = checks.event("x"), checks.event("y")
    assert checks.request_all() == 2 and one.is_set() and two.is_set()


def builder_with_a_threaded_runner(tmp_path, monkeypatch):
    env = Env(tmp_path, [], inline=False)
    closed: list[int] = []
    monkeypatch.setattr(env.builder.db, "close", lambda: closed.append(1))
    return env.builder, closed


def test_closing_the_builder_stops_a_job_that_looks_at_its_flag_and_then_closes_the_database(tmp_path, monkeypatch):
    builder, closed = builder_with_a_threaded_runner(tmp_path, monkeypatch)
    flag, ended = builder.stops.begin("job"), []

    def job() -> None:
        while not flag.is_set():
            time.sleep(0.01)
        ended.append("stopped")

    builder.runner.submit(job)
    time.sleep(0.2)
    started = time.monotonic()
    builder.close(grace_s=5.0)
    assert ended == ["stopped"] and closed == [1] and time.monotonic() - started < 3.0


def test_closing_the_builder_does_not_wait_for_a_job_that_ignores_its_flag_and_leaves_the_database_open(tmp_path, monkeypatch):
    builder, closed = builder_with_a_threaded_runner(tmp_path, monkeypatch)
    release = threading.Event()
    builder.runner.submit(release.wait, 10)  # a model call in flight: it does not look at any flag
    time.sleep(0.2)
    started = time.monotonic()
    builder.close(grace_s=0.3)
    assert time.monotonic() - started < 2.0 and closed == [], "the job is still using the database: it is not closed under it"
    release.set()


def test_the_stop_doc_says_what_happens_to_a_working_job_when_the_server_stops():
    """The doc pins the real default (`grace_s`) and the start-up rule it relies on, so the sentence cannot drift from the code."""
    import inspect

    from skillforge.builder.service import Builder
    from skillforge.db.database import Database

    grace = inspect.signature(Builder.close).parameters["grace_s"].default
    doc = " ".join((BACKEND.parent / "docs" / "stop-a-job.md").read_text(encoding="utf-8").split())
    assert "## When the server is stopped" in doc
    assert f"up to {grace:g} seconds" in doc and "daemon" in doc and "recover_interrupted" in doc and hasattr(Database, "recover_interrupted")
    assert "the database is left open" in doc, "the doc must say what happens to the database when a job does not end"
