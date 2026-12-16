# Slice CB: "Check the change" can check this repository itself (plan)

> For agentic workers: use superpowers:executing-plans (native, inline). Steps use `- [ ]`.

**Goal:** a change to this repository gets a real before-and-after check in the sandbox, by running only the tests named for the changed files, with every limit said in words.
**Spec:** [2026-12-15-check-this-repo-design.md](../specs/2026-12-15-check-this-repo-design.md). **Audit:** item 6 of [the audit](2026-12-14-limits-audit.md).
**Tests:** backend `/c/dev/venvs/aiskills/Scripts/python.exe -m pytest -n 6 -p no:cacheprovider <files>` from `backend/` (never add `-q`: `pyproject.toml` has it); web `NEXT_TELEMETRY_DISABLED=1 npx vitest run <files>` from `frontend/`.

## Global constraints

- Selection is by file **name** only: no file is opened, nothing says "covers", "tests this" or "safe". Every sentence that names the selection also says the match is by name.
- `scope` is present in a record, a view or a report **only when it is "changed"**; a missing `scope` is "all" (existing tests pin exact dict shapes).
- Nothing is run and nothing is installed when no test file is named.
- `check_copy.py`, `checks.py`, `task_checks.py`, `api/task_runs.py`, `taskCheck.ts`, `PlanCheck.tsx` are CRLF: edit with a helper that keeps the file's ending. Tests and docs are LF.
- A test that starts a real git skips itself with `git is not on this machine` (the new test modules that run `run_checks` on a git project carry it).
- The window for vitest moves (3.1 up to 5.x); 6 and later stay refused as untried.

## Review Focus

- `select_tests`: a changed file whose stem is a prefix of another (`checks.py` and `test_checksum.py`), a name with spaces, `..`, a leading dash or glob characters (never passed on), a test folder inside `node_modules`, a link, a changed file outside the folder.
- Before-run and after-run get the **same** files, plus after it the ones the change makes; a new test file is never in the before-run.
- No install and no run when nothing is named; the verdict rule is unchanged (a test that fails after and not before).
- A partial run must reach the headline, never a bare "No problem found".
- The record shape: no `scope` key for "all"; old records still load; a hand-built request with `scope: "everything"` is dropped, not trusted.
- vitest: the report file is on the scratch disk, the exit code is vitest's own, a file name is an argument (`"$@"`) and never part of the script text.
- The 900,000-byte cap stays under the sandbox's 1,000,000-byte keep.

## Task 1: selection by name (test first)

**Files:** `backend/skillforge/conductor/check_copy.py` (`select_tests`, `Selection`, `SCOPED_COMMANDS`); test `backend/tests/test_check_scope.py` (19).

- [x] RED then GREEN: pytest and JS naming rules, new test files, `__init__`/docs/json/css select nothing, `unplain`, `outside`, `cut` at 200, `unnamed`, links and dependency folders skipped.

## Task 2: scope in the check (test first)

**Files:** `backend/skillforge/conductor/checks.py`; test `backend/tests/test_checks_scope.py` (20).

- [x] RED (`run_checks() got an unexpected keyword argument 'scope'`) then GREEN: `file_args` per suite, same files before and after, new files after only, nothing named = no run and no install, the partial-run line in `did_not_run` and the headline, refusals for commands that take no file names, report shape.

## Task 3: the request, the service and the API (test first)

**Files:** `builder/check_request.py`, `builder/task_checks.py`, `api/task_runs.py`; tests `test_task_checks_scope.py` (11), `test_task_checks_api.py` (offer keys), `test_check_request_js.py`.

- [x] preview offers carry `selection` (null for a command that takes no file names); `request_of` keeps only a real `"changed"`; HTTP 422/400/201.

## Task 4: vitest 5 and the output cap

**Files:** `checks.py` (`VITEST_SCRIPT`, window 3.1 to 5.x, `TEST_LIMITS`), `check_parse.py` (`REPORT_MAX`); tests `test_checks_jest.py`, `test_checks_scope.py`, `test_check_request_js.py`.

- [x] Measured first (spikes in the real sandbox, see the design note), then built; a 1,016-test report fits and parses.

## Task 5: the page (test first)

**Files:** `frontend/src/lib/types.ts`, `taskCheck.ts`, `components/plan/PlanCheck.tsx`; tests `lib/taskCheckScope.test.ts` (19), `components/plan/PlanCheckScope.test.tsx` (12).

- [x] RED (13 failed, then 6 failed) then GREEN: the choice only for an offer with a selection, cleared when another offer is picked, sent only when "changed", the request line and the list of test files that ran.
- [x] `e2e/run.mjs`: the output-cut sentence now says 900,000; a new browser step runs the choice end to end against the real server (a changed file outside the folder: nothing named, nothing run, nothing installed).

## Task 6: real proof in the real sandbox (recorded in `docs/check-this-repo.md`)

- [x] The frontend (vitest 5.1.1, `taskCheck.ts` broken on purpose) and the backend (pytest, `check_parse.py` broken on purpose), each `tests_regressed` with the failing tests named, and what did not run said. (Recorded in the doc; run again as the two tests of `test_check_this_repo_live.py`.)
- [x] The live tests with `SKILLFORGE_LIVE_NETWORK=1`: vitest 3.2.4, 4.1.12 (5.1.1 is proved on this repository's own frontend: the container's npm crashes on the synthetic project's lockfile, see the doc), jest 29.7 and 30.5, the scoped test, the output-flood test. **24 passed, 0 skipped, 23 min 55 s, exit 0**, all three live files in one run, this session.

## Task 7: gates, breaks, review, docs

- [x] Deliberate breaks: 56, 55 caught (4 of them only after 5 new tests found real gaps), 1 equivalent mutant (B10, dead guard).
- [x] Full gates: backend `-n 6` **9,391 passed / 48 skipped**, web **1,077 in 52 files** and a clean typecheck, browser **216 of 216** on side ports 3100 and 8100.
- [x] One fresh independent read-only review; findings fixed test-first (see "Final review").
- [x] Docs: `docs/check-this-repo.md`, `check-the-change.md`, `js-test-runners.md`, `README.md`, `roadmap.md`, audit row 6; committed in logical commits. **Not pushed:** the push waits for the owner.

## Result

Built in seven tasks, test-first, on `main` (the owner's one-branch rule); the code in four commits, the review's fix and the documents in their own.

| Check | Result |
|---|---|
| Backend, the whole suite (`-n 6`, no `-q`, exit code kept) | **9,391 passed, 48 skipped, 0 failed**, exit 0 (slice CA ended at 9,301); run twice, before and after the review's fix |
| Web unit tests, typecheck | **1,077 passed** in 52 files (CA: 1,035), `npm run typecheck` exit 0 |
| Browser suite (Edge, side ports 3100 and 8100, the real API, rebuilt first) | **216 passed, 0 failed** (CA: 215) |
| The live tests (real sandbox, real registry), three files in one run | **24 passed, 0 skipped**, 23 min 55 s |
| Deliberate breaks | **59, 58 caught.** 51 of the first 56 at once; 4 survived and were real gaps in the tests (B12 the one budget shared by existing and new files, B15 a new file with an unusual name, B16 an unescaped dot in the `pulled` count, B32 the refusal that must come before any work), each got a test and was then caught; 1 (B10) changes nothing (a guard in `_named_for` that `select_tests` never reaches). B44 to B46 came with the review's fix, all caught. |
| Independent review (a fresh reader, read-only, the most capable model, 22 tool calls) | 0 Critical, 1 Important (fixed, reproduced first), 8 Minor (deferred, below) |

### What the measuring found that the audit did not say

See [the design](../specs/2026-12-15-check-this-repo-design.md) and [check-this-repo.md](../../check-this-repo.md): two of the audit's four reasons were wrong for this repository, vitest 5 needed only `--outputFile`, and the whole-suite limits cannot be fixed by a longer cap, so the slice runs the tests named for the changed files.

## Final review

| # | Finding | What was done |
|---|---|---|
| I1 (Important) | vitest reads a name as a filter on a path. The names of test files the change makes went only to the run after the change, so a new `Panel.test.ts` also picked an existing, already failing `Panel.test.tsx` in that run alone: a false `tests_regressed` for a file the change never touched (the `jsdom` tests of this repository cannot start in the box, so adding `X.test.ts` beside `X.test.tsx` triggers it). | Reproduced with the reviewer's probe (the before-run got one name, the after-run two). Fixed test-first: `SuiteCommand.names_are_filters`, vitest's before-run gets the same names; a new file's name alone is still no run before the change. Three new tests (the fix, the guard for "only new files", jest keeps whole paths); breaks B44 to B46 caught. |
| M6 | Documents unfinished or inexact (a placeholder in the README, "lists what was not run" when it counts them, a script shown without `2>/dev/null`). | Fixed while finishing the documents. |
| M1 to M5, M7, M8 | Deferred minors: the `pulled` count is case-sensitive but vitest is not; a `test*.py` source file is read as a test file; `.vue` and `.svelte` select nothing and are not listed as unnamed; "ran" is counted from the names given to the runner; the preview selects on the real folder and the run on the copy; the finished check does not repeat the whole "by file name only" sentence; a bare `cat` of vitest's report. A headline can also end with two full stops after the "pulled" sentence. | Listed under "Limits, plainly" in [check-this-repo.md](../../check-this-repo.md). Each errs toward saying less than is true. |

**Rulings I made** (in the ledger): stay on `main`; B10 is an equivalent mutant; Task 6 uses this session's combined live run; the code was committed before the review (it needs a commit range) and not pushed; the reviewer's declined-to-judge lines (jest `testPathIgnorePatterns`, the live figures it could not check, the one unexplained vitest 3.2.4 failure, fixture test files, non-code changes, the old "No problem found" badge) all stand.
