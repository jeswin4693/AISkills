"""The native Anthropic adapter (Claude), using the API's structured output: `output_config.format` carries a JSON schema
built by the SDK's `transform_schema`, and the reply text is validated here (so a refusal is seen before any parsing).

Same contract as the OpenAI-compatible adapter: one attempt per call, no hidden SDK retries, usage reported, every failure
classified. Structured output does not use forced tool calls (some Claude models reject them), and no beta flags are used.

Status: checked against a mocked HTTP server only. There is no Anthropic key on the development machine, so it has never
made a real call.
"""

from __future__ import annotations

import time

import anthropic
from pydantic import ValidationError

from ._errors import plain_sentence, retry_after, short
from .base import CallOptions, Capabilities, Generation, ProviderError, T, Usage

DEFAULT_TIMEOUT_S = 90.0
CONNECT_TIMEOUT_S = 5.0
DEFAULT_MAX_TOKENS = 16000  # the API requires a limit; this is the cap when the caller sets none


class AnthropicProvider:
    capabilities = Capabilities()

    def __init__(
        self,
        *,
        name: str,
        model: str,
        api_key: str,
        key_env: str,
        client: anthropic.Anthropic | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.name = name
        self.model = model
        self._key_env = key_env
        self.secrets: tuple[str, ...] = (api_key,) if api_key else ()
        self._client = client or anthropic.Anthropic(
            api_key=api_key, max_retries=0, timeout=anthropic.Timeout(timeout_s, connect=CONNECT_TIMEOUT_S)
        )

    def _say(self, kind: str, status: int | None = None, wait_s: float | None = None) -> str:
        """The plain sentence for a failure of this kind, about this provider and model (never a key, never the provider's own text)."""
        return plain_sentence(kind, name=self.name, model=self.model, key_env=self._key_env, status=status, wait_s=wait_s)

    def generate_structured(self, schema: type[T], prompt: str, *, system: str | None = None) -> T:
        return self.generate(schema, prompt, system=system).value

    def generate(
        self, schema: type[T], prompt: str, *, system: str | None = None, options: CallOptions = CallOptions()
    ) -> Generation[T]:
        extra: dict = {}
        if system:
            extra["system"] = system
        if options.timeout_s is not None:
            extra["timeout"] = options.timeout_s
        started = time.monotonic()
        try:
            response = self._client.messages.create(
                model=self.model, max_tokens=options.max_output_tokens or DEFAULT_MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
                output_config={"format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)}}, **extra,
            )
        # Every sentence below is `plain_sentence`'s: what the provider said (`exc.message`) is read for a number only, and is never kept or shown (slice CP).
        except anthropic.AuthenticationError:
            raise ProviderError(self._say("auth", 401), kind="auth")
        except anthropic.PermissionDeniedError:
            raise ProviderError(self._say("auth", 403), kind="auth")
        except anthropic.NotFoundError:
            raise ProviderError(self._say("model_missing", 404), kind="model_missing")
        except anthropic.BadRequestError:
            raise ProviderError(self._say("bad_request", 400), kind="bad_request")
        except anthropic.RateLimitError as exc:
            wait = retry_after(exc.response.headers, exc.message)
            raise ProviderError(self._say("rate_limit", 429, wait), kind="rate_limit", retry_after_s=wait)
        except anthropic.APIStatusError as exc:
            if exc.status_code == 408:
                raise ProviderError(self._say("timeout", 408), retryable=True, kind="timeout")
            if exc.status_code == 413:  # Request Entity Too Large
                raise ProviderError(self._say("input_too_large", 413), kind="input_too_large")
            busy = exc.status_code >= 500
            raise ProviderError(self._say("overloaded" if busy else "other", exc.status_code), retryable=busy, kind="overloaded" if busy else "other")
        except anthropic.APITimeoutError:
            raise ProviderError(self._say("timeout"), retryable=True, kind="timeout")
        except anthropic.APIConnectionError:
            raise ProviderError(self._say("connection"), retryable=True, kind="connection")

        # The stop reason is read first: a refusal has no content, which would otherwise look like invalid output.
        if response.stop_reason == "refusal":
            raise ProviderError("The model refused the request.", kind="refused")
        if response.stop_reason == "max_tokens":
            raise ProviderError(self._say("too_long"), kind="too_long")
        text = "".join(block.text for block in response.content if getattr(block, "type", "") == "text")
        try:
            value = schema.model_validate_json(text)
        except ValidationError as exc:
            raise ProviderError(self._say("invalid_output"), retryable=True, kind="invalid_output", detail=short(exc))
        return Generation(
            value,
            Usage(response.usage.input_tokens, response.usage.output_tokens),
            time.monotonic() - started,
            getattr(response, "model", "") or "",
        )
