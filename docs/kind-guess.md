# The guess of the kind (slice CF)

Slice CF, 2026-12-16: the skill builder no longer refuses a clear skill description because a weak reading took it for a prompt. It is the W3 half of audit item 7 ([the audit](superpowers/plans/2026-12-14-limits-audit.md); design [kind-guess-design](superpowers/specs/2026-12-16-kind-guess-design.md); plan [2026-12-16-kind-guess-slice-cf](superpowers/plans/2026-12-16-kind-guess-slice-cf.md)). Code: `build/requirements.py` (`EXTRACT_SYSTEM`) and `build/pipeline.py` (`understand_round`); tests: `tests/test_kind_reread.py`.

## What the builder does with the kind

When the skill builder reads your words, the model also says what kind of thing you want: prompt, skill, tool or agent. If it is not "skill", the build is refused ("This looks like a prompt, not a skill. ... Rephrase it as a skill."). The agent builder turns this refusal off, because you chose what to build there.

This guess is a model's opinion, and it is the one place where such an opinion stops a build; every other check (the six items, the quotes, completeness) is judged by code.

## What was wrong (measured, real models, one call per run)

The second walk saw a clear skill refused as "a prompt" in about 1 run of 4 and left it ("a design change"). Measured before the change:

| Model | Description | Refused |
|---|---|---|
| Gemini `gemini-3.5-flash-lite` (the default) | the walk's skill, 12 runs; a clear skill, 6 runs | **0 of 18** |
| Gemini | a prompt-like, a tool-like, an agent-like description, 3 runs each | **9 of 9, each with the right kind** |
| Groq `openai/gpt-oss-120b` (the backup, asked alone) | the walk's skill, 12 runs; a clear skill, 6 runs | **5 of 18**, every time as "a prompt" |

The backup model answers whenever Gemini is overloaded (the walk had 12 Gemini errors), and it read "prompt (one-off text, no reuse)" as fitting a skill description that says nothing about reuse. That is the "1 in 4". The guess of the default model was right in every run.

## What changed

1. **The prompt says how to choose.** The extraction prompt's kind rule is now: choose **skill** unless the words clearly say another kind (a prompt is one piece of text for one occasion, with nothing for an agent to define; a tool is a function with a strict schema and no judgment; an agent owns a loop and a goal), and work that takes inputs and gives outputs is a skill even when it never says it will be repeated.
2. **A refusal needs two readings that agree.** If the first reading says "not a skill", the words are read once more. A second reading of "skill" overrules the first, the build goes on, and a note says so: *the first reading took this for a prompt; a second reading took it for a skill, so it is built as a skill.* Two readings of another kind refuse, as before, naming the first reading's kind. The second reading replaces the first as a whole (nothing is merged) and is verified like every reading (quotes, items kept from earlier rounds, the plain "none" answer). Only a refusal pays for the second call; a request that reads as a skill the first time makes one call, and the agent builder never reads twice.

## After (the same descriptions, the same entry `understand_round`, one model at a time and no fallback)

| Model | Description | Result |
|---|---|---|
| Groq | the walk's skill, 12 runs; a clear skill, 6 runs | **0 of 18 refused** (before: 5 of 18) |
| Groq | prompt-like, tool-like, agent-like, 3 runs each | **9 of 9 refused, each with the right kind** |
| Gemini | the walk's skill, 12 runs | **0 refused** |
| Gemini | the clear skill, 14 runs | **0 refused**, 10 reached the questions, 4 ended in a Gemini error |
| Gemini | prompt-like, tool-like, agent-like, 3 runs each | **6 of 6 that answered were refused with the right kind**, 3 ended in a Gemini error |

The Gemini errors: the one error printed in the second probe was `rate_limit` (too many calls in a short time: the two probes ran side by side); the other six, in the first probe, did not print their kind. None is a refusal and none is counted as a pass.

**What this does and does not show.** In these runs the second reading never had to overrule anything: the first reading already said "skill" in all 40 clear-skill runs that got an answer (18 on Groq, 22 on Gemini), so the prompt change did the work. The second reading is a safety net that only the offline tests (`MockProvider`, 17 tests in `test_kind_reread.py` and 1 in `test_ai_cache.py`, 26 deliberate breaks of the code, all caught) exercise; no real model has been seen to need it yet. A refusal is now two readings (the numbers of calls in the runs, 3 to 5, include the retries the providers made after transient errors).

## Limits (stated, not hidden)

- It is still a model's opinion that can block. Two readings by the same model are not independent, so a clear skill can still be refused; the measurement says 0 of 40, not "never": with about 20 runs per model, a real rate of a few percent would often show no refusal at all.
- A request that is a prompt, a tool or an agent and was read twice as a skill is built as a skill. The note says the first reading differed, but **the person sees the note late**: on the command line the notes print after the build (and are in `report.md`), and on the web page they are in the "Why am I being asked?" fold, which shows only when questions are asked. If the build asks nothing, the web person may see the note only in `report.md`. The requirement itself is always shown before approval.
- A refusal now costs two model calls (and the time of the second) instead of one. The calls count against `LLM_MAX_CALLS`: when the budget ends exactly between the two readings, the person sees the budget message, not the refusal.
- **The second reading skips the response cache.** The opt-in cache (`SKILLFORGE_LLM_CACHE=1`) answers an identical request from a copy, so without care the second reading would only hand back the first answer and the safety net would do nothing (and a wrong refusal would stay stored for 7 days). The second reading is called `fresh`: it never reads the cache, and its new answer replaces the stored one. The first reading still uses the cache as before.
- A refusal says "Two readings of your words agreed." at its end, so the person can tell it was not one reading's guess.
- Deferred, not changed: the sentence "work that takes inputs and gives outputs is a skill" also describes a tool. The measurement shows a tool-like description is still refused (9 of 9 on Groq, 6 of 6 that answered on Gemini), so the wording stands until a real run shows otherwise.
- **Reviewed again in slice CG (2026-12-17) and kept as they are:** the late note (it needs a change to the page and the approval card, a slice of its own), the budget message when the budget ends between the two readings (a refusal needs two readings that agree, and only one exists), and the "inputs and outputs" sentence (a prompt change needs a measured run first, and the measurement above says the wording works).
- Not built: a choice for the person to build it as a skill anyway (command line, API and page), and the note on the approval card. Each is a slice of its own.
- The agent builder, the plugin builder and the stored sessions are unchanged.

## How to see it

- `python -m skillforge build "Write me a funny birthday message for my boss"` is refused as a prompt, after two readings.
- `python -m pytest tests/test_kind_reread.py tests/test_ai_cache.py` (the prompt wording, the call counts, the overrule note, the replaced reading, a failing second call, a later round, the second reading skipping the cache and replacing a stale refusal in it).
- The measurement scripts were throwaway (they are not in the repository): one call per run of `understand_round` on one provider with `LLM_FALLBACKS` empty, counting `state` and the kind read.
