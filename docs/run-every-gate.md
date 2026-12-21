# Run every gate: one command, one honest answer

A **gate** is a check that must be green before a commit. This repository has five of them (plus the opt-in live tests), each with its own command. Slice CC puts them behind one command that
runs them one after another and says plainly what **passed**, what **failed**, what **did not run** and what it **could not read**. The reason it exists: the browser suite once stayed red for several
slices (W4 and W5 of the [second walk](superpowers/plans/2026-12-14-second-walk.md)) while the backend run was green and nobody looked at the browser.

Design: [run-every-gate-design](superpowers/specs/2026-12-16-run-every-gate-design.md). Plan and its real runs: [slice CC](superpowers/plans/2026-12-16-run-every-gate-slice-cc.md).

## Run it

From the repository folder, with the project's Python (a bare `python` has no pytest):

```powershell
C:\dev\venvs\aiskills\Scripts\python.exe scripts\gates.py              # typecheck, web tests, backend, browser, Linux git: about 25 minutes
C:\dev\venvs\aiskills\Scripts\python.exe scripts\gates.py --quick      # typecheck, web tests, backend without the real-git tests: about 8 minutes
C:\dev\venvs\aiskills\Scripts\python.exe scripts\gates.py --live       # the full set plus the opt-in live tests (real Docker sandbox, real network): about 25 minutes more
C:\dev\venvs\aiskills\Scripts\python.exe scripts\gates.py --only web,backend --fail-fast
```

It prints one line when a gate starts and one when it ends (flushed at once, so a Monitor can follow a long run), then one table and one last line. This is a real `--quick` run (from an earlier commit, so its counts are older than today's):

```
Gates on commit 9b32500 (tree clean)
 web typecheck      passed     0:03  exit code 0
 web unit tests     passed     0:18  1,077 passed
 backend tests      passed     7:14  9,223 passed, 36 skipped (real-git tests left out)
      skipped: 19 x needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it
      skipped: 3 x this account cannot create symbolic links
      skipped: 3 x this account cannot make a symbolic link
 browser (Edge)     NOT RUN       -  left out by --quick
 Linux git          NOT RUN       -  left out by --quick
 live tests         NOT RUN       -  you did not ask for --live

Passed what was asked (3 of 6 gates). This is NOT ALL GATES: browser (Edge) not run (left out by --quick); Linux git not run (left out by --quick); live tests not run (you
did not ask for --live); backend tests is partial (real-git tests left out). Not part of any mode: npm run e2e:phone (the hosted sign-in at phone size; the hosted version is out of scope).
```

When a gate fails, the last 15 lines of its log are printed above the table, so the reason is on the screen.

## The gates

| Gate | What it runs (from the folder named) | How its result is read | Time limit |
|---|---|---|---|
| `typecheck` web typecheck | `npm run typecheck` in `frontend/` | the exit code only | 15 min |
| `web` web unit tests | `npm test` with vitest's JSON report, in `frontend/` | the JSON report | 30 min |
| `backend` backend tests | `python -m pytest -n 6 --junitxml=...` in `backend/` (`--quick` adds `-m "not real_git"`) | pytest's JUnit XML | 2 h |
| `browser` browser (Edge) | `npm run build` built for the API address 8100, then `node e2e/run.mjs` on the **side ports 3100 and 8100** | the last line of the suite (`N passed, M failed`) | 15 min, 1 h |
| `linux` Linux git | `scripts/linux-tests.ps1` ([linux-tests.md](linux-tests.md)) | pytest's last line, and the commit the log names must be `HEAD` | 1 h |
| `live` live tests | every `backend/tests/test_*_live.py` with `SKILLFORGE_LIVE_NETWORK=1` | pytest's JUnit XML | 1 h |

A tool's own report is read, never its printed wording, wherever the tool can write one (pytest, vitest). Only the browser suite and the Linux run, which have no report file, are read from their last line, strictly.

## The four states

Only **passed** is green.

| State | Meaning |
|---|---|
| passed | The gate ran, its result was read, nothing failed, at least one test passed |
| failed | A test failed, a step failed, the tool exited with an error and no readable report, or the gate ran out of time |
| not run | It did not start, always with the reason (left out of the set, a port in use, no Edge, `npm` missing, uncommitted changes for Linux git, interrupted) |
| unclear | It ran, but the result cannot be trusted: no readable report; the report and the exit code disagree; 0 tests ran; every test was skipped; for the live gate a test skipped because the switch or the sandbox was missing; Linux git tested another commit than `HEAD` |

The first rule that fits decides, in this order: timed out; no counts expected; no report; failures in the report; a failing exit code; the report's own `success: false`; 0 tests; all skipped; a live skip; passed. A run where pytest could not import a file (0 tests, 1 error) is therefore **failed**, not "0 tests".

## Exit codes and the last line

| Exit code | Meaning |
|---|---|
| 0 | every gate of the chosen set ran and passed |
| 1 | a gate failed |
| 2 | nothing failed, but a chosen gate did not run or was unclear (a mistyped option and "git cannot be read" are 2 too) |

A gate outside the chosen set (for example the browser suite in a `--quick` run) shows as not run with its reason and does not change the exit code. The last line says **ALL GATES** only when all six gates ran and passed and none was partial (a quick backend run is partial). Otherwise it says what failed or what was left out. It always ends by saying what no mode covers: `npm run e2e:phone` (the hosted sign-in at phone size; the hosted version is out of scope).

## Things worth knowing

- **Linux git tests the last commit, not the files on disk.** With uncommitted changes that gate is "not run", and the message gives the command to use after committing: `python scripts\gates.py --only linux`. The header line says how many files are uncommitted. So the usual order is: run the other gates, commit, then run `--only linux` (or run everything on a clean tree).
- **The browser suite never touches your own servers.** It uses ports 3100 and 8100 (yours are 3000 and 8000), checks that both are free first, and is not run if either is busy. It needs Edge (or `E2E_BROWSER_CHANNEL=chrome`). Leftover `TIME_WAIT` connections from a run just before do not count as busy on Windows.
- **One gate at a time.** The backend run uses 6 workers and a timing test can fail on a busy machine, so nothing runs in parallel. Do not run other heavy work while it runs.
- **Windows stays awake** while it runs (a long run was once cut by Modern Standby: 3 minutes took 32). Nothing permanent is changed.
- **Ctrl-C and a time limit end the whole tree** the gate started (and only that); the gate is then failed (time limit) or not run (interrupted), never left running.
- **Skips are shown, with their reasons**, under the gate's row (the three most common). A jump in skipped tests (42 to 73 once, cause never found) is something a person should see; no baseline is kept.
- **Where things go:** a new folder under the system temp folder, `skillforge-gates/<time>-<commit>-<random>/`, holds one log per gate step, the reports and `summary.json` (the table in a form a script can read). Nothing is written into the repository. The path is printed.

## Limits

- It reads reports and last lines; it does not know whether a test is any good. A gate that passes is evidence, not proof.
- A gate with no test count of its own (the type check) passes on its exit code alone.
- Windows is where it was built and run. The Linux and macOS branch (the process-group kill, a port that a `TIME_WAIT` connection still holds) is written but was not run.
- No CI, no git hook and no commit or push: it only reports. The audit's "or CI" was left out on purpose (local use only).
- The Linux gate needs the committed state, so on a dirty tree it cannot run; it does not stash or export your uncommitted files.
- The unit tests of the command use a fake runner; the real tools were run once for every kind of gate, and the results are in the plan's record.

## Tests

`backend/tests/test_gates_core.py` (the readers, the rules, the table, the last line, the exit code), `test_gates_run.py` (real child processes: exit code, log, spaces in paths, time limit, grandchild, Ctrl-C, ports, git, keep-awake), `test_gates_cli.py` (the gate table, the sets, every "not run" case, the fake runner). `backend/tests/gateskit.py` holds the real report samples the readers must accept.
