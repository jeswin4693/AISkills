"""Slice CP, helper 2: the claims docs/ai-engine.md and docs/settings.md make about the models' bad day are true of the code.

The sentences are READ FROM THE CODE and looked for in the doc word for word, so changing a sentence in the code without the doc (or the other way round) fails here.
"""

from __future__ import annotations

import re
from pathlib import Path

from skillforge.ai.doctor import TEST_NOTE
from skillforge.ai.service import busy_note
from skillforge.providers import _errors
from skillforge.providers._errors import plain_sentence, says_the_key_is_bad
from skillforge.providers.base import TEMPORARY_KINDS

ROOT = Path(__file__).resolve().parents[2]


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


ENGINE = _read("docs", "ai-engine.md")
SETTINGS = _read("docs", "settings.md")

# The rows of the table in docs/ai-engine.md, in its order: (kind, HTTP code, wait in seconds). The example provider is groq, the model llama-x, the key GROQ_API_KEY.
TABLE = [
    ("auth", 401, None), ("auth", 403, None), ("auth", 400, None), ("model_missing", 404, None), ("bad_request", 400, None), ("rate_limit", 429, 7.0), ("quota", 429, None),
    ("overloaded", 503, None), ("timeout", None, None), ("connection", None, None), ("input_too_large", 413, None), ("invalid_output", 400, None), ("too_long", None, None),
    ("other", 418, None),
]


def _example(kind: str, status: int | None, wait: float | None) -> str:
    return plain_sentence(kind, name="groq", model="llama-x", key_env="GROQ_API_KEY", status=status, wait_s=wait)


def test_the_ai_engine_doc_holds_every_plain_sentence_the_code_writes_word_for_word_and_in_order():
    block = ENGINE.split("The sentences for `groq`, the model `llama-x` and the key `GROQ_API_KEY`:", 1)[1].split("```")[1]
    lines = [line for line in block.splitlines() if line.strip()]
    assert lines == [_example(*row) for row in TABLE], "the table in docs/ai-engine.md is not what the code writes"


def test_the_busy_sentence_and_the_test_note_are_in_the_docs_word_for_word():
    assert busy_note(["gemini/m1"]) in ENGINE, "docs/ai-engine.md does not hold the sentence that ends an all-models-failed message"
    assert TEST_NOTE in ENGINE, "docs/ai-engine.md does not hold the line `models --test` prints"
    assert TEST_NOTE in SETTINGS, "docs/settings.md does not hold the line `models --test` prints"


def test_the_temporary_kinds_the_doc_lists_are_exactly_the_ones_in_the_code():
    sentence = re.search(r"Temporary kinds: (.*?)\s\(`TEMPORARY_KINDS`", ENGINE, re.S)
    assert sentence, "docs/ai-engine.md no longer says which kinds are temporary"
    listed = set(re.findall(r"`([a-z_]+)`", sentence.group(1)))
    assert listed == set(TEMPORARY_KINDS), (listed, set(TEMPORARY_KINDS))


def test_the_bad_key_words_the_doc_lists_are_all_read_as_a_bad_key_and_the_limit_is_the_codes():
    part = ENGINE.split("calls it `auth` only for these words", 1)[1].split("Any other 400", 1)[0]
    words = re.findall(r"`([^`]+)`", part)
    assert len(words) >= 6, words
    for word in words:
        assert says_the_key_is_bad(word) is True, f"the doc lists {word!r} as a bad-key word and the code does not read it as one"
    assert f"first {_errors._READ} characters" in ENGINE


def test_the_names_the_doc_uses_are_in_the_code():
    sources = {
        "providers/base.py": ("TEMPORARY_KINDS", "busy_before", "waiting_helps"),
        "providers/_errors.py": ("def plain_sentence", "def says_the_key_is_bad"),
        "builder/evals.py": ("def can_try_again", "NOT_RETRYABLE"),
        "ai/service.py": ("def busy_note",),
    }
    for path, names in sources.items():
        source = _read("backend", "skillforge", *path.split("/"))
        for name in names:
            assert name in source, f"{path} has no {name}"
            assert name.replace("def ", "") in ENGINE, f"docs/ai-engine.md does not name {name}"


def test_the_doc_is_right_that_a_build_and_a_suggestion_always_offer_try_again_for_a_model_error():
    assert "self._fail(sid, job_id, str(exc), True)" in _read("backend", "skillforge", "builder", "service.py")
    assert "error=str(exc), retryable=True)" in _read("backend", "skillforge", "builder", "suggestions.py")


def test_the_settings_page_prints_the_note_models_test_prints_and_the_two_docs_say_so():
    """The page's `TEST_NOTE` is `skillforge.ai.doctor.TEST_NOTE` word for word (two notes that drift would tell two stories), the page prints it, and the docs say that it does."""
    library = (ROOT / "frontend" / "src" / "lib" / "settings.ts").read_text(encoding="utf-8")
    assert f'export const TEST_NOTE = "{TEST_NOTE}"' in library, "frontend/src/lib/settings.ts does not hold skillforge.ai.doctor.TEST_NOTE as `TEST_NOTE`"
    page = (ROOT / "frontend" / "src" / "app" / "settings" / "page.tsx").read_text(encoding="utf-8")
    assert "{TEST_NOTE}" in page, "the Settings page does not print the note"
    assert "does not print that line yet" not in SETTINGS and "does not print the sentence above yet" not in ENGINE
    assert "The Settings page prints the same line" in SETTINGS and "prints the same sentence under its" in ENGINE


def test_the_two_docs_say_where_the_providers_own_words_went():
    assert "never the provider's own words" in SETTINGS and "never shown" in ENGINE and "is not logged" in ENGINE
    assert "ai-engine.md" in SETTINGS  # docs/settings.md points at the section that has the sentences
    assert "`models --test` prints it on your own terminal" in ENGINE and "keys removed" in ENGINE and "300 characters" in ENGINE
    assert "dropped for the owner too" not in ENGINE


def test_the_doc_says_the_hint_names_the_setting_of_the_backup_that_failed():
    assert "`LLM_FALLBACKS` when the failing model is a backup" in ENGINE
    assert "says `LLM_MODEL` even when the failing model is a backup" not in ENGINE
    assert "def _hint_for" in _read("backend", "skillforge", "ai", "service.py")
    assert "each row of `models --test`" in ENGINE and "_hint_for" in _read("backend", "skillforge", "ai", "doctor.py"), "models --test must say the same setting a build says (reviewer finding I1)"


def test_every_form_of_a_bad_key_that_the_doc_lists_is_one_the_code_reads_as_a_bad_key():
    from skillforge.providers._errors import says_the_key_is_bad

    for phrase in ("API key not valid", "API key expired", "API key is invalid", "API key was expired", "API_KEY_INVALID", "Invalid API key", "Incorrect API key", "Expired API key"):
        assert f"`{phrase}`" in ENGINE, f"docs/ai-engine.md does not list {phrase!r}"
        assert says_the_key_is_bad(phrase) is True, phrase
    for code in ("invalid_api_key", "api_key_invalid"):
        assert code in ENGINE and says_the_key_is_bad("", code) is True
    assert "also written api_key or api-key" in ENGINE and says_the_key_is_bad("api-key is invalid") and says_the_key_is_bad("api_key expired")
