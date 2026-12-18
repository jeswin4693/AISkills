"""Shared by the tests of slice CK (stop a build, a suggestion run, a scan): a runner that holds jobs back, and a provider whose call is the moment the person presses Stop.

Nothing here listens on a port or writes outside what a test hands in.
"""

from __future__ import annotations

from collections.abc import Callable

from skillforge.ai.service import AIService
from skillforge.builder import JobRunner


class HoldingRunner(JobRunner):
    """A job runner that does not run what it is given: `submit` keeps it, `release()` runs it (on the calling thread, in order). It is how a test presses Stop while a job still waits for a worker,
    and how it holds a row `working` for as long as it needs."""

    def __init__(self) -> None:
        super().__init__(inline=True)
        self.held: list[tuple[Callable[..., None], tuple]] = []

    def submit(self, fn: Callable[..., None], *args) -> None:
        self.held.append((fn, args))

    def release(self) -> None:
        while self.held:
            fn, args = self.held.pop(0)
            fn(*args)


class PressingProvider:
    """Wraps a provider. On its `at_call`-th call (default the first) it runs `press()` (the person pressing Stop, through a new service object as an API request would) and then answers as the
    wrapped provider does: the call was already in flight when the press came."""

    def __init__(self, inner, press: Callable[[], object], *, at_call: int = 1) -> None:
        self.inner, self.press, self.at_call, self.calls = inner, press, at_call, 0
        self.name, self.model = inner.name, inner.model

    def generate_structured(self, schema, prompt, *, system=None):
        self.calls += 1
        if self.calls == self.at_call:
            self.press()
        return self.inner.generate_structured(schema, prompt, system=system)


def pressing_factory(inner, press: Callable[[], object], *, at_call: int = 1) -> Callable[[], AIService]:
    """What a builder's `provider_factory` should be in a test that presses Stop: ONE `PressingProvider` (so its call count runs across jobs: a retry does not press again) behind a new `AIService`
    for each job. What the server hands a job in production is always an `AIService`; behind one every attempt is a usage row, so a test can see that a stopped call stays counted."""
    pressing = PressingProvider(inner, press, at_call=at_call)
    return lambda: AIService.single(pressing)


def finish_before_the_signal_is_asked(stops, holder: "HoldingRunner") -> None:
    """The race a Stop can meet: it has read the row (`working`), and the job ends before the Stop asks the registry for the job's signal. From now on `stops.request` first lets the held job run to its end
    (so the row is `done` and the job has removed its signal), and then asks, as the real call would, and is told that nobody holds a signal."""
    real = stops.request

    def request(key: str) -> bool:
        holder.release()
        return real(key)

    stops.request = request
