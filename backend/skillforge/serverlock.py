"""One server for each data folder (slice CP, docs/database.md "One server at a time").

Why: `serve` marks every job that looks "running" as failed and deletes the check copies that look unfinished (`Builder.default`). That is right after a crash and WRONG when
another server is still running on the same data folder: the second server would wipe the first one's live work. The busy-port check cannot see this (the second server can be
on another port), so the folder itself is locked. (The lock is on the folder, not on the database: with `SKILLFORGE_DATABASE_URL` pointing elsewhere, two folders can share one database and nothing refuses the second.)

How: an exclusive, non-blocking lock of the operating system on `<data folder>/server.lock`, taken before anything else in the folder is touched and kept for as long as the server
runs. The operating system frees it when the process ends, even when it crashes or is killed, so there is never a stale lock to clean up and the file is never deleted (deleting a
lock file is what lets two processes each hold "the" lock). Windows: `msvcrt.locking` on one byte. Other systems: `fcntl.flock` on the file. Standard library only.

What the holder says about itself (its process id and port) is written in the first bytes of the same file, so the second server can say who is in the way. On Windows a locked byte
cannot be read by another process, so the lock is on a byte far past those words (`LOCK_AT`) and the words stay readable. The words are a HINT: they are read as data, checked, and
never shown unless they are plain numbers; a file that cannot be read gives the same refusal without them.
"""

from __future__ import annotations

import errno
import json
import os
import sys
from pathlib import Path

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

LOCK_NAME = "server.lock"  # in the data folder; docs/database.md names it
INFO_BYTES = 512  # the holder's words: the first bytes of the file, padded with spaces
LOCK_AT = 4096  # the byte that is really locked: far past the words, because Windows lets nobody else read a locked byte

# What a person reads. The docs quote BUSY_HEAD and BUSY_ADVICE word for word (a test compares them).
BUSY_HEAD = "Another SkillForge server is already using this data folder"
BUSY_ADVICE = (
    "Two servers must not share one data folder: the second one would mark the first one's running work as failed and delete its working copies. "
    "Close the other server, or point SKILLFORGE_DATA_DIR at another folder."
)
CANNOT_LOCK = "SkillForge could not lock its data folder, so it did not start."

# The errors a lock that somebody else holds gives (Windows: a locking violation is EACCES; Linux: EWOULDBLOCK, the same number as EAGAIN, or EACCES). Any other error is NOT "another server".
_HELD = frozenset({errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK})


class AnotherServerRunning(ValueError):
    """Another process holds the lock on this data folder. A ValueError, so the command line prints it as one plain line."""


def _try_lock(fd: int) -> bool:
    """Take the lock without waiting: True when it is ours, False when another process holds it. Any other trouble (a file system that cannot lock) is an OSError."""
    try:
        if sys.platform == "win32":
            os.lseek(fd, LOCK_AT, os.SEEK_SET)  # `msvcrt.locking` locks from the current position
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in _HELD:
            return False
        raise
    return True


def _unlock(fd: int) -> None:
    if sys.platform == "win32":
        os.lseek(fd, LOCK_AT, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _words(port: int | None) -> bytes:
    text = json.dumps({"pid": os.getpid(), "port": port if port else None}, separators=(",", ":")).encode("ascii")
    return text.ljust(INFO_BYTES - 1, b" ") + b"\n"


def _read_words(path: Path) -> tuple[int | None, int | None]:
    """(process id, port) the holder wrote, each None unless it is a plain number in range. The file is data: anything else in it is ignored, never repeated."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        try:
            raw = os.read(fd, INFO_BYTES)  # exactly this many bytes: a buffered `open(...).read()` asks for 8,192 and on Windows that reaches the locked byte and fails
        finally:
            os.close(fd)
        data = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return None, None
    if not isinstance(data, dict):
        return None, None
    pid, port = data.get("pid"), data.get("port")
    pid_ok = isinstance(pid, int) and not isinstance(pid, bool) and 0 < pid < 2**32
    port_ok = isinstance(port, int) and not isinstance(port, bool) and 0 < port <= 65535
    return (pid if pid_ok else None), (port if port_ok else None)


def _busy(folder: Path, words: tuple[int | None, int | None]) -> str:
    pid, port = words
    who = ""
    if pid is not None:
        who = f" It is process {pid}" + (f" on port {port}" if port is not None else "") + "."
    return f"{BUSY_HEAD} ({folder}).{who} {BUSY_ADVICE}"


def _cannot(folder: Path, exc: OSError) -> str:
    reason = (exc.strerror or "").strip().rstrip(".")
    said = f" The system said: {reason}." if reason else ""
    return (
        f"{CANNOT_LOCK} The data folder is {folder}.{said} "
        "Check that you may write there and that it is a folder on this computer, or point SKILLFORGE_DATA_DIR at another folder."
    )


class ServerLock:
    """A lock this process holds. `release` (or the end of a `with` block, or the end of the process) lets it go; letting go twice does nothing."""

    def __init__(self, fd: int) -> None:
        self._fd: int | None = fd

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            try:  # while it is still ours: say nobody is serving now (a courtesy; a crash leaves the old words, which is why they are only a hint)
                os.lseek(fd, 0, os.SEEK_SET)
                os.write(fd, b" " * (INFO_BYTES - 1) + b"\n")
            except OSError:
                pass
            try:
                _unlock(fd)
            except OSError:
                pass  # closing the file lets it go anyway
        finally:
            os.close(fd)

    def __enter__(self) -> "ServerLock":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()

    def __del__(self) -> None:  # a lock that was never released must not outlive its owner's last reference (an error before the `try` that releases it)
        try:
            self.release()
        except Exception:  # noqa: BLE001 - at interpreter shutdown anything can already be gone
            pass


def hold(folder: Path | str, *, port: int | None = None) -> ServerLock:
    """Take the lock of `folder` (made if it is not there yet) for this process, or raise `AnotherServerRunning` when another process has it.

    `port` is what the holder says about itself (0 or None: not known yet). Any other trouble (the folder cannot be made, the file cannot be opened, the file system cannot lock) is a plain
    `ValueError` that says so and is NOT called "another server": the server did not start, and nothing was changed."""
    folder = Path(folder)
    path = folder / LOCK_NAME
    try:
        folder.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)  # never truncated: the holder's words must stay readable while another process asks
    except OSError as exc:
        raise ValueError(_cannot(folder, exc)) from exc
    try:
        got = _try_lock(fd)
    except OSError as exc:
        os.close(fd)
        raise ValueError(_cannot(folder, exc)) from exc
    except BaseException:
        os.close(fd)
        raise
    if not got:
        os.close(fd)
        raise AnotherServerRunning(_busy(folder, _read_words(path)))
    lock = ServerLock(fd)
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, _words(port))
    except OSError:
        pass  # the lock is what counts; the words are a courtesy to the next server's refusal
    return lock
