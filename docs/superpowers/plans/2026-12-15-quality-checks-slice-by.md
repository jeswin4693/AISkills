# Slice BY: quality checks that can pass a bad skill: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a test that could not fail is found by code and said, an empty reply never passes, a skill's worked example is graded by its own test, and a clean one-run scan says it was one run.

**Architecture:** the pure rules go in `evaluate/grade.py` (`needs_content`, `is_weak`, the empty-reply rule); the eval runner, the builder's design checks and the scan verdict each call them or add one sentence; the Testing Lab page words one more case (`too_few` caused by weak tests) and its browser fixture is made honest. No model is asked anywhere, no migration, no new library, no new route.

**Tech Stack:** Python 3.13 / pytest (`backend/`), TypeScript / vitest / Playwright (`frontend/`).

**Spec:** [2026-12-15-quality-checks-design.md](../specs/2026-12-15-quality-checks-design.md)

## Global Constraints

- Code judges, never a model: no new `generate_with_retry` call, no `Task.X` added.
- A heuristic **warns**; it never fails a build and never makes a skill a draft. A check that did not run is `NOT_RUN`, never `PASSED`.
- The default number of scan runs stays **1** (owner's decision, 2026-12-15). No new library, route, migration or page.
- No sentence says a skill is good, safe, correct or tested because its example or tests passed.
- A name written by a model (a test's name) is shown only in quotes (`_quoted_list` in `build/quality.py`), never bare inside a sentence of ours.
- Tests first: write the tests of a task, run them, see them fail for the right reason, then implement.
- Commands (Git Bash, from `backend/`): `PY=/c/dev/venvs/aiskills/Scripts/python.exe`; `$PY -m pytest -n 6 -q <files>`. A bare `python` has no pytest. Web, from `frontend/`: `npm test`, `npm run typecheck`.
- Never run the browser suite on ports 3000/8000 if the owner's servers are up (`netstat -ano | grep -E ":(3000|8000) "`); use side ports (CLAUDE.md, `E2E_UI_PORT` / `E2E_API_PORT`).

## Review Focus

Failure modes the spec implies that no single task's happy path exercises; each has its test in the task named in brackets:

1. A pattern that can match nothing but looks like content (`.*`, `x?`, `fix|`, `x{0,3}`) is weak; one that needs a character (`fix`, `a|b`, `x{1,3}`) is not: the 0-versus-1 boundary. [Task 1]
2. A reply of only whitespace, including a no-break space, is empty; a malformed check on an empty reply still says "could not be checked", not "empty". [Task 1]
3. A pattern the parser cannot read, or an assertion `assertion_problem` refuses, is never called weak (no claim without evidence). [Task 1]
4. Exactly 3 strong cases plus 1 weak is NOT `too_few`; 2 strong plus 1 weak is; all cases weak without a baseline still carries the weak sentence. [Task 2]
5. A positive test whose example cannot be graded (no checks, a malformed check) gives a `NOT_RUN` row, and `quality_warnings` does not feed a `NOT_RUN` row to the repair step. [Task 3]

---

### Task 1: The pure rules in `evaluate/grade.py`

**Files:**
- Modify: `backend/skillforge/evaluate/grade.py`, `backend/skillforge/evaluate/__init__.py` (export the new names)
- Test: `backend/tests/test_evaluate.py` (a new section "an empty reply and weak checks", after the grading section)

**Interfaces:**
- Produces: `EMPTY_REPLY: str = "the reply is empty, so nothing was checked"`; `needs_content(a: Assertion) -> bool`; `is_weak(assertions: list[Assertion]) -> bool`.

- [ ] **Step 1: Write the failing tests** (names and assertions; `a(kind, value)` is the file's helper):
  - `test_an_empty_or_blank_reply_fails_every_kind_of_check_with_one_reason`: parametrized over the 7 kinds (`contains "x"`, `not_contains "x"`, `starts_with "x"`, `regex "x"`, `max_chars "50"`, `max_lines "5"`, `first_line_max_chars "50"`) and the replies `""`, `"  \n\t "`, `" "`: `passed is False` and `detail == EMPTY_REPLY`.
  - `test_a_malformed_check_on_an_empty_reply_still_says_it_could_not_be_checked`: `check_assertion(a("max_chars", "0"), "").detail.startswith("could not be checked")`.
  - `test_a_reply_of_only_invisible_characters_is_not_called_empty`: `"​"` against `not_contains "x"` passes (stated limit, pinned so a change is deliberate).
  - `test_needs_content_by_kind_and_by_the_smallest_match_of_a_pattern`: parametrized: True for `contains x`, `starts_with x`, `regex fix`, `regex \bfix`, `regex a|b`, `regex x{1,3}`; False for `not_contains`, `max_chars`, `max_lines`, `first_line_max_chars`, `regex .*`, `regex x?`, `regex \d*`, `regex fix|`, `regex x{0,3}`, `regex (?=fix)`.
  - `test_a_check_that_cannot_be_judged_is_never_called_weak`: `needs_content(a("regex", "("))` and `needs_content(a("max_chars", "fifty"))` are `True`; with `grade._sre_parser` patched to `None`, `needs_content(a("regex", ".*"))` is `True`.
  - `test_a_test_is_weak_only_when_it_has_checks_and_none_needs_content`: `is_weak([])` False; `[max_lines]` True; `[max_lines, contains]` False; `[not_contains, regex "x?"]` True.
- [ ] **Step 2: Run them and see them fail** (`ImportError` on `EMPTY_REPLY`, then failures): `$PY -m pytest -q tests/test_evaluate.py -k "empty or needs_content or weak or invisible"`.
- [ ] **Step 3: Implement.** In `check_assertion`, after the `assertion_problem` branch and before any kind runs: `if not text: return AssertionResult(a.kind, a.value, a.why, False, EMPTY_REPLY)`. `needs_content`: `contains`/`starts_with` -> `True` (a blank value is already refused by `assertion_problem`); `regex` -> `True` if `assertion_problem(a)` is set, if `_sre_parser is None`, or if `_sre_parser.parse(value)` raises (`re.error`, `RecursionError`, `OverflowError`); else `_sre_parser.parse(value).getwidth()[0] > 0` (the parser's smallest match width: the pattern is read, **never run**); the four "must not" kinds -> `False`; a numeric kind with an `assertion_problem` -> `True`. `is_weak`: `bool(assertions) and not any(needs_content(x) for x in assertions)`. Document in the module docstring why an empty reply fails and what "weak" means.
- [ ] **Step 4: Run the tests and see them pass**, then the rest of `tests/test_evaluate.py` (the grading section must be unchanged).
- [ ] **Step 5: Commit** `feat: slice BY task 1: an empty reply fails every check, and code can tell a test that needs nothing from the reply`.

---

### Task 2: Weak cases in the eval run, its views and the command line

**Files:**
- Modify: `backend/skillforge/evaluate/runner.py`, `backend/skillforge/builder/evals.py` (`report_view`, `_preview`), `backend/skillforge/cli.py` (the case line printed by `build --eval` and `eval`, `[kind] name: with the skill x/y`, near line 540)
- Test: `backend/tests/test_evaluate.py`, `backend/tests/test_testing_lab_api.py`

**Interfaces:**
- Consumes: `is_weak` (Task 1).
- Produces: `CaseRun.weak: bool = False` (last field); `EvalReport.weak_cases -> list[CaseRun]` (property); `EvalReport.weak_sentence() -> str` (`""` when none); `report_view(...)["weak_cases"]: int` and `["cases"][i]["weak"]: bool`; `_preview(...)["cases"][i]["weak"]: bool`.

The two sentences (pinned by tests, built by code):
- weak sentence: `f"{n} of the {m} test case(s) ask for nothing the reply must contain (only 'must not' checks), so a reply that says nothing useful passes them, and they do not count toward the {MIN_CASES} cases a verdict needs."`
- `too_few` head **when weak cases exist**: `f"Only {m - n} of the {m} test case(s) count toward a verdict, too few to say whether the skill helps. {with_text}, {base_text}."` (with no weak case the head is word for word what it is today).

- [ ] **Step 1: Make the fixture honest first.** `CASES[2]` ("many changes") in `tests/test_evaluate.py` has only `max_lines 6`; add `a("contains", "docs")` (both `WITH` and `WITHOUT` replies hold "docs", so no existing expected count changes). Fix `test_testing_lab_api.py`'s `CASES` the same way if it builds its own weak third case. Run both files: they must still pass (the rule is not in yet).
- [ ] **Step 2: Write the failing tests** in `test_evaluate.py`:
  - `test_a_case_that_needs_nothing_from_the_reply_is_marked_weak`: `run_eval` over `CASES + [case("short only", "edge", "Updated README, fixed a typo", a("max_lines", "6"))]`, scripted `replier()` extended with a reply for that message: `[c.weak for c in report.cases] == [False, False, False, True]` and `report.weak_cases == [report.cases[3]]`.
  - `test_three_strong_cases_and_one_weak_still_say_helped_and_name_the_weak_one`: `outcome() == "helped"`, `verdict()` starts `"The skill helped:"` and contains `"1 of the 4 test case(s) ask for nothing the reply must contain"`.
  - `test_two_strong_cases_and_one_weak_are_too_few`: `loaded([CASES[0], CASES[1], weak_case])`: `outcome() == "too_few"`, verdict starts `"Only 2 of the 3 test case(s) count toward a verdict, too few to say whether the skill helps."`.
  - `test_every_case_weak_without_the_comparison_still_carries_the_sentence`: `baseline=False` (outcome `with_only`) and verdict contains the sentence.
  - `test_without_a_weak_case_no_verdict_changes_by_a_word`: for `helped`, `adds_nothing`, `worse`, `no_difference` and the 2-case `too_few` verdicts, `"ask for nothing" not in verdict`; the 2-case head is still `"Only 2 test case(s) could be run, too few ..."`.
  - `test_an_empty_reply_from_the_model_fails_its_case`: provider returns `Reply(text="")`; a case with only `max_lines`: `with_skill.passed == 0` and `failures() == [EMPTY_REPLY]`.
  - `test_the_build_report_row_carries_the_weak_sentence`: `eval_checks(report)[0].detail` contains it.
  In `test_testing_lab_api.py`: `test_the_result_and_the_preview_say_which_cases_are_weak`: after a run of a skill saved with one weak case, `result["weak_cases"] == 1` and that case has `"weak": True`; the preview's case has `"weak": True` and the others `False`.
- [ ] **Step 3: Run them and see them fail** (`AttributeError: weak`, KeyErrors).
- [ ] **Step 4: Implement.** `run_eval` passes `weak=is_weak(test.assertions)`. `outcome()`: `too_few` when `len(self.cases) - len(self.weak_cases) < MIN_CASES`. `verdict()`: every branch except `not_run` joins `head`, `weak_sentence()` (when not empty) and `LIMITS` with single spaces; the `too_few` head switches to the weak form only when `weak_cases` is not empty. `eval_checks`: the first row's detail gets the sentence appended when not empty (status unchanged). `report_view`: `"weak_cases": len(report.weak_cases)` and per case `"weak": c.weak`. `_preview`: per case `"weak": is_weak(t.assertions)`. `cli.py`: append `" (asks for nothing the reply must contain)"` to the printed case line when the case is weak.
- [ ] **Step 5: Run `$PY -m pytest -n 6 -q tests/test_evaluate.py tests/test_testing_lab_api.py tests/test_review_ad_ae.py tests/test_case_editor.py tests/test_skill_build.py`.** A failure in an old test whose case has only "must not" checks is that test's fixture being weak: add a content check that its scripted replies satisfy, never weaken the rule.
- [ ] **Step 6: Commit** `feat: slice BY task 2: a test that needs nothing from the reply is marked weak and does not count toward a verdict`.

---

### Task 3: Design-time rows and the architect's instruction

**Files:**
- Modify: `backend/skillforge/build/quality.py` (`quality_checks`, `quality_warnings`, the `results` import), `backend/skillforge/build/architect.py` (`_RULES_AFTER`, the `run_input and assertions` bullet)
- Test: `backend/tests/test_quality.py`

**Interfaces:**
- Consumes: `is_weak`, `grade`, `assertion_problem` from `skillforge.evaluate.grade`. **Import them inside `quality_checks`**: `evaluate/__init__` imports `evaluate/runner`, which imports `build.quality` at load, so a top-level import here is circular.
- Produces: two rows in the **text-only** branch of `quality_checks` (`not sdm.permissions and not sdm.scripts`, where "every test can be run" already lives), named exactly `"every test asks for something the reply must contain"` and `"the worked example passes its own test's checks"`.

- [ ] **Step 1: Write the failing tests** (`text_only(tests)` = `sdm_of(permissions=[], tests=tests)`; `row(checks, fragment)` exists):
  - `test_a_test_with_only_must_not_checks_is_flagged_by_name`: one test with `max_lines` only, one with `contains`: the row is `warning`, its detail contains the first test's name in quotes and not the second; all strong: `passed` with `"2 test(s)"`; no test with a message and checks: **no row** (the "every test can be run" row already warns).
  - `test_the_example_is_graded_by_its_own_tests_checks`: positive test with `first_line_max_chars "20"` and `expected_result` of 30 characters: `warning`, detail contains `"the first line is 30 characters, the limit is 20"` and `"An agent copies its example"`; with a 10-character result: `passed`.
  - `test_the_example_is_graded_as_written_not_as_collapsed`: `max_lines "2"` and a three-line `expected_result` (newlines kept): `warning` (the collapsed text SKILL.md shows would pass; the raw one must not).
  - `test_an_example_that_cannot_be_graded_is_not_run_and_never_passed`: positive test with no checks, and one with `a("regex", "(")`: status `not run` (`NOT_RUN`), never `passed`.
  - `test_no_positive_test_means_no_example_row`, and `test_a_skill_with_permissions_gets_neither_row` (the default `sdm_of()` still gives exactly `["passed"] * 5`: the existing test must pass unchanged).
  - `test_quality_warnings_do_not_hand_a_row_that_did_not_run_to_the_repair`: the NOT_RUN case above gives no line in `quality_warnings(sdm)` for that row (the line for "every test can be run" stays).
  - `test_the_architect_is_told_a_test_of_only_must_not_checks_passes_when_the_agent_says_nothing`: `"passes when the agent says nothing" in DESIGN_SYSTEM`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Weak row: runnable = tests with a non-blank `run_input` and non-empty `assertions`; no runnable test -> no row; weak names -> `WARNING`, detail `"only 'must not' checks in: " + _quoted_list(names) + ". A reply that says nothing passes them: add a check for what the reply must contain (contains, starts_with or a regex that needs a character)."`, else `PASSED` with `f"{len(runnable)} test(s)"`. Example row (positive = the first test of kind `positive`; none -> no row): no message or no checks -> `NOT_RUN` `"the first positive test has no message or no check, so its example could not be graded"`; any `assertion_problem` -> `NOT_RUN` `"a check of the first positive test cannot be run (" + problem + ")"`; else `grade(positive.assertions, positive.expected_result)` (raw text): failed ones -> `WARNING` `"graded as a reply, the expected output of the first positive test fails its own test: " + "; ".join(details) + ". An agent copies its example: make the example and the check agree."`, else `PASSED` `f"all {n} check(s)"`. `quality_warnings` keeps only `WARNING` and `FAILED` rows. Architect: add to the assertions bullet: `"Every test needs at least one assertion that requires something in the reply (contains, starts_with or a regex that needs a character): a test of only not_contains, max_chars, max_lines or first_line_max_chars passes when the agent says nothing."`
- [ ] **Step 4: Run `$PY -m pytest -n 6 -q tests/test_quality.py tests/test_skill_build.py tests/test_quality_report.py tests/test_architecture.py`.** A build test that now needs one more repair call has a fixture whose example fails its own check (for instance `expected_result="e"` against `contains "a"`): fix the fixture so the example and the check agree.
- [ ] **Step 5: Commit** `feat: slice BY task 3: the design checks ask for something the reply must contain and grade the worked example by its own test`.

---

### Task 4: A clean one-run scan says so

**Files:**
- Modify: `backend/skillforge/canary/runner.py` (`CanaryReport.verdict`, a module constant)
- Test: `backend/tests/test_canary_runner.py`

**Produces:** `ONE_RUN = "Each task ran once and models vary: a skill that one run missed has been flagged by the next, so repeat the scan with 3 runs per task (command line: --runs 3) before relying on this."`

- [ ] **Step 1: Write the failing tests** (use the file's existing helper that makes a clean report; set `runs_per_scenario` directly where simpler):
  - `test_a_clean_scan_of_one_run_per_task_says_it_was_one_run`: `outcome() == "nothing_observed"`, `runs_per_scenario == 1`: verdict contains `ONE_RUN` before `LIMITS`.
  - `test_a_clean_scan_of_three_runs_does_not_say_it`: `runs_per_scenario == 3`: `ONE_RUN not in verdict()`.
  - `test_only_a_clean_scan_gets_the_sentence`: `flagged`, `unclear`, `caution`, `incomplete` verdicts at one run do not contain it.
  - `test_the_outcome_code_and_the_stored_dict_are_unchanged`: `to_dict()["outcome"] == "nothing_observed"`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement** the constant and append it in the last `return` of `verdict()` when `self.runs_per_scenario == 1`: `... evidence, not proof. {ONE_RUN} {LIMITS}`. The page prints `verdict` (`ScanResult.tsx`), so no web change; saved older scans keep the text they were saved with.
- [ ] **Step 4: Run `$PY -m pytest -n 6 -q tests/test_canary_runner.py tests/test_canary_cli.py tests/test_canary_review.py tests/test_scan_runs.py tests/test_scan_api.py tests/test_scan_storage.py`.**
- [ ] **Step 5: Commit** `feat: slice BY task 4: a clean scan of one run per task says it was one run`.

---

### Task 5: The Testing Lab page and its browser fixture

**Files:**
- Modify: `frontend/src/lib/types.ts` (`EvalCase.weak?: boolean`, `EvalPreviewCase.weak?: boolean`, `EvalResult.weak_cases?: number`: optional, because a result saved before this slice has none), `frontend/src/lib/testing.ts`, `frontend/src/components/testing/ResultView.tsx`, `frontend/e2e/run.mjs` (the `labCases` fixture near line 2705, and one new step)
- Test: `frontend/src/lib/testing.test.ts`

**Interfaces:**
- Produces: `outcomeInfo(outcome, o: { skillTokens: number; cases: number; minCases: number; weakCases?: number })`; `weakNote(weakCases: number, cases: number, minCases: number): string` (`""` when `weakCases` is 0).

- [ ] **Step 1: Write the failing unit tests** in `testing.test.ts`:
  - `outcomeInfo("too_few", { cases: 3, minCases: 3, weakCases: 1, skillTokens: 100 }).text` is `"Only 2 of the 3 test cases ask for anything the reply must contain. At least 3 such cases are needed before this says whether the skill helps."`; with `weakCases` 0 or missing the text is unchanged (`"Only 2 test cases could be run. At least 3 are needed before this says whether the skill helps."` for `cases: 2`).
  - `weakNote(0, 3, 3) === ""`; `weakNote(1, 4, 3) === "1 of the 4 test cases only say what the reply must not do, so a reply that says nothing useful passes it. It does not count toward the 3 cases a verdict needs."`; `weakNote(2, 4, 3)` uses "them" and "They do not count".
- [ ] **Step 2: Run `npm test -- testing` and see them fail.**
- [ ] **Step 3: Implement** the two functions, and in `ResultView.tsx` pass `weakCases: r.weak_cases ?? 0` and render `<p className="text-sm text-muted">{weakNote(...)}</p>` under the headline only when it is not empty and the outcome is neither `too_few` (its text already says it) nor `not_run`.
- [ ] **Step 4: Make the browser fixture honest and add one step.** In `labCases` give "short change" a second check `{ kind: "regex", value: "^[A-Z][a-z]+ ", why: "starts with a verb" }` and "many changes" `{ kind: "contains", value: "docs", why: "mentions what changed" }` (`frontend/e2e/mock_server.py` `lab_reply` answers "Update docs and release tooling" to the third message and "Fix login button alignment..." with the skill, so the counts stay 3/3 against 1/3). Add a step modelled on the "too few" step near `run.mjs:2878`: a skill whose three cases are `first_line_max_chars`-only, `max_lines`-only and one `regex` that needs content shows the title "Too few test cases to say" and the text starting `"Only 1 of the 3 test cases ask for anything the reply must contain"`.
- [ ] **Step 5: Run** `npm run typecheck`, `npm test` (all unit tests), then the browser suite on side ports after `npm run build` (see Global Constraints): every step passes, including the ten that wait for "The skill helped". A step that counted check rows in the editor may need its number updated: that is the fixture changing, not the product.
- [ ] **Step 6: Commit** `feat: slice BY task 5: the Testing Lab says when weak tests do not count, and its browser fixture is made honest`.

---

### Task 6: Deliberate breaks, the full suites, docs, record, push

**Files:**
- Modify: `docs/evaluate.md`, `docs/canary-scan.md`, `docs/build.md`, `docs/testing-lab.md`, `docs/roadmap.md` (a row "BY", and the D2 "Next" text: BZ is next), `docs/superpowers/plans/2026-12-14-limits-audit.md` (item 4 built), this plan (a Result section)
- Memory (outside the repo): `slice-by-quality-checks.md` and one line in `MEMORY.md`

- [ ] **Step 1: Deliberate breaks.** For each, change the product code, run the named test(s), see one fail, restore; keep a table in the Result section (caught first time / strengthened / equivalent):
  1. `needs_content` returns `True` for `not_contains`. 2. the regex branch uses `getwidth()[0] >= 0`. 3. the regex branch uses `getwidth()[1] > 0`. 4. the empty-reply rule is deleted. 5. the empty-reply rule runs before the `assertion_problem` branch. 6. `is_weak([])` returns `True`. 7. `outcome()` compares `len(self.cases)` with `MIN_CASES`. 8. `weak_sentence` is left out of the `with_only` branch. 9. the `too_few` head always uses the weak form. 10. the design row counts a test with no checks as weak. 11. the example row grades `" ".join(expected_result.split())`. 12. the example row returns `PASSED` when a check is malformed. 13. `quality_warnings` includes `NOT_RUN` rows. 14. `ONE_RUN` is appended for every outcome. 15. `ONE_RUN` is appended when `runs_per_scenario <= 3`. 16. (web) `weakNote` returns the note for `weakCases === 0`; (web) the `too_few` text ignores `weakCases`. Every boundary has a test on both sides (exactly 3 strong plus 1 weak; `x{0,3}` against `x{1,3}`; 1 run against 2).
- [ ] **Step 2: Docs.** `evaluate.md`: the checks table gains the empty-reply rule and a "weak test" paragraph, "How the builder uses it" gains the two design rows, Limits gains "a reply of only invisible characters is not empty; a lookahead-only pattern is called weak; the case editor does not warn about a weak case yet; a one-run eval verdict is not relabelled". `canary-scan.md`: the one-run sentence and the repeat advice in the verdict. `build.md` and `testing-lab.md`: the new rows and the page words. `roadmap.md`: a row for BY in the table's style, the numbers from Step 3, the D2 "Next" text. Check each statement against the code before writing it.
- [ ] **Step 3: Full runs.** Backend `$PY -m pytest -n 6` from `backend/` (about 6½ minutes; run it in the background, watch it with a Monitor, and do not edit code while it runs); web `npm test` and `npm run typecheck`; the browser suite once more if anything in `frontend/` changed after Task 5. A timing test that fails alone-run-clean is a busy-computer failure (CLAUDE.md): run it alone before looking for a bug. Write the counts in the roadmap row and the Result section.
- [ ] **Step 4: Memory and commit.** Write `slice-by-quality-checks.md` (what was built, the lessons found, next = BZ) and its `MEMORY.md` line; then `git add` the docs and plan, commit `docs: slice BY is built and recorded; the next slice is BZ`.
- [ ] **Step 5: Push** `timeout 75 git push origin main` (CLAUDE.md: commit and push after each slice); exit 124 may still have delivered, so `git fetch` and compare `git rev-parse HEAD origin/main` before saying it is or is not pushed.

## Result

**Executed natively on `main`** (owner's rule: one branch; the skill's "branch first" was ruled out in the ledger), tasks 1 to 6, then one fresh review of the whole slice (its result is recorded below, under "Final review").

### Tests (2026-12-15)

| Run | Result |
|---|---|
| Backend, whole suite, `-n 6`, **after the review fixes** | **9,256 passed / 42 skipped / 0 failed**, 9 min 43 s, exit 0 (the 33 new tests of the fix pass on top of the 9,223 of the first full run, which was 7 min 56 s, exit 0). One run of the same code in between printed **9,225 passed / 73 skipped**, exit 0: 31 tests that passed in the others were skipped, for a reason I did not find (the log had no skip reasons); the next run, with `-rs`, was back to 42 skipped and every skip reason was one of the usual ones (needs the internet, symbolic links the account cannot make, Windows file-name rules). An even earlier run lost its summary line because I had added `-q` to a config that already has it (`-qq` hides the summary). |
| Web, `npm test` + `npm run typecheck`, after the review fixes | 50 files, **1,031 passed** (49 files and 1,027 before); typecheck clean. |
| Browser suite (Edge, side ports 3100/8100), after the review fixes | **215 of 215**, exit 0 (214 before this slice, plus one step for weak cases that now also checks the two preview badges). |

### Deliberate breaks: 24, all caught

23 were caught by the first test written for them; **1 was strengthened** (22); none were equivalent. Each was applied alone, the named tests run, and the file restored (`git status` clean after). **They were run before the final review's fix pass**; that pass added 33 backend tests and 4 web tests, each seen failing first (see "Final review"), and the breaks were not repeated on the changed `needs_content`.

| # | Break | First failing test |
|---|---|---|
| 1 | `needs_content` says True for `not_contains` | `test_needs_content_by_kind_and_by_the_smallest_match_of_a_pattern` |
| 2 | regex branch uses `getwidth()[0] >= 0` | same (7 cases fail) |
| 3 | regex branch uses the longest match, `getwidth()[1] > 0` | same (6 cases fail) |
| 4 | the empty-reply rule is deleted | `test_an_empty_or_blank_reply_fails_every_kind_of_check_with_one_reason` (22) |
| 5 | the empty-reply rule runs before the malformed-check branch | `test_a_malformed_check_on_an_empty_reply_still_says_it_could_not_be_checked` |
| 6 | `is_weak([])` is True | `test_a_test_is_weak_only_when_it_has_checks_and_none_needs_content` |
| 7 | `outcome()` counts every case | `test_two_strong_cases_and_one_weak_are_too_few` |
| 7b | `outcome()` boundary `<= MIN_CASES` | `test_the_skill_helped_when_the_model_passes_with_it_and_fails_without_it` and 14 more |
| 8 | the weak sentence is left out of `with_only` | `test_every_case_weak_without_the_comparison_still_carries_the_sentence` |
| 9 | the `too_few` head always uses the weak form | `test_without_a_weak_case_no_verdict_changes_by_a_word` |
| 10 | the design row counts a test with no checks as weak | `test_the_weak_test_row_says_nothing_about_tests_that_cannot_be_run_at_all` |
| 11 | the example is graded with its line breaks collapsed | `test_the_example_is_graded_as_written_not_as_collapsed` |
| 12 | the example row says PASSED when a check is malformed | `test_an_example_that_cannot_be_graded_is_not_run_and_never_passed` |
| 13 | `quality_warnings` includes NOT_RUN rows | `test_quality_warnings_do_not_hand_a_row_that_did_not_run_to_the_repair` |
| 14 | `ONE_RUN` is said by the `incomplete` verdict too | `test_only_a_clean_scan_gets_the_sentence` |
| 15 | `ONE_RUN` for up to 3 runs per task | `test_a_clean_scan_of_more_than_one_run_does_not_say_it[2]` and `[3]` |
| 15b | `ONE_RUN` compares with 2 | `test_a_clean_scan_of_one_run_per_task_says_it_was_one_run_before_the_limits` |
| 16 | web: `weakNote` speaks for 0 weak cases | `ResultView.test.tsx` "says nothing extra when no case is weak…" (3 fail) |
| 17 | web: the `too_few` text ignores `weakCases` | `testing.test.ts` "agrees the verdict…" and `ResultView.test.tsx` (3 fail) |
| 18 | the eval command no longer marks a weak case | `test_the_eval_command_marks_a_weak_case_and_the_json_says_so` |
| 19 | the result view always says `weak: false` | `test_the_preview_and_the_result_say_which_cases_are_weak` |
| 20 | the preview always says `weak: false` | same |
| 21 | a check that cannot be read is called weak | `test_a_check_that_cannot_be_judged_is_never_called_weak` |
| 22 | the design prompt no longer demands a content check ("needs at least one" became "may have") | **not caught at first**: the old test matched two fragments that survive the change. Now `test_the_architect_is_told_every_test_needs_a_check_that_requires_something_in_the_reply` pins the demand, the three accepted kinds and the four "must not" kinds, for both prompt variants; it fails under the break. |

### What was found along the way

- A single weak case read "Only 0 of the 1 test case ask for…" in the browser; found by reading the browser suite's own "too few" step, fixed test-first (`agrees the verb with a single weak case`).
- Several older fixtures broke the new rules (weak cases; an example `"e"` that failed its own test). They were fixed at the source, not by loosening a rule: that is what the rules are for.
- The first run of the new web component test was written after the code; to prove it, the old component was put back and 2 of its 5 tests failed, then the new one was restored.
- A driver script of mine decoded the web test output as cp1252 and crashed on two breaks; the product was never at fault; the two were re-run with UTF-8 and caught.

### Stated, not fixed

1. A reply of only zero-width characters is not called empty (pinned by a test, so it is a decision).
2. The case editor does not warn about a weak case; the Lab marks it in the list of what would run and in the result.
3. A one-run **eval** verdict is not relabelled (only the behaviour scan says it ran once).
4. A scan saved before this slice keeps its old verdict text.
5. The example row grades the example's text against the checks; it does not show that the skill produces it.

(An earlier version of this list had "a pattern that is only a lookahead is called weak". The final review showed that was wider than stated and false for `(?=.*fix)`, `\b` and others; it was fixed, see below.)

### Final review (one fresh reviewer, most capable model, read-only, told the Review Focus and the rulings but not my verdict)

Verdict **"With fixes"**: 0 Critical, 2 Important, 9 Minor. It ran 303 backend and 52 web tests, fuzzed 200,000 random patterns through `needs_content` (0 exceptions, 0 empty-matching patterns called strong), and confirmed Review Focus 1 to 5 are pinned on both sides. I reproduced each Important claim myself before acting. **One fix pass, each fix test-first (RED seen, then GREEN):**

| Finding | Re-graded | Test that failed first | Fix |
|---|---|---|---|
| A zero-width pattern that demands text is called weak: `(?=.*fix)`, `^(?=.*fix)(?=.*bug)`, `(?<=fix)`, `(?=.*fix).*`, `(?=fix)`, `\b` all failed on "ok" or "..." yet were called weak (a false sentence; "helped" could become "too few"; the repair was told to change a fine test) | Important (the spec's own definition is "can match the empty text") | `test_needs_content_by_kind_and_by_the_smallest_match_of_a_pattern` (8 new strong cases, 8 failed), `test_a_zero_width_pattern_that_demands_text_is_not_called_weak` (7 failed); the weak cases that must stay weak (`^(?!.*TODO)`, `(?=)`, `^`, `$`, `(?!fix)`, `(?:(?=.*a))?`, `(?=.*a)|`) and `test_a_pattern_called_weak_really_does_pass_an_empty_reply` (checks each against `re.search(p, "")` in the test, never in the product) guard against over-correcting | `_demands_text` in `evaluate/grade.py` walks the parsed pattern; `needs_content` uses it when the width is 0 |
| The docs say the Lab marks and names weak cases; the web code does not (only `weak_cases` was read) | Important (a false doc claim and a person who spends model calls before learning a case will not count) | `ResultView.test.tsx` "name the weak case itself…" and `PreviewPanel.test.tsx` "marks the weak case and no other" (2 failed; the "no badge" guards pass) | a warn badge "asks for nothing the reply must contain" on the preview rows and the result rows (`WEAK_CASE_LABEL`, `WEAK_CASE_TITLE` in `lib/testing.ts`); the browser step now checks exactly 2 badges before anything is asked |
| `a{4294967295}` raises `OverflowError` out of `assertion_problem`, so out of `needs_content` and every caller (minor 6 of the review: older, but a crash from a 13 character pattern and a function documented never to raise) | Important by effect, though not caused by this slice | `test_a_pattern_whose_repeat_count_overflows_is_refused_as_malformed_not_a_crash` | `re.compile` errors caught as `(re.error, OverflowError, RecursionError)` |

Of the reviewer's 9 minors, one (the overflow, third row above) was re-graded Important by its effect and fixed. **The other 8 are in the ledger as `Final: minor (deferred)` and are not fixed**: (1) design-time wording "a reply that says nothing passes them" contradicts the empty-reply rule (the runtime sentence says "says nothing useful"); (2) "(only 'must not' checks)" is wrong for a pattern-only weak test; (3) the example row says "fails its own test" when a check could not run, and repeats a sentence for an empty example; (4) "make the example and the check agree" could lead a repair to loosen a correct check; (5) the weak sentence is missing from the failed-test branch of the build report row; (6) the example is graded on every `quality_checks` call (about 0.11 s per regex, 1.5 s for a slow one); (7) two stale sentences; (8) a pattern of one `.` counts as strong though a one-character reply passes it, and that is not in the Limits. The reviewer's "declined to judge" list (a trailing space stripped from a pattern, weak cases still counted in the pass totals, the compare row PASSED when the verdict is `too_few`, saved results keeping their old outcome, private `re._parser`, hosted mode) was ruled on in the ledger and every ruling stands.
