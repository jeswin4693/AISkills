"""Run slow work (model calls, sandbox runs) off the request, so the browser polls instead of waiting."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)


class JobRunner:
    """A small pool of worker threads. With inline=True the work runs at once on the calling thread (used by tests).

    The functions given to `submit` must catch their own errors and record them (a job's failure is written on its database row); one that still raises is logged, never lost silently.

    The workers are DAEMON threads on purpose (slice CQ). Python waits for an ordinary thread before it lets the process end, so with a build in a model call (minutes) the first Ctrl+C
    on `serve` seemed to do nothing. A daemon thread is simply dropped when the process ends: a job that was working is then marked failed by the next start (`Database.recover_interrupted`).
    `Builder.close` first asks every job to stop and waits a few seconds (`shutdown(wait_s=...)`), so a job that looks at its stop flag ends properly before the database is closed under it."""

    def __init__(self, inline: bool = False, workers: int = 2) -> None:
        self.inline = inline
        self._workers = workers
        self._queue: queue.Queue[tuple[Callable[..., None], tuple] | None] = queue.Queue()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._closed = False

    def submit(self, fn: Callable[..., None], *args) -> None:
        if self.inline:
            fn(*args)
            return
        with self._lock:
            if self._closed:  # the server is stopping: nothing new is started
                return
            self._queue.put((fn, args))
            if len(self._threads) < self._workers:  # started when needed, like a thread pool, so an idle runner holds no thread
                worker = threading.Thread(target=self._work, name=f"skillforge-job-{len(self._threads)}", daemon=True)
                self._threads.append(worker)
                worker.start()

    def _work(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:  # the marker that ends a worker
                return
            fn, args = item
            try:
                fn(*args)
            except Exception:  # noqa: BLE001 - a job records its own errors; this one did not, and a worker must live to take the next job
                log.exception("a background job raised an error it did not record")

    def shutdown(self, wait_s: float = 0.0) -> bool:
        """Stop taking jobs, drop the ones that have not started, tell every worker to end, and wait up to `wait_s` seconds for the ones still in a job.
        True when every worker has ended (so nothing is using what the caller is about to close); False when one is still working. It may be called again."""
        with self._lock:
            self._closed = True
            while True:  # the jobs that were only waiting never start
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
            for _ in self._threads:
                self._queue.put(None)
            threads = list(self._threads)
        deadline = time.monotonic() + wait_s
        for worker in threads:
            worker.join(max(0.0, deadline - time.monotonic()))
        return not any(worker.is_alive() for worker in threads)
