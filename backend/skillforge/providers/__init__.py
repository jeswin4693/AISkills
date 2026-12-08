"""LLM providers behind one small interface: `generate_structured(schema, prompt)`.

`AnthropicProvider` is loaded only when it is asked for (by name, or by `build_provider("anthropic", ...)`): its SDK alone took about 3.6 of the 5.2 seconds the command line needed to start, for people
who never use it (slice BB task 4, found by the first end-to-end walk)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .base import CallOptions, Capabilities, ErrorKind, GeneratingProvider, Generation, LLMProvider, NoModelError, ProviderError, Usage
from .factory import build_provider, key_variables, provider_from_env, supported_names
from .mock import MockProvider
from .openai_compat import OpenAICompatibleProvider

if TYPE_CHECKING:
    from .anthropic_native import AnthropicProvider


def __getattr__(name: str) -> Any:
    if name == "AnthropicProvider":  # `from skillforge.providers import AnthropicProvider` still works: it loads the adapter at that moment
        from .anthropic_native import AnthropicProvider

        return AnthropicProvider
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "AnthropicProvider", "CallOptions", "Capabilities", "ErrorKind", "GeneratingProvider", "Generation", "LLMProvider",
    "MockProvider", "NoModelError", "OpenAICompatibleProvider", "ProviderError", "Usage", "build_provider", "key_variables",
    "provider_from_env", "supported_names",
]
