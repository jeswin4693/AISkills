"""Slice CP, helper 2: what a person is told, and whether Retry is offered, when the models have a bad day.

Four things are pinned here (all offline: a mocked HTTP server for the two adapters, scripted models for the service):

a) When the main model was only BUSY (rate limited, overloaded, timed out, no connection, out of quota for now) and the backup then answered with a 400, the run is still
   worth trying again, so Retry is offered; a bad key or a bad request of the FIRST model is still raised at once and never goes to a backup.
b) The words a person sees are ONE plain sentence per kind, written by our code. The provider's own text (it can hold an organization id and a billing link) is never shown.
c) Google's OpenAI-compatible endpoint answers an expired or invalid key with HTTP 400; that is an `auth` problem (fix the key), not a `bad_request`.
d) "Test my models" says that one tiny question passing does not prove a real-size job will.
"""

from __future__ import annotations

import json

import anthropic
import httpx2
import openai
import pytest
from pydantic import BaseModel
from test_accounts_isolation import world  # noqa: F401  (a pytest fixture)
from test_ai_service import Fake, boom, gen, service
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_evaluate import replier
from test_plan_api import root  # noqa: F401  (a pytest fixture: a small repository)
from test_scan_runs import NAME, owner_world
from test_skill_build import run_cli
from test_task_runs import Lab, read
from test_testing_lab_api import put_skill, start

from skillforge import cli
from skillforge.ai import AIService, Profile, ProfileSet
from skillforge.ai.doctor import TEST_NOTE
from skillforge.ai.service import busy_note
from skillforge.ai.tasks import Task
from skillforge.builder.evals import can_try_again
from skillforge.builder.model_access import _for_a_person
from skillforge.providers import AnthropicProvider, CallOptions, OpenAICompatibleProvider, ProviderError
from skillforge.providers._errors import plain_sentence, says_the_key_is_bad
from skillforge.providers.base import TEMPORARY_KINDS


class Answer(BaseModel):
    word: str
    count: int


# What a provider's error text can hold: an organization id, a billing link, and words nobody should be shown.
RAW = "org-7f3a9c has no billing at https://billing.example.test/upgrade, private-detail"
RAW_PIECES = ("org-7f3a9c", "billing.example.test", "private-detail", "has no billing")


def completion(content: str) -> dict:
    return {
        "id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def openai_adapter(handler) -> OpenAICompatibleProvider:
    client = openai.OpenAI(
        api_key="k", base_url="https://example.test/v1", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
    )
    return OpenAICompatibleProvider(name="groq", model="m", api_key="k", key_env="MY_KEY", client=client)


def anthropic_adapter(handler) -> AnthropicProvider:
    client = anthropic.Anthropic(
        api_key="k", base_url="https://example.test", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
    )
    return AnthropicProvider(name="anthropic", model="m", api_key="k", key_env="MY_KEY", client=client)


def openai_fails(status: int, *, code=None, headers=None):
    body = {"error": {"message": RAW, "type": "x", "code": code}}
    return openai_adapter(lambda request: httpx2.Response(status, json=body, headers=headers or {}))


def anthropic_fails(status: int, *, headers=None):
    body = {"type": "error", "error": {"type": "x_error", "message": RAW}}
    return anthropic_adapter(lambda request: httpx2.Response(status, json=body, headers=headers or {}))


def raised(provider) -> ProviderError:
    with pytest.raises(ProviderError) as info:
        provider.generate(Answer, "q")
    return info.value


def sees_none_of_the_raw_text(error: ProviderError) -> None:
    text = f"{error} {error.detail}"
    for piece in RAW_PIECES:
        assert piece not in text, f"the provider's own words reached the person: {text!r}"
    assert "Error code:" not in text and "Error:" not in text.replace("API error", "")  # nor the SDK's own wording


# ---- b) one plain sentence per kind, and never the provider's own text ---------------------------------------------------------------------------

# status, the kind it must keep, retryable as the adapter set it before this slice, and words the sentence must hold (what happened, whether waiting helps, what to do)
HTTP_CASES = [
    (400, "bad_request", False, ("(HTTP 400)", "will not help", "Check LLM_MODEL in .env.")),
    (401, "auth", False, ("(HTTP 401)", "will not help", "Check MY_KEY in .env.")),
    (403, "auth", False, ("(HTTP 403)", "will not help", "Check MY_KEY in .env.")),
    (404, "model_missing", False, ("(HTTP 404)", "'m'", "will not help", "Check LLM_MODEL in .env.")),
    (408, "timeout", True, ("(HTTP 408)", "Waiting a little and trying again can help")),
    (413, "input_too_large", False, ("(HTTP 413)", "will not help", "smaller request")),
    (429, "rate_limit", False, ("(HTTP 429)", "Waiting a little and trying again")),
    (500, "overloaded", True, ("(HTTP 500)", "Waiting a little and trying again")),
    (503, "overloaded", True, ("(HTTP 503)", "Waiting a little and trying again")),
    (418, "other", False, ("(HTTP 418)", "will not help")),
]


@pytest.mark.parametrize("status, kind, retryable, words", HTTP_CASES)
def test_the_openai_adapter_says_one_plain_sentence_and_never_the_providers_own_text(status, kind, retryable, words):
    error = raised(openai_fails(status))
    assert (error.kind, error.retryable) == (kind, retryable)
    sees_none_of_the_raw_text(error)
    for word in words:
        assert word in str(error), f"{word!r} is missing from {str(error)!r}"
    assert error.detail == ""


@pytest.mark.parametrize("status, kind, retryable, words", HTTP_CASES)
def test_the_anthropic_adapter_says_the_same_plain_sentences(status, kind, retryable, words):
    error = raised(anthropic_fails(status))
    assert (error.kind, error.retryable) == (kind, retryable)
    sees_none_of_the_raw_text(error)
    for word in words:
        assert word in str(error), f"{word!r} is missing from {str(error)!r}"
    assert error.detail == ""


def test_a_529_from_anthropic_is_a_busy_service_in_plain_words():
    error = raised(anthropic_fails(529))
    assert error.kind == "overloaded" and "(HTTP 529)" in str(error) and "Waiting a little" in str(error)
    sees_none_of_the_raw_text(error)


def test_running_out_of_quota_is_its_own_plain_sentence_whichever_way_the_provider_says_it():
    by_code = raised(openai_fails(429, code="insufficient_quota"))
    by_words = raised(openai_adapter(lambda request: httpx2.Response(429, json={"error": {"message": f"You have no credits remaining. {RAW}"}})))
    for error in (by_code, by_words):
        assert error.kind == "quota" and error.retry_after_s is None and "(HTTP 429)" in str(error)
        assert "quota" in str(error) and "add credit" in str(error)
        sees_none_of_the_raw_text(error)


def test_a_rate_limit_says_how_long_the_provider_asked_us_to_wait_as_a_number_we_read_and_never_its_text():
    by_header = raised(openai_fails(429, headers={"retry-after": "7"}))
    assert by_header.retry_after_s == 7.0 and "about 7 seconds" in str(by_header)
    by_words = raised(openai_adapter(lambda request: httpx2.Response(429, json={"error": {"message": f"Quota hit. Please retry in 12.5s. {RAW}"}})))
    assert by_words.retry_after_s == 12.5 and "about 13 seconds" in str(by_words)
    sees_none_of_the_raw_text(by_words)
    anthropic_header = raised(anthropic_fails(429, headers={"retry-after": "9"}))
    assert "about 9 seconds" in str(anthropic_header)
    assert "seconds" not in str(raised(openai_fails(429)))  # no wait given, none promised


def test_a_timeout_and_no_connection_are_plain_sentences_that_say_waiting_can_help():
    def timeout(request):
        raise httpx2.ReadTimeout("slow", request=request)

    def refused(request):
        raise httpx2.ConnectError("down", request=request)

    for make_adapter in (openai_adapter, anthropic_adapter):
        slow, down = raised(make_adapter(timeout)), raised(make_adapter(refused))
        assert slow.kind == "timeout" and "did not answer in time" in str(slow) and "Waiting a little and trying again can help" in str(slow)
        assert down.kind == "connection" and "Could not reach" in str(down) and "network and proxy settings" in str(down)


def test_the_model_name_in_a_missing_model_sentence_is_ours_and_the_providers_reason_is_not_there():
    error = raised(openai_fails(404))
    assert "'m'" in str(error) and "may be retired" in str(error)
    sees_none_of_the_raw_text(error)


def test_a_json_that_did_not_match_says_so_plainly_and_keeps_the_models_own_words_only_for_the_model():
    wrote = '{"parts":[{"id":"kinds"}]}'
    groq = openai_adapter(lambda request: httpx2.Response(400, json={"error": {
        "message": f"Failed to validate JSON. {RAW}", "type": "invalid_request_error", "code": "json_validate_failed", "failed_generation": wrote,
    }}))
    error = raised(groq)
    assert error.kind == "invalid_output" and error.retryable is True and "did not match the schema" in str(error)
    sees_none_of_the_raw_text(error)
    assert "kinds" not in str(error) and "kinds" in error.detail  # what the model wrote goes back to the model, not to the person
    plain = raised(openai_adapter(lambda request: httpx2.Response(200, json=completion('{"word": "x"}'))))
    assert plain.kind == "invalid_output" and "did not match the schema" in str(plain)
    assert "validation error" not in str(plain) and "input_value" not in str(plain) and 0 < len(plain.detail) <= 600
    claude = raised(anthropic_adapter(lambda request: httpx2.Response(200, json={
        "id": "m", "type": "message", "role": "assistant", "model": "c", "content": [{"type": "text", "text": '{"word": "x"}'}], "stop_reason": "end_turn",
        "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
    })))
    assert claude.kind == "invalid_output" and "validation error" not in str(claude) and "input_value" not in str(claude)


def test_a_model_that_says_the_request_is_too_big_by_its_own_code_is_plain_too():
    error = raised(openai_adapter(lambda request: httpx2.Response(400, json={"error": {"message": f"{RAW} maximum context length", "code": "context_length_exceeded"}})))
    assert error.kind == "input_too_large" and "too big for this model" in str(error) and "(HTTP 400)" in str(error)
    sees_none_of_the_raw_text(error)


def test_a_cut_off_answer_does_not_carry_the_sdks_own_dump():
    body = completion('{"word": "ok", "co')
    body["choices"][0]["finish_reason"] = "length"
    error = raised(openai_adapter(lambda request: httpx2.Response(200, json=body)))
    assert error.kind == "too_long" and "cut off" in str(error) and "CompletionUsage" not in str(error) and "ParsedChatCompletion" not in str(error)


def test_every_plain_sentence_is_short_and_a_person_never_sees_a_file_or_a_variable_of_ours():
    """The models test cuts a line at 300 characters; a person on a hosted server has no `.env`, so the Settings words replace its hints."""
    kinds = ("auth", "model_missing", "bad_request", "rate_limit", "quota", "overloaded", "timeout", "connection", "input_too_large", "other")
    for kind in kinds:
        for status in (None, 400, 401, 403, 404, 408, 413, 429, 503):
            sentence = plain_sentence(kind, name="openrouter", model="a-model-name-of-forty-characters-long", key_env="OPENROUTER_API_KEY", status=status, wait_s=30.0)
            assert 0 < len(sentence) <= 300, (kind, status, len(sentence))
            for variable in ("LLM_", "_API_KEY", ".env"):
                assert variable not in _for_a_person(sentence), (kind, status, _for_a_person(sentence))
            assert "will not help" in sentence or "can help" in sentence or "usually helps" in sentence or "try again" in sentence or "usually" in sentence, sentence


def test_no_adapter_puts_a_providers_error_text_into_a_message():
    """A guard on the code: the text of an SDK error (`exc.message`, or the whole `exc`) is read, never written into what a person is shown."""
    import re
    from pathlib import Path

    base = Path(__file__).resolve().parents[1] / "skillforge" / "providers"
    for name in ("openai_compat.py", "anthropic_native.py"):
        source = (base / name).read_text(encoding="utf-8")
        assert not re.search(r"\{exc(\.message)?\}", source), f"{name} writes a provider's own text into a message"
        assert not re.search(r"ProviderError\(\s*f?[\"'][^\"']*\{exc", source), f"{name} writes an exception into a message"


def test_a_kind_the_sentences_do_not_know_still_gets_a_plain_one_and_never_raises():
    sentence = plain_sentence("refused", name="groq", status=None)
    assert sentence and "groq" in sentence


# ---- c) an expired or invalid key that a provider calls a 400 ------------------------------------------------------------------------------------

GOOGLE_EXPIRED = [{"error": {
    "code": 400, "message": "API key expired. Please renew the API key.", "status": "INVALID_ARGUMENT",
    "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID", "domain": "googleapis.com"}],
}}]
GOOGLE_INVALID = [{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}]


@pytest.mark.parametrize("body", [
    GOOGLE_EXPIRED, GOOGLE_INVALID,
    {"error": {"message": "API key not valid. Please pass a valid API key.", "code": None}},
    {"error": {"message": "Incorrect API key provided: sk-123.", "code": "invalid_api_key"}},
    {"error": {"message": "The API key is invalid.", "code": None}},
])
def test_a_400_that_clearly_says_the_key_is_bad_is_auth_so_the_person_is_told_to_fix_the_key(body):
    error = raised(openai_adapter(lambda request: httpx2.Response(400, json=body)))
    assert error.kind == "auth" and error.retryable is False
    assert "Check MY_KEY in .env." in str(error) and "(HTTP 400)" in str(error) and "will not help" in str(error)
    assert "expired" not in str(error) and "Please pass" not in str(error)  # still not the provider's words


@pytest.mark.parametrize("body", [
    {"error": {"message": "bad shape", "code": "invalid_value"}},
    {"error": {"message": "Invalid value for 'response_format'.", "code": None}},
    {"error": {"message": "The API key parameter is missing from the request body.", "code": None}},
    {"error": {"message": "The cached request expired before it was sent.", "code": None}},
    {"error": {"message": "Model gemini-x does not support json_schema output.", "code": None}},
    [{"error": {"code": 400, "message": "Unable to submit request because the tool schema is not valid.", "status": "INVALID_ARGUMENT"}}],
])
def test_an_ordinary_400_stays_a_bad_request(body):
    error = raised(openai_adapter(lambda request: httpx2.Response(400, json=body)))
    assert error.kind == "bad_request"


def test_a_key_word_far_down_in_a_long_400_is_not_read_as_a_bad_key():
    """A provider can quote the request back. Only the start of the text is read, where a provider puts its own reason."""
    echo = "Invalid value for 'messages': " + "x" * 600 + " the api key expired yesterday"
    assert says_the_key_is_bad("API key expired. Please renew the API key.") is True
    assert says_the_key_is_bad(echo) is False


def test_the_words_for_a_bad_key_are_narrow():
    for text in ("API key not valid", "api_key_invalid", "Invalid API Key", "Incorrect API key provided", "API key expired", "The API key is invalid"):
        assert says_the_key_is_bad(text) is True, text
    for text in ("", "bad request", "model expired", "the request is not valid", "invalid value for key", "api key parameter is missing", "tool schema is not valid"):
        assert says_the_key_is_bad(text) is False, text
    assert says_the_key_is_bad("anything", "invalid_api_key") is True


# ---- a) all models failed: the honest outcome ------------------------------------------------------------------------------------------------

def the_first_is_busy_the_backup_refuses(first_kind="overloaded", backup_kind="bad_request", first_results=None):
    first = Fake(first_results or [boom(first_kind), boom(first_kind)], "gemini", "m1")
    backup = Fake([boom(backup_kind, False)], "groq", "g1")
    with pytest.raises(ProviderError) as info:
        service(first, fallbacks=[backup]).generate(Task.DESIGN, Answer, "q")
    return info.value, first, backup


@pytest.mark.parametrize("first_kind", ["rate_limit", "overloaded", "timeout", "connection", "quota"])
def test_when_the_main_model_was_only_busy_and_the_backup_says_bad_request_the_run_is_worth_trying_again(first_kind):
    results = [boom(first_kind, False)] if first_kind in ("rate_limit", "quota") else None
    error, first, backup = the_first_is_busy_the_backup_refuses(first_kind, "bad_request", results)
    assert error.kind == "bad_request"  # the last model's kind is kept, so a caller that reads it (the guide's size cut) still can
    assert error.busy_before is True and error.waiting_helps is True and can_try_again(error) is True
    text = str(error)
    assert text.startswith("No model could answer.") and "gemini/m1" in text and "groq/g1" in text
    assert "waiting a little and trying again can help" in text and busy_note(["gemini/m1"]) in text
    assert len(backup.calls) == 1


def test_the_sentence_says_which_model_was_busy_and_that_the_other_problem_is_separate():
    error, _, _ = the_first_is_busy_the_backup_refuses()
    assert "gemini/m1 could not answer only for now" in str(error) and "needs its own fix" in str(error)


@pytest.mark.parametrize("backup_kind", ["auth", "model_missing", "bad_request", "refused", "input_too_large"])
def test_whatever_the_backup_says_a_busy_first_model_keeps_retry_open(backup_kind):
    error, _, _ = the_first_is_busy_the_backup_refuses(backup_kind=backup_kind)
    assert error.kind == backup_kind and can_try_again(error) is True and error.waiting_helps is True


def test_when_both_models_were_busy_it_is_retryable_and_needs_no_extra_note():
    first = Fake([boom("rate_limit", False)], "gemini", "m1")
    backup = Fake([boom("rate_limit", False), boom("rate_limit", False), boom("rate_limit", False)], "groq", "g1")
    with pytest.raises(ProviderError) as info:
        service(first, fallbacks=[backup]).generate(Task.DESIGN, Answer, "q")
    assert info.value.kind == "rate_limit" and can_try_again(info.value) is True and "only for now" not in str(info.value)


def test_a_bad_key_of_the_first_model_is_still_raised_at_once_and_never_hides_behind_a_backup():
    for kind in ("auth", "bad_request", "model_missing", "refused", "input_too_large"):
        backup = Fake([gen()], "groq", "g1")
        with pytest.raises(ProviderError) as info:
            service(Fake([boom(kind, False)]), fallbacks=[backup]).generate(Task.DESIGN, Answer, "q")
        assert info.value.kind == kind and backup.calls == [] and info.value.busy_before is False and "No model could answer" not in str(info.value)


def test_when_nothing_was_busy_the_run_is_not_offered_a_retry_it_cannot_use():
    first = Fake([boom("invalid_output"), boom("invalid_output")], "gemini", "m1")  # a bad ANSWER is not a busy model
    backup = Fake([boom("bad_request", False)], "groq", "g1")
    with pytest.raises(ProviderError) as info:
        service(first, fallbacks=[backup]).generate(Task.DESIGN, Answer, "q")
    assert info.value.kind == "bad_request" and info.value.busy_before is False and can_try_again(info.value) is False
    assert "only for now" not in str(info.value)


def test_one_model_with_a_bad_request_is_as_before_not_retryable_and_a_busy_one_is():
    with pytest.raises(ProviderError) as bad:
        service(Fake([boom("bad_request", False)])).generate(Task.DESIGN, Answer, "q")
    with pytest.raises(ProviderError) as busy:
        service(Fake([boom("overloaded"), boom("overloaded"), boom("overloaded")])).generate(Task.DESIGN, Answer, "q")
    assert can_try_again(bad.value) is False and can_try_again(busy.value) is True


def test_the_temporary_kinds_are_exactly_the_ones_that_waiting_can_cure():
    assert TEMPORARY_KINDS == {"rate_limit", "quota", "overloaded", "timeout", "connection"}


def test_a_key_in_a_failed_models_error_is_still_removed_from_the_whole_sentence_and_the_note():
    secret = "gsk_" + "Q" * 40
    first = Fake([boom("overloaded"), boom("overloaded")], "gemini", "m1")
    backup = Fake([ProviderError(f"rejected {secret}", kind="bad_request")], "groq", "g1", secrets=[secret])
    with pytest.raises(ProviderError) as info:
        service(first, fallbacks=[backup]).generate(Task.DESIGN, Answer, "q")
    assert secret not in str(info.value) and "[redacted]" in str(info.value) and info.value.busy_before is True


# ---- a) the three places that decide whether Retry is shown ---------------------------------------------------------------------------------------

def a_busy_main_model_and_a_backup_that_refuses():
    first = Fake([boom("overloaded"), boom("overloaded")], "gemini", "m1")
    backup = Fake([boom("bad_request", False)], "groq", "g1")
    return service(first, fallbacks=[backup])


def test_a_test_run_of_a_skill_can_be_run_again_when_the_main_model_was_busy_and_the_backup_refused(make):
    env = make(replier())
    put_skill(env)
    env.builder.provider_factory = a_busy_main_model_and_a_backup_that_refuses
    run = start(env).json()
    assert run["status"] == "failed" and run["retryable"] is True
    assert "No model could answer" in run["error"] and "gemini/m1" in run["error"] and "waiting a little and trying again can help" in run["error"]


def test_a_test_run_with_a_refusing_first_model_still_cannot_be_run_again(make):
    env = make(replier())
    put_skill(env)
    env.builder.provider_factory = lambda: service(Fake([boom("bad_request", False)]), fallbacks=[Fake([gen()], "groq", "g1")])
    run = start(env).json()
    assert run["status"] == "failed" and run["retryable"] is False


def test_a_scan_with_a_busy_main_model_is_retryable_and_with_none_busy_is_not(world):
    def busy_then_refused(side, message, n, prompt):
        raise ProviderError("No model could answer.", kind="bad_request", busy_before=True)

    w, _ = owner_world(world, busy_then_refused)
    assert w.builder.scans.start(NAME, draft=False)["retryable"] is True

    def refused(side, message, n, prompt):
        raise ProviderError("The request was refused.", kind="bad_request")

    w2, _ = owner_world(world, refused)
    assert w2.builder.scans.start(NAME, draft=False)["retryable"] is False


def test_a_task_run_can_be_tried_again_when_the_main_model_was_busy_and_the_backup_refused(make, root):
    lab = Lab(make, root, read("src/util.py", 1, 1), ProviderError("No model could answer.", kind="bad_request", busy_before=True))
    view = lab.start()
    assert (view["status"], view["retryable"]) == ("failed", True)
    refused = Lab(make, root, read("src/util.py", 1, 1), ProviderError("The request was refused.", kind="bad_request"))
    assert refused.start()["retryable"] is False


def test_the_three_call_sites_use_the_one_decision():
    from pathlib import Path

    base = Path(__file__).resolve().parents[1] / "skillforge" / "builder"
    sources = {name: (base / name).read_text(encoding="utf-8") for name in ("evals.py", "scans.py", "task_runs.py")}
    for name, source in sources.items():
        assert "retryable=can_try_again(exc)" in source, f"{name} no longer asks the one decision"
    assert sum(source.count("exc.kind not in NOT_RETRYABLE") for source in sources.values()) == 1, "a call site decides by the last kind alone again"


# ---- d) "Test my models" asks one tiny question, and says that proves little ----------------------------------------------------------------------

def test_the_models_test_says_one_tiny_question_does_not_prove_a_real_size_job(monkeypatch, capsys):
    good = Fake([gen(tokens=(7, 3))], "gemini", "m1")
    svc = AIService(ProfileSet(Profile("default", good, CallOptions())))
    monkeypatch.setattr(cli, "provider_from_env", lambda: svc)
    code, out, _ = run_cli(capsys, "models", "--test")
    assert code == 0 and TEST_NOTE in out
    assert out.index("Checks (one tiny call each):") < out.index(TEST_NOTE)


def test_the_models_command_without_the_test_does_not_say_it():
    assert "tiny question" in TEST_NOTE and "does not prove" in TEST_NOTE and "rate limit" in TEST_NOTE and len(TEST_NOTE) < 200


def test_the_models_test_says_it_once_even_when_a_model_fails(monkeypatch, capsys):
    bad = Fake([boom("quota", False)], "groq", "g1")
    monkeypatch.setattr(cli, "provider_from_env", lambda: AIService(ProfileSet(Profile("default", bad, CallOptions()))))
    code, out, _ = run_cli(capsys, "models", "--test")
    assert code == 1 and out.count(TEST_NOTE) == 1


def test_a_failed_check_reports_the_plain_sentence_the_adapter_wrote():
    from skillforge.ai.doctor import check_models

    provider = openai_fails(429)
    rows = check_models(AIService(ProfileSet(Profile("default", provider, CallOptions()))))
    assert rows[0]["ok"] is False and rows[0]["kind"] == "rate_limit" and "(HTTP 429)" in rows[0]["detail"]
    for piece in RAW_PIECES:
        assert piece not in json.dumps(rows)


# ---- e) the hint names the setting of the model that failed (slice CP close-out, task 4) ----------------------------------------------------------

def unusable(kind, status, *, name="groq", model="g1"):
    """A model that cannot be used, the way an adapter says it: the plain sentence of its kind (it ends with `Check LLM_MODEL in .env.`)."""
    return ProviderError(plain_sentence(kind, name=name, model=model, key_env="GROQ_API_KEY", status=status), kind=kind)


@pytest.mark.parametrize("kind, status", [("model_missing", 404), ("bad_request", 400)])
def test_a_backup_model_that_cannot_be_used_says_to_check_llm_fallbacks_and_not_llm_model(kind, status):
    first = Fake([boom("overloaded"), boom("overloaded")], "gemini", "m1")
    backup = Fake([unusable(kind, status)], "groq", "g1")
    with pytest.raises(ProviderError) as info:
        service(first, fallbacks=[backup]).generate(Task.DESIGN, Answer, "q")
    text = str(info.value)
    assert "Check LLM_FALLBACKS in .env." in text and "LLM_MODEL" not in text
    assert info.value.busy_before is True and can_try_again(info.value) is True  # Retry stays: the first model was only busy


@pytest.mark.parametrize("with_a_backup", [False, True])
def test_the_main_model_that_cannot_be_used_still_says_to_check_llm_model(with_a_backup):
    main = Fake([unusable("model_missing", 404)], "groq", "g1")
    backup = Fake([], "gemini", "m1")
    with pytest.raises(ProviderError) as info:
        service(main, fallbacks=[backup] if with_a_backup else []).generate(Task.DESIGN, Answer, "q")
    assert "Check LLM_MODEL in .env." in str(info.value) and "LLM_FALLBACKS" not in str(info.value) and backup.calls == []


def test_a_person_with_their_own_model_is_sent_to_settings_and_never_to_an_env_setting():
    main = Fake([unusable("model_missing", 404)], "groq", "g1")
    with pytest.raises(ProviderError) as info:
        service(main, reword=_for_a_person).generate(Task.DESIGN, Answer, "q")
    text = str(info.value)
    assert "Check the model name under Settings, My model." in text and "LLM_FALLBACKS" not in text and "LLM_MODEL" not in text


@pytest.mark.parametrize("kind, status", [("model_missing", 404), ("bad_request", 400)])
def test_models_test_names_the_setting_of_each_model_it_asks_the_main_model_and_a_backup_differ(kind, status):
    """`models --test` is the command an owner runs to find a bad backup, so its row says LLM_FALLBACKS for the backup and LLM_MODEL for the main model (reviewer finding I1)."""
    from skillforge.ai.doctor import check_models

    main = Fake([unusable(kind, status, name="groq", model="g1")], "groq", "g1")
    backup = Fake([unusable(kind, status, name="mistral", model="m9")], "mistral", "m9")
    rows = {row["model"]: row for row in check_models(service(main, fallbacks=[backup]))}
    assert "Check LLM_MODEL in .env." in rows["g1"]["detail"] and "LLM_FALLBACKS" not in rows["g1"]["detail"]
    assert "Check LLM_FALLBACKS in .env." in rows["m9"]["detail"] and "LLM_MODEL" not in rows["m9"]["detail"]


# ---- f) the provider's own reason: for the owner's terminal only (slice CP close-out, task 5) -----------------------------------------------------

def one_model(provider) -> AIService:
    return AIService(ProfileSet(Profile("default", provider, CallOptions())))


def a_400_that_quotes_the_key(key: str) -> OpenAICompatibleProvider:
    body = {"error": {"message": f"{RAW}; your key {key} is not allowed", "type": "x", "code": None}}
    client = openai.OpenAI(api_key=key, base_url="https://example.test/v1", max_retries=0,
                           http_client=httpx2.Client(transport=httpx2.MockTransport(lambda request: httpx2.Response(400, json=body))))
    return OpenAICompatibleProvider(name="groq", model="m", api_key=key, key_env="MY_KEY", client=client)


def test_the_default_check_never_carries_the_providers_words_and_the_owner_check_does():
    from skillforge.ai.doctor import check_models

    service_ = one_model(openai_fails(400))
    plain = check_models(service_)
    assert "provider_reason" not in plain[0] and not any(piece in json.dumps(plain) for piece in RAW_PIECES)
    owner = check_models(service_, owner_terminal=True)
    assert "org-7f3a9c" in owner[0]["provider_reason"] and "private-detail" in owner[0]["provider_reason"]
    assert owner[0]["detail"] == plain[0]["detail"] and owner[0]["kind"] == "bad_request"  # the plain sentence is the same in both


@pytest.mark.parametrize("make", [openai_fails, anthropic_fails])
@pytest.mark.parametrize("status", [400, 401, 429, 500])
def test_the_reason_is_read_from_the_error_chain_of_each_adapter(make, status):
    from skillforge.providers._errors import provider_reason

    error = raised(make(status))
    assert "org-7f3a9c" in provider_reason(error)
    assert "org-7f3a9c" not in str(error)  # and still not in what a person is told


def test_the_owner_check_removes_the_key_from_the_reason_and_cuts_it_at_300_characters():
    from skillforge.ai.doctor import check_models

    key = "zz91827364flatkey"
    row = check_models(one_model(a_400_that_quotes_the_key(key)), owner_terminal=True)[0]
    assert key not in json.dumps(row) and "[redacted]" in row["provider_reason"] and "org-7f3a9c" in row["provider_reason"]
    long_body = {"error": {"message": "x" * 2000, "type": "x", "code": None}}
    client = openai.OpenAI(api_key="k", base_url="https://example.test/v1", max_retries=0,
                           http_client=httpx2.Client(transport=httpx2.MockTransport(lambda request: httpx2.Response(400, json=long_body))))
    long_row = check_models(one_model(OpenAICompatibleProvider(name="groq", model="m", api_key="k", key_env="MY_KEY", client=client)), owner_terminal=True)[0]
    assert len(long_row["provider_reason"]) == 300


def test_a_reason_has_no_control_character_in_it():
    from skillforge.providers._errors import provider_reason

    try:
        try:
            raise ValueError("red \x1b[31malert\x1b[0m\x07 and\nnew line")
        except ValueError:
            raise ProviderError("plain sentence", kind="other")
    except ProviderError as error:
        reason = provider_reason(error)
    assert reason == "red [31malert[0m and new line"


def test_a_reason_is_empty_when_no_provider_error_is_behind_it():
    from skillforge.ai.doctor import check_models
    from skillforge.providers._errors import provider_reason

    assert provider_reason(ProviderError("a sentence of ours")) == ""
    row = check_models(one_model(Fake([boom("overloaded")], "groq", "g1")), owner_terminal=True)[0]
    assert row["ok"] is False and row["provider_reason"] == ""


def test_models_test_prints_the_providers_reason_on_the_owners_terminal(monkeypatch, capsys):
    monkeypatch.setattr(cli, "provider_from_env", lambda: one_model(openai_fails(400)))
    code, out, _ = run_cli(capsys, "models", "--test")
    assert code == 1 and "FAILED" in out and "the provider said:" in out and "org-7f3a9c" in out
    code, out, _ = run_cli(capsys, "models", "--test", "--json")
    assert code == 1 and "org-7f3a9c" in json.loads(out)["checks"][0]["provider_reason"]


def test_only_the_command_line_asks_for_the_providers_reason():
    import ast
    from pathlib import Path

    package = Path(cli.__file__).resolve().parent
    users = set()
    for path in package.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):  # real calls, not a word in a docstring
            if isinstance(node, ast.Call) and any(k.arg == "owner_terminal" and not (isinstance(k.value, ast.Constant) and k.value.value is False) for k in node.keywords):
                users.add(path.relative_to(package).as_posix())
    assert sorted(users) == ["cli.py"], f"these files ask check_models for the provider's own words: {sorted(users)}"


def test_a_key_that_sits_across_the_300_character_cut_is_removed_before_the_cut_and_not_halved_by_it():
    from skillforge.ai.doctor import check_models
    from skillforge.providers._errors import provider_reason

    key = "zz91827364flatkey"

    def provider_saying(message: str) -> OpenAICompatibleProvider:
        body = {"error": {"message": message, "type": "x", "code": None}}
        client = openai.OpenAI(api_key=key, base_url="https://example.test/v1", max_retries=0,
                               http_client=httpx2.Client(transport=httpx2.MockTransport(lambda request: httpx2.Response(400, json=body))))
        return OpenAICompatibleProvider(name="groq", model="m", api_key=key, key_env="MY_KEY", client=client)

    # The SDK puts its own words ("Error code: 400 - {...") in front of the provider's, so measure where the message starts, then put the key so that it begins at
    # character 290 of what is printed and ends past the cut at 300.
    start = provider_reason(raised(provider_saying("MARK")), limit=1000).index("MARK")
    saying = "x" * (289 - start) + " " + key + " tail"
    assert provider_reason(raised(provider_saying(saying)), limit=1000).index(key) == 290
    row = check_models(one_model(provider_saying(saying)), owner_terminal=True)[0]
    assert "zz9" not in row["provider_reason"] and "flatk" not in row["provider_reason"] and len(row["provider_reason"]) <= 300
    assert "[redacted]"[:5] in row["provider_reason"]  # the mark itself starts before the cut, so the key really was there


def test_a_reason_is_read_from_an_explicit_cause_too():
    from skillforge.providers._errors import provider_reason

    try:
        raise ProviderError("plain sentence", kind="other") from ValueError("the cause said this")
    except ProviderError as error:
        assert provider_reason(error) == "the cause said this"
