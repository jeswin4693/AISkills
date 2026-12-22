# AI engine: one model service for every builder

**Status: built (2026-11-19), steps A0 to A3. Not built: the tier benchmark (A4).** Written from the assessment of the
existing Gemini integration and approved by the project owner. The plan is
[superpowers/plans/2026-11-19-ai-engine.md](superpowers/plans/2026-11-19-ai-engine.md). Results and limits are at the end.

## Why

Four builders (skill, agent, plugin, MCP server) will share one way of talking to a model. Today every feature calls
`generate_with_retry(provider, Schema, prompt, system)` and gets the one model in `.env`. That works and is verified
live with Gemini, but it has gaps the new builders would hit first:

| Gap in the source today | Effect |
|---|---|
| One model for the whole process | No cheaper model for extraction, no stronger one for code |
| `response.usage` is dropped; only calls are counted | Cost is invisible, and quota use is under-reported |
| SDK retries twice (hidden) and `generate_with_retry` twice more | Up to 6 HTTP calls for one failure, counted as 2 |
| SDK read timeout is 600 s | A hung call holds one of two job threads for 10 minutes |
| A 429 is final after the SDK's retries | No wait, no "try in N seconds" |
| A retry resends the identical prompt | An invalid answer is not told what was wrong |
| No capability declaration (decision D1 promised one) | Nothing warns that a model is a poor fit |
| No Anthropic adapter (only a mocked smoke script) | Adding Claude later would mean new code in every builder |

## Goals

- Gemini stays the default provider and model. With no new setting, every call goes to the same model with the same
  prompt as before.
- A builder says **what kind of task** it is doing; configuration says which model does it. Adding OpenAI or Anthropic
  later changes configuration, not builders.
- Fewer wasted calls, every real attempt counted, tokens recorded, bounded waits.
- Code stays the judge: nothing here asks a model whether its own answer is good.

## Non-goals (not in this slice)

Temperature or seed control, a Settings page, a "test the key" button, fixing `.env` edits needing a restart (the first
`load_dotenv` wins), session-level budgets across jobs, the tier benchmark (A4: it spends quota and needs the new
builders' sample requirements first), and any new Python library (`anthropic` is already pinned).
(Later: the Settings page, the "test the key" button and the `.env` re-read were built in slice X: [settings.md](settings.md).)

## Design

```
builders --task hint--> AIService
                        1 route:   task -> tier -> profile (provider, model, timeout, limits)
                        2 guard:   preflight size estimate, per-run call budget
                        3 call:    one HTTP attempt, no hidden retries (SDK max_retries = 0)
                        4 policy:  classify the error; backoff with jitter; honour Retry-After;
                                   tell the model what was invalid, once; escalate only when asked
                        5 record:  one usage row per attempt (tokens, latency, status), never prompt text
providers/ openai_compat (Gemini, OpenAI, Groq, ...) | anthropic (new) | MockProvider (tests)
```

`AIService` also presents itself as an `LLMProvider` (`name`, `model`, `generate_structured`), so builders keep their
`provider` parameter and tests keep using `MockProvider`. A bare provider is wrapped on the fly with no waiting, so
today's tests behave exactly as before.

### Tasks and tiers

Tiers are named by the kind of work, never by a model. The mapping lives in code; the models live in the environment.

| Task | Tier | Used by |
|---|---|---|
| `extract`, `select` | `fast` | requirement extraction, task intake, rule selection |
| `design`, `suggest` | `design` | skill drafts, suggest review and ideas |
| `code` | `code` | helper scripts (later: MCP tool bodies, hook scripts) |
| `act` | `actor` | `eval` replies (a model standing in for an agent) |
| `conduct` | `code` | the runner (slice AS, [runner.md](runner.md)): one structured action at a time on a real folder, each judged by code first |

### Settings

Existing: `LLM_PROVIDER`, `LLM_MODEL`, the key variables. New, all optional (a tier that is not set uses the default):

```
LLM_<TIER>_PROVIDER, LLM_<TIER>_MODEL        TIER = FAST, DESIGN, CODE, ACTOR
LLM_ESCALATION_PROVIDER, LLM_ESCALATION_MODEL   used only after the checks failed twice (never otherwise)
LLM_TIMEOUT_S (default 90; the code tier defaults to 180 only when this is not set, and an explicit value applies to
              every tier), LLM_<TIER>_TIMEOUT_S
LLM_<TIER>_MAX_OUTPUT_TOKENS (default: none), LLM_MAX_INPUT_TOKENS (default: none)
LLM_MAX_CALLS         HTTP attempts allowed per run (default: none)
LLM_FALLBACKS         "provider:model,provider:model": other models, asked in order when the first cannot answer
SKILLFORGE_LLM_CACHE  1 turns the response cache on (default: off)
```

A tier that names another provider needs that provider's key variable. A mistake (missing key, `LLM_CODE_MODEL` with a
different provider but no model, a number that is not a number) fails at start-up and names the variable. It never
falls back silently to the default model.

### Error policy (code, in `ai/policy.py`)

| Kind | Attempts | Wait |
|---|---|---|
| overloaded (5xx), timeout, connection | 3 | 1.5 s, then 3 s, plus up to 25 % jitter |
| rate_limit (429) | 3 | `Retry-After`, or "retry in N s" in the message, or backoff; stop if the wait is over 30 s |
| invalid_output | 2 | none; the second prompt ends with what was wrong (at most 600 characters) |
| other, marked retryable | 2 | backoff |
| auth, model_missing, bad_request, quota, refused, too_long, input_too_large, budget | 1 | stop |

An explicit `attempts=` from a caller (suggest passes 2) is a hard cap. A length cut-off (`too_long`) is no longer
retried with the same prompt: it would fail the same way.

**`input_too_large`** is a *model* saying the request is too big for it: HTTP 413 (Groq says so for a prompt over its tokens-per-minute limit, Anthropic
for a request over its size limit) or OpenAI's `context_length_exceeded`. It is not `too_long`, which is about the *answer* being cut off or this engine's
own input limit (`LLM_MAX_INPUT_TOKENS`). It is raised at once and is **not** handed to a backup model: the remedy is to send less, and only the caller
can do that (the guide does, see [how-it-works.md](how-it-works.md)). When the first model failed for another reason and a backup then refuses the size,
the final "No model could answer" error still carries this kind, so the caller can tell. Found by a real run: Gemini answered 503, the backup answered 413,
and the error had been plain `other`, which says nothing a caller can act on.

**Groq's `json_validate_failed`** (HTTP 400: the model's own JSON did not match the schema) is `invalid_output`, not `bad_request`. It carries what the model wrote
(`failed_generation`, capped at 600 characters) as the detail, so it is asked again once with that as feedback, and can be handed to a backup model. Found by the
same real run: `openai/gpt-oss-120b` wrote one part of the guide and stopped, and the engine gave up at once because the error had been classed a plain bad request.

### Usage

One row per HTTP attempt in a new table `model_calls` (migration 0002): session, job, task, tier, provider, model,
attempt, status, error kind, input and output tokens (null when the provider gives none), latency. Prompt and reply
text are never stored. The session payload gains a `usage` summary and the result page shows it ("Model use while
building: 4 attempts at the model · 1,734 tokens in and 1,515 out · gemini-3.5-flash-lite."). Tokens are the provider's
numbers, never an estimate. A builder session records rows only when its model is an `AIService`; a bare provider is used as it is.

### Escalation

If `LLM_ESCALATION_MODEL` is set and the skill design still fails structural checks after its one repair, the design
is asked once more on that model and kept only if it scores better. Nothing is escalated by default, and a model's own
confidence never triggers it.

### Fallbacks: several providers working together

`LLM_FALLBACKS=groq:<model>,openai:<model>` lists other models, in order. When the first model cannot answer for a reason that
is not the request's fault, the next one is asked. Those reasons are a rate limit, no quota, overloaded, a timeout, no
connection, and answers that keep failing the format (after one retry that tells the model what was wrong). A bad key, a bad
request, a missing model or a refusal **never** hands over: another model would not help, and the mistake should show.

- With a backup waiting, a rate-limited model hands over at once instead of waiting, and other failures get one retry instead of two.
  The last model in the chain still waits for a rate limit (up to 30 s), as before.
- Every attempt is a usage row with the model that made it (tier `fallback`), so the result page lists each model that took part.
- Any provider works, free or paid: Gemini, Groq, OpenAI, Anthropic, OpenRouter, Mistral, or an OpenAI-compatible endpoint. Only the
  first colon separates the provider from the model, so a model name may contain slashes.
- A broken entry (no colon, an unknown provider, a missing key) stops start-up and names the entry. A copy of the main model is ignored.
- `skillforge models` lists what is set up and the keys nothing uses (with the line to add); `--test` makes one tiny call to each
  distinct model and reports its time, tokens, or why it failed (in one plain sentence, see "When the models have a bad day"), and prints a note that a pass proves little; `POST /api/provider/check` makes the same calls for the web app, without the note.
- The escalation model (a stronger model asked once for a failing design) does not use the fallbacks.

### When the models have a bad day (slice CP)

A closing evaluation found that a person could be left stuck or confused when the models failed. Four fixes, all pinned by `tests/test_model_bad_day.py` and `tests/test_docs_cp_models.py`.

**1. "Run it again" is offered when waiting can help.** When every model failed, the error keeps the LAST model's `kind` (so the guide can still tell "too big" from the rest). The old
rule looked at that kind alone: Gemini overloaded, then the backup (Groq) answering 400 for a retired model name, left `bad_request`, and the Retry button was hidden although waiting
would have helped the main model. Now the error also carries `busy_before`: an EARLIER model failed only for now. Temporary kinds: `rate_limit`, `quota`, `overloaded`, `timeout`, `connection`
(`TEMPORARY_KINDS` in `providers/base.py`). `waiting_helps` is true for either. The three places that decide "run it again" for a failed run (a test run, a behaviour scan, a Task Plan run)
ask one function, `can_try_again` in `builder/evals.py`: true when `waiting_helps`, or when the kind is not in `NOT_RETRYABLE`. The message then ends with this sentence (`busy_note` in `ai/service.py`), naming the busy model:

> gemini/m1 could not answer only for now (busy, limited or out of quota), so waiting a little and trying again can help. The other problem named above is separate and needs its own fix.

What did not change: a bad key, a bad request, a missing model, a refusal or a too-big request of the FIRST model is raised at once and never handed to a backup. A model whose answers
kept failing the format (`invalid_output`) was not busy, so it does not open Retry. A build session and a suggestion run have always offered "try again" for any model error, and still do.

**2. One plain sentence per kind; the provider's own words are never shown.** What a provider writes in its error can hold an organization id or a billing link, and is not written for the
person reading it. Our code now writes the sentence (`plain_sentence` in `providers/_errors.py`): what happened, whether waiting helps, what to do. Only four things of the provider are used: its
name, the model name from our own settings, the HTTP code, and a wait time read as a NUMBER. The sentences for `groq`, the model `llama-x` and the key `GROQ_API_KEY`:

```
The API key was rejected (HTTP 401). Trying again will not help. Check GROQ_API_KEY in .env.
The API key is not allowed to make this request (HTTP 403). Trying again will not help. Check GROQ_API_KEY in .env.
The API key was rejected (HTTP 400). Trying again will not help. Check GROQ_API_KEY in .env.
The model 'llama-x' is not available to this key (HTTP 404). Trying again will not help. Check LLM_MODEL in .env. A model may be retired even while the provider still lists it.
The groq API did not accept this request (HTTP 400). Trying again with the same request will not help. A retired model name, or a model that cannot give structured answers, is the usual cause. Check LLM_MODEL in .env.
The groq API says there were too many requests (HTTP 429). Waiting a little and trying again usually helps. It asked for a wait of about 7 seconds.
The groq API says the quota or credit for this key is used up (HTTP 429). Wait until it resets, or add credit, then try again.
The groq API is busy or having trouble on its side (HTTP 503). Waiting a little and trying again usually helps.
The groq API did not answer in time. Waiting a little and trying again can help.
Could not reach the groq API. Check the network and proxy settings, then try again (a short wait often helps).
The request is too big for this model (HTTP 413). Trying again with the same request will not help; a smaller request is needed.
The model's JSON did not match the schema (HTTP 400), so its answer could not be used. Asking again can help.
The model's answer was cut off (too long). Trying again with the same request will not help.
The groq API answered with an error (HTTP 418). Trying again will not help.
```

Both adapters (`openai_compat.py`, `anthropic_native.py`) use it, so every place that shows `str(error)` to a person (a failed run, the guide, a plan, `skillforge models --test`, the `detail` that
`POST /api/provider/check` returns) shows these words. A person on a hosted server has no `.env`: `builder/model_access.py` still rewrites "Check ... in .env." into "Check your key under Settings, My model.". The key is still
removed from every error by the redaction below. What the model itself wrote in a bad answer is kept only in `detail`, which goes back to the model and is never shown.

**3. An expired or invalid key that a provider calls a 400.** Google's OpenAI-compatible endpoint answers a key that is expired or not valid with HTTP 400, which was `bad_request` and told a
person to retry. `says_the_key_is_bad` reads the first 300 characters of what the provider said (the SDK leaves a JSON list in the body, not in the message, so the body is read too) and
calls it `auth` only for these words, with any case: an API key (also written api_key or api-key) followed by not valid, invalid or expired, with an optional is or was before them
(`API key not valid`, `API key expired`, `API key is invalid`, `API key was expired`, `API_KEY_INVALID`), or invalid, incorrect or expired followed by API key (`Invalid API key`,
`Incorrect API key`, `Expired API key`), or the code `invalid_api_key` or `api_key_invalid` on the error itself. Any other 400 stays `bad_request`.

**4. "Test my models" is a small proof.** `skillforge models --test` prints, under its "Checks" line (and the Settings page prints the same sentence under its "Test my models" button):

> One tiny question passing does not prove a real-size job will: long requests and many calls in a row can still hit a rate limit or a size limit.

**Limits.** The provider's own reason is never shown to a person or to the web, and it is not logged or stored. One place prints it: `models --test` prints it on your own terminal, under the failed row as
`the provider said: ...` (`--json` carries it as `provider_reason`), as one line with keys removed and at most 300 characters (`providers/_errors.py::provider_reason`, asked for only by `cli.py`; a test reads the code
and fails if any other file asks). The Settings page's "Test my models" and the build routes never carry it, so there a bare "HTTP 400" is what is left, and the provider's own dashboard says more. The hint for a missing model or a bad request names `LLM_FALLBACKS` when the failing model is a backup and `LLM_MODEL` otherwise (`ai/service.py`, `_hint_for`, which a build and each row of `models --test` both use; a model chosen for one kind of work, or the stronger model, is also sent to `LLM_MODEL`, which is not its setting); the message names which model failed. A model's
refusal still shows the model's own words ("The model refused the request: ..."): they are the model's answer, not a provider's error. The bad-key words were tested against answers shaped like
Google's, made by a mocked server, not against a real expired key (no real calls are made). `backend/scripts/hello_structured.py`, a hand-run smoke script, keeps its own older messages.
The Settings page shows its own line per kind (`frontend/src/lib/settings.ts`) and prints the sentence above (`TEST_NOTE`, the same file; a test keeps the two copies word for word the same).

### Secrets

A provider's own error text is no longer shown or stored (the section above), but every error still passes through a redaction step that removes the exact key
values the providers hold and common key shapes, as a safety net. The service never reads `.env`; it is given an environment mapping
(like `provider_from_env(env)`), so the test fixture that blocks the real `.env` keeps working.

### Response cache (opt-in)

Off unless `SKILLFORGE_LLM_CACHE=1`. Keyed by a hash of provider, model, schema, system and prompt; stores only answers
that already passed schema validation; never used for `act` (a test must be able to ask twice); entries expire after 7
days, at most 500 are kept. Files are written under the per-user data folder (`llm-cache/`, next to the graph cache,
outside OneDrive), not the database, because the command line never opens the database. **A cache hit returns the same
answer, so a "retry" with the same prompt does not get a fresh sample**; that is why it is off by default. A call that
truly needs a new sample passes `fresh=True` (`AIService.generate`, `generate_with_retry`): it never reads the cache, and
its new answer replaces the stored one. Only the second reading of a refused kind uses it ([kind-guess.md](kind-guess.md)).

## Decisions

Approved by the owner: a thin layer in front of the providers (not a rewrite, not a gateway library); the tier names and
`LLM_<TIER>_…` variables above; SDK retries off in favour of one policy, and a 90 s timeout in place of 600 s; a usage
table that stores counts and timings only; the cache; the Anthropic adapter. Calls of mine, open to change: Anthropic is
asked with `messages.create` and a JSON schema in `output_config.format`, validated by our code, with none of the beta flags
from the smoke script (the SDK's `messages.parse` validates inside the call, so a refusal, which has no content, would have
looked like invalid output); the cache is a file cache, not a database table; the per-run call budget is per `AIService`
instance (one job), not per session; a cache hit is a usage row with status `cache` and attempt 0, and is not a call.

## Results (2026-11-19)

- **Backend:** 802 tests run, 800 passed, 2 skipped (755 at the first AI-engine commit, before fallbacks and the hosted version) (the ones that need a Linux Docker or symlinks, as before), up from 626;
  about 175 are new. Every old test passes unchanged except two edits to old tests that were expected: the
  "Supported providers" message now lists `anthropic`, and the migration test's list of tables now includes `model_calls`.
- **Web UI:** typecheck clean, 57 unit tests (7 new across this and the hosted slice). The real-browser suite (`npm run e2e`) was not run
  for the first AI-engine commit; it was run after the hosted work and passed 39 of 39.
- **Live, Gemini (`gemini-3.5-flash-lite`), through the new service:**
  - one tiny call: 1 attempt, 10 tokens in and 25 out, 1.3 s, routed as `fast`;
  - two real builder conversations in a scratch data folder (your library and database untouched). The first stopped
    after 3 rounds with "requirements still incomplete (4/6)": the model gave a supporting quote for `outputs` that was not
    word for word in the person's text, so the checklist (correctly) did not count it. The second finished: `count-todos`,
    30 checks passed, 0 failed, 4 not run, 4 attempts, 0 errors, 1,734 tokens in and 1,515 out, 7.9 s. In both, the usage rows
    added up exactly to the session totals. Two runs say little about how often the model leaves a slot unanswered;
  - a second real provider, Groq, through the same service: structured calls worked on its gpt-oss models (with tokens), two other
    Groq models were refused with a `bad_request` that the adapter classified and did not retry (one does not accept JSON-schema
    output), a made-up key came back as `auth` without the key in the message, a made-up model as `model_missing`, and with the
    fast tier set to Groq and the rest on Gemini, one task went to each and each got its own usage row.

## Gemini and Groq together (measured 2026-11-19)

The owner's setup: Gemini (`gemini-3.5-flash-lite`) as the main model, Groq (`openai/gpt-oss-120b`) as the backup.

- **The real configuration passes `skillforge models --test`:** Gemini answered in 1.4 s, Groq in 0.6 s, and the OpenAI key that is set
  but unused was reported with the line to add it.
- **A real failover worked:** with the fast tier forced to time out on Gemini (two attempts), Groq answered on the third attempt, and
  each attempt is its own usage row.
- **Extraction (the step that fills the six-item checklist from a complete description), 5 descriptions, 2 runs each:**

  | | complete | slots verified per run | mean time | mean tokens | errors |
  |---|---|---|---|---|---|
  | Gemini flash-lite | 10 of 10 | 6.0 of 6 | 4.4 s | 604 | 0 |
  | Groq gpt-oss-120b | 4 of 10 | 5.8 of 6 | 3.0 s | 2,301 | 5 |

  Every one of Groq's five errors was a **rate limit**, not a bad answer: its free tier allows 8,000 tokens a minute on that model,
  and a reasoning model spends about 2,300 tokens on one extraction. When it answered, it was faster and nearly as complete. So Groq
  is a good **backup**, and Gemini stays the main model; moving the fast tier to Groq would not help on this evidence. This is a small
  sample (one task, one prompt style, one day) and says nothing about design or code quality.
- The same cap could refuse a single request that is larger than 8,000 tokens (a long design prompt). That was **not tried**; a refusal
  like that would come back as a `bad_request` or a rate limit, and the chain would then report both models' errors.

## Limits and what is not verified

- **Never run against the real service:** the Anthropic adapter (mock only: there is no key), escalation with a real stronger
  model, the response cache against a real model, and a real 429 (the wait handling is tested with a mocked server).
- **Behaviour changes** (all approved, all tested): the SDK's hidden retries are off, so each failure is retried by our policy
  and every attempt is counted; the call timeout is 90 s instead of 600 s; a length cut-off is no longer retried with the same
  prompt; connection errors and timeouts are now retried by us (the SDK did it before, invisibly).
- **Escalation covers the skill design only.** Scripts, evaluation repairs and the other call sites do not escalate yet.
- **Which model answered (slice BX).** Provenance used to record the model that was asked FIRST, so a skill written by a backup after the first model was rate
  limited still said it was made by the first. `AIService` now remembers who really answered: `answered_by` (every model that gave an answer, in the order of its first
  answer, each once) and `last_answered_by`. A failed call and an answer taken from the cache name nobody. A skill's or an agent's provenance, a guide's and a suggestion
  list's `provider`/`model`, and the README's "made by" line use `last_answered_by`; a Task Plan's `model` shows all of them (`groq/g1 (also: gemini/m1)`). A provider that does
  not track this (a test double, a plain adapter) is named as before, by `ai/answered.py`. A suggestion list makes two calls (a review and then ideas), so when more than one
  model answered, its notes say so ("More than one model answered this run: groq/g1 (also: gemini/m1). The model named in the result is the one that answered last."; found by
  the review of slice BX). What is still true: a skill names the model that gave the LAST answer before it was put together (normally its design), so an earlier call of the same
  build (reading the requirement) may have been answered by another model; the usage table has every attempt, but only for builder sessions; the command line does not write usage
  anywhere (it has no database).
- **With the answer cache on (`SKILLFORGE_LLM_CACHE=1`, off by default) the model named can be wrong** (found while building slice BX and by its review, not fixed). The cache is keyed
  by the model asked first, even when a backup model wrote the answer, and it stores no author. So: (a) a later run that asks the first model for the same thing gets the backup's
  answer, named as the first model's; (b) a live fallback answer followed by a cache hit in one run names the fallback for a draft that came from the cache; (c) with no live answer at
  all, the model named is the default profile's, not the model of the tier that was asked. The fix would be to store the answering model in the cache entry.
- **The call budget is per run (one job), not per session.**
- **Not fixed here, found in the assessment:** an edit to `.env` is not noticed by a running server (the first `load_dotenv`
  wins), "configured" in the status panel does not prove the key works, and `.env` sits in a OneDrive-synced folder (a real
  user environment variable would avoid that; it wins over the file).
- **The tier benchmark (A4) is not built.** Which tasks need a stronger model than Flash-Lite is still a guess: it needs sample
  requirements for the agent builder, and it spends quota, so it waits for them.
- **The cache stores model answers on disk** (under the per-user data folder, outside OneDrive). They come from what the
  person typed, so the folder is as private as the account.

## Left for the builder

The exact wording of redaction patterns, the file layout of the cache, and the wording of the usage line in the UI.
