# Check the change (slice AU, Task Conductor step C5, third part)

A Task Run can propose edits, but neither the run nor this check ever applies them (since slice AX a **person** can, in section 10, after reading the change: [apply-change.md](apply-change.md)). Until now the person had a diff and a patch file and **nobody had tried either**. Now they can press **Check the change**: code makes a **throwaway copy** of the project, puts the proposed files into it, runs four checks (some of them in the Docker sandbox) and shows one verdict. **Nothing in your folder is touched, and no model is asked.** (Slice AV adds an optional fifth step before the four, **packages**, which installs what the project lists so its tests can run: [install-packages.md](install-packages.md).)

Design: [the design](superpowers/specs/2026-12-02-check-the-change-design.md). Plan: [the plan](superpowers/plans/2026-12-02-check-the-change-slice-au.md). Where it fits: [runner.md](runner.md) (the run that proposed the edits) and [task-conductor.md](task-conductor.md) (step C5). Since slice AW the run's own model can ask for this same check while it works, read what it found and try again: [check-loop.md](check-loop.md).

## In plain words

| Question | Answer |
|---|---|
| What is it? | A button under a finished (or paused, or stopped) run: **9. Check the change**. It answers: *if I applied this patch, would it apply, would the files still compile, and would the project's tests that can run still pass?* |
| Why is it needed? | A run ends with "the model said it was finished" and a patch nobody has tried. The Conductor's third stop rule, "the same test fails twice", needs test results, and before a loop can use them the single question above has to be answerable and honest. |
| How does it work inside? | `conductor/check_copy.py` makes the copy. `conductor/checks.py` runs the four checks and picks the verdict. `conductor/check_parse.py` reads test output. `builder/task_checks.py` keeps the check as a row, so it is polled, survives a reload and is cleaned up after a restart. |
| Where is it used? | The Task Plan page, section **9. Check the change**, under a run that proposed at least one edit. The same routes are under `/api/task-runs/{id}/checks`. |
| A simple example | A run changed `invoice.py` so `total()` rounds down. You press **Check the change** and choose *Python unittest*. The copy's tests pass **before** the change and one fails **after** it, so the verdict is **Tests that passed now fail**, and the failing test's name is shown. |
| An ERP comparison | Think of a posting **preview** in an ERP: before you post a journal, the system shows what would happen (does it balance, are the accounts open?) *without posting it*. The check is that preview for a code change. And just as "the preview found no errors" never means the journal is the right one, "no problem found" never means the change is right. |

## What leaves your computer

**Nothing**, unless the person ticks *Install the project's packages first* (slice AV): then the **names and versions of the packages the project lists** go to the public registry (pypi.org or registry.npmjs.org), after a confirmation the page asks for, and **no file contents** leave ([install-packages.md](install-packages.md)). A saved copy of an earlier install sends nothing. No model is asked and nothing is sent to a provider. The copy is made on the server's disk (under the data folder, next to the builds), the tests run in a container with **no network**, and the copy is **always removed** when the check ends (in a `finally`; a leftover after a crash is swept at the next start).

## The throwaway copy

- It holds every regular file of the project **except**: the folders the runner also skips (`.git`, `node_modules`, `.venv`, `__pycache__` and similar), any file whose **name looks like a key or a secret** (the same net the runner uses, so the box never holds a file the runner would refuse to read), **links and junctions** (never followed), **files with a second name on disk** (a hard link cannot be told from a file inside the folder), and files over **1,000,000 bytes**.
- **What was left out is counted by reason and shown.** A JavaScript project loses its `node_modules`, so its tests will say "could not run". That is true, and is what **installing packages** is for: a tick box before the check (slice AV, [install-packages.md](install-packages.md)) installs the project's listed packages once into a cache and mounts them read-only. The tick is cleared by default, so a check without it is exactly what this page describes.
- **At most 5,000 files and 50 MB.** Over that the check is **refused before anything is copied**, in words, and the preview already says so. The walk stops the moment a bound is passed, so a huge folder cannot hold the server.
- For a **GitHub link**, the repository is downloaded again for the check. If it moved on since the run, the files are stale and the check says so.

## The four checks

Each is reported as **passed**, **failed** or **could not run** (with the reason). "Could not run" is grey, never green.

| # | Check | What it does | Where it runs |
|---|---|---|---|
| 1 | **Same files** | Every file a proposal was made from must still be as the run read it (a new file must not exist yet). If not, the verdict is `stale` and **nothing else is run**: a change built on files that moved is not the change that was proposed. | Code |
| 2 | **The patch applies** | `git apply --check` of the downloadable patch against the **unchanged** copy. What you will run is the patch, so this is the one that matters. **This is the one step that runs on the host, not in the sandbox**, so git is given only what it needs: an **empty repository of its own** (made for the one call, outside the copy and outside your folder) with the copy as its work tree, **none of anybody's git settings** (not the system's, not yours, not a `HOME` file) and none of the `GIT_*` variables of this process. A project's own files can be laid out like a repository (a `HEAD`, a `config`, an `objects/` folder) and git would take the copy for one and read the project's `config`, where a "filter" is a command git runs: the independent review proved this on the first version, and a test now plants exactly that project and fails if its command runs. No `git` means "could not run: git was not found". | The server's own `git` |
| 3 | **The changed files compile** | Python: `compile()` of the file in the sandbox. JavaScript (`.js .mjs .cjs`): `node --check`. Any other kind of file: "could not run: no checker for this kind of file" (TypeScript is left out on purpose: a wrong "passed" is worse). | Sandbox |
| 4 | **Tests, before and after** | You choose a command code **offers** (never typed): *Python unittest* if the copy has `test*.py` or `*_test.py` files, *Node's test runner* if it has `*.test.js/.mjs/.cjs` files or a `test/` folder with scripts, *jest* or *vitest* if it has `*.test.*` or `*.spec.*` JavaScript or TypeScript files (and the project lists that runner among its own packages: slice BO, [js-test-runners.md](js-test-runners.md)), or *none*. It is run on the copy **before** the change and **after**, and the two are compared. | Sandbox |

### How the tests are compared

- **The "before" run decides whether tests can be compared at all.** A missing module (`ModuleNotFoundError`, `Cannot find module`) in a run that failed, no tests found, a timeout, or output that is not the test runner's own: the tests are **could not run**, the "after" run is skipped, and the reason says so. **A project whose packages are missing never looks like a project whose tests failed.** (A run that *passed* is never "missing a module", whatever it printed: a test may assert that an import fails.)
- Failing test names are read with strict patterns (`unittest`: `FAIL:` and `ERROR:` lines, the id may use letters of any alphabet; TAP: `not ok` lines). When both runs give names, **newly failing = after minus before, counted**: a test that failed before is not the change's fault, and the page says so. They are **counted, not just named**, because node names a test by its title only and two files often share one: a second failure with the same title is a new failure (the independent review's finding).
- **Names are trusted only when they are the whole list.** If the run's own closing line says more tests went wrong than there were lines to name (`FAILED (failures=2, errors=1)`), if a name had to be left out (control characters, too long), or if the sandbox **cut the output** (it keeps the first 200,000 bytes, or 900,000 for a test run since slice CB, so a failure listed at the end can be lost), the comparison falls back to the **exit code only, and the page says so**. Passed before and failing after is then a failure; failing before and after is **could not run** ("whether it got worse cannot be said"), never a pass. A name is never guessed.
- **A module the tests can no longer import after the change is a failure**, with both ways it can happen in the sentence: the change imports something that does not exist (a typo, or a rename that missed one importer, which is the likely mistake) or it adds a dependency the sandbox does not have. The tests ran before, so the sandbox has everything the project needed; calling this "could not run" (the first version) let a plain break come out as "nothing found".
- A test that passes before and times out or finds no tests after the change is a **failure**: the change broke something.

## The verdict

One code, chosen by code, **worst first**:

| Code | Headline | Colour |
|---|---|---|
| `stale` | A file the change is made from is not as the run read it, so the proposed change was not checked. | amber |
| `patch_fails` | The patch does not apply cleanly to a copy of the project. | red |
| `syntax_errors` | A changed file does not compile. | red |
| `tests_regressed` | Tests that did not fail before the change fail after it. | red |
| `nothing_found` | No problem found by the checks that ran. **That is evidence, not proof: the change may still be wrong.** | green |
| `not_run` | None of the checks could run, so nothing is known about this change. | grey |

- **`nothing_found` needs at least one real check to have passed** (the patch, the compile or the tests). Check 1 is only a precondition, so a run in which nothing else could run is `not_run`, never "nothing found".
- **Every headline ends with the list of what did not run.** No sentence says the change *works*, is *safe*, is *correct* or was *tested*. A test pins this.

## What the sandbox may do

The sandbox's flags are **not loosened for this**: no network, a read-only root disk, the copy mounted read-only, no capabilities, no new privileges, a non-root user, a small scratch disk that cannot run programs. Only the numbers change for tests: **120 seconds and 512 MB** (compile checks keep the defaults). It is the same container the skill and MCP checks use (`python:3.13-slim` and `node:22-slim`), and **it fails closed**: no Linux container engine, or an image that is not pulled, means the checks that need it say "could not run", and **no project code is ever run on the host** (the one thing that runs on the host is git's own `git apply --check`, with the guard described under check 2).

Two bounds that the container's own flags do not give, added after the independent review:

- **Memory of this server.** The container's 512 MB limit covers the container, not the server's copy of what it prints. A test that printed in a loop for 120 seconds could have grown the server by gigabytes with the standard reader (`subprocess.run` keeps everything until the run ends). The check's runner now reads through `bounded_run` (`sandbox/docker.py`): two reader threads keep only the **first 1,000,000 bytes of each stream** and throw the rest away, so memory is bounded; what is shown is still clipped to the call's own limit (200,000 bytes, and 900,000 for a test run since slice CB) and the run says it was cut.
- **Time.** No sandbox call **starts** after **480 seconds** since the check began (`CHECK_DEADLINE_S`); every check after that is "could not run: the checks used up their overall time". The call that was already running can take its 120 seconds and git its 30, so a check ends in **about ten minutes at most** (it used to be the sum of every limit: up to twenty changed files at 30 seconds each, plus two test runs).

## What is shown from a project's output

The last **4,000 characters** of what the sandbox kept of each run (a test runner prints what failed at the end; the sandbox keeps the **first 200,000 bytes**, or 900,000 for a test run since slice CB, so for a run that printed more, this is the end of that first part, and the check says the output was cut instead of letting a missing failure pass), as **plain text**: every line ending becomes a line feed, every control and invisible character is removed (except line feed and tab), and nothing is ever shown as markup. A project's output is not more trusted than a model's: the behaviour scan's review once found a forged verdict hidden in terminal escapes.

## Only the tests named for the changed files (slice CB)

A project whose whole test suite does not fit the 120 seconds a test run gets (this repository's own: [check-this-repo.md](check-this-repo.md)) can be checked by running only the test files **named for the changed files**: a choice on the page, `scope` on the request (`"all"` by default). The selection is by file name only, for pytest, jest and vitest; the same files run before and after the change; a partial run is said in the headline; no test file named means nothing runs and nothing is installed. The same slice made vitest 5 run (a report written to the box's scratch disk) and raised the test run's output cap to 900,000 bytes.

## What is stored

A row in `task_checks` (migration 0015): the run it belongs to, who made it, `working` / `done` / `failed`, the outcome code, which test command was chosen, the result (the four checks, the test summary, the copy's counts, what did not run) and an error in words if it failed. **The copy is never stored** and neither is the project's output beyond the clipped text above.

- **One working check per run.** A second press while one works is refused (409).
- **Polled like a run**, so it survives a reload.
- **A server restart fails a working check** ("press Check again") and the sweep at the next start removes any copy left behind (a link inside it is never followed).
- **Deleting a run deletes its checks.** Deleting a run whose check is still working is refused. Erasing a person erases their checks, and a working check counts as that person's work in progress (`Builder.working_for`), so erasing them or deleting a library entry waits until it ends.
- **Another person's run is a 404**, identical to a missing one.
- **Off in the hosted version**: it reads a folder on the server's disk.

## What was measured

All of it on 2026-12-02, on the author's machine.

### One real check, through the page's own routes

A throwaway project `shopcalc` (`calc.py` with `add` and `multiply`, `test_calc.py` with three `unittest` tests), the configured model, the real Docker sandbox (Docker inside WSL), the same HTTP routes the page uses, a temporary data folder:

| Step | What happened |
|---|---|
| Plan, answers, approval | Task "In calc.py, rename the function add to total. Change nothing else." The plan was answered, approved and kept. |
| Run | 5 steps. Two proposals: `calc.py` (`add` renamed) and `test_calc.py` (**the import line only**: the model did not change the two places that call `add`). The runner kept both as diffs, with the files' Windows line endings. |
| Preview | Sandbox ready, one test command offered (*Python unittest*), a copy of 3 files and 495 bytes, nothing left out. |
| Check | **4 seconds.** Outcome `tests_regressed`: *Tests that did not fail before the change fail after it.* Same files: passed. The patch applies: passed. 2 changed files compile: passed. Tests: **failed**, 3 ran before (0 failed) and 3 after (2 failed), compared by names, newly failing `test_calc.CalcTests.test_add` and `test_calc.CalcTests.test_add_negative`. |
| Afterwards | The data folder's `checks` folder was empty (the copy is gone), the project's folder held the same three files and `calc.py` still started with `def add(`, and the server's log held no key. |

This is the kind of mistake the check exists for: a change that **compiles, applies cleanly and still breaks the tests**. It also shows what the check does not do: it did not say the rename was *wrong*, only that two tests that passed now fail.

### Tests

- **Backend: 5,079 tests, 5,073 passed, 6 skipped, 0 failed** (160 of them new: 138 when the slice was built and 22 added by the review's fixes, in `test_check_copy.py`, `test_check_parse.py`, `test_checks.py`, `test_task_checks.py`, `test_task_checks_api.py`, `test_sandbox.py` and `test_checks_live.py`; the 10 tests in the live file ran in a real container). Everything else is offline with a scripted runner. Measured again after the review's fixes: the whole suite, 587 seconds.
- **Web: 627 tests** (`taskCheck.test.ts` and friends) and a clean typecheck, run again after the review.
- **Browser: 158 of 158**, run again after the review on a fresh build, because the page's exit-code sentence was reworded (a real Edge against the real API, with the sandbox scripted): five new steps drive the preview and its offered tests ("Nothing leaves this computer"), a check that finds nothing, a change that regresses a test (the project's output `AssertionError: <img src=x onerror=...>` is shown as characters, never run), the section following the run, and a run's delete taking its checks with it.

### Deliberate breaks

A harness substitutes one exact text in the source, runs the tests, and restores the file; a break that no test notices is a weak test, dead code or an equivalent change.

| Where | Breaks | Caught first time | Weak tests strengthened (each new test fails on its break) | Equivalent |
|---|---|---|---|---|
| Backend (`check_copy`, `check_parse`, `checks`, `task_checks`, the routes) | 73 | 60 | 12 | 1 (an explicit `check_name` that `check_inside` already does: the line was deleted) |
| The page's rules (`lib/taskCheck.ts`) | 15 | 14 | 1 | 0 |
| **The fixes of the independent review** (the git guard, the comparison rules, the bounded reader, the deadline) | 27 | 26 | 1 (the "output was cut" flag was not pinned) | 0 |
| **In the browser** (`PlanCheck.tsx` shows a tool's output with `dangerouslySetInnerHTML`) | 1 | 1: **157 passed, 1 failed**, the failing step is exactly *"the failing test is named, and the project's own text is shown as plain text"*; the file was restored, rebuilt, and the suite is 158 of 158 again | 0 | 0 |

### The independent review

One fresh reviewer on the most capable model read the whole slice (12 commits, about 160,000 tokens) after everything above was done. **1 Critical, 3 Important and 10 Minor.** Each Critical and Important finding was reproduced as a failing test first, then fixed; the full account is in [the design](superpowers/specs/2026-12-02-check-the-change-design.md) under "Changed after the independent review".

| Finding | What it was | What changed |
|---|---|---|
| **Critical** | The host's `git apply --check` took a project laid out like a bare repository (`HEAD`, `config`, `objects/`, `refs/`) for a repository, read its `config`, and ran a **clean filter command the project chose, on the host, outside the sandbox**, then showed a green "nothing found". | Git gets an **empty repository of its own**, none of anybody's settings and none of this process's `GIT_*` variables. A test plants the reviewer's exact project and fails if its command runs. |
| **Important** | A real regression shown as a pass: failures compared as a set of names (two failures with one title count once), a long output cut after the failure (the sandbox keeps the start), a failure whose name could not be read. | Failures are **counted**; names are trusted only when they are the whole list; otherwise the comparison is by exit code and says so, and "failed before and after, cannot say which is worse" is **could not run**, never a pass. |
| **Important** | A module the tests can no longer import after the change was "could not run", so a typo or a missed rename came out as "nothing found". | It is now a **failure**, because the tests ran before and so the sandbox had everything the project needs. A passing run that merely prints "No module named" is a pass. |
| **Important** | The bounds were weaker than this page said: a run's output was held whole by the server, and "about five minutes at most" was a sum of fewer limits than a run can add up to. | The check reads through `bounded_run` (the first 1,000,000 bytes of each stream) and no sandbox call starts after 480 seconds: **about ten minutes at most**. |

**Deliberate breaks of the fixes themselves: 27.** 26 were caught the first time. One survived (the output's "cut" flag was dropped from the record and no test looked), the test was strengthened and the break is caught now. One more is worth saying: removing `GIT_CONFIG_GLOBAL` is caught only by the test that pins the guarded environment's contents, not by the behavioural test, because `HOME`, `USERPROFILE` and `XDG_CONFIG_HOME` already point at an empty folder; it is belt and braces for git versions that read the variable, and the behavioural test for `HOME` does fail when that is removed.

### A defect the browser suite found

The first version of the page mounted the run's view and the check's section as siblings with the **same React key** (`run.id`). React kept a stale copy of the run view at every poll (seven copies of "The run" after one stopped run), and seven earlier steps failed with "resolved to 2 elements". Unit tests could not see it: it needs the real page polling a real server. Fixed with a distinct key, and the suite now asserts that exactly one run is on the page.

## Limits, said out loud

- **Tests run only if they need nothing installed, unless the person ticks "Install the project's packages first"** (slice AV, [install-packages.md](install-packages.md): prebuilt wheels only or `npm ci --ignore-scripts`, a public registry only, one confirmation before the package names leave the computer). Always in **Python 3.13 or Node 22**, whatever the project uses. A project that needs a package built from source, or one with an install script, still says "could not run".
- **The copy is read-only to the tests.** A test that writes into its own folder fails; the failure is shown, not hidden.
- **Test names are read for `unittest`, Node's TAP output, (slice AV) `pytest` and (slice BO) the JSON reports of jest and vitest ([js-test-runners.md](js-test-runners.md)).** pytest is offered only when it is one of the packages the project lists and the person installs them; otherwise the check says, in words, that pytest is not among the project's packages. A project's own `pytest` options are not used (a flag may need a plugin the box does not have).
- **A pass means the checks that ran found nothing, never that the change is right.** Tests that exist can pass on a wrong change, and no tests may exist.
- ~~A check cannot be stopped once it has started.~~ **Fixed by slice BT: a check you started can be stopped** ([stop-a-check.md](stop-a-check.md)): the running sandbox call is ended and its container killed, no other call starts, and the check ends as `stopped` within a couple of seconds, with no verdict. **What remains:** a check the run's *model* asks for inside a run cannot be stopped by itself (stop the run; it ends within its time limits, **about ten minutes at most**: no sandbox call starts after 480 seconds, see "What the sandbox may do"), and the two short git steps of the patch check (30 s at most) finish before a stop is seen. A check holds one of the server's two background workers while it runs.
- **Git runs with none of your git settings** (the patch check, on the host). Settings such as `core.autocrlf` or a `.gitattributes` that you rely on in your real repository are read from the project's own files only; a patch that applies in your repository under your settings could differ from what the check says. The check is evidence, as always.
- **Found by the independent review and left as they are (Minor):**
  - ~~The output box shows the end of the first 200,000 bytes the sandbox kept, with no "cut" mark of its own.~~ **Fixed in two steps (slice BB task 5, then slice BD).** Task 5: the page says in words when the START was cut ("Only the last 4,000 characters are shown: whatever the tool printed before that was cut off"), recognised only by the exact shape the server makes ("..." and exactly the limit the preview states; a project's own leading dots are never taken for it). **Slice BD:** each check item now carries `output_cut`, set by the server, and the box says "The sandbox keeps only the first part of what a tool prints, and this tool printed more, so the last part of its output is missing here." (with the earlier sentence added when both cuts happened). The flag describes **the output that item shows**: the tests item shows the "after" run (or the "before" run when the comparison could not be made), so it carries that run's `truncated`, never the other run's; the compiles item shows only the failing files' complaints, so it is cut if any of those was; the patch, same-files and packages items never show sandbox output and are never cut. A report saved before slice BD has no `output_cut` and the page claims nothing new for it. **Limit that remains (compile complaints only):** the sandbox keeps the first 200,000 bytes of the output stream and of the error stream separately and reports one flag for both, but a compile complaint shows only one of them (the error stream, else the output stream). So a complaint shown whole can still be marked cut when the stream it does NOT show was the long one; the note then claims a missing end that is not missing, which errs on the safe side. The tests item shows both streams joined, so its flag is exact.
  - The copy uses `shutil.copyfile`: a file swapped for a link between the scan and the copy (it needs somebody with write access to your folder at that moment) would be followed, and its size is not looked at again.
  - If the job queue refuses a check after its row was added, the row stays "working" until the next restart and blocks further checks and the deleting of the run.
  - ~~A proposed file that the copy left out (hard-linked, unreadable) is reported as "changed since the run read them".~~ **Fixed in slice BB task 3:** the headline is now true for every cause (edited since, gone, or left out of the copy). The detail lists the files in two groups, "not in the copy" (a file with a second name on disk, one over the size limit, one that could not be read) and "not as the run read them", up to ten names each time; the left-out ones are found by comparing the project with the copy.
  - A server killed in the middle of a check leaves its container running until the container ends; the copy is swept at the next start, the container is not.
  - The compile checks also use Python 3.13 and Node 22, so a project written for another version can get a false "does not compile" (this limit was written for the tests only).
  - ~~A test run that exits 0 and printed nothing of the runner's own is "passed".~~ **Fixed in slice BB task 3:** a run that exits 0 and prints nothing of the runner's own is never a pass. Before the change it is "could not run" (there is nothing to compare with); after the change it is a **failed** check, like "no tests were found". A run whose output the sandbox cut short is not treated this way (the runner's count comes at the end, which is what was cut), so a chatty project that really passed stays a pass.
  - The test commands are offered from the project's own folder, not from the copy (the design says the copy; the two differ only by files the copy leaves out).
  - No live test covers a hanging test (the kill path), an output flood in a real container, or a CRLF/BOM file through real git beside a hostile `.gitattributes`.
  - ~~A comment in `builder/erase.py` says a person "has none" of something it has.~~ **Fixed in slice BB task 3** (the comment now says what is true).
- **A GitHub-link project is downloaded again.** If the repository moved on, the check says the files are stale.
- **The secret-name net is a net.** A secret inside a file with an ordinary name would be in the copy (it stays in a container with no network, and the copy is removed, but it is there while the tests run).
- **A file over 1,000,000 bytes, a link and a hard link are left out**, which can break a project's tests; that is counted and shown, not hidden.
- **This check does not apply the change to your folder.** **Apply** does that, only when you press it ([apply-change.md](apply-change.md), slice AX), and a kept branch ("apply it for real, on a new branch") is [branch-commit.md](branch-commit.md) (slice AZ).

## How to try it

1. Run a plan on a folder that has a few `unittest` tests (see [runner.md](runner.md)) and let it propose an edit.
2. Open **9. Check the change** under the run. Read the preview: the files that would change, the copy's size, whether the sandbox is ready, and which test commands are offered.
3. Pick a test command (or none) and press **Check the change**. It is polled.
4. Read the verdict and each of the four checks. A test run shows how many tests ran before and after, and which ones newly fail.

From a program: `GET /api/task-runs/{id}/checks/preview`, `POST /api/task-runs/{id}/checks` with `{"tests": "python-unittest"}`, then poll `GET /api/task-runs/{id}/checks/{cid}`; see `api/task_runs.py`.

## Files

- `backend/skillforge/conductor/check_copy.py`: the copy and its rules, the survey (what would be copied, or why it is refused), the stale-file test, writing the proposals into the copy.
- `backend/skillforge/conductor/checks.py`: the four checks, the verdict and its sentences, the sandbox runner (`SandboxCheckRunner`, replaceable by anything shaped like `CheckRunner`).
- `backend/skillforge/conductor/check_parse.py`: the strict readers of `unittest`, TAP, `pytest` and jest/vitest JSON output, and the output cleaner.
- `backend/skillforge/builder/task_checks.py`, `db/models.py::TaskCheck`, migration `0015_task_checks`: the row, preview, start, get, list, delete, restart sweep.
- `backend/skillforge/api/task_runs.py`: `GET .../checks/preview`, `POST .../checks`, `GET .../checks`, `GET .../checks/{cid}`, `DELETE .../checks/{cid}` (all off in the hosted version).
- `frontend/src/components/plan/PlanCheck.tsx`, `lib/taskCheck.ts`, `lib/useTaskCheck.ts`.
- Tests: `tests/test_check_copy.py`, `test_check_parse.py`, `test_checks.py`, `test_task_checks.py`, `test_task_checks_api.py`, `test_checks_live.py` (a real container; skipped without a Linux Docker).
