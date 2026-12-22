"""Slice AV, task 4: the cache of installed packages (`conductor/install_cache.py`, docs/install-packages.md).

One folder per dependency list, named by a hash of it, filled by a build that raises or succeeds, written to a private `tmp-*` folder and renamed into place, with `ready.json` as the only proof that
an entry is whole. The tests use a fake clock (expiry and "used in the last 15 minutes" are about time) and a fake size function (so no test writes gigabytes).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

import pytest

from skillforge.conductor.install_cache import (
    ENTRY_MAX_BYTES,
    ENTRY_MAX_FILES,
    FLOATING_MAX_AGE_S,
    IN_USE_S,
    KEY_LENGTH,
    READY_MAX,
    TOTAL_MAX_BYTES,
    InstallCache,
    InstallFailed,
    cache_key,
    measure,
)

DAY = 86400.0


class Clock:
    def __init__(self, now: float = 1_700_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def key(n: int) -> str:
    return f"{n:032x}"


def make_cache(tmp_path: Path, clock: Clock | None = None, **more) -> tuple[InstallCache, Clock]:
    clock = clock or Clock()
    return InstallCache(tmp_path / "installs", clock=clock, **more), clock


def filler(files: dict[str, str] | None = None, calls: list[Path] | None = None) -> Callable[[Path], None]:
    def build(path: Path) -> None:
        if calls is not None:
            calls.append(path)
        for name, text in (files or {"pkg/__init__.py": "x = 1\n"}).items():
            target = path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)

    return build


def folder_link(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=True)
        return
    except OSError:
        pass
    if os.name == "nt":
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if done.returncode == 0:
            return
    pytest.skip("this account may create neither a symbolic link nor a junction")


def names(root: Path) -> list[str]:
    return sorted(p.name for p in root.iterdir()) if root.exists() else []


# ---- the constants ----------------------------------------------------------------------------------------------------------------------------


def test_the_bounds_are_the_designs():
    assert (KEY_LENGTH, ENTRY_MAX_BYTES, ENTRY_MAX_FILES, TOTAL_MAX_BYTES) == (32, 600_000_000, 60_000, 2_000_000_000)
    assert (FLOATING_MAX_AGE_S, IN_USE_S) == (7 * DAY, 15 * 60)
    assert READY_MAX == 4_096


# ---- the key ----------------------------------------------------------------------------------------------------------------------------------


def test_the_key_is_32_lowercase_hex_and_always_the_same_for_the_same_parts():
    one = cache_key("python", "python:3.13-slim", "v1", b"flask==3.0\n")
    assert len(one) == 32 and one == one.lower() and all(c in "0123456789abcdef" for c in one)
    assert one == cache_key("python", "python:3.13-slim", "v1", b"flask==3.0\n")


@pytest.mark.parametrize("other", [("node", "python:3.13-slim", "v1", b"x"), ("python", "python:3.12-slim", "v1", b"x"), ("python", "python:3.13-slim", "v2", b"x"), ("python", "python:3.13-slim", "v1", b"y")])
def test_a_different_kind_image_flags_or_payload_gives_a_different_key(other):
    assert cache_key("python", "python:3.13-slim", "v1", b"x") != cache_key(*other)


def test_two_parts_that_run_together_alike_give_different_keys():
    assert cache_key("ab", "c", "v1", b"p") != cache_key("a", "bc", "v1", b"p")
    assert cache_key("python", "im", "v1", b"ab") != cache_key("python", "im", "v1a", b"b")


# ---- a key is never a path --------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["", "../x", "A" * 32, "g" * 32, "0" * 31, "0" * 33, "0" * 31 + "/", "..\\" + "0" * 29, "0" * 16 + "/" + "0" * 15, "tmp-" + "0" * 16, "0" * 31 + "\n", " " + "0" * 31])
def test_a_key_that_is_not_32_lowercase_hex_is_refused_before_any_path_is_made(tmp_path: Path, bad: str):
    cache, _ = make_cache(tmp_path)
    for call in (lambda: cache.find(bad, floating=False), lambda: cache.make(bad, floating=False, packages=1, build=filler())):
        with pytest.raises(ValueError):
            call()
    assert not (tmp_path / "installs").exists()


# ---- making an entry --------------------------------------------------------------------------------------------------------------------------


def test_make_builds_into_a_private_folder_then_finds_it_and_writes_ready_last(tmp_path: Path):
    cache, clock = make_cache(tmp_path)
    calls: list[Path] = []
    entry = cache.make(key(1), floating=True, packages=3, build=filler(calls=calls))
    assert len(calls) == 1 and calls[0].parent == cache.root and calls[0].name.startswith("tmp-") and len(calls[0].name) == len("tmp-") + 16
    assert entry.path == cache.root / key(1) and entry.key == key(1) and entry.floating is True and entry.packages == 3
    assert (entry.path / "pkg" / "__init__.py").read_text() == "x = 1\n"
    ready = json.loads((entry.path / "ready.json").read_text())
    assert ready == {"v": 1, "key": key(1), "installed_at": entry.installed_at, "floating": True, "packages": 3}
    assert datetime.fromisoformat(entry.installed_at).timestamp() == pytest.approx(clock.now)
    assert names(cache.root) == [key(1)]  # the private folder is gone: it was renamed into place
    assert cache.find(key(1), floating=True) == entry


def test_a_second_make_of_a_ready_key_builds_nothing(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    calls: list[Path] = []
    first = cache.make(key(1), floating=False, packages=1, build=filler(calls=calls))
    second = cache.make(key(1), floating=False, packages=1, build=filler(calls=calls))
    assert len(calls) == 1 and first == second


@pytest.mark.parametrize("error", [RuntimeError("boom"), InstallFailed("pip said no")])
def test_a_build_that_raises_leaves_no_entry_and_no_private_folder(tmp_path: Path, error: Exception):
    cache, _ = make_cache(tmp_path)

    def build(path: Path) -> None:
        (path / "half").write_text("x")
        raise error

    with pytest.raises(type(error)):
        cache.make(key(1), floating=False, packages=1, build=build)
    assert names(cache.root) == [] and cache.find(key(1), floating=False) is None
    cache.make(key(1), floating=False, packages=1, build=filler())  # and the key is usable again
    assert names(cache.root) == [key(1)]


def test_a_build_that_made_too_much_is_refused_and_removed(tmp_path: Path):
    cache, _ = make_cache(tmp_path, size=lambda path: (ENTRY_MAX_BYTES + 1, 5))
    with pytest.raises(InstallFailed, match="larger"):
        cache.make(key(1), floating=False, packages=1, build=filler())
    assert names(cache.root) == []
    cache, _ = make_cache(tmp_path, size=lambda path: (5, ENTRY_MAX_FILES + 1))
    with pytest.raises(InstallFailed, match="files"):
        cache.make(key(1), floating=False, packages=1, build=filler())
    assert names(cache.root) == []


def test_two_threads_making_one_key_build_once_and_both_get_the_entry(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    calls: list[Path] = []
    started, release = threading.Event(), threading.Event()
    results: list = []

    def slow(path: Path) -> None:
        calls.append(path)
        started.set()
        release.wait(5)
        (path / "f").write_text("x")

    def worker() -> None:
        results.append(cache.make(key(7), floating=False, packages=1, build=slow))

    first = threading.Thread(target=worker)
    first.start()
    assert started.wait(5)
    second = threading.Thread(target=worker)
    second.start()  # it must wait for the first, not start a second build
    release.set()
    first.join(10)
    second.join(10)
    assert len(calls) == 1 and len(results) == 2 and results[0] == results[1] and results[0].path.is_dir()
    assert names(cache.root) == [key(7)]


def test_different_keys_do_not_wait_for_each_other(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    started, release = threading.Event(), threading.Event()

    def slow(path: Path) -> None:
        started.set()
        release.wait(5)

    thread = threading.Thread(target=lambda: cache.make(key(1), floating=False, packages=1, build=slow))
    thread.start()
    assert started.wait(5)
    other = cache.make(key(2), floating=False, packages=1, build=filler())  # returns while key 1 is still being built
    assert other.key == key(2)
    release.set()
    thread.join(10)


# ---- an entry is whole only with a valid ready.json -------------------------------------------------------------------------------------------

GOOD = {"v": 1, "key": key(5), "installed_at": "2026-12-02T10:00:00+00:00", "floating": False, "packages": 2}


def plant(cache: Path, name: str, ready: object | None) -> Path:
    folder = cache / name
    folder.mkdir(parents=True)
    (folder / "pkg.py").write_text("x")
    if ready is not None:
        (folder / "ready.json").write_text(ready if isinstance(ready, str) else json.dumps(ready))
    return folder


BAD_READY = [
    None,  # no ready.json at all
    "not json",
    "[]",
    "null",
    '{"v": 1}',
    {**GOOD, "key": key(6)},  # says it is another entry
    {**GOOD, "v": 2},
    {**GOOD, "v": True},
    {**GOOD, "v": "1"},
    {**GOOD, "floating": "yes"},
    {**GOOD, "floating": 1},
    {**GOOD, "packages": -1},
    {**GOOD, "packages": "2"},
    {**GOOD, "packages": True},
    {**GOOD, "packages": 10**9},
    {**GOOD, "installed_at": "yesterday"},
    {**GOOD, "installed_at": 5},
    {**GOOD, "extra": 1},
    {k: v for k, v in GOOD.items() if k != "installed_at"},
]


@pytest.mark.parametrize("ready", BAD_READY, ids=range(len(BAD_READY)))
def test_an_entry_without_a_valid_ready_json_is_not_found_and_sweep_removes_it(tmp_path: Path, ready):
    cache, _ = make_cache(tmp_path)
    folder = plant(cache.root, key(5), ready)
    assert cache.find(key(5), floating=False) is None
    assert cache.sweep() == 1
    assert not folder.exists()


def test_a_good_planted_entry_is_found_and_left_alone_by_sweep(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    plant(cache.root, key(5), GOOD)
    entry = cache.find(key(5), floating=False)
    assert entry is not None and entry.packages == 2 and entry.floating is False
    assert cache.sweep() == 0 and (cache.root / key(5)).is_dir()


def test_a_huge_ready_json_is_not_read(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    plant(cache.root, key(5), json.dumps({**GOOD, "pad": "x" * 100_000}))
    assert cache.find(key(5), floating=False) is None


def test_a_ready_json_may_be_four_kilobytes_and_not_one_byte_more(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    exact = json.dumps(GOOD)
    plant(cache.root, key(5), exact + " " * (READY_MAX - len(exact)))  # white space after the JSON is still valid JSON: only the size can refuse it
    assert cache.find(key(5), floating=False) is not None
    over = json.dumps({**GOOD, "key": key(6)})
    plant(cache.root, key(6), over + " " * (READY_MAX + 1 - len(over)))
    assert cache.find(key(6), floating=False) is None


def test_a_ready_json_that_is_a_link_is_not_believed(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    folder = plant(cache.root, key(5), None)
    real = tmp_path / "somewhere-else.json"
    real.write_text(json.dumps(GOOD))
    try:
        (folder / "ready.json").symlink_to(real)
    except OSError:
        pytest.skip("this account cannot make symbolic links")
    assert cache.find(key(5), floating=False) is None


def test_sweep_removes_private_folders_a_stopped_server_left_and_nothing_else(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    cache.make(key(1), floating=False, packages=1, build=filler())
    plant(cache.root, "tmp-" + "ab" * 8, None)
    plant(cache.root, "tmp-" + "cd" * 8, {"anything": 1})
    (cache.root / "notes.txt").write_text("not ours")
    (cache.root / "someone").mkdir()
    assert cache.sweep() == 2
    assert names(cache.root) == [key(1), "notes.txt", "someone"]  # a valid entry, and what is not ours, stay


def test_sweep_leaves_a_private_folder_that_is_being_built_right_now(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    seen: dict[str, object] = {}

    def build(path: Path) -> None:
        (path / "pkg.py").write_text("x = 1\n")
        seen["removed"] = cache.sweep()  # another thread's start-up sweep, while this very build is still filling its folder
        seen["still_there"] = path.exists()

    entry = cache.make(key(1), floating=False, packages=1, build=build)
    assert seen == {"removed": 0, "still_there": True} and (entry.path / "pkg.py").exists()


def test_sweep_with_no_cache_folder_does_nothing(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    assert cache.sweep() == 0 and cache.prune() == 0 and cache.find(key(1), floating=False) is None


def test_an_entry_folder_that_is_a_link_is_never_found_and_never_followed_by_sweep(tmp_path: Path):
    cache, _ = make_cache(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "ready.json").write_text(json.dumps({**GOOD, "key": key(5)}))
    (outside / "keep.txt").write_text("mine")
    cache.root.mkdir(parents=True)
    folder_link(cache.root / key(5), outside)
    assert cache.find(key(5), floating=False) is None
    cache.sweep()  # leaves the link alone (it is not something the cache makes)
    assert (outside / "keep.txt").read_text() == "mine" and (outside / "ready.json").exists()
    with pytest.raises(InstallFailed):
        cache.make(key(5), floating=False, packages=1, build=filler())
    assert (outside / "keep.txt").read_text() == "mine"


# ---- expiry and last use ----------------------------------------------------------------------------------------------------------------------


def test_a_floating_entry_older_than_seven_days_is_not_found_and_the_next_make_replaces_it(tmp_path: Path):
    cache, clock = make_cache(tmp_path)
    calls: list[Path] = []
    cache.make(key(1), floating=True, packages=1, build=filler({"old.py": "1"}, calls))
    clock.now += FLOATING_MAX_AGE_S - 60
    assert cache.find(key(1), floating=True) is not None  # not yet
    clock.now += 120
    assert cache.find(key(1), floating=True) is None
    entry = cache.make(key(1), floating=True, packages=1, build=filler({"new.py": "2"}, calls))
    assert len(calls) == 2 and (entry.path / "new.py").exists() and not (entry.path / "old.py").exists()  # replaced, not merged
    assert cache.find(key(1), floating=True) == entry


def test_a_pinned_entry_is_found_at_four_hundred_days(tmp_path: Path):
    cache, clock = make_cache(tmp_path)
    cache.make(key(1), floating=False, packages=1, build=filler())
    clock.now += 400 * DAY
    assert cache.find(key(1), floating=False) is not None


def test_either_the_asker_or_the_entry_saying_floating_makes_it_expire(tmp_path: Path):
    cache, clock = make_cache(tmp_path)
    cache.make(key(1), floating=False, packages=1, build=filler())  # the entry says: pinned
    cache.make(key(2), floating=True, packages=1, build=filler())  # the entry says: floating
    clock.now += FLOATING_MAX_AGE_S + 60
    assert cache.find(key(1), floating=True) is None  # the asker says the list is floating (a damaged or out-of-date entry must not outlive that)
    assert cache.find(key(2), floating=False) is None  # the entry itself says floating
    assert cache.find(key(1), floating=False) is not None  # both say pinned: it does not expire


def test_find_touches_the_entry(tmp_path: Path):
    cache, clock = make_cache(tmp_path)
    entry = cache.make(key(1), floating=False, packages=1, build=filler())
    ready = entry.path / "ready.json"
    assert ready.stat().st_mtime == pytest.approx(clock.now, abs=1)  # made now
    clock.now += 3 * DAY
    assert cache.find(key(1), floating=False) is not None
    assert ready.stat().st_mtime == pytest.approx(clock.now, abs=1)  # used now
    assert cache.find(key(2), floating=False) is None  # a miss touches nothing and raises nothing


# ---- keeping the whole cache small ------------------------------------------------------------------------------------------------------------


def sizes_for(sizes: dict[str, int]) -> Callable[[Path], tuple[int, int]]:
    return lambda path: (sizes.get(path.name, 1), 1)


def three_entries(tmp_path: Path, total_max: int):
    """Entries 1, 2 and 3 used one day, two hours and five minutes ago, 100 bytes each, in a cache that may hold `total_max`."""
    sizes = {key(1): 100, key(2): 100, key(3): 100}
    clock = Clock()
    root = tmp_path / "installs"
    for n, age in ((1, DAY), (2, 2 * 3600), (3, 300)):
        clock.now = 1_700_000_000.0 - age
        InstallCache(root, clock=clock, size=sizes_for(sizes), total_max=10**12).make(key(n), floating=False, packages=1, build=filler())
    clock.now = 1_700_000_000.0
    return InstallCache(root, clock=clock, size=sizes_for(sizes), total_max=total_max), clock


def test_prune_removes_the_least_recently_used_first_until_it_fits(tmp_path: Path):
    cache, _ = three_entries(tmp_path, total_max=250)  # 300 used: one must go
    assert cache.prune() == 1
    assert names(cache.root) == [key(2), key(3)]


def test_prune_never_removes_an_entry_used_in_the_last_fifteen_minutes(tmp_path: Path):
    cache, _ = three_entries(tmp_path, total_max=0)  # everything is over the bound
    assert cache.prune() == 2
    assert names(cache.root) == [key(3)]  # five minutes ago: still protected, even though the bound is not met


def test_the_fifteen_minute_rule_ends_at_fifteen_minutes(tmp_path: Path):
    cache, clock = three_entries(tmp_path, total_max=0)
    clock.now += IN_USE_S - 300 - 1  # entry 3 was used 14 minutes 59 seconds ago
    assert cache.prune() == 2 and names(cache.root) == [key(3)]
    clock.now += 2
    assert cache.prune() == 1 and names(cache.root) == []


def test_prune_removes_nothing_under_the_bound(tmp_path: Path):
    cache, _ = three_entries(tmp_path, total_max=300)
    assert cache.prune() == 0
    assert names(cache.root) == [key(1), key(2), key(3)]


def test_a_find_moves_an_entry_to_the_back_of_the_queue(tmp_path: Path):
    cache, clock = three_entries(tmp_path, total_max=250)
    assert cache.find(key(1), floating=False) is not None  # the oldest is used again, so entry 2 is now the least recently used
    clock.now += 2 * IN_USE_S
    assert cache.prune() == 1
    assert names(cache.root) == [key(1), key(3)]


def test_prune_does_not_touch_an_entry_that_is_being_made_or_a_private_folder(tmp_path: Path):
    cache, clock = three_entries(tmp_path, total_max=0)
    started, release = threading.Event(), threading.Event()

    def slow(path: Path) -> None:
        (path / "partial").write_text("x")
        started.set()
        release.wait(5)

    thread = threading.Thread(target=lambda: cache.make(key(4), floating=False, packages=1, build=slow))
    thread.start()
    assert started.wait(5)
    assert cache.prune() == 2  # entries 1 and 2; not the one being made, and not the private folder it is being made in
    assert [n for n in names(cache.root) if n.startswith("tmp-")] != [] and key(3) in names(cache.root)
    release.set()
    thread.join(10)
    assert cache.find(key(4), floating=False) is not None


def test_prune_skips_an_entry_whose_key_is_being_made_or_replaced_right_now(tmp_path: Path):
    cache, clock = make_cache(tmp_path, total_max=1)  # everything is over the bound
    cache.make(key(1), floating=False, packages=1, build=filler())
    clock.now += DAY  # no longer "in use": only the lock can protect it now
    held = cache._lock_for(key(1))  # what `make` holds while it finds, replaces or builds this key (white box: there is no other way to hold it still)
    assert held.acquire(blocking=False)
    try:
        assert cache.prune() == 0 and (cache.root / key(1)).is_dir()
    finally:
        held.release()
    assert cache.prune() == 1 and not (cache.root / key(1)).exists()  # once the lock is free it goes


def test_a_successful_make_prunes_afterwards(tmp_path: Path):
    sizes = {key(1): 100, key(2): 100}
    clock = Clock()
    root = tmp_path / "installs"
    InstallCache(root, clock=clock, size=sizes_for(sizes), total_max=10**12).make(key(1), floating=False, packages=1, build=filler())
    clock.now += DAY
    cache = InstallCache(root, clock=clock, size=sizes_for(sizes), total_max=150)
    cache.make(key(2), floating=False, packages=1, build=filler())
    assert names(root) == [key(2)]  # the old one made room; the new one (just used) stays


# ---- measuring --------------------------------------------------------------------------------------------------------------------------------


def test_measure_counts_whole_blocks_and_files(tmp_path: Path):
    (tmp_path / "a.txt").write_text("x" * 100)
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "b.bin").write_bytes(b"y" * 5000)
    (tmp_path / "empty").write_bytes(b"")
    # a.txt 1 block, d 1 block, b.bin 2 blocks, empty 1 block (an empty file still takes an entry)
    assert measure(tmp_path) == (5 * 4096, 3)


def test_measure_of_a_missing_folder_is_nothing(tmp_path: Path):
    assert measure(tmp_path / "nope") == (0, 0)


def test_measure_does_not_follow_a_link(tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    for n in range(5):
        (outside / f"f{n}").write_bytes(b"z" * 10_000)
    inside = tmp_path / "inside"
    inside.mkdir()
    (inside / "a.txt").write_text("x")
    folder_link(inside / "linked", outside)
    assert measure(inside) == (2 * 4096, 2)  # the file and the link itself, one block each; nothing from the folder it points at


# ---- the rename into place (found by the one full run of slice CQ: a live test failed once with "could not be saved in the cache folder", twenty-two repeats passed) -------------------------------


def refusing_rename(monkeypatch, times: int | None) -> dict:
    """Make the cache's own folder rename fail with 'Access is denied' the first `times` calls (every call when None), as a virus scanner or the search indexer can on Windows for a folder of files
    that were just written. Only the cache's private `tmp-*` folders are refused, and no test really waits."""
    real, calls = os.replace, {"n": 0, "waits": []}

    def replace(src, dst, *args, **kwargs):
        if Path(src).name.startswith("tmp-"):
            calls["n"] += 1
            if times is None or calls["n"] <= times:
                raise PermissionError(13, "Access is denied")
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr("skillforge.conductor.install_cache.os.replace", replace)
    monkeypatch.setattr("skillforge.conductor.install_cache.time.sleep", calls["waits"].append)
    return calls


def test_a_rename_that_windows_refuses_for_a_moment_is_tried_again(tmp_path: Path, monkeypatch):
    calls = refusing_rename(monkeypatch, times=2)
    cache, _ = make_cache(tmp_path)
    entry = cache.make(key(1), floating=False, packages=1, build=filler())
    assert calls["n"] == 3 and entry.path == cache.root / key(1) and names(cache.root) == [key(1)]
    assert calls["waits"] == [0.5, 1.0]  # it waits between the tries, a little longer each time
    assert cache.find(key(1), floating=False) == entry


def test_a_rename_that_keeps_being_refused_is_the_same_plain_error_and_leaves_nothing_behind(tmp_path: Path, monkeypatch, caplog):
    from skillforge.conductor import install_cache

    calls = refusing_rename(monkeypatch, times=None)
    cache, _ = make_cache(tmp_path)
    with caplog.at_level(logging.WARNING), pytest.raises(InstallFailed, match="could not be saved in the cache folder"):
        cache.make(key(1), floating=False, packages=1, build=filler())
    assert calls["n"] == install_cache.RENAME_TRIES  # bounded: it gives up
    assert names(cache.root) == [] and cache.find(key(1), floating=False) is None
    assert "PermissionError" in caplog.text  # the real cause is in the log (the message holds none), so a failure like the one in the full run is explained next time
    assert str(tmp_path) not in caplog.text  # and no path
    monkeypatch.undo()  # the scanner lets go
    cache.make(key(1), floating=False, packages=1, build=filler())  # the key is usable again
    assert names(cache.root) == [key(1)]
