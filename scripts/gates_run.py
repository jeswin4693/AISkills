"""Starting programs for the "run every gate" command (slice CC, docs/run-every-gate.md): a child with a log and a time limit whose whole process tree is ended, a free-port check, what git says
about the working folder, and keeping Windows awake. Standard library only. Every program is started from an argument list, never through a shell, so a path with spaces ("OneDrive - Company")
cannot be split or reinterpreted.
"""

from __future__ import annotations

import contextlib
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002  # a Modern Standby computer sleeps when the screen turns off even if a program asked for the system alone
GIT_SECONDS = 60
REAP_SECONDS = 10


@dataclass(frozen=True)
class Outcome:
    exit_code: int | None  # None only after a timeout: the run was ended and has no exit code of its own
    timed_out: bool
    seconds: float


def kill_tree(pid: int) -> None:
    """End the process `pid` and everything it started (and nothing else). Windows has no process groups to signal, so `taskkill /T` walks the tree; elsewhere the child was started as the
    leader of its own session and the whole group is signalled."""
    if sys.platform == "win32":
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False, timeout=30)
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(os.getpgid(pid), signal.SIGKILL)


def _own_group() -> dict:
    # A new process group on Windows (so a Ctrl-C meant for this script is not also delivered to the child, which is ended on purpose, by kill_tree); a new session elsewhere.
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}


def run_process(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], log: Path, timeout: float) -> Outcome:
    """Run `argv` in `cwd` with exactly the environment `env` (the caller decides it whole; nothing is merged in here), its output and errors both into the file `log`, for at most `timeout`
    seconds. Whatever happens (a timeout, Ctrl-C, an error here), a child that is still running has its whole tree ended before this returns or raises."""
    log.parent.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    with log.open("wb") as sink:
        child = subprocess.Popen(list(argv), cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT, **_own_group())
        try:
            try:
                code = child.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                return Outcome(None, True, time.monotonic() - began)
            return Outcome(code, False, time.monotonic() - began)
        finally:
            if child.poll() is None:  # only a child that is still running: the number of one that ended could belong to another program by now
                kill_tree(child.pid)
                try:
                    child.wait(timeout=REAP_SECONDS)
                except subprocess.TimeoutExpired:
                    child.kill()


def port_is_free(port: int, host: str = "127.0.0.1") -> bool:
    """True when nothing holds `port`. It only tries to bind it (and lets go at once); it never connects to what is there. No address-reuse option is set: on Windows that would let two
    programs share one port and the answer would be wrong."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((host, port))
    except OSError:
        return False
    finally:
        probe.close()
    return True


def _git(repo: Path, *args: str) -> str:
    try:
        done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=GIT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("git could not be run, so the commit being checked is not known") from None
    if done.returncode != 0:
        raise RuntimeError(f"{repo} is not a git repository (or git failed there), so the commit being checked is not known")
    return done.stdout


def git_state(repo: Path) -> tuple[str, int]:
    """(the short name of the commit `HEAD` is on, how many paths `git status --porcelain` lists: a changed file and an untracked one each count once)."""
    commit = _git(repo, "rev-parse", "--short", "HEAD").strip()
    changed = len([line for line in _git(repo, "status", "--porcelain").splitlines() if line.strip()])
    return commit, changed


def _windows_execution_state(flags: int) -> None:
    import ctypes

    ctypes.windll.kernel32.SetThreadExecutionState(flags)


@contextlib.contextmanager
def keep_awake(*, windows: bool | None = None, setter: Callable[[int], None] | None = None):
    """While the block runs, ask Windows not to go to sleep and to keep the screen on (a long run was once cut by Modern Standby: 3 minutes took 32; asking for the system alone was not enough, two live
    runs on 2026-12-22 were cut once the screen had turned off). Nothing permanent is changed: the request ends with this thread and is also taken back at the end. `windows` and `setter` exist so a test can run it anywhere."""
    on_windows = sys.platform == "win32" if windows is None else windows
    if not on_windows:
        yield
        return
    set_state = setter or _windows_execution_state
    set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
    try:
        yield
    finally:
        set_state(ES_CONTINUOUS)
