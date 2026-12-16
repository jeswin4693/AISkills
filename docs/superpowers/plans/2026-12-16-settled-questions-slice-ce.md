# Settled Questions (Slice CE) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A blocking question that code can answer from graph facts it computed (where a named thing is, where a new test goes) is not asked: it is listed as "answered by the code" with the fact, and the person has nothing to approve.

**Architecture:** The model labels each question with a kind (`where_is_code`, `where_does_the_test_go`, `other`) and, for the first, the name it is about. A new `conductor/settle.py` judges the label against the mentions, the reach and the test files, and splits the questions into kept and settled. `make_plan` calls it after the reach is known and before sorting, so the blocking count, the answer boxes and the answers stored by position never see a settled question. A new `Reading.settled` list is rendered in the Markdown plan and on the web plan page.

**Tech Stack:** Python 3.13, pydantic (strict model schema, no defaults), pytest with `MockProvider`; web: Next.js, React, vitest/jsdom, Playwright against a mock server (`frontend/e2e/mock_server.py`).

**Spec:** [docs/superpowers/specs/2026-12-16-settled-questions-design.md](../specs/2026-12-16-settled-questions-design.md)

## Global Constraints

- What the model returns is a **strict schema, no defaults** (`conductor/models.py`): `kind` and `about` on `GapAsked` are required, and every test that builds a `GapAsked` gets both.
- Plan-side models are stored JSON: `Gap.kind = "other"`, `Gap.about = ""`, `Reading.settled = []` have defaults, so a plan stored before this slice still loads and shows.
- Models see only facts code computed: names, places and counts, never file contents. A settled fact is a sentence code builds from graph data (a path, a count, a line), never the model's words.
- Code settles only with **exactly one** candidate, only a question the model labelled, and only `source == "model"` questions. Zero or several candidates, a wrong label, an empty `about`, or an ambiguous mention: the question stays, exactly as today.
- `is_test_path` in `graph/files.py` is NOT changed (test counts, risk and coverage depend on it). `graph/` stays deterministic: no AI, no new git.
- No new library, no new model call, no change to how stored answers are kept (by position in `reading.gaps`).
- Tests are offline (`MockProvider`) and safe in parallel (`-n 6`). Never add `-q` (pyproject has it). Run pytest from `backend/` with `C:\dev\venvs\aiskills\Scripts\python.exe`.

## Review Focus

1. A label that does not fit (the model says `where_is_code` but `about` names nothing the graph resolved, or says `other`): the question stays and nothing is hidden.
2. An ambiguous name: a mention with `ambiguous=True` never settles a question, and two resolved mentions that match the same written name (a file and a symbol) settle nothing.
3. Test files: zero, or two, files that hold tests keep the question; `conftest.py`, `__init__.py` and anything in `fixtures`, `mocks`, `__mocks__`, `testing` folders do not count as holding tests (so `tests/__init__.py` plus one real test file is one).
4. A plan stored before this slice (no `settled`, no `kind`, no `about`) still loads, renders and counts its blocking questions as before; a plan with nothing settled renders no new section; and when a plan is made again from answers, the answers still line up with the kept questions (settled questions are not in `reading.gaps`).
5. A question that joins two asks ("which file ... and where should the test go?") with one label: the settled list shows the **whole** question beside the fact, so a narrower answer is visible. Names are matched after removing backticks, quotes, a trailing `()` and case.

---

### Task 1: The labels, the prompt, the facts and the test-file rule

**Files:**
- Modify: `backend/skillforge/conductor/models.py` (`GapAsked`, `Gap`, new `Settled`, `Reading`)
- Modify: `backend/skillforge/conductor/intake.py` (`INTAKE_SYSTEM`, `facts_for_model`, `verify_reading`)
- Create: `backend/skillforge/conductor/settle.py` (the test-file rule only in this task)
- Modify: `backend/skillforge/conductor/plan.py` (`make_plan` passes the test files to `facts_for_model`)
- Modify: every test that builds `GapAsked(` (list: `test_conductor.py`, `test_plan_again_cli.py`, `test_plan_api.py`, `test_plan_approval.py`, `test_plan_sessions.py`, `test_replan.py`, `test_replan_api.py`, `test_suite.py`, `test_task_runs.py`) and `frontend/e2e/mock_server.py` (two `GapAsked` calls near line 203): add `kind="other", about=""`
- Test: `backend/tests/test_settled_models.py` (create)

**Interfaces:**
- Produces: `GapAsked.kind: Literal["where_is_code", "where_does_the_test_go", "other"]` and `GapAsked.about: str`, both required, no defaults. `Gap.kind: str = "other"`, `Gap.about: str = ""`. `Settled(question: str, kind: str, answer: str)`. `Reading.settled: list[Settled] = Field(default_factory=list)`.
- Produces: `settle.holds_tests(path: str, is_test: bool) -> bool` and `settle.files_holding_tests(g) -> list[str]` (sorted paths of graph files that hold tests).
- Produces: `intake.facts_for_model(mentions, languages, file_count, test_files: list[str] | None = None) -> str`; with a list it adds `"test_files": {"count": N, "paths": [first 10]}`, with `None` the key is absent.
- Produces: `verify_reading` copies `kind` and `about` onto each `Gap` it makes.

- [ ] **Step 1: Write the failing tests** in `test_settled_models.py`:
  - `test_the_model_schema_requires_kind_and_about_and_keeps_no_default`: `GapAsked.model_json_schema()` has `required` containing `kind` and `about`, no property has a `default`, `properties["kind"]["enum"] == ["where_is_code", "where_does_the_test_go", "other"]`; `GapAsked(question="q", why="w", blocking=True)` raises `ValidationError`.
  - `test_an_old_stored_plan_without_the_new_fields_still_loads`: a `Reading` and a `Gap` built from JSON without `kind`, `about`, `settled` load with `kind == "other"`, `about == ""`, `settled == []`.
  - `test_holds_tests_leaves_out_scaffolding`: parametrised: `tests/test_a.py` True; `tests/__init__.py`, `tests/conftest.py`, `conftest.py`, `tests/fixtures/data.py`, `tests/mocks/m.py`, `web/__mocks__/x.ts`, `tests/testing/h.py` False; `src/a.py` (is_test False) False; matching ignores case of folder names.
  - `test_test_files_of_a_graph_counts_only_files_that_hold_tests` (build a graph with `tests/__init__.py`, `tests/test_one.py`, `src/a.py`: `files_holding_tests(g) == ["tests/test_one.py"]`).
  - `test_the_facts_give_the_model_the_test_file_count_and_at_most_ten_names`: 12 paths gives `count == 12` and 10 names; `None` gives no `test_files` key; the facts contain no file contents.
  - `test_the_prompt_asks_one_thing_per_question_names_the_kinds_and_says_not_to_ask_where_the_test_goes_when_there_is_one_test_file`: `INTAKE_SYSTEM` contains the exact phrases chosen in step 3 (write them first in the test: `one thing`, `where_is_code`, `where_does_the_test_go`, `one test file`).
  - `test_verify_reading_carries_the_kind_and_the_name_onto_the_stored_question`.
- [ ] **Step 2: Run them to see them fail** (`python -m pytest tests/test_settled_models.py`). Expected: FAIL (missing fields, missing `settle` module).
- [ ] **Step 3: Implement** the models (a `Field(description=...)` on each new `GapAsked` field saying what the kind means, since the schema goes to the model), `settle.holds_tests` (not `conftest.py` and not `__init__.py` by file name; not in a folder named `fixtures`, `mocks`, `__mocks__`, `testing`, case-insensitive; `is_test` must be true), `settle.test_files`, the `facts_for_model` change, the three `INTAKE_SYSTEM` lines, `verify_reading`, and the `make_plan` call: `intake.facts_for_model(mentions, languages, len(g.files), settle.files_holding_tests(g))`.
- [ ] **Step 4: Update every existing `GapAsked(` call** in the files listed above (`kind="other", about=""`), then run `python -m pytest tests/test_settled_models.py tests/test_conductor.py tests/test_plan_approval.py tests/test_replan.py tests/test_plan_api.py tests/test_suite.py -n 6`. Expected: all pass, nothing skipped for a reason of ours.
- [ ] **Step 5: Commit** `feat: the model labels each question, and the facts tell it how many test files there are (slice CE, 1/3)`.

---

### Task 2: Settling the questions and showing them in the plan

**Files:**
- Modify: `backend/skillforge/conductor/settle.py` (`settle_gaps`)
- Modify: `backend/skillforge/conductor/plan.py` (`make_plan` calls it; `render_markdown` section 2)
- Test: `backend/tests/test_settle.py` (create)

**Interfaces:**
- Consumes (Task 1): `Gap.kind`, `Gap.about`, `Settled`, `Reading.settled`, `settle.files_holding_tests(g)`.
- Produces: `settle.settle_gaps(gaps: list[Gap], mentions: list[Mention], reach: list[Reach], test_files: list[str]) -> tuple[list[Gap], list[Settled]]`. Kept questions keep their order; settled ones are in their original order.
- Produces: `Reading.settled` filled by `make_plan`; `render_markdown` adds the "Answered by the code, not asked" list.

- [ ] **Step 1: Write the failing unit tests** on made-up facts (build `Gap`, `Mention`, `Reach` directly):
  - `where_is_code` settles when exactly one resolved, unambiguous mention matches `about` by its written text, by file path or by symbol: answer contains the name, the file and the line (`` `remove_stock` is in `inventory.py` (line 12) ``); the exact wording is the test's assertion (it must contain the name, the file and `line 12`).
  - `about` is normalised: `` `remove_stock()` ``, `"Remove_Stock"` and `remove_stock` all settle against the mention `remove_stock`.
  - Stays: label `other`; label `where_is_code` with empty `about`; `about` that matches no mention; an ambiguous mention; two resolved mentions matching the same written name; a `source == "code"` question with the label.
  - `where_does_the_test_go` settles when `test_files` has exactly one path (answer contains "The repository has one file that holds tests" and the path); stays with zero or two; with two test files and a reach whose `tests_tied` (filtered with `holds_tests`-style names: only paths that are in `test_files`) is exactly one, it settles with "by a proven link" and the path; stays when `tests_tied` holds two (after keeping only the paths that are in `test_files`), or when the one tied test is not in `test_files`.
  - Order and counts: three questions (settled, kept blocking, kept other) give `kept` in order and one `Settled(question=<the whole original question>, kind=..., answer=...)`.
- [ ] **Step 2: Write the failing plan-level tests** (temporary repository from the `repo` fixture, `MockProvider([reading(gaps=[GapAsked(..., kind=..., about=...)])])`):
  - one test file and a question labelled `where_does_the_test_go`: `plan.reading.gaps == []`, `plan.reading.settled` has it, the blocking count is 0, `render_markdown(plan)` contains "Answered by the code, not asked", the whole question and the fact;
  - two test files: the question stays blocking, `settled == []`, and `render_markdown` has no "Answered by the code" heading;
  - a named function in the request and a `where_is_code` question about it: settled; an ambiguous name (same function in two files): kept;
  - a question labelled `other` is never touched, even if its words say "where";
  - `approval.missing(plan, answers)` lists only the kept blocking questions, and `approval.carry(old, old_answers, new)` still carries an answer to a kept question when a plan made again settles another one;
  - a plan with no model (`--no-ai`) renders as before (compare a stored plan's Markdown with settled empty: no new heading).
- [ ] **Step 3: Run them to see them fail.** Expected: FAIL (`settle_gaps` missing, no section).
- [ ] **Step 4: Implement** `settle_gaps` (candidates found by comparing the normalised `about` with each resolved, unambiguous mention's normalised `text` and with its `file`; exactly one distinct mention settles) and call it in `make_plan` between computing `reach` and building `gaps`: split `reading.gaps` (the model's questions only; code questions are never passed), then `gaps = sorted([*code_gaps, *kept], key=...)` and `reading.model_copy(update={"gaps": gaps, "settled": settled})`. `render_markdown`: in section 2, only when `p.mode == "model"` and `r.settled` is not empty, after the questions: a bold line "**Answered by the code, not asked** (nothing to approve; if you meant something else, say so in the request and plan again):" and one bullet per settled question with the whole question and the fact.
- [ ] **Step 5: Run** `python -m pytest tests/test_settle.py tests/test_settled_models.py tests/test_conductor.py tests/test_plan_approval.py tests/test_replan.py tests/test_plan_api.py tests/test_suite.py tests/test_task_runs.py -n 6`. Expected: all pass.
- [ ] **Step 6: Commit** `feat: a question the code already answered is listed with its fact, not asked (slice CE, 2/3)`.

---

### Task 3: The web plan page, the browser suite, the docs, and the proof

**Files:**
- Modify: `frontend/src/lib/types.ts` (`PlanGap` gets `kind?`/`about?` only if the page needs them; new `PlanSettled`; `PlanReading.settled?: PlanSettled[]`, optional because a stored plan may not have it)
- Modify: `frontend/src/components/plan/PlanView.tsx` (list under the questions, model mode only, only when not empty)
- Modify: `frontend/src/components/plan/PlanView.test.tsx`, `frontend/src/test/fixtures.ts` if the fixture needs the field
- Modify: `frontend/e2e/mock_server.py` (already given the two fields in Task 1) and `frontend/e2e/run.mjs` (one browser step: the plan made with the fake model shows the settled list)
- Create: `docs/settled-questions.md`; modify `docs/task-conductor.md`, `docs/roadmap.md` (D2 row and the audit item 7a row), `README.md` if a line says "questions the model asks"
- Test: `backend/tests/test_plan_api.py` (the saved plan returned by the API carries `reading.settled`)

**Interfaces:**
- Consumes (Task 2): the stored plan JSON `reading.settled: [{question, kind, answer}]`.

- [ ] **Step 1: Write the failing tests.** Web: `PlanView` with `reading.settled` of two items renders the heading "Answered by the code, not asked", both questions and both facts, and no approve or answer control for them; with `settled` missing or empty it renders no such heading (the old-plan case); it is not shown for a plan made without a model. API: a plan made with a settled question returns it under `reading.settled` from the plan route and from the stored-plan route.
- [ ] **Step 2: Run them to see them fail** (`npm test -- PlanView` from `frontend/`; the API test with `python -m pytest tests/test_plan_api.py`). Expected: FAIL.
- [ ] **Step 3: Implement** the type and the list (follow the existing question list's markup; a plain list, no inputs), then `npm run typecheck` and `npm test`. Expected: pass.
- [ ] **Step 4: Browser step** in `run.mjs`: the plan made in the existing "a request is planned with a model" step shows the settled list (the fake model's reply in `mock_server.py` adds one `where_does_the_test_go` question and the mock repository has one test file). Build the page and run it on side ports as `scripts\gates.py --only browser` does. Expected: the browser suite passes, one step more than before.
- [ ] **Step 5: Docs**: `docs/settled-questions.md` (what, why, the two kinds, the rule for "a file that holds tests", the limits from the spec's "Limits to state, not hide", how to see it), a paragraph in `docs/task-conductor.md`, the roadmap D2 row and the audit status row for item 7a (W2 built, W3 left), the plan's "Result" section at the end of this file.
- [ ] **Step 6: Deliberate breaks** (a script in the session scratchpad, each break reverted after the run; every one must make a test fail): settle with two candidates; settle an ambiguous mention; skip normalising `()`; settle a `source == "code"` question; ignore the label (settle any question that mentions a name); count `__init__.py` as a test file; drop the filter of `tests_tied` by `test_files`; keep the settled question inside `reading.gaps` as well; render the list in `--no-ai` mode; drop `kind`/`about` in `verify_reading`; give `GapAsked.kind` a default. A break that survives is a test gap: add the test.
- [ ] **Step 7: A real-model run** (key from `.env` only, never printed): run `python -m skillforge plan "<the walk's request>" --repo C:\dev\walk2\sample` (and the same for `C:\dev\walk2\poetrysample`) with the real model, using the requests the walk used (print them with `scratchpad\walk_plans.py`). The "before" is the plans the walk already saved in `C:\dev\walk2\data\skillforge.db` (made by the unchanged code). Write down in `docs/settled-questions.md` what came back, as it came, including a wrong label or a question that stayed.
- [ ] **Step 8: Gates**: full backend run (`python -m pytest -n 6`), then `python scripts\gates.py --live` on the clean committed tree. Expected: ALL GATES passed, exit 0. Then the fresh review, one fix pass test-first, the memory entry, and the workspace deleted.
- [ ] **Step 9: Commit** the code, then the docs, in two commits.

## Result

Built as planned in three tasks, then a fix pass. Task 1: 472 tests passed in its run; Task 2: 519; Task 3: 184 (and web 1,081, browser 216 of 216).

- **Rulings:** the helper is `files_holding_tests` (pytest collects any function named `test_*`); the browser check is four assertions inside the existing Task Plan step (the fake model got a third question, settled by the graph), not a new step; the "what is sent" notice was extended in the same slice because the model now also gets test-file names; an equivalent mutant of the breaks (a dead `not per_target`) was removed rather than tested.
- **Deliberate breaks:** 56, 55 caught, 1 equivalent (removed). Two first survived (no plan-level test used the proven test links; the plan fixture's empty `__init__.py` and `conftest.py` never reached the graph, since the graph leaves an empty file out) and got tests.
- **Real model** (gemini-3.5-flash-lite, 3 runs of 3 requests): see [settled-questions.md](../../settled-questions.md). The judge had no work in the product runs because the prompt stopped the questions first; the probe (two prompt lines cut in memory only) labelled 12 of 12 questions right.
- **Fresh review:** no Critical, three Important (all fixed test-first): a fact about a different function; a false doc claim about wrong labels (guards added, "was a blocking question" shown, docs corrected); a plan made again settling a question the person had answered.
- **Deferred minors:** the page shows the fact's backticks as written; the test-file paths in the facts block are not cleaned of prompt tags (same exposure as the existing named-file paths, Linux checkouts only, the model's output is verified by code); the notice says "the names of up to 10 files" and not also "and how many".
- **Gates:** ALL GATES passed on `7be7ac7` (`python scripts\gates.py --live`, 17:45 to 18:32, 46 minutes): web type check, web unit tests 1,082, backend 9,613 passed and 60 skipped (the biggest reasons: 21 need the internet, 12 need a Linux sandbox and WSL did not answer in time on this run, 10 are Windows file names), browser 216, Linux git 9,544 passed and 129 skipped, live tests 63 passed. Not part of any mode: the phone-size hosted sign-in (`npm run e2e:phone`; the hosted version is out of scope).

