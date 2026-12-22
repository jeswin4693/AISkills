"""The stop signal of every build, suggestion run and behaviour scan that is working in this server (slice CK, docs/stop-a-job.md).

One `threading.Event` for each job, by the job's id (a session id for a build, a run id for a suggestion run or a scan: all random 32-hex, so one registry cannot clash). It is a plain in-memory registry,
as slice BT's `CheckStops` is, and for the same reason: a job lives only in this server's job runner (a restart fails every working row, `Database.recover_interrupted`), so the signal needs to live no
longer than the process. It is kept on the `Builder` because the services are made again for every request and the press that stops a job comes in a different request from the one that started it.

Unlike `CheckStops`, every job gets its OWN event (`begin` always makes a new one) and a job removes an event only if it is still the one it was given (`end`). A build keeps one id for all of its steps and a
person can press Try again the moment a job is marked `stopped`, while the old job is still ending: with one shared event per id the new job would start already stopped, or the old job's end would remove the
new job's signal and a press would find nobody holding one.
"""

from __future__ import annotations

import threading

from ..cancelled import Cancelled

# What a stopped item says, written by the server and used as it is (the web has the same words for the moment the server's own are missing). Never "failed": a stop is the person's own act.
STOPPED_BUILD = "You stopped this build before it finished. Nothing it made is kept."
STOPPED_RUN = "You stopped this run before it finished. No ideas were kept."
STOPPED_SCAN = "You stopped this scan before it finished. Nothing it found is shown, because part of a scan is not a scan."


class JobStops:
    def __init__(self) -> None:
        self._events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    def begin(self, key: str) -> threading.Event:
        """A new, unset signal for the job about to start under `key`. It replaces any earlier one: that job (if it is still ending) keeps holding its own object."""
        event = threading.Event()
        with self._lock:
            self._events[key] = event
        return event

    def request(self, key: str) -> bool:
        """Set the signal of the job working under `key`. False when no job holds one (nobody is working on it)."""
        with self._lock:
            found = self._events.get(key)
        if found is None:
            return False
        found.set()
        return True

    def request_all(self) -> int:
        """Set the signal of EVERY job that is working (the server is being stopped). How many were set. A job that looks at its signal ends at its next step boundary or model call."""
        with self._lock:
            found = list(self._events.values())
        for event in found:
            event.set()
        return len(found)

    def asked(self, key: str) -> bool:
        """True when the job working under `key` has been asked to stop and has not ended yet."""
        with self._lock:
            found = self._events.get(key)
        return found is not None and found.is_set()

    def end(self, key: str, event: threading.Event) -> None:
        """The job that was given `event` is over: forget `key`, but only if its current signal is that very object."""
        with self._lock:
            if self._events.get(key) is event:
                del self._events[key]

    def __len__(self) -> int:
        with self._lock:
            return len(self._events)


def look(stop: threading.Event | None) -> None:
    """Raise `Cancelled` when a stop has been asked for. A job calls this at its own step boundaries that take real time and ask no model."""
    if stop is not None and stop.is_set():
        raise Cancelled()
