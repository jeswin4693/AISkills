"""Starting programs for the "run every gate" command (slice CC, docs/run-every-gate.md): a child with a log and a time limit, the whole process tree ended, a free-port check, git's commit and
changed-file count, and keeping the PC awake. The children are real (`sys.executable -c ...`), all inside `tmp_path`; no port is fixed.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

import gateskit
import pytest
from gitkit import HAS_GIT, git, isolate_git

run = gateskit.load("gates_run")


def start(tmp_path, *args, timeout=60, env=None, cwd=None, log=None):
    return run.run_process([sys.executable, *args], cwd=cwd or tmp_path, env=env if env is not None else dict(os.environ), log=log or tmp_path / "x.log", timeout=timeout)


def test_the_exit_code_and_both_output_streams_go_to_the_log(tmp_path):
    outcome = start(tmp_path, "-c", "import sys; print('to-out'); print('to-err', file=sys.stderr); sys.exit(3)")
    text = (tmp_path / "x.log").read_text(encoding="utf-8")
    assert outcome.exit_code == 3 and outcome.timed_out is False and outcome.seconds >= 0
    assert "to-out" in text and "to-err" in text


def test_a_folder_with_spaces_and_a_hyphen_works(tmp_path):
    # Review focus 2: a repository kept in a synced folder has a path like "OneDrive - Company". The program, the folder it runs in and the log all have spaces.
    folder = tmp_path / "A folder - with spaces"
    folder.mkdir()
    script = folder / "say where.py"
    script.write_text("import os; print('cwd=' + os.path.basename(os.getcwd()))", encoding="utf-8")
    outcome = run.run_process([sys.executable, str(script)], cwd=folder, env=dict(os.environ), log=folder / "the log.txt", timeout=60)
    assert outcome.exit_code == 0 and "cwd=A folder - with spaces" in (folder / "the log.txt").read_text(encoding="utf-8")


def test_the_environment_given_is_the_one_the_child_sees(tmp_path, monkeypatch):
    monkeypatch.setenv("GATE_OTHER", "from-the-parent")
    given = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT") if key in os.environ} | {"GATE_PROBE": "yes"}
    start(tmp_path, "-c", "import os; print(os.environ.get('GATE_PROBE'), os.environ.get('GATE_OTHER'))", env=given)
    assert (tmp_path / "x.log").read_text(encoding="utf-8").split() == ["yes", "None"]  # run_process does not merge os.environ: the caller decides the whole environment


def test_a_timeout_ends_the_run_and_says_so(tmp_path):
    began = time.monotonic()
    outcome = start(tmp_path, "-c", "import time; time.sleep(30)", timeout=1)
    assert outcome.timed_out is True and outcome.exit_code is None
    assert time.monotonic() - began < 15


def test_a_timeout_also_ends_a_grandchild(tmp_path):
    # Review focus 5: the child starts a grandchild that would write a marker at a fixed clock time, 3 seconds after the time limit, then waits. After the timeout the marker must never appear.
    # (Slice CP: the limit is 8 seconds, not 3, so a busy computer can start the grandchild in time; the marker's time is a clock time worked out first, so a late start cannot make the grandchild write it before the limit.)
    marker, ready = tmp_path / "marker.txt", tmp_path / "ready.txt"
    due = time.time() + 11
    grandchild = f"import time, pathlib; time.sleep(max(0, {due!r} - time.time())); pathlib.Path({str(marker)!r}).write_text('still alive')"
    child = f"import subprocess, sys, time, pathlib; subprocess.Popen([sys.executable, '-c', {grandchild!r}]); pathlib.Path({str(ready)!r}).write_text('go'); time.sleep(60)"
    outcome = start(tmp_path, "-c", child, timeout=8)
    assert outcome.timed_out is True
    assert ready.exists(), "the child was too slow to start its grandchild before the timeout: the test proves nothing"
    time.sleep(max(0.0, due - time.time()) + 1)  # past the moment the grandchild would have written its marker
    assert not marker.exists(), "a grandchild outlived the timeout"


def test_ctrl_c_ends_the_tree_and_is_raised_again(tmp_path, monkeypatch):
    made = []
    real_init, real_wait = subprocess.Popen.__init__, subprocess.Popen.wait
    waits = {"n": 0}

    def init(self, *a, **k):
        real_init(self, *a, **k)
        made.append(self)

    def wait(self, timeout=None):
        waits["n"] += 1
        if waits["n"] == 1:
            raise KeyboardInterrupt  # the person pressed Ctrl-C while the gate was running
        return real_wait(self, timeout)

    monkeypatch.setattr(subprocess.Popen, "__init__", init)
    monkeypatch.setattr(subprocess.Popen, "wait", wait)
    with pytest.raises(KeyboardInterrupt):
        start(tmp_path, "-c", "import time; time.sleep(60)")
    assert made[0].poll() is not None, "the child was left running"


def test_port_is_free_is_false_for_a_port_that_something_listens_on_and_true_after_it_closes():
    import socket

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))  # port 0: the system picks a free one, so no test ever depends on a fixed port
    listener.listen()
    port = listener.getsockname()[1]
    try:
        assert run.port_is_free(port) is False
    finally:
        listener.close()
    assert run.port_is_free(port) is True


needs_git = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")


@needs_git
def test_git_state_counts_changed_and_untracked_files_in_a_throwaway_repository(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "a.txt").write_text("one", encoding="utf-8")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-q", "-m", "first")
    commit, changed = run.git_state(repo)
    assert commit == git(repo, "rev-parse", "--short", "HEAD") and changed == 0
    (repo / "a.txt").write_text("two", encoding="utf-8")  # a changed file
    (repo / "b.txt").write_text("new", encoding="utf-8")  # an untracked one: the Linux run would not see it either
    assert run.git_state(repo)[1] == 2


@needs_git
def test_git_state_raises_a_plain_sentence_when_the_folder_is_not_a_repository(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    with pytest.raises(RuntimeError, match="not a git repository"):
        run.git_state(tmp_path / "nothing-here")


def test_keep_awake_asks_for_the_system_and_the_display_and_restores_it_even_after_an_error():
    """The display flag is what keeps a Modern Standby computer awake: with only "system required" it went to sleep once the screen turned off, and two live runs on 2026-12-22 were cut that way
    (the System log has the entering and exiting events, ids 506 and 507)."""
    assert (run.ES_CONTINUOUS, run.ES_SYSTEM_REQUIRED, run.ES_DISPLAY_REQUIRED) == (0x80000000, 0x00000001, 0x00000002)
    calls = []
    with run.keep_awake(windows=True, setter=calls.append):
        assert calls == [0x80000003]
    assert calls == [0x80000003, 0x80000000]
    calls.clear()
    with pytest.raises(ZeroDivisionError):
        with run.keep_awake(windows=True, setter=calls.append):
            raise ZeroDivisionError
    assert calls == [0x80000003, 0x80000000]


def test_keep_awake_does_nothing_off_windows():
    calls = []
    with run.keep_awake(windows=False, setter=calls.append):
        pass
    assert calls == []


@pytest.mark.skipif(sys.platform != "win32", reason="the real call exists on Windows only")
def test_keep_awake_with_the_real_windows_call_does_not_raise():
    with run.keep_awake():
        pass
