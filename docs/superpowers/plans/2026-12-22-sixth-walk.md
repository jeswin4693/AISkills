# The sixth end-to-end walk (2026-12-22)

**What this is.** A walk through the parts slice CQ changed, on a real server with a real model and the real Linux sandbox, not on test doubles. The earlier walks: [first](2026-12-08-first-walk-slice-bb-task-4.md), [second](2026-12-14-second-walk.md), [third](2026-12-17-third-walk.md), [fourth](2026-12-21-fourth-walk.md), [fifth](2026-12-21-fifth-walk.md).

**How.** The code is the branch `slice-cq` at `f51e54b` (worktree `C:\dev\wt-cq`; the server's own `backend` folder is the worktree's, checked by `skillforge.__file__`). One server on a free port with a throwaway data folder (`SKILLFORGE_DATA_DIR`), started in its own hidden console so that a real Ctrl+C could be sent to it. Model: the configured Gemini model (one earlier build, the void first Ctrl+C attempt, fell back to the backup model after the first one failed five times). Sandbox: "Docker inside WSL is running Linux containers." The `.env` was copied from the main repository as a file and never printed. The walk's scripts and data are in the session's scratch folder and are not kept.

## What was walked, and what happened

| Part | What | Result |
|---|---|---|
| W1. An agent, start to saved | `POST /api/builds` (kind `agent`) with a plain-English requirement, 4 questions answered, requirement approved, saved | A requirement with a verified quote for every item, built in **8 s** after the approval (3 model calls). 26 checks passed, 0 failed, 1 not run (agent test cases are not run against a model: said so in the report). Saved as version 1; `GET /api/library` lists skills only and `GET /api/library?kind=agent` lists agents, as the API says. |
| W2. A skill with a script, through the real sandbox | the same, kind `skill`, `with_scripts: true`, 2 questions | Built in **18 s** (5 model calls). The first design had one warning; the model was asked once and the build says so in a note (warnings 1 → 0). 40 passed, 0 failed, 4 not run. **Three script test cases ran in the sandbox**: exit 0 with 4 expectations matched, exit 2 for a missing folder, exit 0 for a folder with no comments. Saved as version 1. |
| **W3. Ctrl+C on a server that is working (slice CQ, task 3)** | a build approved, then 1 s later the build is still `working` and a real `CTRL_C_EVENT` goes to the server's console | **The server ended 2.3 s after the Ctrl+C.** The log ends with "Shutting down", "Waiting for application shutdown", "Application shutdown complete", "Finished server process"; the word Traceback is not in it. After a restart on the same data, the row is `stopped`, `retryable: true`, no result, and says "You stopped this build before it finished. Nothing it made is kept." Nothing half-built reached the library (it holds the two things saved on purpose). |
| W4. The safety net: a hard kill | the same build, but the server's whole process tree is killed (no Ctrl+C), then a restart | The row is `failed`, `retryable: true`: "The server stopped while this was running. Retry to run that step again." **Retry worked**: `working`, then `done` in 10 s. So both ways out leave a row a person can act on. |
| W5. Cross-site requests (slice CQ, task 4) | the real server, `GET /api/builds` and `/api/health` with different headers | No extra headers (a script): 200. `Origin` = this app's own page: 200. `Sec-Fetch-Site: same-origin`: 200. **`Origin: https://evil.example`: 403. `Origin: null`: 403. `Sec-Fetch-Site: cross-site` with no `Origin`: 403.** The 403 says "This request comes from a page this API does not trust." |
| W6. Plain words (slice CQ, task 2) | `skillforge validate` on a skill whose script does not parse, on main and on the branch | Main: `scripts/broken.py: SyntaxError`. Branch: `scripts/broken.py: the code could not be parsed`. |

## Findings

| | Finding | What was done |
|---|---|---|
| **H1** | **My first Ctrl+C test said the server did NOT end (61 s), and it was not the product.** A plain test program started the same way did not end either, while its signal handler read as the normal one. The cause is Windows: a program can be started with "ignore Ctrl+C" switched on and its children inherit that; Python cannot see it (`signal.getsignal` still shows the normal handler). The tool that runs my commands does this. With the flag cleared in the launching script first, the same test program ended in 1.1 s through both the real interpreter and the virtual environment's launcher. | Harness fix (the walk's `serve` clears the flag before it starts the server), the walk run again: W3 above. A person's own terminal does not set the flag. A note in [stop-a-job.md](../../stop-a-job.md) says what it looks like when a launcher does. |
| H2 | **Mine: the first set of command-line checks ran in the main repository's folder, which has no slice CQ code.** Found by checking `skillforge.__file__` from both folders. | Run again from the worktree (W6). The server checks were not affected: the walk server's folder is the worktree's. |

**No defect in the product was found by this walk.**

## What was NOT checked

- **The grammar list retry** (task 1): it needs a failed read of the grammar list; only its unit tests ran (6 tests, with a clock that is moved by the test).
- **Ctrl+C while a script runs in the sandbox, or while a task run or a "Check the change" is working.** The stop flag is looked at at a model call (documented in [stop-a-job.md](../../stop-a-job.md)); these were not pressed. Slice CK's own tests and walk cover the Stop button for them.
- **Which model call was in flight at the moment of the Ctrl+C, and whether it returned inside the 5 s wait.** The row says `stopped`, so the job saw its flag before the server ended; I did not read the model's side.
- **The web pages in a browser** (this walk used the API and the command line; the browser gate covers the pages), **hosted mode** (untried on a real host, and not in use), **Linux and macOS Ctrl+C** (the dev machine is Windows; the Linux test run covers the code, not a real signal).
- One build per case, not many. W2 had one warning-and-repair round; W1 and W3 did not.
