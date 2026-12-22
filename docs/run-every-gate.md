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

A full `--live` run took 47:06 on `542f57f` (2026-12-22): web type check 0:09, web tests 0:25, backend 12:47, browser 5:01, Linux git 5:03, live tests 23:40.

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
| `linux` Linux git | `scripts/linux-tests.ps1` ([linux-tests.md](linux-tests.md)) | pytest's last line, its `SKIPPED` lines (the reasons), and the commit the log names must be `HEAD` | 1 h |
| `live` live tests | every `backend/tests/test_*_live.py` with `SKILLFORGE_LIVE_NETWORK=1` | pytest's JUnit XML | 1 h |

A tool's own report is read, never its printed wording, wherever the tool can write one (pytest, vitest). Only the browser suite and the Linux run, which have no report file, are read from their last line, strictly (the Linux run's skip reasons are read from its `SKIPPED` lines, see Skips below).

## The four states

Only **passed** is green.

| State | Meaning |
|---|---|
| passed | The gate ran, its result was read, nothing failed, at least one test passed |
| failed | A test failed, a step failed, the tool exited with an error and no readable report, or the gate ran out of time |
| not run | It did not start, always with the reason (left out of the set, a port in use, no Edge, `npm` missing, uncommitted changes for Linux git, interrupted) |
| unclear | It ran, but the result cannot be trusted: no readable report; the report and the exit code disagree; 0 tests ran; every test was skipped; a test was skipped for a reason the project does not know ([Skips](#skips-a-reason-nobody-listed-is-unclear)); for the live gate a test skipped because the switch or the sandbox was missing; Linux git tested another commit than `HEAD` |

The first rule that fits decides, in this order: timed out; no counts expected; no report; failures in the report; a failing exit code; the report's own `success: false`; 0 tests; all skipped; a live skip; a skip for a reason the project does not know; passed. A run where pytest could not import a file (0 tests, 1 error) is therefore **failed**, not "0 tests".

## Exit codes and the last line

| Exit code | Meaning |
|---|---|
| 0 | every gate of the chosen set ran and passed |
| 1 | a gate failed |
| 2 | nothing failed, but a chosen gate did not run or was unclear (a mistyped option and "git cannot be read" are 2 too) |

A gate outside the chosen set (for example the browser suite in a `--quick` run) shows as not run with its reason and does not change the exit code. The last line says **ALL GATES** only when all six gates ran and passed and none was partial (a quick backend run is partial). Otherwise it says what failed or what was left out. It always ends by saying what no mode covers: `npm run e2e:phone` (the hosted sign-in at phone size; the hosted version is out of scope).

## Skips: a reason nobody listed is "unclear"

A skipped test is not a failure, but a skip nobody expected can hide a missing tool, a broken import or a forgotten fixture while the gate still says "passed" (the old table also showed only the five most common reasons, which hid 12 of the 51 skips of a real run). So, since slice CP, the tool keeps **one list of the skip reasons the project knows**, in `scripts/gates_skips.py`, each with a short *why*, and every reason a skipped test gives is checked against it. A reason that is not on the list makes the gate **unclear**, and the gate says which one:

```
3 skipped test(s) give a reason this project does not know: "<the reason>". If it is expected, add it to scripts/gates_skips.py.
```

- **What is on the list:** facts about the machine, the operating system or an opt-in switch: no right to make a symbolic link on Windows, Windows file-name rules, the opt-in switch of the real-network tests, no Linux sandbox, an IPv6 address the machine does not have. **What is not:** a missing program (git, node), a missing package, an image that was not pulled, a grammar that could not be downloaded, a git older than a test needs. Those tests did not run what they are for, so the gate stays unclear until a person looks. **One scoped exception:** an entry can name the gates that accept it (`gates=("linux",)` in `scripts/gates_skips.py`). The Linux test image has no Node and no git-lfs on purpose (it is there for git on Linux), so the Linux gate accepts "node is not installed here" and the git-lfs reason (54 of its 130 skips on 2026-12-22); no other gate does, and the backend gate, where those tests run, still says unclear for them.
- **How a reason is matched:** as a whole sentence, so a reworded reason is a new reason until it is added. To add one, put a line in `KNOWN_SKIPS` (`exact(...)` for one sentence, `KnownSkip(...)` with a regular expression for a family of wordings) and say why it is fine. A test checks that every entry matches the sample sentence it carries, so a pattern that matches nothing is caught.
- **Every reason is read**, up to 200 different ones per report. The rest are counted as one reason that is never known, so a report with that many is unclear too.
- **The grammar downloads:** the language tests need a grammar that is downloaded the first time it is used. If it cannot be loaded (a fresh computer with no internet) the test is still skipped, so the suite can run offline, but with one explicit reason that names the grammar and the command that fixes it (`python -m skillforge languages --download-all`). That reason is not on the list, so the gate is unclear instead of passed. A missing grammar **pack** (`tree-sitter-language-pack`, listed in `requirements.txt`) is a broken install, so those tests fail in plain words.
- **The live gate** keeps its own, stricter rule: a live test that skipped because the switch or the sandbox was missing is unclear, though the same skip is known in the backend run.

## Things worth knowing

- **Linux git tests the last commit, not the files on disk.** With uncommitted changes that gate is "not run", and the message gives the command to use after committing: `python scripts\gates.py --only linux`. The header line says how many files are uncommitted. So the usual order is: run the other gates, commit, then run `--only linux` (or run everything on a clean tree).
- **The browser suite never touches your own servers.** It uses ports 3100 and 8100 (yours are 3000 and 8000), checks that both are free first, and is not run if either is busy. It needs Edge (or `E2E_BROWSER_CHANNEL=chrome`). Leftover `TIME_WAIT` connections from a run just before do not count as busy on Windows.
- **One gate at a time.** The backend run uses 6 workers and a timing test can fail on a busy machine, so nothing runs in parallel. Do not run other heavy work while it runs.
- **Windows stays awake and the screen stays on** while it runs (a long run was once cut by Modern Standby: 3 minutes took 32). Asking for the system alone is not enough on a Modern Standby computer: it sleeps when the screen turns off, which cut two live runs on 2026-12-22 (a stalled `npm` request in a test, once at each sleep; the System log shows the events 506 and 507). If a run fails for no reason in the code, look there before changing a test. Nothing permanent is changed; the screen goes back to its own settings when the run ends.
- **Ctrl-C and a time limit end the whole tree** the gate started (and only that); the gate is then failed (time limit) or not run (interrupted), never left running.
- **Skips are shown, with their reasons**, under the gate's row (the three most common; `summary.json` has all of them). A jump in skipped tests (42 to 73 once, cause never found) is something a person should see; no baseline is kept, but a reason nobody listed makes the gate unclear (see Skips above).
- **Where things go:** a new folder under the system temp folder, `skillforge-gates/<time>-<commit>-<random>/`, holds one log per gate step, the reports and `summary.json` (the table in a form a script can read). Nothing is written into the repository. The path is printed.

## Limits

- It reads reports and last lines; it does not know whether a test is any good. A gate that passes is evidence, not proof.
- A gate with no test count of its own (the type check) passes on its exit code alone.
- Windows is where it was built and run. The Linux and macOS branch (the process-group kill, a port that a `TIME_WAIT` connection still holds) is written but was not run.
- No CI, no git hook and no commit or push: it only reports. The audit's "or CI" was left out on purpose (local use only).
- The Linux gate needs the committed state, so on a dirty tree it cannot run; it does not stash or export your uncommitted files.
- Only the web tests give no reasons (vitest writes none), so that gate shows its count of skipped tests and nothing more. The backend and live gates read every reason from their JUnit report, and the reasons must add up to the report's own skipped count, or the gate is unclear (a skip nobody explained). The Linux gate reads them from the `SKIPPED` lines (`SKIPPED [n] file:line: reason`) that pytest prints when it is asked for `-rs`: `scripts/linux-tests.ps1` ends its pytest arguments with `-rfEs` (its `s` is that request), and the numbers on those lines must add up to the skipped count of the summary line (an expected failure is counted there but has no line), or the gate is unclear: a skip line that went missing must not pass. Every reason is checked against the same list as the backend's.
- An expected failure (`xfail`) is a skip with the reason the marker gives, so the backend gate would be unclear until that reason is on the list: the suite carries no `xfail` marker at all (a test reads the code and fails on one). Fix the thing, or delete the test.
- The unit tests of the command use a fake runner; the real tools were run once for every kind of gate, and the results are in the plan's record.

## Tests

`backend/tests/test_gates_core.py` (the readers, the rules, the table, the last line, the exit code), `test_gates_run.py` (real child processes: exit code, log, spaces in paths, time limit, grandchild, Ctrl-C, ports, git, keep-awake), `test_gates_cli.py` (the gate table, the sets, every "not run" case, the fake runner). `backend/tests/gateskit.py` holds the real report samples the readers must accept. `test_gates_skip_allowlist.py` (the list of known skips and the "unclear" state, on fake reports, with the 16 reasons of a real run) and `test_grammar_skips.py` (what a test does when a grammar is missing) belong to the Skips section.
