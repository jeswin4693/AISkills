# Slice CG: close the deferred minors of slices CD and CF (design)

Date: 2026-12-17. Status: **approved by the owner on 2026-12-17** (the three fixes, and the three CF items left unchanged and only recorded). Size: a small change, so this is the short design.

## Intent

Two slices (CD, guarded git reads; CF, the guess of the kind) each ended with a few "deferred minors": things the independent review or the slice's own limits list named and that were left for later. They are small, they sit in code that is already tested, and an old limit that nobody closes becomes a limit nobody reads. This slice closes the ones that are real defects and writes down why the others were kept.

## Goals

1. **An inherited `GIT_DIR`, `GIT_WORK_TREE` or `GIT_INDEX_FILE` no longer aims the graph's and the evidence's git reads at another repository** (CD deferred minor 1; today `docs/guarded-git-reads.md` says "Not changed by this slice").
2. **The guard test that says "the graph and the evidence start git only through `run_git`" can fail for more than the word `subprocess`** (CD deferred minor 2). Today `os.system(...)` or `os.popen(...)` in `graph/` would pass it.
3. **The include test says what git answers** (CD deferred minor 3). Today it accepts `HAS_FILTERS` or `UNKNOWN`; measured on git 2.53 it is `HAS_FILTERS`.
4. The three CF items are **reviewed and recorded as kept**, with the reason, in the roadmap row and the slice record.

## Non-goals and anti-goals

- **No change to the CF behaviour.** The late note on the web page ("a slice of its own", `docs/kind-guess.md`), the budget message when the budget ends between the two readings (a refusal needs two readings that agree, and only one exists), and the "inputs and outputs" sentence (a prompt change needs a measured run first; the measurement says it works).
- **No `[ ]` file-name change** (`suite.py` plain names): that loosens a safety rule and is the owner's decision.
- **Not "strip every `GIT_*` variable"** the way `conductor/gitrun.py` does: the tests keep the machine's real git settings out with `GIT_CONFIG_NOSYSTEM=1` (the system file) and a temporary `HOME` (the global file) (`tests/gitkit.py::isolate_git`), and `git_env` sets `GIT_CEILING_DIRECTORIES` on purpose. Stripping `GIT_CONFIG_NOSYSTEM` would let git read the system file (on Git for Windows it holds `filter.lfs`), so a test would read the real settings; stripping the ceiling would let a read see a repository above the data folder. **Anti-goal: a fix that makes the guarded reads more correct and a test read the real machine.**

## Constraints

- Local use only; no deployment. No new library. No model call, route, migration or page changes.
- `graph/` stays free of AI and of any `subprocess` call outside `graph/gitenv.py::run_git`.
- Tests are offline, safe side by side, and never read the machine's real git settings.
- Test first: each change starts with a test that fails on the old code, shown failing.

## Approaches considered

| Item | Chosen | Not chosen, and why |
|---|---|---|
| 1. inherited git variables | Remove only the variables that aim git at another repository or cut its history: git's own list of repository-local variables (`git rev-parse --local-env-vars`) minus the two that inject settings (`GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`), plus `GIT_NAMESPACE` and `GIT_QUARANTINE_PATH` (15 names: the first draft had a hand-made list of ten, and the independent review found five of git's own missing), compared as they are (measured: Python on Windows already gives every name in capitals), inside `guarded_env`. | Remove every `GIT_*` like `gitrun.py`: breaks test isolation and the ceiling (above). Leave it documented: a server started from a git hook reads the wrong repository, silently. |
| 2. the guard test | Parse each file with `ast` and flag the names that start a program (`subprocess`, `pty`, `os.system`, `os.popen`, `os.exec*`, `os.spawn*`, `os.startfile`, `asyncio.create_subprocess_*`, `Popen`), with sample sources that must be flagged and one that must not (a proof that can fail). | Make `Popen` and `os.system` fail while the graph code runs, as the apply tests do: stronger against dynamic calls, but it only sees the paths a test happens to run. Keep the word search: it misses `os.system`. |
| 3. the include test | `== HAS_FILTERS`, skipped with a reason when git is older than 2.28 (no `--name-only`), the same way the other git tests skip when plain git does not behave. The Linux run (git 2.47.3) confirms it. | Keep accepting both answers: it cannot tell "found" from "not known". |

## What was measured first

On git 2.53.0 (this machine), with the machine's own settings left out, a repository whose `include.path` pulls in a file holding `[filter "x"]` answers `filter_state == HAS_FILTERS` (`git config --show-scope --name-only --get-regexp ...` prints `local filter.x.clean`).

## Left to the builder

- The exact test for item 1: two repositories, one asked about and one named by `GIT_DIR`, with a control that the isolation variables still reach git.
- The deliberate breaks to run on each change (one source change at a time, all must be caught).
- Docs: the CD limit line in `docs/guarded-git-reads.md`, one clause in the `CLAUDE.md` git rule, the roadmap row, a short slice record.
- If the live test `test_a_break_in_this_repositorys_backend_is_found_by_the_tests_named_for_the_file` fails again in a full live run (it failed once in the run on `8171734` and passed alone), investigate it here; otherwise record it as one unexplained failure.
- The slice ends with the full set of gates on the new commit, `--live` included.
