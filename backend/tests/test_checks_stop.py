"""Slice BT: stopping a check (`conductor/checks.py`, `conductor/install.py`; docs/stop-a-check.md).

A stop must reach every place a check waits: before it starts, between two sandbox calls, inside a sandbox call, and inside the package install. Each one ends with `Cancelled`, the copy is
removed, and nothing new is handed to a sandbox or an installer that was not asked to stop (every existing fake keeps working).
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from test_checks import BASE, EDIT, OK, UT_OK, FakeInstaller, FakeRunner, installed, project, propose, ready
from test_install import maker, nothing_left, ok_python, python_project

from skillforge.conductor import checks
from skillforge.conductor.checks import SandboxCheckRunner, run_checks
from skillforge.sandbox import Cancelled, Limits


def checking(tmp_path: Path, runner, *, stop: threading.Event | None, installer=None, tests: str = "python-unittest"):
    root = project(tmp_path, BASE)
    return run_checks(root, propose(root, EDIT), tests, runner, tmp_path / "work", installer=installer, **({"stop": stop} if stop is not None else {}))


class StoppedMidCall(FakeRunner):
    """A sandbox whose call is ended by the stop, as `bounded_run` ends a program: it raises `Cancelled`."""

    def __call__(self, image, folder, argv, limits, **extra):
        self.calls.append((image, tuple(argv), limits))
        self.extras.append(dict(extra))
        raise Cancelled()


class StoppableInstaller:
    """An installer that takes a `stop`, records it, and is stopped while it installs."""

    def __init__(self) -> None:
        self.more: dict = {}

    def install(self, kind, root, folder="", **more):
        self.more = dict(more)
        raise Cancelled()


def test_a_stop_set_before_the_check_begins_copies_nothing_and_runs_nothing(tmp_path: Path, monkeypatch):
    copies: list[int] = []
    real = checks.make_copy
    monkeypatch.setattr(checks, "make_copy", lambda *a, **k: (copies.append(1), real(*a, **k))[1])  # a copy made and removed again would leave no trace on the disk, so it is counted
    stop = threading.Event()
    stop.set()
    runner = FakeRunner()
    with pytest.raises(Cancelled):
        checking(tmp_path, runner, stop=stop)
    assert runner.calls == [] and copies == [], "not even the copy was made"
    assert not (tmp_path / "work").exists()


def test_a_stop_during_the_copy_is_seen_before_the_install_or_any_call(tmp_path: Path, monkeypatch):
    stop = threading.Event()
    real = checks.make_copy
    monkeypatch.setattr(checks, "make_copy", lambda *a, **k: (stop.set(), real(*a, **k))[1])  # the person presses Stop while a big project is being copied
    runner, installer = FakeRunner(), FakeInstaller(installed())
    with pytest.raises(Cancelled):
        checking(tmp_path, runner, stop=stop, installer=installer)
    assert installer.calls == [] and runner.calls == []
    assert not (tmp_path / "work").exists()


def test_a_stop_between_two_sandbox_calls_starts_no_further_call_and_removes_the_copy(tmp_path: Path):
    stop = threading.Event()

    def respond(image, folder, argv, limits):
        stop.set()  # the person presses Stop while the first run of the tests is working; it ends by itself
        return UT_OK

    runner = FakeRunner(respond)
    with pytest.raises(Cancelled):
        checking(tmp_path, runner, stop=stop)
    assert len(runner.calls) == 1, "the compile and the run after the change were never started"
    assert not (tmp_path / "work").exists()


def test_a_stop_inside_a_sandbox_call_ends_the_check_and_the_call_was_given_the_stop(tmp_path: Path):
    stop = threading.Event()
    runner = StoppedMidCall()
    with pytest.raises(Cancelled):
        checking(tmp_path, runner, stop=stop)
    assert runner.extras[0]["cancel"] is stop, "the running call must be able to see the stop, or it could not be ended"
    assert not (tmp_path / "work").exists()


def test_without_a_stop_nothing_new_is_handed_to_the_sandbox_or_the_installer(tmp_path: Path):
    runner = FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK)
    installer = FakeInstaller(installed())  # its `install(kind, root, folder)` takes no `stop`: handing it one would be a TypeError
    report = checking(tmp_path, runner, stop=None, installer=installer)
    assert report.checks and all("cancel" not in extra for extra in runner.extras)
    assert installer.calls, "the installer was used"


def test_the_stop_reaches_the_installer_and_a_stop_there_ends_the_check(tmp_path: Path):
    stop = threading.Event()
    runner, installer = FakeRunner(), StoppableInstaller()
    with pytest.raises(Cancelled):
        checking(tmp_path, runner, stop=stop, installer=installer)
    assert installer.more == {"stop": stop}
    assert runner.calls == [], "no test run was started after the install was stopped"
    assert not (tmp_path / "work").exists()


# ---- the real installer: its catch-all must not swallow the stop ----------------------------------------------------------------------------------


def test_a_stop_in_the_real_installer_is_not_turned_into_could_not_run(tmp_path: Path):
    def stopped(call):
        raise Cancelled()

    installer, runner, cache = maker(tmp_path, stopped)
    stop = threading.Event()
    with pytest.raises(Cancelled):  # `PackageInstaller.install` has an `except Exception` that makes "could not run" out of any surprise; a stop must pass through it
        installer.install("python", python_project(tmp_path), "", stop=stop)
    assert runner.calls[0].watch is not None and runner.calls[0].watch.stop is stop
    assert nothing_left(tmp_path, cache), "no half-made entry and no staging folder is left behind"


def test_the_real_installer_gives_the_install_no_stop_when_none_was_given(tmp_path: Path):
    installer, runner, _cache = maker(tmp_path, ok_python)
    installer.install("python", python_project(tmp_path), "")
    assert runner.calls[0].watch is not None and runner.calls[0].watch.stop is None


# ---- the runner that really starts the box -----------------------------------------------------------------------------------------------------


def test_the_sandbox_check_runner_hands_the_stop_to_the_box_only_when_it_was_given_one(tmp_path: Path):
    seen: list[dict] = []

    def execute(cmd, **kw):
        seen.append(dict(kw))
        return type("Done", (), {"stdout": b"", "stderr": b"", "returncode": 0})()

    runner = SandboxCheckRunner(probe=ready, execute=execute)
    stop = threading.Event()
    runner("python:3.13-slim", tmp_path, ["true"], Limits(), cancel=stop)
    runner("python:3.13-slim", tmp_path, ["true"], Limits())
    assert seen[0]["cancel"] is stop and "cancel" not in seen[1]
