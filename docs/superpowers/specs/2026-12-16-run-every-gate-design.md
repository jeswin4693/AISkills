# Slice CC: one "run every gate" command (design)

Date: 2026-12-16. Audit item 9 ([the audit](../plans/2026-12-14-limits-audit.md)); "Start to work on next phase of development that still pending" and "Yes, go ahead with that design" (owner, 2026-12-16).

## Why

A **gate** is a check that must be green before a commit. There are five, each with its own command in CLAUDE.md. The browser suite stayed red for several slices (W4 and W5 of the
[second walk](../plans/2026-12-14-second-walk.md): 49 steps failed) while the backend run was green and everyone looked at that. Nothing ran the whole set, and nothing said "this gate did not run".
The owner wants one command and one honest answer, so a green is never trusted when it was only half run.

## What was found first (it shapes the design)

- **Five gates plus opt-in ones.** Web typecheck (`npm run typecheck`), web unit tests (`npm test`), backend tests (`python -m pytest -n 6`, about 6½ minutes), the browser suite (`npm run build`
  then `npm run e2e`: needs Edge, a build made for the API address, free ports), and the Linux-git run (`scripts/linux-tests.ps1`, about 3½ minutes). The opt-in live tests need the real
  Docker sandbox and the network.
- **The Linux run tests the last commit, not the files on disk** (`git archive HEAD`). On a tree with uncommitted changes a green there is a false green for the change being checked.
- **The browser suite can run beside the owner's own servers** (3000 and 8000) on side ports, but the UI must be built for that API address (`NEXT_PUBLIC_API_URL`). It must never run on a port
  something else owns: an earlier run once drove the owner's real API and left test rows in the real library.
- **Windows Modern Standby cut a run once**: the 3½-minute browser suite took 32 minutes.
- **`backend/pyproject.toml` already has `-q` in `addopts`.** A second `-q` hides pytest's summary line (slice BY), so the runner never adds one.
- **A stopped background task leaves its children running** (second-walk lesson): the runner must end everything it starts, and only that.
- **Nothing under `scripts/` is tested today.**

## Goals

1. `python scripts\gates.py` runs every gate of the chosen set, one after another, and prints one table and one verdict.
2. A gate is **passed only if it ran and its result was read**. Three more states exist and are never green: **failed**, **not run** (with the reason) and **unclear** (it ran, but its count could not be read).
3. The exit code is usable by a script: 0 only when every gate of the chosen set ran and passed; 1 when any gate failed; 2 when any gate could not run or could not be read (and none failed).
4. The last line says **"ALL GATES"** only when every gate, the opt-in ones included, ran and passed; otherwise it says which set ran and what did not (a quick run says it is not the full check).
5. The decision logic (reading each tool's report, choosing the state, choosing the exit code) is plain Python with real tests, so the thing that must not lie is itself checked.

## Non-goals and anti-goals

- **No CI, no GitHub Actions, no git hook.** Scope is local use only (owner, 2026-12-08); Edge and the WSL Docker sandbox are not on GitHub's servers; a hook would add about 20 minutes to every commit.
- **No commit, no push.** The command only reports. Committing and pushing stay the owner's step.
- **`npm run e2e:phone` (the hosted sign-in at phone size) is not a gate here**: the hosted version is out of scope. The last line lists it under "not part of any mode".
- **No new library**, no change to a product file, no change to any gate's own command or to a test.
- **Anti-goal:** a result that looks green when something was skipped, left out or could not be read. Every "not run" carries its reason.

## Approaches considered

- **A. A PowerShell script** like `scripts/linux-tests.ps1`. Fits the existing scripts, but the pass/fail logic is exactly the part that must be tested and PowerShell has no test setup here.
- **B. A Python file with the decision logic in a small module beside it, tested from `backend/tests`.** Standard library only. Chosen (my call, the owner approved it on 2026-12-16).
- **C. GitHub Actions or a git hook.** Rejected above (scope, platform, cost per commit).

## Design

**Files.** `scripts/gates.py` (arguments, starting the tools, the table) and a small pure module beside it, `scripts/gates_core.py` (parsing the reports, the states, the exit code, the last line). Tests in
`backend/tests/test_gates_*.py` import the module by path. The exact names are the plan's to settle.

**Modes.**

| Command | Gates |
|---|---|
| `gates.py` | typecheck, web unit tests, backend (all), browser, Linux git |
| `gates.py --quick` | typecheck, web unit tests, backend with `-m "not real_git"` (says so in its row) |
| `gates.py --live` | the full set plus the opt-in live tests |
| `gates.py --only a,b` | the named gates only (the last line says the set is partial) |

**Order and independence.** Cheap gates first. One after another, never in parallel: the backend run uses 6 workers and a timing test can fail on a busy machine (CLAUDE.md). A failed gate does not stop
the others by default (one run shows everything that is wrong); `--fail-fast` stops after the first failure and the rest are "not run: stopped after a failure".

**Reading a result.** Each gate's own machine-readable output where it has one: pytest's JUnit XML (counts of tests, failures, errors, skips and the skip reasons, grouped and shown), vitest's JSON
report; for the browser suite its own final line, read strictly. A gate whose exit code and report disagree, or whose count is missing or zero, is **unclear** (a run with 0 tests collected is never
a pass). Skips are shown with their reasons, because a jump in skipped tests (42 to 73 once, cause never found) is exactly what a person should see.

**Not run, with a reason.** The Linux gate: uncommitted changes (it would test the commit, not the change) or no Docker in WSL. The browser gate: a side port is not free, no Edge, no Node. A
gate that needs the network or the sandbox and cannot get it. The live gate: "you did not ask for `--live`".

**Side ports.** The browser gate defaults to 3100 and 8100, checks both are free before the build, builds the UI for that API address, passes `SKILLFORGE_PYTHON` (the same interpreter that runs the
script) and leaves the owner's servers alone. It never runs on a port that something else owns.

**Staying awake.** While the run lasts, the process asks Windows not to sleep (`SetThreadExecutionState` through `ctypes`); nothing permanent is changed and it ends with the process.

**Ending cleanly.** A time limit per gate (generous, the plan sets the numbers) and Ctrl-C both end the whole process tree the gate started (and only that), and the gate is "failed: stopped" or
"not run: interrupted", never left half running.

**What is kept.** One log per gate and a `summary.json` in a folder under the system temp folder (outside the repository, so nothing to commit and nothing synced by OneDrive); the path is printed.
One progress line is printed when each gate starts and when it ends, so a Monitor can follow a 20-minute run.

**The table** (a sketch; the real wording is test-first):

```
Gates on commit 1b203af (tree clean)
 web typecheck      passed       0:35
 web unit tests     passed       1,077 tests
 backend tests      passed       9,391 passed, 48 skipped (reasons listed)
 browser (Edge)     passed       216 of 216
 Linux git          passed       tested commit 1b203af
 live tests         NOT RUN      you did not ask for --live
Quick run / full run ... what did not run ... not part of any mode: e2e:phone
```

## What is left to the builder

- The exact JUnit and vitest report shapes and the browser suite's final line (probe each tool first, as the project does for every reader).
- The time limits, the folder name, the column layout, the names of the files.
- How the live tests are switched on (read from the tests, never guessed).

## How it is checked

- **Test-first** for the decision logic: every state, every exit code, an unreadable report, zero tests, a mismatch between exit code and report, a dirty tree, a busy port, the "ALL GATES" rule.
- **Deliberate breaks** of each rule, all caught (the project's practice).
- **A real full run** on this repository, watched with a Monitor, and one real failure made on purpose in each kind of gate (a type error, a failing unit test, a failing backend test, a failing
  browser step) to see that it turns red and that the exit code says so. The run's numbers go into the record.
- No independent review (no product code changes); the owner can ask for one.
