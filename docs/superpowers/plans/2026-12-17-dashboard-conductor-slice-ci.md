# Slice CI: the Dashboard shows the Task Conductor's work: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the Dashboard lists what waits for the person in the Task Conductor (plans and runs) under "Needs attention", shows a Task Conductor card, and says only what it really read.

**Architecture:** web app only. Pure functions in `lib/dashboard.ts` decide the items, the card and what could not be read; `Dashboard.tsx` loads the two lists (`GET /api/plans` exists, `GET /api/task-runs` without `plan` exists) and draws them. No server change.

**Tech Stack:** TypeScript, React (Next.js), vitest (unit), the browser suite (`frontend/e2e/run.mjs`, real Edge against a real API with a scripted model).

**Spec:** [2026-12-17-dashboard-conductor-ci-design.md](../specs/2026-12-17-dashboard-conductor-ci-design.md)

## Global Constraints

- **No new server route, column or migration.** Only web files, docs and the browser suite change.
- Pure functions in `lib/dashboard.ts`: they ask no model, run nothing, call no API (tests run in Node without a browser).
- A part that cannot be read **says so and is never shown as zero or as "nothing needs you"**; every part loads on its own.
- A **403** from the plan or run list means "off here" (the hosted version): the card is hidden and nothing is said about plans and runs. Any other failure is said in words.
- Attention order stays: problem, warning, to do; inside one tone the order the data came in: scans, builds, then plans, then runs, then the model and the sandbox; at most `MAX_ATTENTION` (10) and a count of the rest.
- Items that can never go away are not allowed: no item for a finished run, an approved plan, a working run or a stopped run.
- No file or folder path, no key, is shown (a plan's `repo` is a name, a task text is cut to the first words).
- Web files in this repo hold mixed line endings: change them with a tool that keeps each file's own (check with `git ls-files --eol <file>`).

## Review Focus

- A plan that is **open with a blocking question answered but an assumption undecided** is "waiting", not "ready" (approval needs both). A plan whose `questions` or `assumptions` are absent (a plan stored before those fields) must not crash and must not be "ready".
- A run **paused at a budget** reads differently from a run paused with a question.
- **Two lists, one fails:** the other still shows; the failing one is said in the problems list; the "nothing needs you" sentence names only what was read.
- **403 on only one of the two** lists: treat the whole Task Conductor as off (it is one switch on the server), hide the card, say nothing.
- A task text with HTML or very long words is shown as plain text, cut (React text nodes; no `dangerouslySetInnerHTML`); a plan with an empty task is "(untitled)".
- The Dashboard at **phone width** does not scroll sideways with the new card (the suite already checks that).

---

### Task 1: the pure logic

**Files:**
- Modify: `frontend/src/lib/dashboard.ts`
- Test: `frontend/src/lib/dashboard.test.ts`

**Interfaces:**
- Consumes: `PlanSummary`, `TaskRunSummary` from `./types` (exist).
- Produces (all exported from `lib/dashboard.ts`):
  - `DashboardInput` gains `plans?: PlanSummary[]` and `runs?: TaskRunSummary[]` (absent: not asked yet or not readable: nothing is said).
  - `attentionItems(input, limit?)` also returns items for plans and runs (table in the design), keys `plan:<id>` and `run:<id>`, `href: "/plan"`.
  - `taskLabel(task: string): string` (the first words, at most 60 characters with an ellipsis, `"(untitled)"` for blank); `buildLabel` keeps its behaviour and uses it for the description.
  - `conductorOverview(plans: PlanSummary[], runs: TaskRunSummary[], limit = 5): { counts: string; recent: ConductorRow[] }` where `ConductorRow = { key: string; kind: "plan" | "run"; label: string; state: string; tone: AttentionTone | "ok" | "neutral"; updated_at: string; detail: string }`; `counts` is one sentence such as `"3 plans (1 open, 2 approved) · 4 runs (1 paused, 2 finished, 1 failed)"`, an absent group is left out ("2 plans (…)" only), both empty gives `""`.
  - `readConductor(plans: { data?: PlanSummary[]; error?: Error }, runs: { data?: TaskRunSummary[]; error?: Error }): { off: boolean; plans?: PlanSummary[]; runs?: TaskRunSummary[]; problems: string[] }`: `off` is true when either error carries `status === 403`; then no plans, no runs and no problems. Otherwise a failure becomes `"The kept plans could not be read: <message>"` or `"The task runs could not be read: <message>"` and its data is absent.

- [ ] **Step 1: Write the failing tests** in `dashboard.test.ts` (new `describe` blocks; helpers `plan(id, over)` and `run(id, status, over)` next to `build`). Names and assertions:
  - `a plan waiting for answers is a to-do with the number of blocking questions and assumptions still open`: `questions {total:2, blocking:2, answered:1, blocking_answered:1}`, `assumptions {total:1, decided:0}` gives title `Waiting for your answers: <task>`, tone `info`, detail contains `1 blocking question` and `1 assumption`, `href "/plan"`, key `plan:<id>`.
  - `an open plan with every blocking question answered and every assumption decided is ready for approval`.
  - `a blocking question answered but an assumption undecided is still waiting` and `a plan with no questions or assumptions fields is neither waiting nor ready` (absent fields: no item and no crash).
  - `an approved plan is not an item`.
  - `a plan that cannot be read is a warning, named by its request`.
  - `a run paused with a question names the question`, `a run paused at a budget asks for a decision`, `a failed run is a problem with its error cut, and says it can be tried again only when it can`.
  - `a working, stopped or finished run is not an item` (all three statuses in one parametrised test, the finished one with `proposed: 2`).
  - `plans and runs come after the builds inside the same tone and before the model and the sandbox`.
  - `without plans or runs (not read) nothing is said about them`.
  - `the limit still counts plan and run items` (12 waiting plans give 10 items and `more: 2`).
  - `taskLabel cuts a long request, keeps a short one, and calls a blank one untitled`.
  - `conductorOverview counts plans and runs by state in one sentence`, `... leaves out a group that is absent and is empty when both are`, `... lists the newest five of plans and runs together by last change, a run's state word and its proposed files`, `a run's row for a finished run with proposed edits says how many files, with no tone of its own`.
  - `readConductor says off on a 403 from either list and says nothing`, `... says a failure in words and keeps the other list`, `... passes the data through when nothing failed`.
- [ ] **Step 2: Run them and watch them fail.** Run (from `frontend/`): `npx vitest run src/lib/dashboard.test.ts`. Expected: FAIL (the new names are not exported / items missing), the old tests still pass.
- [ ] **Step 3: Implement** in `lib/dashboard.ts` with the signatures above: `fromPlan(p)` and `fromRun(r)` next to `fromBuild`; "missing" means `blocking - blocking_answered` blocking questions plus `assumptions.total - assumptions.decided` assumptions (the server's own rule for approving); wording exactly as the design's table; `plural` from `./format`; details cut with the existing `cut`.
- [ ] **Step 4: Run the whole file and watch it pass.** `npx vitest run src/lib/dashboard.test.ts`. Expected: all pass.
- [ ] **Step 5: Breaks.** Make each of these on purpose, run the file, see a test fail, put it back: (a) "ready" ignores undecided assumptions, (b) a finished run becomes an item, (c) `off` ignores 403, (d) the budget pause uses the question wording, (e) plan items sorted before build items, (f) `counts` shows a group that is absent. Write what each break did in the ledger.
- [ ] **Step 6: Commit** `feat: the Dashboard's logic for plans and runs (slice CI, task 1)`.

### Task 2: the page

**Files:**
- Modify: `frontend/src/lib/api.ts` (add `allTaskRuns: () => get<TaskRunSummary[]>("/api/task-runs")`), `frontend/src/components/dashboard/Dashboard.tsx`
- Test: none of its own (the browser suite in Task 3 covers it); the typecheck and the unit suite must stay green.

**Interfaces:**
- Consumes: Task 1's `readConductor`, `conductorOverview`, `attentionItems` with `plans` and `runs`; `api.keptPlans`, `api.allTaskRuns`.
- Produces: the page behaviour of the design (card, items, problems line, the sentence, 403 rule, "Check again").

- [ ] **Step 1: Add `allTaskRuns` to `api.ts`.** One line; the type `TaskRunSummary` is already imported there.
- [ ] **Step 2: Wire `Dashboard.tsx`:** `const plans = useAsync(api.keptPlans, "dashboard-plans")`, `const runs = useAsync(api.allTaskRuns, "dashboard-runs")`, `const conductor = readConductor(plans, runs)`; pass `plans`/`runs` to `attentionItems` only when read; add `conductor.problems` to `problems`; the "nothing needs you" sentence adds `N plans, M runs` only when read; `again()` reloads both; the grid becomes `md:grid-cols-2 xl:grid-cols-3` and the card (heading "Task Conductor") lists `conductorOverview(...)`: the counts line, the rows (badge, label as a link to `/plan`, `relativeTime`), `Empty` ("No plans yet" / "Describe a task in Task Plan.") when none, "could not be read: …" per list that failed, nothing at all when `conductor.off`. The card does not wait for the other cards (its own `Loading`).
- [ ] **Step 3: Typecheck and unit tests.** `npm run typecheck` and `npm test` (from `frontend/`). Expected: clean, all pass.
- [ ] **Step 4: Commit** `feat: the Dashboard shows plans and runs (slice CI, task 2)`.

### Task 3: the browser suite

**Files:**
- Modify: `frontend/e2e/run.mjs` (the "The dashboard" section)

**Interfaces:**
- Consumes: the suite's server already holds kept plans and runs by then (the plan steps run earlier in the same file).
- Produces: new steps; the suite's total goes from 216 to 216 + the new steps.

- [ ] **Step 1: Write the new steps first and run only them against the old page** (a build of the old code, or the steps placed before Task 2's build): they fail. Steps, each in the file's own `step(...)` style:
  1. `the dashboard has a Task Conductor card with counts that match what the API holds` (reads `/api/plans` and `/api/task-runs` from the page, compares the number of plans and runs written in the card).
  2. `a plan that waits for the person is on the list with its first words and links to the Task Plan page` (find one plan from the API with a blocking question or an undecided assumption, or make one through the API with `no_ai`; wait for its `Waiting for your answers:` / `Ready for your approval:` item; its link is `/plan`).
  3. `plans and runs that cannot be read are said so, and the rest of the page stays` (`page.route` makes `/api/task-runs` answer 500 once: the card says it, the problems list says it, "Nothing needs you right now." is absent, the library card is still there; the two deliberate 500s are taken out of `problems` the way the existing step does).
  4. `a Task Conductor that is turned off (403) is not shown and not called broken` (`page.route` 403 on both lists: no "Task Conductor" heading, no "could not be read" for plans, no problem line; the 403s taken out of `problems`).
  5. the existing phone-width step stays and must still pass.
- [ ] **Step 2: Run the dashboard steps against the new page.** The browser suite is run as a whole (it is one script): `npm run build` then `npm run e2e` with side ports (`E2E_UI_PORT=3101 E2E_API_PORT=8101 NEXT_PUBLIC_API_URL=http://127.0.0.1:8101`, and `SKILLFORGE_PYTHON` set, see CLAUDE.md), one log, watched by a Monitor. Expected: all steps pass, the total is 216 + the new ones.
- [ ] **Step 3: Commit** `test: the browser suite checks the Dashboard's Task Conductor (slice CI, task 3)`.

### Task 4: docs, result, review, gates

**Files:**
- Modify: `docs/dashboard.md`, `docs/roadmap.md` (a row CI and the D2 "Next" sentence), `README.md` (the Dashboard line), this plan (a Result section)

- [ ] **Step 1: Write the docs** (plain words; the limits of the design's last section; the two things not built; the numbers).
- [ ] **Step 2: Whole-branch review** by a fresh reviewer on the most capable model, given the diff, the spec and the Review Focus. Fix Critical and Important findings test-first; list Minor ones.
- [ ] **Step 3: All gates.** `python scripts\gates.py --live` from `backend/..` with one log and a Monitor (the T7 fix of the third walk is in this run too). Expected: every gate passed, exit 0.
- [ ] **Step 4: Result section, memory note, commit.** Pushing waits for the owner's word.

## Result (2026-12-17)

**Built, reviewed, fixed.** The Dashboard shows the Task Conductor's work (no new server code). Commits on `main`, in order: design and plan (72ff05a), the logic (553571c), the page (9032dd1), the layout fix found by the browser suite (b6ee0e5), the browser steps (2a6f196), docs (59c34ee), the review's fixes (af839cc), docs after the review (c249d90) and the gate numbers. Pushing waits for the owner's word.

**Numbers.** Web: 31 new unit tests (52 in `dashboard.test.ts`; the task 1 commit message says 23, which was the number that failed at the red step), 1,114 in all, clean typecheck. Browser: 221 of 221 (216 before, five new steps; the first four failed on the old page). Deliberate breaks: 8 of the logic (all caught by unit tests) and 5 of the page (all caught by the browser step meant for them). **All gates passed in one run with `--live` on `c249d90`** (exit 0, 42 minutes): backend 9,736 passed / 48 skipped, Linux git 9,655 passed / 129 skipped, live 63 passed. `e2e:phone` is not part of any mode (the hosted version is out of scope).

**What the browser suite found by itself.** The new card made the phone-width page scroll 43px sideways (a one-column grid grows to the widest line that cannot wrap: fixed with `grid-cols-1`), and the card's one-line titles shrank to three letters in the three-column layout (rows now have two lines). The phone-width step had also been measuring the page while "Needs attention" still said "Loading": it now waits for the page to settle.

**Independent review (a fresh reviewer, read-only).** No Critical. Important: the "...and N more items" sentence sent the person only to the Library and the builds although plan and run items are cut first (fixed: `moreItemsText`, unit test first); a roadmap placeholder for the gate numbers (done above). A Minor finding was re-graded to Important by its effect and fixed: attention titles could not break inside a word, so a plan whose words start with a file path pushed the phone page 111px sideways. The browser step for it failed first, and its first version had passed on the broken page because it measured before the page finished loading (the screenshot showed "Loading"): it now waits until no text says "Loading". Docs slips found by the review (the list of item kinds, the "A run is paused" item, the counts) are fixed.

**Rulings.** (1) A finished run is not an attention item (it can never go away: the list cannot say whether its change was read); it is in the card. (2) A 403 on either list hides the whole card. (3) The order plans-before-runs stays, so beyond ten items a waiting run is cut first; the sentence now names Task Plan. (4) The existing phone-width step was changed (it waits for the page to settle). (5) Browser step 1 keeps a plan from the facts alone if none is left and accepts an empty run list (the suite deletes its runs).

**Deferred minors (not fixed).** `looked` (the "what was looked at" sentence) is built in the component and has no unit test; the 500 step's page-note check could pass on an unrelated problem; row order is tested only in unit tests; plan timestamps carry milliseconds and run timestamps microseconds and are compared as strings; one run with a status outside the five, or a missing pause text or error, would blank the page (the server always sends them); the "Ready for your approval" detail says only that every blocking question is answered; a truncated title has no `title` attribute and the full time is only in a `title` attribute; an emoji can be cut in half; a failed run's error without a full stop reads "...Timeout You can try again."; the hosted version flashes "Loading" before a 403 hides the card.

**Lessons.** (1) A new element in a grid can widen a phone page: the existing phone-width check caught it, which is why that check stays. (2) A test that measures before the page has finished loading can pass on a broken page: check the screenshot, not only the result. (3) The first red run failed on my own precondition (no runs left), not on the missing card: a red run is only proof when it fails for the reason you expect. (4) A review finding "reasoned, not run" is worth a failing test before it is dismissed.
