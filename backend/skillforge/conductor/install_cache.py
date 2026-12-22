"""A bounded, expiring cache of installed packages (slice AV, docs/install-packages.md).

An install (pip or npm, in a container with a network) takes a while and fetches from the internet. Its result is kept in one folder per dependency list, named by a hash of the list, so the next
check of the same list (and every "after" run of the same check) starts the tests from disk and no network. The folder is mounted READ-ONLY into the test box.

* An entry is built in a private `tmp-<16 hex>` folder next to it and renamed into place; `ready.json` (strictly read: exact keys, exact types, the entry's own key) is the only proof an entry
  is whole. A build that raises leaves nothing. Two threads asking for one key build once.
* A key is 32 lowercase hex digits and nothing else, checked before any path is made: nothing a project says can reach a path through a key.
* A list that is not fixed (a floating Python list) expires after 7 days; a pinned list or an npm lockfile never does. Total size is bounded (2 GB) by dropping the least recently used entries,
  but never one used in the last 15 minutes (a check is shorter than that, and `find` marks an entry used) and never one being made.
* Removal never follows a link (`library/remove.py::remove_tree`). A folder that is a link is never an entry, and is never touched.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import stat
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ..library.package import LibraryError
from ..library.remove import is_link, remove_tree

log = logging.getLogger(__name__)

KEY_LENGTH = 32
ENTRY_MAX_BYTES = 600_000_000  # one entry, in whole disk blocks
ENTRY_MAX_FILES = 60_000
TOTAL_MAX_BYTES = 2_000_000_000  # all entries together
FLOATING_MAX_AGE_S = 7 * 86400
IN_USE_S = 15 * 60
READY = "ready.json"
VERSION = 1
READY_MAX = 4_096  # bytes of ready.json that are ever read
MAX_PACKAGES = 1_000_000
BLOCK = 4_096  # what the smallest file or folder takes on a disk
RENAME_TRIES = 8  # Windows refuses to rename a folder while a virus scanner or the search indexer has one of its files open, likely for files that were just written
RENAME_DELAY = 0.5  # seconds, growing with each try (at most about 14 seconds in all, and only when the folder is not let go)

_KEY = re.compile(r"[0-9a-f]{32}")
_TMP = re.compile(r"tmp-[0-9a-f]{16}")
_READY_KEYS = frozenset({"v", "key", "installed_at", "floating", "packages"})


class InstallFailed(Exception):
    """The packages could not be installed or kept. The message is plain words for the person."""


def cache_key(kind: str, image: str, flags: str, payload: bytes) -> str:
    """The first 32 hex digits of SHA-256 over the four parts, each preceded by its length, so two lists of parts that run together alike ("ab","c" and "a","bc") are different keys."""
    digest = hashlib.sha256()
    for part in (kind.encode("utf-8"), image.encode("utf-8"), flags.encode("utf-8"), bytes(payload)):
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    return digest.hexdigest()[:KEY_LENGTH]


def _check_key(key: object) -> str:
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ValueError("A cache key is 32 lowercase hex digits.")
    return key


def _charged(size: int) -> int:
    return -(-max(size, 1) // BLOCK) * BLOCK


def measure(path: Path) -> tuple[int, int]:
    """(bytes, files) under `path`: each file in whole disk blocks (an empty one still takes one), each folder one block, each link one block and one file. A link (a symbolic link, or a junction
    on Windows) is never followed, so a link inside an entry can neither make it look small nor lead the walk out of it. A folder that cannot be read counts as empty."""
    total = files = 0
    pending = [str(path)]
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    try:
                        junction = getattr(entry, "is_junction", None)
                        if entry.is_symlink() or (junction is not None and junction()):
                            total += BLOCK
                            files += 1
                        elif entry.is_dir(follow_symlinks=False):
                            total += BLOCK
                            pending.append(entry.path)
                        else:
                            total += _charged(entry.stat(follow_symlinks=False).st_size)
                            files += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total, files


@dataclass(frozen=True)
class Entry:
    key: str
    path: Path
    installed_at: str  # ISO 8601 with a time zone
    floating: bool
    packages: int


def _entry_from(key: str, path: Path, value: object) -> Entry | None:
    """An entry from what ready.json held, or None: exact keys, exact types (a bool is not an int), the entry's own key, a dated time stamp."""
    if not isinstance(value, dict) or set(value) != _READY_KEYS:
        return None
    if type(value["v"]) is not int or value["v"] != VERSION or value["key"] != key:
        return None
    installed, floating, packages = value["installed_at"], value["floating"], value["packages"]
    if type(floating) is not bool or type(packages) is not int or not 0 <= packages <= MAX_PACKAGES:
        return None
    if not isinstance(installed, str):
        return None
    try:
        if datetime.fromisoformat(installed).tzinfo is None:
            return None
    except ValueError:
        return None
    return Entry(key, path, installed, floating, packages)


class InstallCache:
    """The folder of entries. `clock` and `size` can be replaced in a test; nothing else about the cache depends on them."""

    def __init__(
        self,
        root: Path,
        *,
        clock: Callable[[], float] = time.time,
        size: Callable[[Path], tuple[int, int]] = measure,
        total_max: int = TOTAL_MAX_BYTES,
    ) -> None:
        self.root = Path(root)
        self._clock = clock
        self._size = size
        self._total_max = total_max
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._making: set[str] = set()  # private folders being filled right now

    # ---- reading ------------------------------------------------------------------------------------------------------------------------------

    def _lock_for(self, key: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    def _read_ready(self, key: str) -> Entry | None:
        path = self.root / key
        try:
            if is_link(path) or not path.is_dir():
                return None
            ready = path / READY
            info = os.lstat(ready)
            if not stat.S_ISREG(info.st_mode) or info.st_size > READY_MAX:
                return None
            with open(ready, "rb") as handle:
                data = handle.read(READY_MAX + 1)
            value = json.loads(data.decode("utf-8"))
        except (OSError, ValueError, RecursionError):
            return None
        return _entry_from(key, path, value)

    def _age(self, entry: Entry) -> float:
        return self._clock() - datetime.fromisoformat(entry.installed_at).timestamp()

    def _touch(self, entry: Entry) -> None:
        now = self._clock()
        try:
            os.utime(entry.path / READY, (now, now))
        except OSError:
            pass  # a cache on a read-only disk still serves; it only cannot say what was used last

    def find(self, key: str, *, floating: bool) -> Entry | None:
        """The ready entry for `key`, marked as used now; None when there is none, it is damaged, or the list is floating and the entry is older than 7 days."""
        _check_key(key)
        entry = self._read_ready(key)
        if entry is None:
            return None
        if (floating or entry.floating) and self._age(entry) > FLOATING_MAX_AGE_S:
            return None
        self._touch(entry)
        return entry

    # ---- making -------------------------------------------------------------------------------------------------------------------------------

    def _discard(self, path: Path) -> None:
        try:
            remove_tree(path, self.root, allow_inner_links=True)
        except Exception:  # noqa: BLE001 - what will not go is left for `sweep` at the next start
            log.warning("a cache folder could not be removed: %s", path.name, exc_info=True)

    def _put_in_place(self, tmp: Path, target: Path) -> None:
        """Rename the finished private folder to its entry's name. A refusal is tried again for a moment (the same cause and the same answer as `builder/github.py::_move_into_place`: a folder of thousands of files
        just written is the likeliest to be held), and the real cause goes to the log, because the message holds none: the one full run of slice CQ failed once here and nothing said why."""
        for attempt in range(RENAME_TRIES):
            try:
                os.replace(tmp, target)
                return
            except OSError as exc:
                log.warning("the installed packages could not be moved into the cache (%s, winerror %s, try %d of %d)", type(exc).__name__, getattr(exc, "winerror", None), attempt + 1, RENAME_TRIES)
                if attempt == RENAME_TRIES - 1:
                    raise InstallFailed("The installed packages could not be saved in the cache folder.") from exc
                time.sleep(RENAME_DELAY * (attempt + 1))

    def make(self, key: str, *, floating: bool, packages: int, build: Callable[[Path], None]) -> Entry:
        """The entry for `key`, built by `build(folder)` if there is no ready one. `build` fills an empty private folder and may raise; nothing is kept then. Callers for one key take turns, so
        the second finds what the first made. Too many bytes or files after the build is a failure, not an entry."""
        _check_key(key)
        with self._lock_for(key):
            found = self.find(key, floating=floating)
            if found is not None:
                return found
            target = self.root / key
            try:
                if os.path.lexists(target):  # damaged, or expired: replaced whole, never merged
                    remove_tree(target, self.root, allow_inner_links=True)
            except LibraryError as exc:
                raise InstallFailed("The saved packages for this list could not be replaced (their folder is a link), so nothing was installed.") from exc
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.root / f"tmp-{secrets.token_hex(8)}"
            with self._guard:
                self._making.add(tmp.name)
            try:
                tmp.mkdir()
                build(tmp)
                used, count = self._size(tmp)
                if used > ENTRY_MAX_BYTES:
                    raise InstallFailed(f"The installed packages take {used / 1_000_000:,.0f} MB, which is larger than the {ENTRY_MAX_BYTES // 1_000_000} MB a check may keep.")
                if count > ENTRY_MAX_FILES:
                    raise InstallFailed(f"The installed packages are {count:,} files; a check may keep at most {ENTRY_MAX_FILES:,} files.")
                now = self._clock()
                installed = datetime.fromtimestamp(now, tz=timezone.utc).isoformat()
                ready = {"v": VERSION, "key": key, "installed_at": installed, "floating": bool(floating), "packages": int(packages)}
                (tmp / READY).write_text(json.dumps(ready), encoding="utf-8")
                os.utime(tmp / READY, (now, now))
                self._put_in_place(tmp, target)
            except BaseException:
                self._discard(tmp)
                raise
            finally:
                with self._guard:
                    self._making.discard(tmp.name)
            entry = Entry(key, target, installed, bool(floating), int(packages))
            self.prune()
            return entry

    # ---- keeping it small ---------------------------------------------------------------------------------------------------------------------

    def _names(self) -> list[str]:
        try:
            return [entry.name for entry in os.scandir(self.root)]
        except OSError:
            return []

    def prune(self) -> int:
        """Remove the least recently used entries until the cache fits, skipping any used in the last 15 minutes and any whose key is being made. Returns how many were removed."""
        found: list[tuple[float, str, int, Entry]] = []
        for name in self._names():
            if not _KEY.fullmatch(name):
                continue
            entry = self._read_ready(name)
            if entry is None:
                continue
            try:
                last = os.stat(entry.path / READY).st_mtime
            except OSError:
                continue
            found.append((last, name, self._size(entry.path)[0], entry))
        total = sum(item[2] for item in found)
        if total <= self._total_max:
            return 0
        now = self._clock()
        removed = 0
        for last, name, used, entry in sorted(found, key=lambda item: (item[0], item[1])):
            if total <= self._total_max:
                break
            if now - last < IN_USE_S:
                continue
            lock = self._lock_for(name)
            if not lock.acquire(blocking=False):  # being made or replaced right now
                continue
            try:
                try:
                    gone = remove_tree(entry.path, self.root, allow_inner_links=True)
                except LibraryError:
                    continue
                if gone:
                    total -= used
                    removed += 1
            finally:
                lock.release()
        return removed

    def sweep(self) -> int:
        """Remove what an earlier server left: private folders and entries that are not whole. Called once at start. What is not the cache's (other names, a link) is left alone. Returns how many
        were removed."""
        removed = 0
        for name in self._names():
            path = self.root / name
            lock = None
            if _TMP.fullmatch(name):
                with self._guard:
                    if name in self._making:
                        continue
            elif _KEY.fullmatch(name):
                if self._read_ready(name) is not None:
                    continue
                lock = self._lock_for(name)
                if not lock.acquire(blocking=False):
                    continue
            else:
                continue
            try:
                if remove_tree(path, self.root, allow_inner_links=True):
                    removed += 1
            except Exception:  # noqa: BLE001 - a link, or something that will not go: left alone, and the next start tries again
                log.warning("a cache folder could not be removed: %s", name, exc_info=True)
            finally:
                if lock is not None:
                    lock.release()
        return removed
