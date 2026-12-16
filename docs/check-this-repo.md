# "Check the change" can check this repository itself (slice CB)

"Check the change" ([check-the-change.md](check-the-change.md)) puts a run's proposed edit into a throwaway copy of a project and runs the project's tests before and after, in the sandbox. It could check someone else's small project. It could not check **this** repository: the audit ([item 6](superpowers/plans/2026-12-14-limits-audit.md)) listed four reasons. This slice measured each one in the real sandbox first, then built what was true.

**It never says a change works.** Choosing "only the tests named for the changed files" makes the check weaker than running everything, not stronger, and every place that names the choice says the match is by file name only.

## In plain words

| Question | Answer |
|---|---|
| What is it? | A choice on the **Check the change** panel: **All the tests in this folder** (what it always did) or **Only the tests named for the changed files**. The second runs just the test files whose *names* belong to the files the change touches. |
| Why is it needed? | This repository's tests do not fit the box. The backend suite takes 6½ minutes on six workers (17 on one) and a test run gets 120 seconds; the frontend suite never finished, even with 420 seconds. A person fixing `invoice.py` runs `test_invoice.py`, not the whole ERP test suite; this does the same. |
| How does it work inside? | `conductor/check_copy.py::select_tests` reads **file names only** (it never opens a file) and returns which test files are named for the changed files. `conductor/checks.py::run_checks(scope="changed")` gives that same list to the runner before the change and after it (after it, also the test files the change makes). The report says how many test files ran out of how many. |
| Where is it used? | The Task Plan page, section 9. The request field is `scope` (`"all"` or `"changed"`) on `POST /api/task-runs/{id}/checks`. The model's own check loop (slice AW) keeps asking for all the tests. |
| A simple example | A run changes `backend/skillforge/conductor/check_parse.py`. "Only the tests named" runs `test_check_parse.py` and `test_check_parse_jest.py`, and says "only 2 of 222 test files ran, the ones named for the changed files". |
| An ERP comparison | After a change to the *pricing* module you re-run the pricing tests, not the payroll tests. That is a sensible habit and it is **not** a promise that payroll cannot be affected; the page says the same about names and coverage. |

## What the audit said, and what was true

| The audit's reason | What the check found |
|---|---|
| vitest 5 is refused (the frontend pins 5.1.1) | True, and fixable: vitest 5 only needs its report written elsewhere. Built. |
| A report over about 800 tests is cut (the frontend has 1,016) | True; the cap is raised to 900,000 bytes (about 2,000 tests). But it was not the binding limit, see below. |
| A 120 s test cap (the backend suite takes 6 to 17 minutes) | True, and **not fixable by a longer cap**. Fixed by running fewer tests instead. |
| `src` layouts and `dev-requirements.txt` are not read | **Wrong for this repository.** It has neither: `backend/` is a flat layout with `requirements.txt` and `requirements-dev.txt`, and `conductor/deps.py` already reads every top-level `requirements*.txt`. Nothing built. |

## Which test files are "named for" a changed file

By name only, from the folder the tests start in:

- **Python (pytest):** changed `mod.py` is named for `test_mod.py`, `mod_test.py` and `test_mod_<more>.py`. The `_` ends the name, so `test_checksum.py` is **not** named for `checks.py`.
- **JavaScript and TypeScript (jest, vitest):** changed `mod.ts` is named for `mod.test.<ext>` and `mod.spec.<ext>` in any folder below the folder the tests start in.
- A changed **test file** is named for itself. If it does not exist yet (the change makes it), it is `new`: it runs after the change only, never before.
- `__init__.py`, `__main__.py`, documents, JSON and CSS are named for nothing.
- A file name outside `[A-Za-z0-9_][A-Za-z0-9_.-]*` in any part (a space, a bracket or parenthesis, an `@`, a letter that is not ASCII, a leading dash or dot) is counted as `unplain` and **never passed on** to the command line. If the only test files named are of that kind, the report says so, and not "no test file is named".
- At most **200** test files **and 12,000 characters of names** (a command line has a length limit too, 32,767 characters on Windows, where the box is started through `wsl.exe`); the rest are counted (`cut`) and said.
- **vitest reads a name as a filter on a path, not as a path** (measured: `vitest list --filesOnly Check.test.ts` lists `taskCheck.test.ts` and `PlanCheck.test.tsx`). The check passes whole paths from the folder (`src/lib/taskCheck.test.ts` lists exactly one file), but a path that is part of a longer one still pulls that one in: a `.tsx` next to a `.ts` of the same name, or a file at the top of the folder whose name another file's path contains. `select_tests` knows every test file of the folder, so it counts those (`pulled`) and the report says "N more test files ran too, because vitest reads a name as part of a longer path". jest and pytest are given exact paths and pull nothing in.
- `outside` counts changed files that are not in the folder the tests start in; `unnamed` lists changed code files that no test is named for ("these tests are named for what changed" must never be read as "every change has a test").

The page shows `1 of 3 test files is named for the changed files: tests/test_util.py.` **before** anything starts, and the finished check lists the files that ran. When no run was made (the install failed, or there was no box), it says **"asked for"** instead of "run": the files are stored before anything is installed, so a check that stopped early still has a list, and a list is not a run.

## What the check does with it

1. The files are still as the run read them (as before).
2. The same selected test files run **before** the change; the same files plus the ones the change makes run **after** it. **For vitest the names of the files the change makes are given to the run before the change too** (the final review): vitest reads a name as a filter on a path, so the name of a new `Panel.test.ts` also picks an existing `Panel.test.tsx` beside it, and given to the run after only, that file would run after the change and not before, and a test in it that already failed would count against the change. A name that matches no file yet runs nothing. jest and pytest are given whole paths, which pull nothing in. The verdict rule is unchanged: a test that fails after the change and not before counts.
3. **No test file named:** the tests row is "could not run" with a sentence ("No test file is named for the changed files, so no test was run and no package was installed. To run tests anyway, choose all the tests in the folder."). Nothing is run and **nothing is installed** (an install sends package names to a registry).
4. **Only new test files named:** "nothing to compare with", the same way.
5. **A run before the change in which no test ran is "could not run".** A test file that cannot even start (a jsdom component test in the box; a syntax error) is a failed *file*, not a failed test: the report has one failed file and zero tests. The run after the change fails the same way, and "it failed before it too" would have called that a pass, though nothing was tested (found by the independent review; it applies to every scope). The sentence names the files: `No test ran before the change (exit code 1): frontend/src/x.test.tsx (suite failed), so there is nothing to compare the run after it with.`
6. **A partial run reaches the headline.** `Did not run: Tests, before and after the change: only 1 of 52 test files ran, the ones named for the changed files; the other 51 were not run.` A pass on a part is never read as a pass on the whole.

## vitest 5

Measured in the real box with this repository's frontend (vitest 5.1.1):

| Run | Result |
|---|---|
| the old command | crash: `ENOENT: mkdir '/skill/frontend/.vitest/json'`, exit 1, no report |
| `--outputFile=/tmp/...`, one logic file | exit 0 in 9 s, 58 tests, a 23,041-byte report, the project folder untouched |
| the product's new command, one logic file | exit 0 in 12 s, 58 tests, report parsed |
| one `jsdom` component file | **fails to start a worker** after 67 s, with 512 MB, 1 GB and 2 GB alike |
| the whole suite (50 files, 1,016 tests) | three runs hit the 120 s cap with no output; a run given 420 s still timed out with 12 dots printed |

So one command form is used for every vitest version (`sh -c`, the report on the scratch disk, printed last, vitest's own exit code kept, file names as `"$@"`), the window is **3.1 up to 5.x**, and 6 and later are refused as untried (`vitest 6.0.0 is newer than 5.x, the newest version this check was tried with, so it is not run here.`).

## The request, on the wire and in the record

- `POST .../checks` takes `scope: "all" | "changed"` (a made-up word is a 422). The preview's offers carry `selection` (`null` for a command that takes no file names).
- `scope` is kept in the check's request record **only when it is "changed"**, and appears in the report (`tests.scope`, `tests.selection`) and in the API view only then. A record or report without it is "all", so nothing already saved changes shape and no migration is needed.
- A restarted check re-runs with exactly the scope that was saved.

## Real proof on this repository (2026-12-15, the real sandbox)

The product's own `run_checks` (the real Docker sandbox in WSL, the real package installer and the real registry) was run on a copy of **this repository** with `scope="changed"` and one deliberate break per half. Nothing was written into the repository: the check works on a throwaway copy and the break is only a proposal.

| | Backend | Frontend |
|---|---|---|
| The break | `check_parse.py::clean_output`: `kept[-limit:]` became `kept[:limit]` (the start kept instead of the end) | `taskCheck.ts::outcomeTone`: `nothing_found` returned `"bad"` instead of `"ok"` |
| Command and folder | pytest in `backend` | vitest 5.1.1 in `frontend` |
| Packages | 19 packages from `requirements.txt` and `requirements-dev.txt`, wheels only, installed for the first time in this run | 205 packages, from the saved copy |
| Test files named for the changed file | `tests/test_check_parse.py`, `tests/test_check_parse_jest.py` (**2 of 222**) | `src/lib/taskCheck.test.ts` (**1 of 52**) |
| Before the change | 191 tests ran, 0 failed | 58 tests ran, 0 failed |
| After the change | 191 tests ran, **1 failed** | 58 tests ran, **1 failed** |
| Newly failing, by name | `tests/test_check_parse.py::test_clean_output_keeps_the_end_and_says_it_cut` | `frontend/src/lib/taskCheck.test.ts::how a check reads never calls a check that found nothing 'bad', ...` |
| Verdict | **`tests_regressed`** | **`tests_regressed`** |
| Time | 174 s (most of it the first install) | 24 s |
| What did not run, said in the headline | `only 2 of 222 test files ran, the ones named for the changed files; the other 220 were not run` | `only 1 of 52 test files ran, ...; the other 51 were not run`, and `The changed files compile: No checker for this kind of file` (TypeScript has none) |

So the whole suite (about 6½ minutes on six workers) was not run, a break in a file was found by the tests named for it, and the headline says how much was left out. The tests that did **not** run (the other 220 and 51 test files) could have failed too: that is what "named for" cannot know.

**The same two proofs are now opt-in tests** (`backend/tests/test_check_this_repo_live.py`, `SKILLFORGE_LIVE_NETWORK=1`): both passed (6 min 30 s). They fail in words if the lines they break move on.

**Run again, all together, at the end of the slice** (the three live files one after another, `SKILLFORGE_LIVE_NETWORK=1`, the PC kept awake): **24 passed, 0 skipped, in 23 min 55 s, exit 0** (`test_check_this_repo_live.py`, `test_js_runners_live.py`, `test_checks_live.py`).

**The live runner tests** (`test_js_runners_live.py`, the real registry and sandbox), run after the vitest change:

| | Result |
|---|---|
| jest 29.7.0 and 30.5.2: a break is `tests_regressed` by name; no test files is "could not run"; **only the named test file runs** | passed |
| vitest 3.2.4 and 4.1.12 with the new `sh -c` / `--outputFile` command: a break is `tests_regressed` by name; no test files is "could not run" | passed (so the one command is true for every vitest version tried) |
| vitest 4.1.12, only the named test file runs | passed |
| vitest 3.2.4, only the named test file runs | passed 5 times of 6. **The one failure came in a 38-minute full run, right after a stall of about 20 minutes, and its cause was not kept** (the assertion text was cut; the verdict was `nothing_found`, so the tests did not run). Reruns passed in 42, 47, 49 and 52 seconds, and it passed again in the 24-minute run above (kept awake, no stall). Not explained, not repeated since; a stall that long is what Windows Modern Standby does to a long run, but that was not proved for that one failure. |
| vitest 5.1.1 on a small synthetic project | **did not work, and the case was dropped:** the container's npm 10.9.9 crashes in `npm ci` on that project's lockfile (`Cannot read properties of null (reading 'edgesOut')`), the same bug that makes the test's lockfile need `--legacy-peer-deps`. The product's vitest 5 path is proved on this repository's own frontend instead (above). |
| the flood test (output over the sandbox's keep) and the other live checks of `test_checks_live.py` | passed |

## How it was checked

| Check | Result |
|---|---|
| Backend, the whole suite (`-n 6`) | **9,391 passed, 48 skipped, 0 failed** (slice CA ended at 9,301) |
| Web unit tests, typecheck | **1,077 passed** in 52 files (CA: 1,035), `npm run typecheck` exit 0 |
| Browser suite (Edge, side ports 3100 and 8100, the real API, rebuilt first) | **216 passed, 0 failed** (CA: 215); the new step drives the choice against the real server |
| The live tests (real sandbox, real registry) | **24 passed, 0 skipped**, 23 min 55 s, run again at the end of the slice |
| Deliberate breaks | **59, 58 caught.** 51 of the first 56 were caught at once. 4 survived and were real gaps in the tests (the one budget shared by existing and new files, a new file with an unusual name, an unescaped dot in the `pulled` count, the refusal that must come before any work): each now has a test and was then caught. 1 survived because it changes nothing (a guard in `_named_for` that `select_tests` never reaches). The review's fix added 3 breaks, all caught. |
| Independent review (a fresh reader, read-only, the most capable model) | 0 Critical, **1 Important** (fixed, reproduced first), 8 Minor (deferred, see Limits) |

### What the review found that my own breaks could not

vitest reads each name as a filter on a path. The names of test files the change makes were given only to the run after the change, so a new `Panel.test.ts` also picked an existing `Panel.test.tsx` beside it, in the run after only. If that file already failed (the `jsdom` component tests of this repository cannot start in the box), the check said the change broke a test it never touched (`tests_regressed`). Fixed test-first: for vitest both runs get the same names (`SuiteCommand.names_are_filters`), and a name that matches no file yet runs nothing. A break that removes it is caught by two tests.

## Limits, plainly

- **The whole frontend suite cannot run in the box**, and **`jsdom` component tests (`*.test.tsx` here) cannot start a worker in it** (cause not known; it is not memory). On this repository the frontend check can prove only the plain-Node tests (`src/lib/*.test.ts`).
- **A test file is "named for" a changed file by its name only.** A change to a file that nothing is named for is not tested at all, and a change that breaks a distant caller is not seen. The report lists the changed files no test is named for.
- **vitest takes names as substring filters.** The check counts the extra files it finds by name (`pulled`), so "only N test files ran" is a count of the files the name filters match. It is worked out from the names before the run, not read back from vitest's report; a dependency folder is skipped by the walk, and vitest leaves those out by default as well.
- vitest 5 prints a warning on standard error that the box shows instead of the JSON; the verdict is read from the JSON.
- **Selection is for pytest, jest and vitest only.** `unittest` and Node's own runner are not given file names by this check (they could take them; it was not built), so asking for "only the tests named" there is refused in words.
- A project outside the copy limits (5,000 files, 50 MB) is still refused; a test run still stops after 120 seconds. **This repository is at 76% of the size limit:** a copy of it holds about 1,390 files and 38 MB, of which about 20 MB is the git-ignored `graphify-out/` folder (generated by the graphify tool; delete or move it if the repository grows past the limit, the check says plainly when it is over). A folder of that name is not skipped by the copy, on purpose: skipping is by the dependency and tool folders in `actions.SKIPPED_DIRS`, and this was not widened for one local tool.
- Not built, on purpose: choosing tests by the call graph (a stronger claim than a name), a longer test time, a bigger box.
- **Small gaps the final review found and I left; each one errs toward saying less than is true, never more** (also listed in [the plan](superpowers/plans/2026-12-15-check-this-repo-slice-cb.md)):
  - vitest compares names without regard to case and the count of files it pulls in (`pulled`) does not, so a `Check.test.tsx` beside a `check.test.ts` is run by vitest and not counted.
  - A Python source file named `test*.py` (for example `app/testing.py`) is read as a test file, so the tests named for it are not selected. This repository has none under `backend/skillforge`.
  - A changed `.vue` or `.svelte` file selects nothing and is not listed as "no test is named for"; `src/__tests__/Baz.ts` is not "named for" `src/Baz.ts` (that one is listed).
  - "only N of M test files ran" is worked out from the names given to the runner, not read back from its report: a selected file that could not start still counts as "ran" when another selected file ran tests.
  - The preview selects on the real folder and the run on the copy, which leaves out links, hard links, large files and secret names, so a linked test file can be counted in the preview and be absent in the run.
  - The finished check says "named for the changed files" and lists them; the whole sentence "the match is by file name only" is shown with the choice, before the check starts.
  - vitest's report is printed with a plain `cat`: a last line of test output with no newline would join it, and the check would end as "could not run", never as a pass.
  - A headline can end with two full stops after the "pulled" sentence.

## Files

| File | What it holds |
|---|---|
| `conductor/check_copy.py` | `select_tests`, `Selection` (with `pulled`), `SCOPED_COMMANDS`, `SELECT_MAX`, `SELECT_CHARS` |
| `conductor/checks.py` | `run_checks(scope=...)`, `file_args` and `names_are_filters` per suite, `selection_info`, the partial-run sentence, `VITEST_SCRIPT`, the vitest window, `TEST_LIMITS` |
| `conductor/check_parse.py` | `REPORT_MAX` |
| `builder/check_request.py`, `builder/task_checks.py`, `api/task_runs.py` | the request, the preview's `selection`, the record |
| `frontend/src/lib/taskCheck.ts`, `types.ts`, `components/plan/PlanCheck.tsx` | the choice, the words, what is sent |

Design: [the design record](superpowers/specs/2026-12-15-check-this-repo-design.md). Plan: [the plan](superpowers/plans/2026-12-15-check-this-repo-slice-cb.md).
