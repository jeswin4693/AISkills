"""Small helpers the adapters share when they turn a vendor's error into a `ProviderError`."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping

MAX_DETAIL = 600
_RETRY_IN = re.compile(r"retry in ([0-9]+(?:\.[0-9]+)?)\s*s", re.IGNORECASE)


def short(text: object, limit: int = MAX_DETAIL) -> str:
    """One line, at most `limit` characters: what is shown back to a model or in a message."""
    return " ".join(str(text).split())[:limit]


def provider_reason(error: BaseException, limit: int = 300) -> str:
    """The provider's OWN words behind a `ProviderError`, or "" when there are none. For the owner's terminal only (`models --test`): nothing stores, logs or sends it to a web page.

    The adapters raise the error inside an `except` block, so the vendor's exception is `__cause__` or `__context__`; its `message` is what the provider wrote. The text is made safe to
    print: one line, control characters (an ANSI escape could move a terminal's cursor) removed, at most `limit` characters. Keys are NOT removed here; the caller does that, and only
    then cuts (a cut first could split a key in half)."""
    behind = error.__cause__ or error.__context__
    if behind is None:
        return ""
    said = getattr(behind, "message", None)
    text = said if isinstance(said, str) and said.strip() else str(behind)
    printable = "".join(ch for ch in text if ch.isprintable() or ch.isspace())
    return " ".join(printable.split())[:limit]


def plain_sentence(kind: str, *, name: str = "", model: str = "", key_env: str = "", status: int | None = None, wait_s: float | None = None) -> str:
    """The ONE sentence a person is shown for a failure of this kind: what happened, whether waiting helps, what to do. Written here, by us.

    The provider's own words are never used: they can hold an organization id or a billing link, and they are not written for the person who reads them. What is shown of the
    provider is its name, the model name from our own settings, the HTTP code (`status`, when there is one) and a wait we read as a NUMBER (`wait_s`). A key is never shown;
    a person's own key and model name are fixed under Settings, so the hints use the words `Check ... in .env.` that `builder/model_access.py` rewrites for them."""
    code = f" (HTTP {status})" if status else ""
    api = f"{name} API" if name else "model's API"
    the_api = f"The {api}"
    key_hint = f"Check {key_env} in .env." if key_env else "Check the key in the settings."
    if kind == "auth":
        what = "The API key is not allowed to make this request" if status == 403 else "The API key was rejected"
        return f"{what}{code}. Trying again will not help. {key_hint}"
    if kind == "model_missing":
        return (
            f"The model '{model}' is not available to this key{code}. Trying again will not help. Check LLM_MODEL in .env. "
            "A model may be retired even while the provider still lists it."
        )
    if kind == "bad_request":
        return (
            f"{the_api} did not accept this request{code}. Trying again with the same request will not help. "
            "A retired model name, or a model that cannot give structured answers, is the usual cause. Check LLM_MODEL in .env."
        )
    if kind == "rate_limit":
        asked = f" It asked for a wait of about {math.ceil(wait_s)} seconds." if wait_s is not None else ""
        return f"{the_api} says there were too many requests{code}. Waiting a little and trying again usually helps.{asked}"
    if kind == "quota":
        return f"{the_api} says the quota or credit for this key is used up{code}. Wait until it resets, or add credit, then try again."
    if kind == "overloaded":
        return f"{the_api} is busy or having trouble on its side{code}. Waiting a little and trying again usually helps."
    if kind == "timeout":
        return f"{the_api} did not answer in time{code}. Waiting a little and trying again can help."
    if kind == "connection":
        return f"Could not reach the {api}. Check the network and proxy settings, then try again (a short wait often helps)."
    if kind == "input_too_large":
        return f"The request is too big for this model{code}. Trying again with the same request will not help; a smaller request is needed."
    if kind == "invalid_output":
        return f"The model's JSON did not match the schema{code}, so its answer could not be used. Asking again can help."
    if kind == "too_long":
        return "The model's answer was cut off (too long). Trying again with the same request will not help."
    return f"{the_api} answered with an error{code}. Trying again will not help."


# What a provider says when a key is bad. Google's OpenAI-compatible endpoint answers an expired or invalid key with HTTP 400 ("API key expired. Please renew the API key.",
# reason API_KEY_INVALID), not with 401, so a plain 400 rule would tell the person to retry. The words are narrow on purpose: "api key" and "not valid / invalid / expired" together.
_BAD_KEY = re.compile(
    r"api[ _-]?key[ _]*(?:(?:is|was)[ _]+)?(?:not[ _]+valid|invalid|expired)|(?:invalid|incorrect|expired)[ _]+api[ _-]?key", re.IGNORECASE
)
_BAD_KEY_CODES = frozenset({"invalid_api_key", "api_key_invalid"})
_READ = 300  # a provider puts its own reason first; a request quoted back later in the text is not read


def words_of(exc: object) -> str:
    """Everything a provider's error says, as one text, to be READ by our code and never shown. The SDK puts a JSON object's message in `exc.message`, but a JSON LIST
    (Google's OpenAI-compatible endpoint answers with one) is left in `exc.body` and the message is only "Error code: 400"."""
    message = str(getattr(exc, "message", "") or "")
    body = getattr(exc, "body", None)
    if isinstance(body, (list, tuple)):
        try:
            return f"{message} {json.dumps(body, default=str)}"
        except (TypeError, ValueError):
            return message
    return message


def says_the_key_is_bad(message: str, code: object = None) -> bool:
    """True when a 400 clearly says the API key is invalid or expired. Reads the start of the text only, and only the words above."""
    if isinstance(code, str) and code.lower() in _BAD_KEY_CODES:
        return True
    return bool(_BAD_KEY.search((message or "")[:_READ]))


def retry_after(headers: Mapping[str, str] | None, message: str) -> float | None:
    """Seconds the provider asked us to wait: the `Retry-After` header when it is a number, else "retry in 12.5s" in the
    message (a heuristic: some providers say it only there). A date, or nothing, gives None."""
    value = headers.get("retry-after") if headers is not None else None
    if value:
        try:
            seconds = float(value)
            if seconds >= 0:
                return seconds
        except ValueError:
            pass
    found = _RETRY_IN.search(message or "")
    return float(found.group(1)) if found else None
