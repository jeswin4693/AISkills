"""Slice BT: the sandbox can be told to stop (docs/stop-a-check.md).

A call in progress ends within a moment, its container is killed by name (the way a timeout already does it), and the signal is a `BaseException` so no `except Exception` on the way up can
swallow it. Real subprocesses stand in for the program (so "it really is dead" is checked, not assumed); small fakes stand in for `docker`.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from skillforge.sandbox import INSTALL_LIMITS, DockerRunner, Limits, Mount, SandboxStatus, Watch, run_install
from skillforge.sandbox.docker import Cancelled, bounded_run

AVAILABLE = SandboxStatus(True, "Docker is running Linux containers.", "linux")

# A program that says it is up and then writes a heartbeat file every 50 ms for ever: if the file stops changing, the program is dead.
BEAT = "import sys, time, pathlib\np = pathlib.Path(sys.argv[1])\nprint('up', flush=True)\nwhile True:\n    p.write_text(str(time.time()))\n    time.sleep(0.05)\n"


def stop_after(seconds: float) -> threading.Event:
    stop = threading.Event()
    threading.Timer(seconds, stop.set).start()
    return stop


def test_cancelled_is_not_an_exception_so_no_catch_all_can_swallow_it():
    assert issubclass(Cancelled, BaseException) and not issubclass(Cancelled, Exception)
    with pytest.raises(Cancelled):
        try:
            raise Cancelled()
        except Exception:  # noqa: BLE001 - this is exactly the handler that must NOT catch it
            pytest.fail("an `except Exception` swallowed the stop")


# ---- bounded_run -----------------------------------------------------------------------------------------------------------------------------


def test_bounded_run_ends_the_program_when_told_to_stop(tmp_path: Path):
    beat = tmp_path / "beat.txt"
    started = time.monotonic()
    with pytest.raises(Cancelled):
        bounded_run([sys.executable, "-c", BEAT, str(beat)], timeout=120, cancel=stop_after(0.8))
    assert time.monotonic() - started < 30, "a stop must not wait for the program or its time limit (120 s)"  # the stop comes at 0.8 s and the run measures about 1.5 s: a bound of 30 s is slack for a busy computer
    assert beat.exists(), "the program was started and was working when the stop came"
    seen = beat.read_text()
    time.sleep(0.5)
    assert beat.read_text() == seen, "the program is still writing: it was not killed"


def test_bounded_run_starts_nothing_when_the_stop_is_already_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # A marker file alone cannot tell "never started" from "started and killed a moment later" (the program dies before it can write), so
    # the real question is asked of `Popen` itself: it must not be called at all. (A deliberate break that dropped this check survived the
    # marker-only version of this test.)
    started: list[object] = []
    real_popen = subprocess.Popen

    def spy(*args, **kwargs):
        started.append(args)
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spy)
    mark = tmp_path / "ran.txt"
    stop = threading.Event()
    stop.set()
    with pytest.raises(Cancelled):
        bounded_run([sys.executable, "-c", "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text('x')", str(mark)], cancel=stop)
    time.sleep(0.6)
    assert started == [], "no program may be started for a check that was already stopped"
    assert not mark.exists()


def test_bounded_run_with_a_stop_that_never_comes_runs_as_before_and_still_times_out():
    stop = threading.Event()
    done = bounded_run([sys.executable, "-c", "print('hi'); raise SystemExit(4)"], timeout=30, cancel=stop)
    assert done.returncode == 4 and done.stdout.strip() == b"hi"
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        bounded_run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=1, cancel=stop)
    assert time.monotonic() - started < 30, "the time limit (1 s) must end the program, not wait for its 60 s"  # measured about 1.1 s


# ---- DockerRunner ----------------------------------------------------------------------------------------------------------------------------


def test_docker_runner_kills_the_container_by_name_when_a_run_is_cancelled(tmp_path: Path):
    calls: list[tuple[list[str], dict]] = []

    def runner(cmd, **kw):
        calls.append((list(cmd), kw))
        if cmd[1] == "kill":
            return SimpleNamespace(stdout=b"", stderr=b"", returncode=0)
        raise Cancelled()

    stop = threading.Event()
    box = DockerRunner("python:3.13-slim", Limits(), probe=lambda: AVAILABLE, runner=runner)
    with pytest.raises(Cancelled):
        box.run(tmp_path, ["python", "-c", "pass"], cancel=stop)
    run_cmd, run_kw = calls[0]
    assert run_kw["cancel"] is stop
    name = run_cmd[run_cmd.index("--name") + 1]
    assert [c[0] for c in calls[1:]] == [["docker", "kill", name]], "exactly one kill, of the container that was started"


def test_docker_runner_passes_no_stop_to_a_runner_unless_it_was_given_one(tmp_path: Path):
    seen: dict = {}

    def runner(cmd, **kw):
        seen.update(kw)
        return SimpleNamespace(stdout=b"", stderr=b"", returncode=0)

    DockerRunner("python:3.13-slim", Limits(), probe=lambda: AVAILABLE, runner=runner).run(tmp_path, ["true"])
    assert "cancel" not in seen, "a runner written before stopping existed (`subprocess.run`) must keep working"


def test_a_failed_kill_never_hides_the_stop(tmp_path: Path):
    def runner(cmd, **kw):
        if cmd[1] == "kill":
            raise OSError("docker went away")
        raise Cancelled()

    box = DockerRunner("python:3.13-slim", Limits(), probe=lambda: AVAILABLE, runner=runner)
    with pytest.raises(Cancelled):
        box.run(tmp_path, ["true"], cancel=threading.Event())


# ---- run_install -----------------------------------------------------------------------------------------------------------------------------


class Hanging:
    """A `docker run` that only a `docker kill` ends."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.killed = threading.Event()

    def __call__(self, cmd, *, capture_output=True, timeout=None, **kw):
        self.calls.append(list(cmd))
        if cmd[1] == "kill":
            self.killed.set()
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        self.killed.wait(10)
        return subprocess.CompletedProcess(cmd, 137, b"", b"Killed")

    def kills(self) -> list[list[str]]:
        return [c for c in self.calls if c[1] == "kill"]


def installing(tmp_path: Path, fake: Hanging, stop: threading.Event):
    (tmp_path / "out").mkdir(exist_ok=True)
    return run_install(
        "python:3.13-slim", [Mount(tmp_path / "out", "/out", writable=True)], ("sh", "-c", "true"), INSTALL_LIMITS, workdir="/tmp", env={},
        watch=Watch(lambda: (0, 0), 100, 10, stop=stop), probe=lambda: AVAILABLE, runner=fake, poll_s=0.05, sleep=lambda s: time.sleep(0.01),
    )


def test_run_install_kills_the_container_and_raises_cancelled_when_stopped(tmp_path: Path):
    fake = Hanging()
    with pytest.raises(Cancelled):
        installing(tmp_path, fake, stop_after(0.3))
    kills = fake.kills()
    assert len(kills) == 1 and kills[0][:2] == ["docker", "kill"]
    assert kills[0][2] == fake.calls[0][fake.calls[0].index("--name") + 1], "the container that was started is the one that was killed"


def test_run_install_starts_no_container_when_the_stop_is_already_set(tmp_path: Path):
    fake = Hanging()
    stop = threading.Event()
    stop.set()
    with pytest.raises(Cancelled):
        installing(tmp_path, fake, stop)
    assert fake.calls == []
