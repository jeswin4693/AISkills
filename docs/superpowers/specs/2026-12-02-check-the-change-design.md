# Check the change (slice AU, Task Conductor step C5, third part): design

Date: 2026-12-02. Status: approved by the owner's standing instruction ("Go with your recommendation", given after the options were laid out). The owner chose the split (checks that need no installed packages now, installing a project's packages in the slice after); **every call below about how it is built is mine, and says why**. Two calls move away from what the roadmap said, and are marked **(changed from the roadmap)**.

## Why

Slices AS and AT built a runner that proposes edits as diffs and never applies them. A run ends with "the model said it was finished" and a patch nobody has tried. The Conductor wants three stop rules that need *run results*; two exist (reading budget, size of the change). The third ("the same test fails twice") needs tests to be run. Before that, the simpler question has to be answerable: **if the person applied this patch, would it apply, would the files still compile, and would the project's tests that can run still pass?**

The sandbox decides what is possible. It has no network, a read-only disk, 16 MB of scratch space and two stock images (`python:3.13-slim`, `node:22-slim`) with no pytest and none of a project's packages. So most real projects' tests cannot run in it today (this repository's own backend cannot). The design must say "could not run" plainly, never count it as a pass, and still give the person every check that *can* run.

## Goals

1. From a run that has proposed edits, a person can press **Check the change**. Code makes a **throwaway copy** of the project folder, puts the proposed files into it, and runs checks. **Nothing in the person's folder is touched.** No model is asked, so it costs no tokens.
2. The checks, in order, each reported as **passed / failed / could not run (with the reason)**:
   - **Same files**: every file a proposal was made from is still as it was (else the patch is stale).
   - **Patch applies**: the downloadable `.patch` applies cleanly to the copy with `git apply --check` (needs `git`).
   - **Compiles**: each changed Python and JavaScript file passes a syntax check **in the sandbox**.
   - **Tests, before and after**: the person picks a test command from a short list code offers; it is run on the copy **before** the change and **after**, in the sandbox, and the two are compared. A test that failed before is not the change's fault.
3. One **verdict code** chosen by code, and a headline written from it that never says "works", "safe", "correct" or "tested" (like the behaviour scan: `nothing_found` is information, "evidence, not proof").
4. The result is kept (a row), shown on the Task Plan page under the run, and survives a reload.

## Non-goals and anti-goals

- **The change is not applied to the person's folder.** Putting it there stays what it is today: download the patch and `git apply` it. Saying "applied" about the person's folder would be the failure.
- **No installing of packages** (slice AV). No network is given to the box for any reason.
- **No model runs tests in a loop and no "same test fails twice" stop** (slice AW). **(changed from the roadmap.)** The stop needs the model to *see* test results and try again, which is a bigger step (a model reading the output of running code). With stock images most real test runs would say "could not run", so a loop around them would almost never be exercised by real use. Building the single, person-triggered check first gives the loop something real to call.
- **No git worktree.** **(changed from the roadmap.)** A worktree needs the project to be a git repository, writes a branch and metadata into the person's `.git`, and a GitHub-link copy is not a repository at all. A throwaway copy works for every kind of folder and leaves nothing behind. A kept branch ("apply it for real, on a new branch") is a later, separate decision.
- **No free-typed test command.** The list is fixed (below). A command the person types is a later question.
- Not a judge of whether the change is *right*: tests that exist can pass on a wrong change, and no tests may exist.

## The decisions (mine, with reasons)

| Question | Call | Why |
|---|---|---|
| Who starts a check and when? | A person presses **Check the change** on a run that has at least one proposal and is **not working** (paused, done, stopped or failed). Never automatic. It does not need the plan to still be approved | It asks no model and changes nothing, so nothing a resume protects is at stake. A person decides when to spend the minutes |
| Is it a background job? | Yes: a row in a new table `task_checks` (migration 0015): `id, run_id (cascade), user_id, status working/done/failed, outcome, tests_choice, result (JSON), error, created_at, updated_at`. Polled like a run. **One working check per run** (a second press is a 409). A server restart fails a working check ("press Check again"); the sweep removes a leftover copy | The same bookkeeping shape as runs and scans, so the page, the restart rule and the erase rule are the ones people already know. Deleting a run deletes its checks; deleting a run whose check is working is refused |
| Where is the copy and what goes in it? | A new folder under the data folder, named by a random id, **always removed in a `finally`**. It holds every regular file of the project except: the folders in `SKIPPED_DIRS` (`.git`, `node_modules`, `.venv`, ...), any file whose name `check_name` refuses (the same secret-name net as the runner), links and junctions (never followed), and files with more than one name on disk. A file over 1,000,000 bytes is skipped. **The counts of what was skipped, by reason, are shown** | The box must never hold a secret the runner itself would refuse to read; the same rules, from one place. Skipping `node_modules` means a JavaScript project's tests will say "could not run": that is true and is what slice AV is for |
| How big may the copy be? | At most **5,000 files and 50 MB** after skipping. Over that the check is **refused before anything is copied**, in words, and the preview already says so | A bound the person can read first. The walk stops as soon as a bound is passed, so a huge folder cannot hold the server |
| How is the changed copy made? | Each proposal's whole proposed text (`Proposal.text`, already in the file's own line endings and byte-order mark) is written over the file, or created, in the copy. The **patch file** is checked separately (next row) | One exact way to make the changed files. `Proposal.text` is the same text the patch was made from |
| Why check the patch too? | `git apply --check` of `patch_text(...)` against the **pristine** copy, with the git environment from `git_env` (so git cannot climb out of the data folder). If `git` is not found the check is "could not run: git was not found" | What the person will run is the patch, not our file writes. If a rare line-ending case made the patch wrong, this is where it shows |
| How is "same files" decided? | For each proposal, the copy's file (read with the runner's own `_load`) fingerprinted with `_digest` must equal the proposal's `base`; a new file must not exist. Any difference: outcome `stale`, which files, and **nothing further is run** | A change built on files that moved is not the change that was proposed. Mixing would mislead |
| Which compile checks? | Python: a `compile()` of the file's bytes in the sandbox (`python -c`, no file written: the mount is read-only). JavaScript (`.js .mjs .cjs`): `node --check`. Any other extension: "could not run: no checker for this kind of file". After the change only | Each checker needs nothing installed. TypeScript is left out on purpose: its strip-types mode is experimental and a wrong "passed" would be worse than "could not run" |
| Which test commands? | Offered by code from what is in the copy, never typed: **Python `unittest`** (`python -m unittest discover`) when there are `test*.py` or `*_test.py` files; **Node's runner** (`node --test --test-reporter=tap`) when there are `*.test.js/.mjs/.cjs` files or a `test/` folder with scripts. The person may also pick **None** | `unittest` and `node --test` are the two runners that are in the stock images. A pytest-style project is told, in words, that pytest is not in the image |
| What is "could not run" for tests? | The **before** run decides. If it shows a missing module (`ModuleNotFoundError`, `Cannot find module`), no tests were found, a timeout, or the sandbox/image is missing, the tests are **could not run**, the after run is skipped, and the reason names the missing module only if it is a plain dotted name | A project whose packages are absent must never look like a project whose tests failed |
| How are before and after compared? | Failing test names are read from the output with strict patterns (`unittest`: `FAIL:`/`ERROR:` lines; TAP: `not ok` lines). When both runs give names, **newly failing = after minus before**. When a run fails but no name can be read, the comparison is by exit code only and says so | Names are the evidence a person can act on. Never guess a name |
| What is the verdict? | The first of these that is true: `stale`, `patch_fails`, `syntax_errors`, `tests_regressed`, then `nothing_found` (at least one check ran and found nothing) or `not_run` (nothing could run). The headline names how many checks ran and **lists those that did not** | Worst first, like the other pages. `nothing_found` is not "fine" |
| Sandbox limits? | The existing flags are **not loosened** (no network, read-only root and mount, no capabilities, non-root). Only the numbers change for tests: `Limits(timeout_s=120, memory="512m")`; compile checks keep the defaults | Tests are heavier than a script. The safety is in the flags, not in the numbers |
| Is the runner replaceable? | Yes: a `DockerRunner`-shaped object is passed in (the existing `probe`/`runner` hooks), so tests, the browser suite and a machine with no Docker all work and the real one is used by default | The same way the scripted model works in every test |
| What is shown from test output? | The last **4,000 characters** of each run, as plain text, with every control character except line feed and tab removed, and never as HTML or markup | The behaviour scan's review found a forged verdict through terminal escapes in model text. This text is a project's, not trusted either |
| Hosted? | **Off in the hosted version** (the routes say so), like the runner: it reads a folder on the server | The copy is made from a folder on the server's disk |
| What does the page say first? | A **preview** (`GET`, no work): which files would change, the copy's file count and size (or why it would be refused), whether the sandbox and each image are ready, which test commands are offered, **that nothing leaves the computer**, the time limit | The same rule as every page that spends something: say before |

## Approaches considered

- **A. A throwaway copy, stock images, started by a person (chosen).** Described above. Small, honest, works for any folder.
- **B. A git worktree** (the roadmap's wording). Rejected for now: needs a repository, writes into the person's `.git`, does not work for a GitHub-link copy. Right later, for *keeping* the work on a branch.
- **C. The model runs tests inside the loop and the run stops on "the same test fails twice".** Deferred to AW: it needs this slice's check to exist, and with stock images it would mostly meet "could not run".
- **D. Install the project's packages first (network on, install scripts off, then offline tests, as the Node MCP image does).** Deferred to AV: it is the riskiest step (a Python package can run code when it is built) and deserves its own design.

## Planned order after this slice (not committed to)

AV: installing a project's packages into a cached image. AW: the model runs the checks and the run stops when the same test fails twice; an optional "apply to a new branch" with the person's confirmation. Then Node servers in plugins and the Streamable HTTP transport (unchanged from the roadmap).

## What is built

- Three modules in `conductor/`: `check_copy.py` (the copy and its rules, the survey, the stale-file test, writing the proposals into the copy), `checks.py` (the four checks, the verdict and its sentences, the sandbox runner) and `check_parse.py` (the strict readers of `unittest` and TAP output, the output cleaner).
- `builder/task_checks.py`, `db/models.py::TaskCheck`, migration `0015_task_checks`: the row, preview, start, get, list, delete, restart sweep.
- `api/task_runs.py`: `GET /api/task-runs/{id}/checks/preview`, `POST /api/task-runs/{id}/checks`, `GET /api/task-runs/{id}/checks`, `GET /api/task-runs/{id}/checks/{cid}`, `DELETE /api/task-runs/{id}/checks/{cid}` (all off in the hosted version).
- Page: section **9. Check the change** under the run (`components/plan/PlanCheck.tsx`, `lib/taskCheck.ts`, `lib/useTaskCheck.ts`).
- Docs: a new [check-the-change.md](../../check-the-change.md), pointers from `docs/runner.md`, the Conductor and roadmap rows, README, `CLAUDE.md`.

## Limits, said out loud (written now, checked against the finished code at the end)

- Tests run only if they need nothing installed, in **Python 3.13 or Node 22**, whatever the project uses. Most real projects' tests will say "could not run".
- The copy is read-only to the tests, so a test that writes into its own folder fails; the failure is shown, not hidden.
- Test names are read for `unittest` and Node's TAP output only.
- A pass means the checks that ran found nothing, never that the change is right.
- A GitHub-link copy is downloaded again for the check; if it moved on, the files are stale and the check says so.
- A check cannot be stopped once started; it ends within its time limits (about five minutes at most).

## Checks of this slice

Offline tests with a scripted runner (every verdict, every "could not run" reason, the copy rules including a secret-named file, a junction and a hard link that must not be copied, the size bounds, the restart sweep, another person's run is a 404); **deliberate breaks** of each guard; the browser suite driven with a scripted runner; the full backend and web suites; **a real run in the Docker sandbox** on a small project of my own (a `unittest` project whose edit makes a test fail, and one whose packages are missing) and on a project with a syntax error; and **one independent review** at the end (about 160,000 tokens, said before it starts).
