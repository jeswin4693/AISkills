# Slice BZ: a plan that says what code does: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (native, inline) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the Task Plan (Markdown, web page, what the runner shows the model) says, for each of its nine "stops and asks" triggers, what code really does in the in-app run and in a Claude Code suite, says the in-app run does not walk the phases, and no longer promises "enforcement comes with the hooks step"; a guard test keeps each claim tied to a real test.

**Architecture:** one table in `conductor/process.py` keyed by the (unchanged) trigger text; looked up when a plan is read, never stored; added to the plan's Markdown (`plan.render_markdown`) and to the plan dict the API sends (`stop_cover`, `phases_note`), shown by `PlanView.tsx`.

**Tech Stack:** Python (pydantic, pytest), Next.js / React (vitest). No new library.

**Spec:** [2026-12-15-plan-says-what-code-does-design.md](../specs/2026-12-15-plan-says-what-code-does-design.md). Audit: [2026-12-14-limits-audit.md](2026-12-14-limits-audit.md), item 5.

## Global Constraints

- Tests are offline (`MockProvider`). Backend, from `backend/`: `/c/dev/venvs/aiskills/Scripts/python.exe -m pytest -n 6 -p no:cacheprovider [files]`. **Never add `-q`** (pyproject has it: a second one hides the summary line). Web, from `frontend/`: `NEXT_TELEMETRY_DISABLED=1 npx vitest run <files>`, `npm run typecheck`.
- **The texts in `STOP_TRIGGERS` do not change** (saved plans store them; the table is keyed by them). **Stored plan data does not change**: `stop_cover` and `phases_note` are computed when a plan is read and removed in `PlanSessions.keep`, so an approval fingerprint (which covers the stored plan, `approval.fingerprint`) is the same as before.
- A status is one of four words: `stops`, `partly`, `not checked`, `cannot happen`. A text the table does not know reads `not checked` ("no claim without evidence"). No sentence says a plan is safe, secure, guaranteed or prevented.
- No new stop is built. The suite's entry skill text (`suite.py::_entry_skill`) is not changed.
- All files this slice edits use LF line endings.

## Review Focus

1. **A plan saved before this slice** (stored without `stop_cover`, with the old "not checked" sentence) still reads, shows the table, and its approval stays intact (same fingerprint). Task 3 test.
2. **A trigger text the table does not know** shows `not checked` and never raises. Task 1 test.
3. **A "how" sentence can break the Markdown table** (a `|` or a line break in a cell). Task 1 test over every row.
4. **A server that sends no `stop_cover`** (an older one, the mock server): the page falls back to the plain list. Task 3 vitest.
5. **A claim whose test was renamed or deleted** must fail the guard test, and the runner starting to read phases must fail the absence pin. Task 1 tests.

---

### Task 1: the table and its guard tests

**Files:**
- Modify: `backend/skillforge/conductor/process.py`
- Create: `backend/tests/test_stop_cover.py`

**Interfaces:**
- Produces (in `process.py`): constants `STOPS = "stops"`, `PARTLY = "partly"`, `NOT_CHECKED = "not checked"`, `CANNOT = "cannot happen"`; frozen dataclass `Cover(run: str, run_how: str, suite: str, suite_how: str, run_tests: tuple[str, ...] = (), suite_tests: tuple[str, ...] = ())`; `COVER: dict[str, Cover]` keyed by the text in `STOP_TRIGGERS`; `cover_of(text: str) -> Cover` (unknown text: `Cover(NOT_CHECKED, "Nothing in the code is known to act on this one.", NOT_CHECKED, same)`); `stop_cover(texts: Sequence[str]) -> list[dict[str, str]]` returning `{"text", "run", "run_how", "suite", "suite_how"}` per text, in the order given; `PHASES_NOTE: str`.

- [ ] **Step 1: Write the failing tests** in `test_stop_cover.py` (they import from `skillforge.conductor import process`):
  - `test_every_stop_trigger_has_a_cover_row_and_no_row_is_left_over`: `set(COVER) == {t for t, _ in STOP_TRIGGERS}`.
  - `test_every_status_is_one_of_the_four_words`: for each row, `run` and `suite` in `{STOPS, PARTLY, NOT_CHECKED, CANNOT}`; `suite != CANNOT` for every row is **not** required (only `run` may say "cannot happen" for trigger 4: assert `CANNOT` appears nowhere except `run` of "A destructive action is about to happen (delete, overwrite, force).").
  - `test_a_how_sentence_is_one_plain_line_that_cannot_break_a_table_or_claim_safety`: each `run_how`/`suite_how` is non-empty, at most 220 characters, has no `|`, no `\n`, no backtick, and does not match `(?i)\b(safe|safely|secure|secured|guarantee\w*|prevent\w*|protect\w*)\b`.
  - `test_a_claim_that_code_acts_names_the_test_that_shows_it`: a row whose `run` is `stops` or `partly` has `run_tests`; likewise `suite`/`suite_tests`; a row whose status is `not checked` or `cannot happen` has an empty tuple on that side.
  - `test_every_named_test_exists`: each name is `tests/<file>.py::<name>`; the file exists under `backend/tests/` (path from `Path(__file__).parent`) and contains `def <name>(`.
  - `test_the_in_app_run_never_reads_the_phases_or_the_stop_triggers`: the source of `runner.py`, `task_runs.py` (in `skillforge/builder/`), `actions.py` and `loop_check.py` matches none of `phases`, `stop_trigger`, `STOP_TRIGGERS`; the failure message says "the table in process.py and the phases note say it does not: change them on purpose".
  - `test_the_run_has_no_action_that_deletes_a_file`: `typing.get_args(Action.model_fields["action"].annotation)` equals the exact seven kinds (`read_file`, `list_folder`, `propose_edit`, `replace_text`, `check_change`, `ask`, `finish`); the message says a new kind must be judged against trigger 4's "cannot happen".
  - `test_a_text_the_table_does_not_know_reads_not_checked_and_never_raises`: `process.stop_cover(["something else"])` is one dict with `run == suite == "not checked"`; `stop_cover([])` is `[]`; order of the input is kept.
  - `test_the_cover_of_a_tier_has_one_row_for_each_of_its_triggers`: for tiers 0 to 3, `[r["text"] for r in stop_cover(stop_triggers_for(t))] == stop_triggers_for(t)`.
- [ ] **Step 2: Run them; expect FAIL** (`AttributeError: module ... has no attribute 'COVER'` / `ImportError`): `python -m pytest -p no:cacheprovider tests/test_stop_cover.py`.
- [ ] **Step 3: Implement** the interface above in `process.py` (a `dataclass(frozen=True)`; `from collections.abc import Sequence`). The rows are exactly:

| Trigger text (the key) | run | run_how | suite | suite_how | run_tests | suite_tests |
|---|---|---|---|---|---|---|
| A question marked blocking is still unanswered. | stops | The plan cannot be approved while one has no answer, and a run starts only from an approved plan. | stops | The same: a suite is made only from an approved plan. | `test_plan_sessions.py::test_an_approval_with_blocking_questions_unanswered_is_refused_and_lists_each_one`, `test_task_runs.py::test_a_run_starts_only_from_an_approved_plan_whose_record_is_intact` | `test_plan_sessions.py::test_an_approval_with_blocking_questions_unanswered_is_refused_and_lists_each_one`, `test_suite_api.py::test_a_plan_that_is_not_approved_makes_no_suite` |
| An action would touch a file the plan does not allow. | stops | The edit is refused and the model is told why. Three refusals end the run. | partly | Only if you turned the hook on, and only for Write, Edit and NotebookEdit. A shell command is not seen. | `test_runner_actions.py::test_an_edit_is_allowed_only_on_an_exact_listed_path`, `test_runner_loop.py::test_three_refusals_of_the_rules_stop_the_run` | `test_enforce_task_files.py::test_a_file_that_is_not_on_the_list_is_blocked_and_says_so_in_words` |
| A rule from the plan would be broken. This is a hard stop, not a question. | not checked | No rule is checked by code. Only the list of allowed files is. | not checked | No rule is checked by code. The skill asks the agent to follow them, and a person reviews each one. | | |
| A destructive action is about to happen (delete, overwrite, force). | cannot happen | The run applies nothing and has no action that deletes a file. A person applies the diff. | not checked | The hook does not see shell commands such as rm or git. | | |
| A new dependency, a secret, or network access appears. | partly | File names that look like a key or a secret are refused. An edit to a dependency list is not stopped: a check only says it could not test it. | not checked | Nothing looks for a new dependency, a secret or network use. | `test_runner_actions.py::test_secret_names_and_dependency_folders_are_refused`, `test_checks.py::test_change_that_edits_a_dependency_file` | |
| The change grows much larger than the plan said. | stops | The plan names no size, so a limit on changed lines by tier stands in. A bigger proposal is refused, and the run pauses at 80%. | not checked | Nothing measures how much the change grows. | `test_runner_loop.py::test_a_change_that_would_pass_the_limit_is_refused_in_words_and_a_smaller_one_still_works`, `test_runner_loop.py::test_the_size_of_the_change_pauses_at_80_percent_once_and_not_again_after_continue` | |
| The same test fails twice. | partly | Only when checks are turned on for the run: then two checks that fail the same test end it. Without checks no test is run. | not checked | Nothing counts test failures. | `test_runner_checks.py::test_the_same_test_twice_stops_the_run_and_keeps_the_proposals` | |
| The reading budget is 80% used or exceeded. | stops | The run pauses at 80% and asks you to continue or stop. A read that would pass 100% is refused. | partly | A script exits 2 at 80% of the budget, but the agent has to run it and report what it used. | `test_runner_loop.py::test_the_reading_budget_pauses_at_80_percent_once_and_never_shows_a_read_that_would_pass_100` | `test_suite.py::test_the_script_exits_2_when_80_percent_of_the_budget_is_used` |
| Any phase of a tier 3 task ends. | not checked | The run has no phases. It asks for one approval, the plan's, before it starts. | partly | Only if you turned the approval hook on: the next phase's file is refused until you have typed the approval. A shell command can still write it. | | `test_enforce_approvals.py::test_a_phase_file_is_refused_until_the_person_approved_the_earlier_phase` |

  `PHASES_NOTE = "These phases are walked by the Claude Code suite made from this plan, and only there. The in-app run does not walk them and does not ask these approvals: it asks for one approval, the plan's, before it starts."` Test names are stored as `"tests/<file>"` + `"::"` + name.
- [ ] **Step 4: Run them; expect PASS**, and `tests/test_conductor.py` + `tests/test_suite.py` still pass.
- [ ] **Step 5: Commit** (`feat: slice BZ: a table of what code does for each stop trigger, tied to the tests that show it`).

### Task 2: the plan's Markdown and the stale sentences

**Files:**
- Modify: `backend/skillforge/conductor/plan.py`, `backend/tests/test_conductor.py`, `frontend/e2e/run.mjs` (the one regex), `docs/task-plan-page.md` (the one diagram line)

**Interfaces:**
- Consumes: `process.stop_cover`, `process.PHASES_NOTE`.
- Produces: `render_markdown` prints, after the phases table, the line `PHASES_NOTE`, then `**It stops and asks when:**`, then a table `| # | It stops and asks when | In the in-app run | In a Claude Code suite |` with a row `| {i} | {text} | **{run}**: {run_how} | **{suite}**: {suite_how} |` for each of `p.stop_triggers`; the rules paragraph says `**No rule is checked by code.**` (replacing `**None is enforced yet.**`) and then `A person must review each one. Code keeps to one list only: the files the work may change.`; the stored `not_checked` sentence is `"No rule is checked by code: a person must review each one. Code keeps only the list of files the work may change (in the in-app run always; in Claude Code only with the hook turned on, and not for shell commands)."`

- [ ] **Step 1: Write the failing tests** in `test_conductor.py`: (a) in `test_the_written_plan_shows_...` replace `"None is enforced yet"` by `"No rule is checked by code"` and add `"In the in-app run"`, `"In a Claude Code suite"`; (b) `test_the_written_plan_says_what_code_does_for_every_stop_trigger_of_its_tier`: for tiers 0 to 3 (`make_plan(PROMPT, repo=small, tier=t, allow_lower=True)`, facts only), every row's text and both of its `how` sentences are in the Markdown, and the table has exactly `len(plan.stop_triggers)` data rows; (c) `test_the_written_plan_says_the_in_app_run_does_not_walk_the_phases`: `PHASES_NOTE` in the Markdown, after the phases table and before the triggers; (d) `test_a_new_plan_no_longer_promises_enforcement_with_the_hooks_step`: no string of `plan.not_checked` contains `hooks step`, and one contains `No rule is checked by code`; (e) `test_a_plan_saved_with_an_unknown_trigger_text_still_writes_and_says_not_checked`: `plan.model_copy(update={"stop_triggers": ["Something new."]})` renders a row with `**not checked**`.
- [ ] **Step 2: Run; expect FAIL** (old strings still there).
- [ ] **Step 3: Implement** in `plan.py` (the bullets line, the phases note line, the rules paragraph, the `not_checked` sentence). Update `frontend/e2e/run.mjs:816` regex to `/No rule is checked by code/` and `docs/task-plan-page.md:20`.
- [ ] **Step 4: Run `tests/test_conductor.py tests/test_stop_cover.py tests/test_plan_cli.py tests/test_plan_approval.py tests/test_suite.py tests/test_task_runs.py`; expect PASS** (the runner and the approval text embed this Markdown: any test that pins an old sentence is updated, never loosened).
- [ ] **Step 5: Commit.**

### Task 3: the API and the web page

**Files:**
- Modify: `backend/skillforge/builder/plans.py` (the dict at line ~79), `backend/skillforge/builder/plan_sessions.py` (`_view` and `keep`), `frontend/src/lib/types.ts`, `frontend/src/components/plan/PlanView.tsx`, `frontend/src/components/plan/PlanView.test.tsx`, `frontend/e2e/run.mjs` (one extra wait in the same step)
- Test: `backend/tests/test_plan_api.py` and `backend/tests/test_plan_sessions.py` (find the files that already test `plan_task` and `PlanSessions` views with `grep -ln "tier_name" backend/tests`)

**Interfaces:**
- Consumes: `process.stop_cover`, `process.PHASES_NOTE`.
- Produces: the plan dict of `POST /api/plan` and of a session view carries `"stop_cover": [{"text","run","run_how","suite","suite_how"}, ...]` (one per `plan.stop_triggers`, same order) and `"phases_note": str`. `keep` never stores either (`k not in ("markdown", "stop_cover", "phases_note")`). TypeScript: `type StopCover = { text: string; run: string; run_how: string; suite: string; suite_how: string }`; `TaskPlan` gets `stop_cover?: StopCover[]` and `phases_note?: string` (optional: an older server or a fixture has neither).

- [ ] **Step 1: Write the failing tests.** Backend: (a) `plan_task` returns `stop_cover` with one row per `stop_triggers` entry, and `phases_note == process.PHASES_NOTE`; (b) a kept session's stored `row.plan` has neither key, and its view has both; (c) **old plan**: store a plan dict with the old `not_checked` sentence and no `stop_cover` straight into a row, approve it, and check the view has the table and the approval's fingerprint equals `approval.fingerprint(row.plan, answers)` taken before the change of code (compute it in the test from the stored dict, then assert the view's approval still `intact`). Web (`PlanView.test.tsx`): (d) with `stop_cover` of two rows, the page shows a table named "Stop triggers" with the column heads "It stops and asks when", "In the in-app run", "In a Claude Code suite" and each status word and sentence; (e) with no `stop_cover` it shows the plain list as before; (f) `phases_note` is shown under the phases table; (g) the rules paragraph says "No rule is checked by code" and not "None is enforced yet".
- [ ] **Step 2: Run; expect FAIL** (`KeyError: 'stop_cover'`, vitest: no such table).
- [ ] **Step 3: Implement.** In `PlanView.tsx` reuse the page's `Table` and `TD`; show the status word in bold (never colour alone); the `<h4>` "It stops and asks when" stays as the heading of the section (the table's first head says the same words, so name the table `label="Stop triggers"`).
- [ ] **Step 4: Run** the new backend tests, `tests/test_plan_api.py tests/test_plan_sessions.py tests/test_plan_approval.py`, `vitest run src/components/plan src/lib/plan.test.ts`, `npm run typecheck`; expect PASS.
- [ ] **Step 5: Commit.**

### Task 4: docs, roadmap, memory

**Files:** `docs/task-conductor.md` ("When it stops and asks": the table; the sentence "Triggers computed by code, not by the model feeling unsure" says which are; the stale "Enforcement"/"hooks" lines), `docs/task-plan-page.md`, `docs/runner.md` (Limits: ignores phases and approvals), `docs/enforcement.md` and `docs/suite.md` (one line each pointing to the table), `README.md` (the sentence about "when to stop and ask"), `docs/roadmap.md` (a BZ paragraph in the D2 row; "not built: the runner walking phases, rule checks, a destructive-action stop"), `docs/superpowers/plans/2026-12-14-limits-audit.md` (status row 5), this plan's Result section.

- [ ] **Step 1:** write the docs from the real numbers (tests, breaks, review). **Step 2:** `git grep -n "Enforcement comes with the hooks step"` finds nothing outside the audit and this slice's own docs. **Step 3:** commit.

### Final steps (after Task 4, before the review)

- [ ] Full backend suite (`-n 6`, no `-q`, exit code captured, in the background with a Monitor), `npm test` + `npm run typecheck`, the browser suite on side ports (`E2E_UI_PORT=3100 E2E_API_PORT=8100`, build first with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8100`, `SKILLFORGE_PYTHON=C:\dev\venvs\aiskills\Scripts\python.exe`; the owner's ports are not used).
- [ ] Deliberate breaks (each must be caught): drop a COVER row; change a status without its witness; rename a witness test; make the runner read `.phases`; add a delete action; put a `|` in a how; stop `keep` from removing `stop_cover`; print the old sentence again; leave the table out of the Markdown, out of the API dict, out of the page; drop the page's fallback.
- [ ] One fresh whole-branch review on the most capable model (the Review Focus above verbatim); fix Critical and Important test-first; ledger the rest.

---

## Result (2026-12-15)

Built in four tasks, test-first, on `main` (the owner's one-branch rule), with the independent review's fixes in a fifth commit.

| Check | Result |
|---|---|
| Backend, the whole suite (`-n 6`, no `-q`, exit code kept) | **9,290 passed, 42 skipped, 0 failed** (slice BY ended at 9,256 passed). The first full run before the review fixes: 9,282 passed. |
| Web unit tests, typecheck | **1,035 passed** in 50 files (BY: 1,031), `npm run typecheck` exit 0 |
| Browser suite (Edge, side ports 3100 and 8100, the real API) | **215 passed, 0 failed**; the plan-page step now also waits for the "Stop triggers" table and the phases note |
| Deliberate breaks of the new code | **35, all caught** (ids 1 to 27 on the first build; 28 to 35 for the review's fixes; 10 and 18 re-aimed at the new sentences). Two of my own tests were tightened before the first run, because a swapped column would not have been caught. |
| Independent review (a fresh reader, the most capable model, read-only, 19 tool calls, 162k tokens) | 0 Critical, 8 Important (all fixed test-first, each test seen RED first), 8 Minor deferred |

### Final review

Re-graded by effect, then one fix pass (commit "fix: slice BZ review"): every Important finding got a test that failed first. Nine tests were added; the full suites were run again after the pass.

| # | Finding (reproduced by me in the code first) | Fix |
|---|---|---|
| 1, 2 | The suite's guard sentences said "only if you turned the hook on", but the guard lets everything through until the agent has made the task folder (the entry skill's first step); and there is one switch (the hook), not a separate "approval hook"; nothing waits behind the last phase | The sentences name both conditions and the last phase |
| 3, 4 | "Code keeps to one list only: the files the work may change" overclaimed for a suite without the hook (code keeps nothing) and underclaimed for the in-app run (a size limit, a budget, secret names) | Both sentences (the Markdown, the page, "What was NOT checked") point to the table instead |
| 5 | The suite's `rules.md`, without the hook, still said "hooks that enforce them come in a later step" | "None of these is checked by code: a person must review each one." |
| 6 | "Cannot happen" for a destructive action left out that a run can propose to replace or empty a whole file it may change | The sentence says so; a person applies the diff |
| 7 | A budget script that nothing runs and that stops no tool was "partly" | "Not checked", with the script named in the sentence |
| 8 | **A regression of mine.** On this repository the plan Markdown was already about 20,900 to 21,700 characters (tiers 0 to 3, worked out by subtraction); the table added about 1,200 to 2,500 and took tier 3 to 24,173 (measured), over `PLAN_CHARS` (24,000) the runner shows its model, so the person's answers and the approval, which come last, are cut first | `render_markdown(cover=False)`: the run's model gets the plain list it always had (no table, no phases note); the suite and the page get the table |
| (folded in) | Two clauses in the table said more than the code does: a check "says it could not test it" only with checks on; the same-test stop also needs a test command | Both sentences name the setting |

**Deferred minors:** (1) `plan --json` prints `model_dump()`, so it has no `stop_cover` (the command's Markdown has it); (2) a plan saved before keeps its stored "Enforcement comes with the hooks step" line in "What was NOT checked" (the Markdown is not in the fingerprint, so it could be swapped when read); (3) `plan.py` replaces `|` in a trigger text but not a line break (the texts are made by code); (4) the guard test matches `def name(` only, so a named test that was gutted or skipped still passes; (5) each rule still reads "not enforced yet" (`rules.py`), which is true but says "yet"; (6) the pin on the run's actions checks names, not that `propose_edit` with an empty text on an existing file is only a proposal; (7) no test covers a plan near `PLAN_CHARS` (measured instead, above); (8) the agent-read `00-plan.md` says a shell command can still write the approval marker, the entry skill says shell commands are unseen: both true.

**Rulings I made:** work on `main` (the owner's standing rule); no per-task subagents, one fresh review at the end; a plan saved earlier keeps its stored "not checked" sentence (the table, the phases note and the rules paragraph are worked out when a plan is read, so they show on old plans); the suite's entry skill text is unchanged; no new stop was built (the owner's "best approach"); a budget script that nothing runs reads "not checked" (the weaker word, "no claim without evidence").
