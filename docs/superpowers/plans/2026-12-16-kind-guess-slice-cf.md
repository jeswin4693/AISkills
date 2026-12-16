# The Guess of the Kind (Slice CF) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A clear skill description is no longer refused because a weak reading took it for a prompt: the extraction prompt says how to choose when unsure, and a refusal needs two readings that agree.

**Architecture:** `build/requirements.py::EXTRACT_SYSTEM` gets a kind rule (skill unless the words clearly say another kind). `build/pipeline.py::understand_round` reads once; when the builder is skill-only and the reading's kind is not "skill" it reads a second time, uses the second reading when that says skill (with a note), and refuses only when both say another kind. Nothing else changes (states, API, page, command line).

**Tech Stack:** Python 3.13, pydantic, pytest with `MockProvider` (one reply per call, in order).

**Spec:** [docs/superpowers/specs/2026-12-16-kind-guess-design.md](../specs/2026-12-16-kind-guess-design.md)

## Global Constraints

- Tests are offline (`MockProvider`) and safe in parallel (`-n 6`). Never add `-q` (pyproject has it). Run pytest from `backend/` with `C:\dev\venvs\aiskills\Scripts\python.exe`.
- Every model call names its task: the second reading goes through `extract_spec` (`Task.EXTRACT`), never a provider directly.
- `Round.calls` is the SUM of all readings, so the usage rows, `LLM_MAX_CALLS` and the web session's `model_calls` count both.
- A skill-only builder that reads "skill" the first time makes exactly ONE call. The agent builder (`skill_only=False`) never makes a second call.
- Each reading is verified like every reading (`verify_extraction`, `keep_verified`, `settle_none_answers`); the second reading REPLACES the first as a whole, nothing is merged.
- The refusal text keeps "This looks like a {kind}, not a skill." (command line, web page and four existing tests read it).
- No new library. No change to the stored session, the API or the web page.

## Review Focus

1. A refusal on a LATER round (round 2 or 3, with labelled answers in the words): the second reading runs there too, on all the words, and a first reading that said skill never costs a second call.
2. The two readings differ in what they back (the second backs fewer items): the round's result is the second reading's, whole, and `keep_verified` still carries earlier rounds' items.
3. Both readings say another kind, but not the same one (prompt, then tool): refused, and the message names the first reading's kind.
4. The model fails or answers badly on the second call (`ProviderError`, a reply that does not parse): the error is raised as for any call, and it is never turned into "skill" or hidden.
5. The call count: a refused request costs 2, a request that reads as a skill costs 1, an overruled first reading costs 2 and builds on.

## Task 1: the prompt says how to choose

**Files:** Modify `backend/skillforge/build/requirements.py` (`EXTRACT_SYSTEM`); Test `backend/tests/test_kind_reread.py` (new).

**Interfaces:** Produces: `EXTRACT_SYSTEM` whose kind line contains the three phrases below (the test pins them).

- [ ] **Step 1: RED tests** `test_the_kind_rule_says_to_choose_skill_when_unsure`, `test_the_kind_rule_names_what_each_other_kind_looks_like`, `test_the_kind_rule_does_not_ask_for_reuse_to_be_stated` (the old "no reuse" wording is gone: a skill description rarely says anything about reuse). Assert phrases: `unless the words clearly`, `a function with a strict schema`, `owns a loop`, and `not` + `reuse`.
- [ ] **Step 2: run, see them fail.**
- [ ] **Step 3: the kind line** in `EXTRACT_SYSTEM`: *"kind: choose skill (reusable instructions an AI agent follows, with inputs and outputs it defines), unless the words clearly say another kind: a prompt (one piece of text for one occasion, nothing for the agent to define), a tool (a function with a strict schema and no judgment) or an agent (owns a loop and a goal). A description of work to do is a skill even when it never says the work will be repeated."*
- [ ] **Step 4: run, see them pass; commit.**

## Task 2: a refusal needs two readings that agree

**Files:** Modify `backend/skillforge/build/pipeline.py` (`understand_round`); Test `backend/tests/test_kind_reread.py`; Update `backend/tests/test_skill_requirements.py`, `test_skill_build.py`, `test_builder.py`, `test_agent_build.py` where they assume one call.

**Interfaces:** Consumes: `extract_spec(provider, words, round_no, system) -> (spec, notes, calls)`, `keep_verified`, `settle_none_answers`, `check_completeness(spec, skill_only=...)`. Produces: `understand_round(...)` with the same signature and `Round`; `Round.calls` is the sum.

- [ ] **Step 1: RED tests** (each builds `MockProvider([...extractions...])`, with the extractions of `tests/test_agent_build.py`'s helpers):
  - `test_a_first_reading_of_skill_makes_one_call` (calls == 1, the second reply is never used).
  - `test_a_prompt_reading_overruled_by_a_skill_reading_builds_on` (state is `questions` or `complete`, calls == 2, a note says the first reading took it for a prompt and the second for a skill, the spec is the second reading's).
  - `test_two_readings_that_both_say_another_kind_refuse` (state `blocked`, message holds "looks like a prompt, not a skill", calls == 2).
  - `test_two_readings_that_say_different_other_kinds_refuse_naming_the_first` (prompt then tool: "looks like a prompt").
  - `test_the_agent_builder_never_reads_twice` (`skill_only=False`, an agent reading, calls == 1, state not blocked).
  - `test_the_second_reading_replaces_the_first_as_a_whole` (the first reading backed `goal` with a quote; the second backs only `inputs`; the spec has no goal from the first).
  - `test_the_second_reading_is_verified_like_every_reading` (a quote that is not the person's words counts as not answered, in the second reading too).
  - `test_a_failing_second_call_raises_and_is_not_hidden` (a provider that raises on call 2: the error reaches the caller).
  - `test_a_refusal_in_round_two_reads_again` (words with a labelled answer, the first reading says tool, the second skill).
- [ ] **Step 2: run, see them fail** (the whole file errors or fails on call counts).
- [ ] **Step 3: implement** in `understand_round`: a local `read()` doing `extract_spec` + `keep_verified` + `settle_none_answers` (the round's existing three steps) and returning `(spec, notes, used)`; call it once; if `skill_only and spec.kind != "skill"`, call it again, add the first reading's `used` to the total, and when the second reading's kind is "skill" use it and add the overrule note (prefixed `round N:`), else keep the first reading for the message. `check_completeness` then judges the chosen reading as before.
- [ ] **Step 4: update the four existing tests** that put ONE reply in a `MockProvider` for a refusal: they now need two (the refusal is the same, the call count is 2).
- [ ] **Step 5: run the build and builder test files (`-n 6`), see them pass; commit.**

## Task 3: measure, docs, breaks

- [ ] **Step 1: the same measurement as the design's table, after:** Gemini through `w3_measure.py after` (12 + 6 + 3 + 3 + 3) and Groq alone through `w3_groq.py` extended to the three other kinds. Record the counts in `docs/kind-guess.md`, honestly, including any false refusal that is left.
- [ ] **Step 2: deliberate breaks** (the design lists them), each run against the new test file and the neighbours; every survivor is a missing test or an equivalent mutant (removed, not tested).
- [ ] **Step 3: docs:** `docs/kind-guess.md` (new: what, why, measurements, limits, how to see it), `docs/build.md` (the sentence about the refusal), `docs/roadmap.md` (D2 row and "Next"), `docs/superpowers/plans/2026-12-14-limits-audit.md` (item 7 status: the W3 half), `README.md` if it states the refusal, the second walk's W3 row (now "fixed in slice CF").
- [ ] **Step 4: a fresh independent review** (opus) with the Review Focus above; one fix pass, test-first.
- [ ] **Step 5: the gates:** `python scripts\gates.py --quick` after the fix pass, then `python scripts\gates.py --live` before any push (the owner pushes only on their say; for this slice the standing rule is "push when told").

## Result

Built 2026-12-16 on `main`, test-first. Doc: [kind-guess.md](../../kind-guess.md).

**Commits:** the design and plan (`48634a7`), task 1 the prompt (`594b200`), task 2 the second reading (`38d2f00`), the overrule note made to stand alone (`4f8ad56`), the docs (`66f4474`), the review's fix pass (`65f8e68`) and its limits (`4f5c6b1`).

**Measured with the real models first.** The default model (Gemini) was right every time (0 of 18 clear skills refused, 9 of 9 non-skills refused with the right kind); the backup model (Groq) refused 5 of 18 clear skills as "a prompt". After: Groq 0 of 18 refused, 9 of 9 non-skills refused; Gemini 0 refused of the 22 skill runs that answered, 6 of 6 non-skill answers refused (7 runs ended in a Gemini error, the one printed was `rate_limit`). The second reading never had to overrule in a real run.

**Checks:** 17 tests in `test_kind_reread.py` and 1 in `test_ai_cache.py` (the first batch of each RED before the code); 26 deliberate breaks (19 on the first build, 7 on the review's fix pass), all caught, none survived. Gates on the code commit `4f5c6b1`: web type check passed, web tests 1,082, backend 9,643 passed / 48 skipped. **The browser, Linux git and live gates did not run on this commit** (the owner asked to push after the backend gate; the run was stopped at that point).

**Rulings:**
- Work stays on `main` (the owner's standing rule), no branch.
- "Warn, never block" was dropped after the measurement: it would have lost 9 of 9 correct refusals. The approved approach is the prompt plus two readings that agree.
- The overrule note was reworded to stand alone: the first wording said "check the requirement below", which was false because notes are not shown next to the requirement.
- The second reading is a `fresh` call (a new flag in `AIService.generate`, `generate_with_retry` and `extract_spec`) instead of a changed prompt, so it asks the same question and only the cache is skipped.
- A refusal now ends with "Two readings of your words agreed."

**Review (fresh reader, opus): no Critical, 1 Important (fixed: the cache made the second reading a copy of the first), 4 Minor.** Fixed: the refusal left no trace of the second reading. Deferred minors: (1) at the `LLM_MAX_CALLS` budget edge the person sees the budget message, not the refusal (said in the doc); (2) on the web page the note may be visible only in `report.md` when no questions are asked (said in the doc); (3) "work that takes inputs and gives outputs is a skill" also describes a tool (measured: tools are still refused; wording left as it is).

**Not built:** a "build it as a skill anyway" choice and the note on the approval card.
