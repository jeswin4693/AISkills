"""Slice BT: stopping a check for real, in the locked Docker sandbox (docs/stop-a-check.md). Skipped unless a Linux sandbox with the Python image exists on this machine.

The scripted tests prove the wiring; only a real container can prove the thing the button promises: that the container which was running is GONE a moment after the press, and that the check
comes back at once instead of at its time limit. Each project is a few lines of standard-library code in a temp folder; no network is used (the install test runs `sleep`).
"""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import pytest
from test_checks import project, propose

from skillforge.conductor.checks import SandboxCheckRunner, run_checks
from skillforge.sandbox import INSTALL_LIMITS, Cancelled, Mount, Watch, probe_sandbox, run_install
from skillforge.sandbox.images import RUNNERS

SLOW_TEST = {
    "calc.py": "def add(a, b):\n    return a + b\n",
    "test_calc.py": "import time\nimport unittest\n\n\nclass Slow(unittest.TestCase):\n    def test_slow(self):\n        time.sleep(100)\n",
}


@pytest.fixture(scope="module")
def sandbox():
    status = probe_sandbox()
    if not status.available:
        pytest.skip(f"no Linux sandbox on this machine: {status.reason}")
    return status


def containers(status) -> set[str]:
    """The names of the sandbox's containers that exist right now (`docker ps`, whatever the engine's prefix is)."""
    out = subprocess.run([*status.prefix, "ps", "--filter", "name=skillforge-", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=60)
    return {line.strip() for line in out.stdout.splitlines() if line.strip()}


def wait_for_new_container(status, before: set[str], alive, seconds: float = 90.0) -> str | None:
    """The name of a container that was not there before, or None when `alive()` says the work ended without one."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and alive():
        fresh = containers(status) - before
        if fresh:
            return sorted(fresh)[0]
        time.sleep(0.5)
    return None


def test_a_stop_ends_a_real_test_run_and_the_container_is_gone(tmp_path: Path, sandbox):
    before = containers(sandbox)
    root = project(tmp_path, SLOW_TEST)
    stop = threading.Event()
    outcome: dict = {}

    def work() -> None:
        try:
            outcome["report"] = run_checks(root, propose(root, {"calc.py": "def add(a, b):\n    return b + a\n"}), "python-unittest", SandboxCheckRunner(), tmp_path / "work" / "copy", stop=stop)
        except Cancelled:
            outcome["cancelled"] = True

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    name = wait_for_new_container(sandbox, before, thread.is_alive)
    if name is None:
        thread.join(timeout=10)
        report = outcome.get("report")
        pytest.skip(f"no container was started (is the Python image pulled?): {report.did_not_run if report else outcome}")
    pressed = time.monotonic()
    stop.set()
    thread.join(timeout=30)
    took = time.monotonic() - pressed
    assert not thread.is_alive(), "the check did not come back after the press"
    assert outcome.get("cancelled") is True, outcome
    assert took < 15, f"a stop must not wait for the test's 100 seconds (it took {took:.1f} s)"
    deadline = time.monotonic() + 10
    while name in containers(sandbox) and time.monotonic() < deadline:
        time.sleep(0.5)
    assert name not in containers(sandbox), f"the container {name} is still running after the stop"
    assert not (tmp_path / "work" / "copy").exists(), "the copy was removed"


def test_a_stop_ends_a_real_install_container_and_it_is_gone(tmp_path: Path, sandbox):
    out = tmp_path / "out"
    out.mkdir()
    before = containers(sandbox)
    stop = threading.Event()
    outcome: dict = {}

    def work() -> None:
        try:
            run_install(
                RUNNERS["python"][0], [Mount(out, "/out", writable=True)], ("sh", "-c", "sleep 100"), INSTALL_LIMITS, workdir="/tmp", env={},
                watch=Watch(lambda: (0, 0), 10_000_000, 10_000, stop=stop),
            )
            outcome["ended_by_itself"] = True
        except Cancelled:
            outcome["cancelled"] = True
        except Exception as exc:  # noqa: BLE001 - shown in the failure message
            outcome["error"] = repr(exc)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    name = wait_for_new_container(sandbox, before, thread.is_alive)
    if name is None:
        thread.join(timeout=10)
        pytest.skip(f"no install container was started (is the Python image pulled?): {outcome}")
    pressed = time.monotonic()
    stop.set()
    thread.join(timeout=30)
    assert not thread.is_alive() and outcome.get("cancelled") is True, outcome
    assert time.monotonic() - pressed < 15, "the poll is 2 s; a stop must not wait for the container's 100 seconds"
    deadline = time.monotonic() + 10
    while name in containers(sandbox) and time.monotonic() < deadline:
        time.sleep(0.5)
    assert name not in containers(sandbox), f"the install container {name} is still running after the stop"
