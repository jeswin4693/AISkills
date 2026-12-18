# Slice CJ: the small clean-up after slice CI, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the known loose ends of slice CI and the third walk that need no decision from the owner: name the unresolved imports in `graph stats`, make the Dashboard's small rough edges safe and tested, tighten two browser checks, and correct one stale roadmap sentence.

**Architecture:** One backend change (`graph/query.py::stats` and the text `graph stats` prints). The rest is web: pure functions in `frontend/src/lib/dashboard.ts` (tested without a browser), a small change in `Dashboard.tsx`, and two stricter steps in the browser suite. No new library, no new server route.

**Tech Stack:** Python 3 / pytest (backend), TypeScript / vitest and Playwright (web).

**Spec:** [superpowers/specs/2026-12-17-cleanup-cj-design.md](../specs/2026-12-17-cleanup-cj-design.md)

## Global Constraints

- Tests are offline; no new library; the graph stays deterministic (no AI in `backend/skillforge/graph`). What the graph counts as unresolved does **not** change.
- Every fix starts with a test that fails for the stated reason (watch it fail), then the smallest change. Never add a second `-q` to pytest (pyproject already has one).
- Run backend tests from `backend/` with `C:\dev\venvs\aiskills\Scripts\python.exe -m pytest <file>`; web tests from `frontend/` (`npx vitest run <file>`, `npm run typecheck`, `npm test`).
- `frontend/src/lib/dashboard.ts` and `Dashboard.tsx` are CRLF in the working copy: single-line edits with the Edit tool are fine; multi-line additions need a CRLF-aware edit (a small script in the scratchpad, never a bare `python -`). `dashboard.test.ts` and `e2e/run.mjs` are LF.
- Browser suite: from `frontend/`, `NEXT_PUBLIC_API_URL=http://127.0.0.1:8101 npm run build`, then `E2E_UI_PORT=3101 E2E_API_PORT=8101 SKILLFORGE_PYTHON='C:\dev\venvs\aiskills\Scripts\python.exe' NEXT_PUBLIC_API_URL=http://127.0.0.1:8101 npm run e2e` (one log, one Monitor, never the ports 3000 and 8000).
- Do not push: the owner is asked after the gates.

## Review Focus

- A plan or run whose `updated_at` is missing, empty or not a date: no throw, no `NaN` comparator, it sorts last and the order of the others is unchanged.
- A title or error made only of emoji, longer than the cut: never a lone half of a pair; a task that is only spaces is "(untitled)".
- A failed run whose error is blank or only spaces: the fallback "Open Task Plan to see why."; one that ends with `)`, a digit or `…`: exactly one full stop is added only where none of `. ! ? …` ends it.
- `graph stats` on a repository with no unresolved imports: `unresolved_examples` is `[]` and the text line has no empty parentheses; with more than three it says how many more there are.
- A task text with quotes or markup in the hover title is plain attribute text (React escapes it).

---

### Task 1: `graph stats` names the unresolved relative imports

**Files:**
- Modify: `backend/skillforge/graph/query.py` (`stats`, near line 355), `backend/skillforge/cli.py` (the "Unresolved relative imports" line, near line 161), `docs/graph.md`
- Test: `backend/tests/test_query.py` (use its own imports and the `graph` fixture from `conftest`; for the text line follow how `backend/tests/test_cache_history_cli.py` runs the command)

**Interfaces:**
- Produces: `stats(g)["unresolved_examples"]: list[str]`, each `"<file>: <import>"` (for example `"frontend/src/app/layout.tsx: ./globals.css"`), files in sorted order and each file's imports in the order the graph holds them, at most `UNRESOLVED_EXAMPLES = 3`. The existing `unresolved_imports` (the total) is unchanged.
- The text line becomes `Unresolved relative imports: N (<e1>; <e2>; <e3>[; and K more]).` when `N > 0` and stays `Unresolved relative imports: 0.` when there are none (no parentheses).

- [ ] **Step 1: Write the failing tests** in `test_query.py`:
  - `test_stats_names_the_unresolved_relative_imports`: `g = graph({"web/layout.tsx": 'import "./globals.css";\nimport { a } from "./missing";\nexport const x = 1;\n', "web/globals.css": "body {}\n"})`; `s = stats(g)`; assert `s["unresolved_imports"] == 2` and `s["unresolved_examples"] == ["web/layout.tsx: ./globals.css", "web/layout.tsx: ./missing"]` (if the graph holds the two in the other order, the implementer fixes the expected list to the order the graph really holds and says so in the ledger).
  - `test_stats_shows_at_most_three_examples_in_sorted_file_order`: four files `a.ts`..`d.ts`, each `import "./nope-<letter>";`: total 4, examples are the first three files' imports in sorted order.
  - `test_stats_has_no_examples_when_every_import_resolves`: one TS file importing an existing `./b` : `unresolved_examples == []`.
  - `test_the_stats_text_names_the_unresolved_imports`: the command's text contains `Unresolved relative imports: 4 (` and `; and 1 more)` for the four-file repository, and `Unresolved relative imports: 0.` (no parentheses) for the clean one.
- [ ] **Step 2: Run them.** Expected: FAIL with a `KeyError: 'unresolved_examples'` (and the text assertions failing); no other test in the file fails.
- [ ] **Step 3: Implement** the examples in `stats` (flatten `g.gaps`, sorted by path, first three as `f"{path}: {imp}"`; the constant next to the function) and the text line in `cli.py`.
- [ ] **Step 4: Run the file again.** Expected: all pass. Then run `tests/test_cache_history_cli.py` and `tests/test_languages.py` (the other callers of `stats`). Expected: pass.
- [ ] **Step 5: Docs.** In `docs/graph.md` add one paragraph under the unresolved/ambiguous rules: what is counted (a relative import that matches no *code* file the graph knows, so a stylesheet, JSON or image import counts too), that `graph stats` shows up to three, and that the whole-repository run of 2026-12-17 had exactly one (`./globals.css`).
- [ ] **Step 6: Commit** `feat: graph stats names the unresolved relative imports (slice CJ, task 1)`.

### Task 2: the Dashboard's logic is safe and tested

**Files:**
- Modify: `frontend/src/lib/dashboard.ts`
- Test: `frontend/src/lib/dashboard.test.ts`

**Interfaces:**
- Produces: `lookedAt(read: { checkedVersions: number; builds: number; plans?: number; runs?: number }): string[]` returning, in order, `today's checks on <N stored version(s)>`, `<N build(s)>`, `<N kept plan(s)>` only when `plans` is given, `<N task run(s)>` only when `runs` is given, and `the model and the sandbox`. `taskLabel(text: string | null | undefined): string`. `RowTone`, `ConductorRow` and `conductorOverview` keep their shape.
- Consumes: the existing `plural` (`./format`), `fromRun`, `fromPlan`, `runRow`, `conductorOverview`, `cut`.

- [ ] **Step 1: Write the failing tests** (one `it` each, in the file's own style):
  1. `lookedAt` joins to `today's checks on 22 stored versions, 3 builds, 2 kept plans, 4 task runs, the model and the sandbox`; with `plans` absent there is no "kept plan"; with `runs` absent no "task run"; `1 kept plan` and `1 task run` are singular.
  2. Ordering by real time: a plan with `updated_at: "2026-12-17T10:00:00.500+00:00"` is listed before a run with `updated_at: "2026-12-17T11:00:00.000000+01:00"` (the same instant minus half a second; a text comparison puts the run first). A row with `updated_at: ""` or `"not a date"` is last, and the rows before it keep their order.
  3. An unknown run status (`"exploded"` cast through `unknown`) gives a row whose state is `exploded` with tone `neutral`, no throw from `conductorOverview` or `attentionItems`, and no attention item.
  4. A paused run with `pause: { kind: "question" }` (no text) has the detail `Open Task Plan to answer it.`; a failed run with no `error`, or an error of only spaces, has `Open Task Plan to see why.`; a plan or run with no `task` is `(untitled)`.
  5. The "Ready for your approval" detail is `Every blocking question is answered and every assumption decided. Open Task Plan to read the plan and approve it.`
  6. A failed run's detail: error `Timeout` and `retryable` gives `Timeout. You can try again.`; `Timed out.` stays `Timed out. You can try again.`; an error of 300 characters ends with `…` and gets no extra full stop.
  7. `taskLabel("😀".repeat(70))` has 60 code points (`Array.from(label).length === 60`), ends with `😀…`, and has no lone surrogate (`/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/` does not match); `taskLabel("   ")` is `(untitled)`.
- [ ] **Step 2: Run them.** Expected: FAIL (`lookedAt` is not exported; the others fail on their own assertions). The 52 existing tests still pass.
- [ ] **Step 3: Implement** in `dashboard.ts`: `lookedAt`; a `whenOf(text)` (`Date.parse`, not a number gives `-Infinity`) used by the sort in `conductorOverview` with an explicit three-way comparator (equal times return 0 so the sort stays stable); a `RUN_STATE[r.status] ?? { state: String(r.status), tone: "neutral" }`; `r.pause.text ?? ""`, `r.error ?? ""`, `taskLabel` taking `string | null | undefined`; the Ready sentence; the full stop rule (`/[.!?…]$/`); a shared `clip(text, n)` counting code points (`Array.from`) used by `taskLabel` and `cut`. CRLF-aware edits.
- [ ] **Step 4: Typecheck and unit tests.** `npm run typecheck`, `npm test`. Expected: clean, all pass (1,114 plus the new ones).
- [ ] **Step 5: Commit** `fix: the Dashboard's logic: times by the clock, one odd row cannot blank it, sentences and cuts (slice CJ, task 2)`.

### Task 3: the page and the browser suite

**Files:**
- Modify: `frontend/src/components/dashboard/Dashboard.tsx`, `frontend/e2e/run.mjs` (the dashboard section)

**Interfaces:**
- Consumes: `lookedAt` from Task 2.
- Produces: no new interface; the browser suite goes from 221 steps to 221 (steps get stricter; none added).

- [ ] **Step 1: Write the stricter checks first** in `run.mjs` and run the suite against the page as it is (build the page as committed after Task 2): 
  - In the step "a plan waiting for answers, a plan ready ...": after `rows.count() === 5`, read `rows.locator("a")` inner texts and assert they equal, in order, `Merge the duplicate customer records`, `Show the tax on its own line`, `Send the stock report by email`, `Add the tax column to the invoice export`, `Round stock counts to whole units`; and assert the first link has a `title` equal to its text.
  - In the step "a task-run list that cannot be read ...": also fake `**/api/builds` as `[]` and `**/api/plans` as one **approved** readable plan (so no attention item can exist), keep the 500 on `**/api/task-runs`, and assert the `status` role element holding `The task runs could not be read: The run list is on fire.` is visible and "Nothing needs you right now." is absent. Unroute the two extra routes in the `finally`.
  Expected: the title assertion FAILS (no `title` yet); the rest pass.
- [ ] **Step 2: Change `Dashboard.tsx`:** `looked` becomes `lookedAt({ checkedVersions, builds: (builds.data ?? []).length, plans: conductor.plans?.length, runs: conductor.runs?.length })`; the row link gets `title={r.label}`.
- [ ] **Step 3: Build and run the whole browser suite** (commands in Global Constraints). Expected: 221 of 221, exit 0; read the screenshots `36p` once.
- [ ] **Step 4: Break proof** (one run, three breaks in the page, restored with `git checkout --`): remove the `title`, make `lookedAt` ignore `plans`, and drop `...conductor.problems` from the page's `problems`; each must be caught by its step or by the unit test (the third by the stricter 500 step: the problem message or "Nothing needs you right now."). Record the result.
- [ ] **Step 5: Commit** `test: the browser suite checks the Task Conductor card's row order and an unreadable list for real (slice CJ, task 3)`.

### Task 4: roadmap, docs, review, gates

**Files:**
- Modify: `docs/roadmap.md` (the stale "Next" sentence of the Product row and a slice CJ sentence), `docs/dashboard.md` (one paragraph: what CJ changed), `README.md` only if a number it quotes changed, this plan (a Result section)

- [ ] **Step 1: Docs.** Replace the sentence in the Product row that starts `**Next: development goes on with the known gaps listed in each slice's Limits` and ends `(see the end of this row).**` with one that says the audit of the documented limits is finished (all ten items built, slices BW to CH), that slice CJ closed the small leftovers of slice CI and the third walk, and that what is built next is the owner's decision. Add the slice CJ sentence before the final `**Next:**` of that row (what changed, the numbers, the gates). Update `docs/dashboard.md`'s limits (the minors now fixed are removed from "not verified"; the hosted "Loading" flash and the keyboard-reachable full time stay listed).
- [ ] **Step 2: Whole-branch review** by a fresh reviewer on the most capable model (the diff from the design commit, the spec, the Review Focus). Fix Critical and Important findings test-first; list the Minor ones.
- [ ] **Step 3: All gates.** `python -u scripts\gates.py --live` from the repository root, one log, one Monitor, no edits while it runs. Expected: every gate passed, exit 0.
- [ ] **Step 4: Result section, memory note, commit.** Pushing waits for the owner's word.

---

## Result (2026-12-18)

All four tasks are built, independently reviewed, fixed and green. **Not pushed:** the owner is asked.

**Commits** (all on main, no branch): task 1 `be9bc24`, task 2 `fd25d0b`, task 3 `abee2f1` and `22e52d0`, task 4 docs `7827fac`, the review's fix pass `03a5b95`.

**Numbers.** 5 new backend tests (`test_query.py`), 8 new web unit tests (60 in `dashboard.test.ts`, 1,122 in all), browser suite 221 of 221 (no step added; two steps stricter). **All gates passed in one run with `--live` on `03a5b95`** (exit 0, 43 minutes): web typecheck, web 1,122, backend 9,741 passed / 48 skipped (9:17), browser 221 of 221 (4:12), Linux git 9,660 passed / 129 skipped (4:46), live tests 63 passed (24:29). This is the first clean full browser run of the final code: an earlier full run of the fix was spoiled by Modern Standby (`ERR_NETWORK_IO_SUSPENDED`, 214 passed, 7 failed, all in the minutes the network was suspended) and is not counted.

**Red before green (task 3).** The stricter checks on the page as committed: 220 passed, 1 failed (the missing hover title). Four deliberate breaks, all caught: the title removed (the row step), `...conductor.problems` dropped from the page (the stricter 500 step), `lookedAt` ignoring the plans (its unit test; the browser suite alone did not see it), and the page no longer handing `lookedAt` the plans and runs (caught by nothing until a sentence check was added to the 500 step; it now fails with the sentence the page actually said). Task 3 was committed before its break proof because the plan's way of restoring (`git checkout --`) would have erased uncommitted work.

**The independent review** (a fresh reviewer on the most capable model, read-only, with this plan's Review Focus): no Critical, one Important, seven Minor. Every Review Focus item held. The Important one was in my own added assertion: the 500 step still used the machine's real sandbox, so on a machine with no sandbox it failed for a reason that was not the page's, and with any other item on the card its "not nothing" check passed whatever the page did. It was shown first by a run that pretended there was no sandbox (219 passed, 2 failed: the step, and the "no console errors" step after it); the step now answers the sandbox, the model and the library checks as fine, asserts the card holds no item besides the problem, and passes on the same pretend machine.

**Rulings I made**
- Worked on main with no branch (the project's standing rule). Cost if wrong: none; nothing is pushed.
- Committed task 3 before its break proof (above). Cost if wrong: none.
- Added one assertion to an existing browser step (the page hands `lookedAt` the lists it read) after the break proof showed a hole. Cost if wrong: a browser assertion that depends on the page's state; it passed on every run.
- Re-graded four of the reviewer's Minor findings to wording fixes in the docs, because each was a sentence in the docs that was untrue or incomplete (a combined emoji can still be cut; the hover title is the 60-character label; "the model and the sandbox" is named while loading; the Python form of an unresolved import). No guard test for these: they are caveats, not facts a test can check. Cost if wrong: the wording could drift.
- The reviewer's "declined to judge" lines all stand as out of scope (spec non-goals, older behaviour or unrealistic). One was not checked: a time with no offset is read as local time by `Date.parse`; plans and runs carry an offset, but that was not re-verified. Cost if wrong: such a row could sort by the local clock; it still sorts and never throws.

**Deferred minors**
- The full-stop rule gives an odd ending for an error that ends in a quote or bracket after its stop, or in `:` or `,` (listed in `docs/dashboard.md`).
- `graph stats` prints a very long import specifier whole (no clip).
- The browser row-order check cannot tell clock order from text order (all fake times share one format); the unit test covers it.
- "The model and the sandbox" is named in the "nothing needs you" sentence while they are loading or after a failed call (older behaviour; listed in `docs/dashboard.md`).
- When the 500 step fails, the "no console errors" step after it fails too (the deliberate 500 is taken out of the list after the try block): noise in a failure report, never a wrong pass.
