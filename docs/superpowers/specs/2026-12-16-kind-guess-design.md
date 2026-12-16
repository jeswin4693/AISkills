# Slice CF: the guess of the kind (audit item 7, W3)

Design, 2026-12-16. Approved by the owner in conversation: first "Go ahead with the recommended approach" (warn, never block), then, after the measurements below changed the picture, "Go ahead with your updated recommendation" (the approach in this document). Written as a short design: a small change.

## Why

The skill builder reads a person's words with a model, and the model also guesses the **kind** of thing they want: prompt, skill, tool or agent. If the guess is not "skill", the whole build is refused ("This looks like a prompt, not a skill ...", `build/requirements.py::check_completeness`). It is the one place where a model's opinion stops a build; every other check is judged by code.

The second end-to-end walk ([record](../plans/2026-12-14-second-walk.md), W3) saw a clear skill description refused as "a prompt" in about 1 run of 4. It was left unfixed because "a kind that code decides from the words would be a design change". It was not measured, so nobody knew how often or why.

## What was measured (real models, one call per run, the pushed code at `7be7ac7`/`f0761d5`)

| Model | Description | Result |
|---|---|---|
| Gemini (default) | the walk's flaky skill ("Check a code diff against a project's rules text and say, rule by rule ..."), 12 runs | 0 refused |
| Gemini | a clear skill (meeting transcript to decisions and actions), 6 runs | 0 refused |
| Gemini | prompt-like, tool-like, agent-like, 3 runs each | **9 of 9 refused, each with the right kind** |
| Groq `openai/gpt-oss-120b` (the backup, alone, no fallback) | the flaky skill, 12 runs | **2 refused**, both read as "prompt" |
| Groq | the clear skill, 6 runs | **3 refused**, all read as "prompt" |

So: the default model's guess is right in 27 of 27 runs, and the backup model (which answers whenever Gemini is overloaded or down; the walk had 12 Gemini errors) refuses a clear skill in **5 of 18 runs (28%)**. That is the walk's "1 in 4". The cause is the model that happened to answer, and the extraction prompt's wording: "prompt (one-off text, no reuse)" is applied by a weaker model to a skill description that says nothing about reuse.

## Goals

1. A clear skill description is no longer refused because of a weak reading. Measured the same way, after, on both models.
2. A **refusal needs two readings that agree**. If the first reading says "not a skill" and a second reading says "skill", the build goes on and a note says the first reading was overruled.
3. The refusals that are right stay right (9 of 9 on Gemini). They cost one more model call each, and only they do.
4. The extraction prompt says how to choose when unsure: **skill**, unless the words clearly say a one-off text, a function with a strict schema, or an agent that owns a loop.

## Non-goals

- Code that decides the kind from keywords. It would be a new guess with the power to refuse, wrong in both directions.
- Removing the refusal, or making the guess only a warning. The measurement shows the refusal is right when the model that answers is the default one.
- A button or flag "build it as a skill anyway" (the person's override). It would need the API, the web page and the command line; stated, not built (see Approaches).
- The agent builder (it already turns the refusal off), the plugin builder, MCP: unchanged. No change to which model answers, to the fallback, or to the stored sessions.
- A new library, or any call that does not name its task (`Task.EXTRACT`).

## Anti-goals

- A wrong "skill" second reading silently builds a prompt as a skill. The note names the first reading's kind, and the requirement is still shown to the person for approval, which is the existing gate.
- A cheaper path that weakens the checks: **each reading is verified like every reading** (quotes, kept items, the none-answer rule). The second reading replaces the first as a whole; nothing is merged.
- Hiding that it is still a model's opinion. The docs say so.

## Constraints

- Tests are offline (`MockProvider` takes a list of replies, one per call). Models see the person's words only.
- The call count stays truthful: `Round.calls` is the sum, so the usage rows, `LLM_MAX_CALLS` and the web session's `model_calls` count both readings.
- The agent builder (`skill_only=False`) never reads twice. A skill description that reads as a skill the first time never costs a second call.

## Approaches considered

1. **Warn, never block** (first recommendation, dropped). The guess becomes a note. It never produces a dead end, and it removes code. But it throws away the 9 of 9 right refusals, and the problem is narrower than it looked: it comes from the backup model.
2. **Prompt only.** Cheap and aimed at the cause. But a weaker model can still misread, and one prompt change can never be shown to give zero.
3. **Two readings only.** A safety net in code. But two readings of the same words by the same model are correlated, and the cause stays.
4. **Let the person override** (a "build it as a skill anyway" choice on the command line and on the page). The person has the last word, so no dead end at all. But it touches the API, the web page and the browser suite: a slice of its own.
5. **Prompt plus two readings (chosen).** The prompt removes the cause at the source, the second reading catches what is left, both are small and both are measured. The override (4) is stated, not built.

## Design

- `EXTRACT_SYSTEM`'s kind line: choose **skill** unless the words clearly say another kind; each kind is described by what the person would say (a one-off text with no inputs and outputs to define; a function with a strict schema and no judgment; something that owns a loop and a goal). Tests pin the wording.
- `understand_round`: read once. If the builder is skill-only and the reading's kind is not "skill", read once more (a fresh `extract_spec`, then the same `keep_verified` and `settle_none_answers` steps). The second reading is used when it says skill (a note: `round N: the first reading took this for a prompt; a second reading took it for a skill, so it is built as one. Check the requirement below.`). When both say another kind the request is refused as before, with the first reading's kind named, after two calls.
- The message, the Round states, the web page, the API and the command line do not change.

## Limits to state, not hide

- It is still a model's opinion that can block. Two readings by the same model are not independent, so a clear skill can still be refused; the measurement below says how often, not "never".
- A request that is a prompt, a tool or an agent and was read twice as a skill is built as a skill. The note says the first reading differed.
- A refusal now costs two calls (about 8 seconds) instead of one.

## How it is shown (measured after the build)

The same descriptions, same models, same counts as the table above, reported in [kind-guess.md](../../kind-guess.md).

## Deliberate breaks planned (a break that is not caught is a missing test)

No second reading; a second reading even when the first said skill; a second reading in the agent builder; the second reading's spec thrown away (the first one kept); the calls not summed; the note missing; both non-skill readings that do not refuse; the first reading's kind lost from the message; each of the three new prompt phrases cut.
