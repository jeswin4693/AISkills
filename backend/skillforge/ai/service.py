"""AIService: the one place that calls a model for every builder.

It routes a task to a model (by tier), makes one attempt at a time, decides by the error's kind whether to try again (one
policy, in `policy.py`), counts every real attempt, records what each cost, and cleans keys out of any error. It is also an
`LLMProvider` (`name`, `model`, `generate_structured`), so a builder that holds a `provider` keeps working unchanged.

Nothing here asks a model whether its own answer is good: callers check answers with code, and ask for a stronger model
(`escalate=True`) only when those checks fail.
"""

from __future__ import annotations

import logging
import os
import random
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ValidationError

from ..cancelled import Cancelled
from ..graph.store import data_dir
from ..providers.base import TEMPORARY_KINDS, CallOptions, Generation, LLMProvider, ProviderError, T, Usage
from .cache import FileCache, ResponseCache, cache_key
from .policy import FALLBACK_KINDS, NO_WAIT, Decision, Policy, decide
from .profiles import Profile, ProfileSet, load_profiles, positive_number
from .redact import redact
from .tasks import TIER_OF, Task

log = logging.getLogger(__name__)


@dataclass
class UsageRecord:
    """One HTTP attempt. Never any prompt or reply text."""

    task: str
    tier: str
    provider: str
    model: str
    attempt: int
    status: str  # "ok" or "error"
    error_kind: str  # "" when ok
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int


class UsageRecorder(Protocol):
    def record(self, rec: UsageRecord) -> None: ...


@dataclass(frozen=True)
class UsageTotals:
    calls: int
    input_tokens: int  # tokens the providers reported; a provider that reports none adds 0
    output_tokens: int


class _Counters:
    """Shared by a service and the escalated service made from it, so one budget covers both."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.answered: list[tuple[str, str]] = []  # (provider, model) of each model that has answered, in the order of its first answer
        self.last: tuple[str, str] | None = None  # the model that gave the most recent answer


def _hint_for(profile: Profile, message: str) -> str:
    """`providers/_errors.plain_sentence` ends a "model not available" or "bad request" sentence with `Check LLM_MODEL in .env.`, the setting of the main model. When the model that failed
    is a backup (`LLM_FALLBACKS`), that names the wrong setting, so it is changed here, where the profile is known (an adapter does not know whether it is a main model or a backup)."""
    if profile.tier != "fallback":
        return message
    return message.replace("Check LLM_MODEL in .env.", "Check LLM_FALLBACKS in .env.")


def _clone(exc: ProviderError, message: str, secrets: tuple[str, ...], *, busy_before: bool = False) -> ProviderError:
    return ProviderError(
        redact(message, secrets), retryable=exc.retryable, kind=exc.kind, retry_after_s=exc.retry_after_s,
        detail=redact(exc.detail, secrets), busy_before=exc.busy_before or busy_before,
    )


def busy_note(names: list[str]) -> str:
    """The sentence that ends an "No model could answer" message when an EARLIER model failed only for now (busy, limited, out of quota, no connection) and the LAST one
    failed for a reason of its own: the first failure may pass, the last one will not, and a person must be told both (slice CP)."""
    return (
        f"{' and '.join(names)} could not answer only for now (busy, limited or out of quota), so waiting a little and trying again can help. "
        "The other problem named above is separate and needs its own fix."
    )


def _estimate(*texts: str) -> int:
    from ..build.quality import estimate_tokens  # imported here: the build package is a user of this one, not the reverse

    return estimate_tokens("".join(texts))


class AIService:
    def __init__(
        self,
        profiles: ProfileSet,
        *,
        policy: Policy = Policy(),
        recorder: UsageRecorder | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: Callable[[], float] = random.random,
        max_calls: int | None = None,
        cache: ResponseCache | None = None,
        _counters: _Counters | None = None,
        gate: Callable[[], None] | None = None,
        reword: Callable[[str], str] | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        self.profiles = profiles
        self.policy = policy
        self.recorder = recorder
        self.max_calls = max_calls
        self.cache = cache
        # Runs before EVERY attempt at a model (a retry is an attempt) and may raise a ProviderError to stop it: a person's daily allowance on the
        # server's model is checked here (builder/model_access.py). Its error kind ("allowance") never hands over to a backup model.
        self.gate = gate
        # Says an error's message again for whoever is reading it (a person's own key: "Settings" instead of "the .env file"); the error's kind is untouched.
        self.reword = reword
        # A person's Stop (slice CK, docs/stop-a-job.md): looked at before every attempt (before the gate, so no slot is taken), right after each attempt's usage row is written (a late answer is thrown
        # away and still counted) and during the wait between retries. It raises `Cancelled`, a BaseException, so no `except Exception` on the way up turns it into a failure.
        self.stop = stop
        self._sleep = sleep
        self._rng = rng
        self._counters = _counters or _Counters()

    # ---- the LLMProvider face ---------------------------------------------------------------------

    @property
    def name(self) -> str:
        return self.profiles.default.provider.name

    @property
    def model(self) -> str:
        return self.profiles.default.provider.model

    def generate_structured(self, schema: type[T], prompt: str, *, system: str | None = None) -> T:
        return self.generate(Task.DESIGN, schema, prompt, system)[0]

    # ---- construction helpers ---------------------------------------------------------------------

    @classmethod
    def single(cls, provider: LLMProvider) -> AIService:
        """A bare provider (a test double, or an adapter used directly) behind the same interface: one model for every task,
        the old retry counts, and no pauses between attempts."""
        return cls(ProfileSet(Profile("default", provider, CallOptions())), policy=NO_WAIT, sleep=lambda seconds: None)

    def with_recorder(self, recorder: UsageRecorder, *, gate: Callable[[], None] | None = None) -> AIService:
        """The same models and rules, a recorder for this run, and fresh counters. A `gate` given here replaces this service's own; none keeps it."""
        return AIService(
            self.profiles, policy=self.policy, recorder=recorder, sleep=self._sleep, rng=self._rng, max_calls=self.max_calls,
            cache=self.cache, gate=gate if gate is not None else self.gate, reword=self.reword, stop=self.stop,
        )

    def with_stop(self, event: threading.Event) -> AIService:
        """The same models and rules, the same recorder and gate, the SAME counters (one budget covers both), and `event` as the person's stop: when it is set, no attempt starts and a call in flight is
        allowed to return, its answer thrown away (it stays counted)."""
        return AIService(
            self.profiles, policy=self.policy, recorder=self.recorder, sleep=self._sleep, rng=self._rng, max_calls=self.max_calls,
            cache=self.cache, _counters=self._counters, gate=self.gate, reword=self.reword, stop=event,
        )

    def escalated(self) -> AIService | None:
        """A service that sends every task to the escalation model, or None when none is configured. It shares this service's
        counters, so one call budget covers both."""
        profile = self.profiles.escalation
        if profile is None:
            return None
        return AIService(
            ProfileSet(profile), policy=self.policy, recorder=self.recorder, sleep=self._sleep, rng=self._rng,
            max_calls=self.max_calls, cache=self.cache, _counters=self._counters, gate=self.gate, reword=self.reword, stop=self.stop,
        )

    @property
    def usage(self) -> UsageTotals:
        c = self._counters
        with c.lock:
            return UsageTotals(c.calls, c.input_tokens, c.output_tokens)

    @property
    def answered_by(self) -> tuple[tuple[str, str], ...]:
        """(provider, model) of every model that has really answered a call so far, in the order of its first answer. A model that failed, and an
        answer taken from the cache, are not here: this says who wrote what was made, which is not always the model that was asked first."""
        with self._counters.lock:
            return tuple(self._counters.answered)

    @property
    def last_answered_by(self) -> tuple[str, str] | None:
        """(provider, model) of the model that gave the most recent answer, or None when no model has answered."""
        with self._counters.lock:
            return self._counters.last

    # ---- the call ---------------------------------------------------------------------------------

    def generate(
        self, task: Task, schema: type[T], prompt: str, system: str | None = None, *, attempts: int | None = None,
        escalate: bool = False, fresh: bool = False,
    ) -> tuple[T, int]:
        """(the validated answer, HTTP attempts made, across every model asked). Raises ProviderError with keys removed.

        `fresh` asks the model again on purpose: with the opt-in cache on, the stored answer is not read back (a second reading of the same words
        would otherwise be a copy of the first), but the new answer IS stored, so it replaces the old one.

        The first model is asked first. When it cannot answer for a reason that is not the request's fault (a rate limit, no
        quota, overloaded, a timeout, no connection, answers that keep failing the format) the next fallback model
        (LLM_FALLBACKS) is asked, and so on. A bad key or a bad request is raised at once: another model would not help."""
        tier = TIER_OF[task]
        use_escalation = escalate and self.profiles.escalation is not None
        profile = self.profiles.escalation if use_escalation else self.profiles.profile_for(tier)
        chain = [profile] if use_escalation else [profile, *self.profiles.fallbacks]
        secrets = self.profiles.secrets()
        key = None
        if self.cache is not None and task is not Task.ACT:  # eval replies must be asked for again, so they are never cached
            key = cache_key(profile.provider.name, profile.provider.model, schema, system, prompt)
            hit = None if fresh else self._cached(key, schema)
            if hit is not None:
                self._record(task, self._tier_name(profile, tier), profile, 0, "cache", "", Usage(), 0.0)  # it never reached a model
                return hit, 0
        made = [0]
        failures: list[str] = []
        busy: list[str] = []  # the models that failed only for now (see TEMPORARY_KINDS): a wait can cure them, whatever a model after them says
        for position, candidate in enumerate(chain):
            more = position < len(chain) - 1
            who = f"{candidate.provider.name}/{candidate.provider.model}"
            try:
                generation = self._run(candidate, task, self._tier_name(candidate, tier), schema, prompt, system, attempts, secrets, more, made)
            except ProviderError as exc:
                if exc.kind in TEMPORARY_KINDS:
                    busy.append(who)
                if more and exc.kind in FALLBACK_KINDS:
                    failures.append(f"{who}: {exc}")
                    continue
                if failures:
                    text = "No model could answer. " + " | ".join([*failures, f"{who}: {exc}"])
                    if busy and exc.kind not in TEMPORARY_KINDS:  # the last model's own problem would otherwise hide that the first one was only busy (and hide Retry)
                        text += " " + busy_note(busy)
                    raise _clone(exc, text, secrets, busy_before=bool(busy)) from exc
                raise
            if key is not None:
                self._store(key, generation.value)
            return generation.value, made[0]
        raise AssertionError("unreachable: the last model either answers or raises")  # pragma: no cover

    @staticmethod
    def _tier_name(profile: Profile, tier) -> str:
        return profile.tier if profile.tier in ("escalation", "fallback") else tier.value

    def _run(
        self, profile: Profile, task: Task, tier_name: str, schema: type[T], prompt: str, system: str | None,
        attempts: int | None, secrets: tuple[str, ...], more: bool, made: list[int],
    ) -> Generation[T]:
        """Ask ONE model until it answers or the policy says stop. `more` is True when another model could answer instead:
        then a rate limit hands over at once (waiting would only delay the answer) and other failures get one retry, not two."""
        current = prompt
        tries = 0
        while True:
            self._look()  # before the guard: a stopped job takes no slot of the person's allowance
            self._guard(profile, system, current)
            tries += 1
            made[0] += 1
            self._count_call()
            started = time.monotonic()
            try:
                generation = self._attempt(profile, schema, current, system)
            except ProviderError as exc:
                error = _clone(exc, self._say(_hint_for(profile, str(exc))), secrets)
                self._record(task, tier_name, profile, tries, "error", error.kind, Usage(), time.monotonic() - started)
                self._look()  # the attempt is a row; a person who pressed Stop meanwhile gets a stop, not a retry and not the error
                cap = attempts if not more else 2 if attempts is None else min(attempts, 2)
                decision = decide(error, tries, self.policy, cap=cap, rng=self._rng)
                if more and decision.retry and error.kind == "rate_limit":
                    decision = Decision(False, reason="handing over to the next model")
                if not decision.retry:
                    if tries > 1:
                        raise _clone(error, f"No usable answer after {tries} attempt(s): {error}", secrets) from exc
                    if decision.reason:
                        raise _clone(error, f"{error} ({decision.reason})", secrets) from exc
                    raise error from exc
                if decision.wait_s > 0:
                    self._pause(decision.wait_s)
                current = f"{prompt}\n\n{decision.feedback}" if decision.feedback else prompt
                continue
            except Exception:
                # Not a provider's own error (a library under it broke): the attempt still went out, so it is still a row (a person's allowance counts rows),
                # and the error goes on as it was.
                self._record(task, tier_name, profile, tries, "error", "other", Usage(), time.monotonic() - started)
                raise
            self._add_tokens(generation.usage)
            self._note_answer(profile)
            self._record(task, tier_name, profile, tries, "ok", "", generation.usage, generation.latency_s)
            self._look()  # the answer is counted and recorded, then thrown away: it came back after the person pressed Stop
            return generation

    # ---- internals --------------------------------------------------------------------------------

    def _look(self) -> None:
        if self.stop is not None and self.stop.is_set():
            raise Cancelled()

    def _pause(self, seconds: float) -> None:
        """The wait between two attempts. With a stop it is a wait on the stop itself, so a press ends it at once."""
        if self.stop is None:
            self._sleep(seconds)
        elif self.stop.wait(seconds):
            raise Cancelled()

    def _cached(self, key: str, schema: type[T]) -> T | None:
        """A stored answer that still fits the schema, or None (an old or damaged entry is simply not used)."""
        try:
            text = self.cache.get(key) if self.cache is not None else None
            return schema.model_validate_json(text) if text is not None else None
        except (ValidationError, OSError, ValueError):
            return None

    def _store(self, key: str, value: BaseModel) -> None:
        """Only an answer that already passed schema validation is kept. A cache that cannot write never breaks a call."""
        try:
            if self.cache is not None:
                self.cache.put(key, value.model_dump_json())
        except Exception:  # noqa: BLE001
            log.exception("could not store a model answer in the cache")

    def _attempt(self, profile: Profile, schema: type[T], prompt: str, system: str | None) -> Generation[T]:
        provider = profile.provider
        generate = getattr(provider, "generate", None)
        if callable(generate):
            return generate(schema, prompt, system=system, options=profile.options)
        return Generation(provider.generate_structured(schema, prompt, system=system))  # a bare provider reports no usage

    def _say(self, message: str) -> str:
        """A message as the reader should see it: reworded when this service is for a person (builder/model_access.py)."""
        return self.reword(message) if self.reword else message

    def _guard(self, profile: Profile, system: str | None, prompt: str) -> None:
        if self.max_calls is not None and self.usage.calls >= self.max_calls:
            raise ProviderError(
                self._say(f"Stopped: this run has used its limit of {self.max_calls} model calls (LLM_MAX_CALLS)."), kind="budget"
            )
        if profile.max_input_tokens is not None:
            estimate = _estimate(system or "", prompt)
            if estimate > profile.max_input_tokens:
                raise ProviderError(
                    self._say(f"Not sent: the request is about {estimate} tokens, over the limit of {profile.max_input_tokens} (LLM_MAX_INPUT_TOKENS)."),
                    kind="too_long",
                )
        if self.gate is not None:
            # LAST, so a slot a gate reserves is taken only for an attempt that really goes out: before anything is counted or sent, a refused attempt is
            # not an attempt (builder/model_access.py reserves in-flight slots here and gives them back when the attempt's usage row is written).
            self.gate()

    def _note_answer(self, profile: Profile) -> None:
        who = (profile.provider.name, profile.provider.model)
        with self._counters.lock:
            if who not in self._counters.answered:
                self._counters.answered.append(who)
            self._counters.last = who

    def _count_call(self) -> None:
        with self._counters.lock:
            self._counters.calls += 1

    def _add_tokens(self, usage: Usage) -> None:
        with self._counters.lock:
            self._counters.input_tokens += usage.input_tokens or 0
            self._counters.output_tokens += usage.output_tokens or 0

    def _record(
        self, task: Task, tier: str, profile: Profile, attempt: int, status: str, error_kind: str, usage: Usage, seconds: float
    ) -> None:
        if self.recorder is None:
            return
        try:
            self.recorder.record(UsageRecord(
                task.value, tier, profile.provider.name, profile.provider.model, attempt, status, error_kind,
                usage.input_tokens, usage.output_tokens, max(0, round(seconds * 1000)),
            ))
        except Exception:  # noqa: BLE001 - keeping count must never break the call it is counting
            log.exception("could not record model usage")


def stoppable(provider: LLMProvider, event: threading.Event) -> AIService:
    """A job's model, made able to stop (slice CK): `provider` as an `AIService` (a bare provider, such as a test double, is put behind `AIService.single`, as `generate_with_retry` already does for it)
    with `event` as the person's stop. The service it was made from is untouched, and shares its counters."""
    service = provider if isinstance(provider, AIService) else AIService.single(provider)
    return service.with_stop(event)


def service_from_env(env: Mapping[str, str] | None = None) -> AIService:
    """The model service for this run, built from an environment mapping (`os.environ` when none is given).

    Settings are read here and nowhere else (docs/ai-engine.md). With none of the optional ones set this is one model for every
    task: the behaviour from before tiers existed."""
    env = os.environ if env is None else env
    profiles = load_profiles(env)
    limit = positive_number(env, "LLM_MAX_CALLS", int)
    cache = FileCache(data_dir() / "llm-cache") if env.get("SKILLFORGE_LLM_CACHE", "").strip() == "1" else None  # off unless asked
    return AIService(profiles, max_calls=int(limit) if limit else None, cache=cache)
