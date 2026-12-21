"""One adapter for OpenAI and for any OpenAI-compatible endpoint (Gemini has one).

It makes exactly one attempt per call. The SDK's own hidden retries are off (`max_retries=0`): the AI service owns the
retry policy, so every real attempt is counted, timed and recorded in one place.
"""

from __future__ import annotations

import time

import openai
from pydantic import ValidationError

from ._errors import plain_sentence, retry_after, says_the_key_is_bad, short, words_of
from .base import CallOptions, Capabilities, Generation, ProviderError, T, Usage

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_TIMEOUT_S = 90.0  # the SDK's own default is 600 s, which would hold a job thread for ten minutes
CONNECT_TIMEOUT_S = 5.0


class OpenAICompatibleProvider:
    capabilities = Capabilities()

    def __init__(
        self,
        *,
        name: str,
        model: str,
        api_key: str,
        key_env: str,
        base_url: str | None = None,
        client: openai.OpenAI | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.name = name
        self.model = model
        self._key_env = key_env
        self.secrets: tuple[str, ...] = (api_key,) if api_key else ()
        self._client = client or openai.OpenAI(
            api_key=api_key, base_url=base_url, max_retries=0, timeout=openai.Timeout(timeout_s, connect=CONNECT_TIMEOUT_S)
        )

    def _say(self, kind: str, status: int | None = None, wait_s: float | None = None) -> str:
        """The plain sentence for a failure of this kind, about this provider and model (never a key, never the provider's own text)."""
        return plain_sentence(kind, name=self.name, model=self.model, key_env=self._key_env, status=status, wait_s=wait_s)

    def generate_structured(self, schema: type[T], prompt: str, *, system: str | None = None) -> T:
        return self.generate(schema, prompt, system=system).value

    def generate(
        self, schema: type[T], prompt: str, *, system: str | None = None, options: CallOptions = CallOptions()
    ) -> Generation[T]:
        messages = ([{"role": "system", "content": system}] if system else []) + [
            {"role": "user", "content": prompt}
        ]
        extra: dict = {}
        if options.timeout_s is not None:
            extra["timeout"] = options.timeout_s
        if options.max_output_tokens is not None:
            extra["max_completion_tokens"] = options.max_output_tokens
        started = time.monotonic()
        try:
            response = self._client.chat.completions.parse(
                model=self.model, messages=messages, response_format=schema, **extra
            )
        # Every sentence below is `plain_sentence`'s: what the provider said (`exc.message`) is read for its kind and a number, and is never kept or shown (slice CP).
        except openai.AuthenticationError:
            raise ProviderError(self._say("auth", 401), kind="auth")
        except openai.PermissionDeniedError:
            raise ProviderError(self._say("auth", 403), kind="auth")
        except openai.NotFoundError:
            raise ProviderError(self._say("model_missing", 404), kind="model_missing")
        except openai.BadRequestError as exc:
            if getattr(exc, "code", None) == "context_length_exceeded":  # OpenAI's own code for a prompt over the model's window
                raise ProviderError(self._say("input_too_large", 400), kind="input_too_large")
            if getattr(exc, "code", None) == "json_validate_failed":
                # Groq: the model's own JSON did not match the schema (found by a real run: it wrote one part and stopped). That is invalid output, not a
                # bad request: it is asked again once with what it wrote, and another model may do better. `failed_generation` is what the model wrote.
                wrote = exc.body.get("failed_generation") if isinstance(exc.body, dict) else None
                raise ProviderError(
                    self._say("invalid_output", 400), retryable=True, kind="invalid_output",
                    detail=short(f"The JSON did not match the schema. The model wrote: {wrote}" if wrote else "The JSON did not match the schema."),
                )
            if says_the_key_is_bad(words_of(exc), getattr(exc, "code", None)):  # Google's endpoint answers an expired or invalid key with 400: the person must fix the key, not retry
                raise ProviderError(self._say("auth", 400), kind="auth")
            raise ProviderError(self._say("bad_request", 400), kind="bad_request")
        except openai.RateLimitError as exc:
            quota = exc.code == "insufficient_quota" or "no credits" in exc.message.lower()
            wait = None if quota else retry_after(exc.response.headers, exc.message)
            raise ProviderError(self._say("quota" if quota else "rate_limit", 429, wait), kind="quota" if quota else "rate_limit", retry_after_s=wait)
        except openai.APIStatusError as exc:
            if exc.status_code == 408:
                raise ProviderError(self._say("timeout", 408), retryable=True, kind="timeout")
            if exc.status_code == 413:  # Request Entity Too Large (Groq says so for a prompt over its tokens-per-minute limit)
                raise ProviderError(self._say("input_too_large", 413), kind="input_too_large")
            busy = exc.status_code >= 500
            raise ProviderError(self._say("overloaded" if busy else "other", exc.status_code), retryable=busy, kind="overloaded" if busy else "other")
        except openai.APITimeoutError:
            raise ProviderError(self._say("timeout"), retryable=True, kind="timeout")
        except openai.APIConnectionError:
            raise ProviderError(self._say("connection"), retryable=True, kind="connection")
        except openai.LengthFinishReasonError:
            raise ProviderError(self._say("too_long"), kind="too_long")
        except openai.ContentFilterFinishReasonError:
            raise ProviderError("The model did not finish its answer cleanly. Asking again can help.", retryable=True)
        except ValidationError as exc:
            raise ProviderError(self._say("invalid_output"), retryable=True, kind="invalid_output", detail=short(exc))

        choice = response.choices[0]
        if choice.message.refusal:
            raise ProviderError(f"The model refused the request: {choice.message.refusal}", kind="refused")
        if choice.message.parsed is None:
            raise ProviderError(
                f"No parsed output. finish_reason={choice.finish_reason}", retryable=True, kind="invalid_output",
                detail=f"no parsed output (finish_reason={choice.finish_reason})",
            )
        usage = response.usage
        return Generation(
            choice.message.parsed,
            Usage(usage.prompt_tokens, usage.completion_tokens) if usage else Usage(),
            time.monotonic() - started,
            getattr(response, "model", "") or "",
        )
