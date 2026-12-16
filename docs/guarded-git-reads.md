# Guarded git reads: a repository cannot start a program just by being read

Slice CD (2026-12-16), item 8 of the [limits audit](superpowers/plans/2026-12-14-limits-audit.md). Design: [guarded-git-reads-design](superpowers/specs/2026-12-16-guarded-git-reads-design.md). Plan and its real runs: [slice CD](superpowers/plans/2026-12-16-guarded-git-reads-slice-cd.md).

## The problem in plain words

To understand a repository the product asks git four small questions: *which files are here* (`ls-files`), *what is the history* (`log`), *which commit is this* (`rev-parse`) and *has anything changed* (`status`).
Git is helpful, and a repository can tell it to start programs of the repository's own: inside `.git/config` or `.git/hooks`. If the folder came from somebody else (a zip, a copy), reading it could run their program **as you**.

ERP example: it is like opening a customer's zipped project in your editor, and the editor quietly runs a script they hid in the project settings.

A normal `git clone` does not bring the other side's settings over, so this needs a folder that includes someone's `.git`. It is rare. The harm is large, and the project's own rule (it then said "the only program the product starts for git is `conductor/gitrun.py`") said it must not happen. The rule now names the two places that start git and what the second one does.
The audit said whether it could happen was not tested. **It was tested on 2026-12-16, and it could.**

## What was measured

For each route a harmless program (it only writes a marker file) was planted in a throwaway repository, and **plain git was run first as a control**: if plain git does not start the program, the probe says nothing.
Then the product's own calls were run.

| Route: what the repository holds | Product call that started it (before the fix) | What closes it now |
|---|---|---|
| `core.fsmonitor` in `.git/config` | `git status`, `git ls-files` | `-c core.fsmonitor=false` |
| the same, with `.git` as a FILE pointing elsewhere | the same | the same switch |
| a clean filter (`.gitattributes` plus `filter.X.clean` in `.git/config`) | `git status` | `git_dirty` does not run `status` when the repository's own settings define a filter |
| a `post-index-change` hook in `.git/hooks` (fired because `git status` refreshes, and so writes, the index) | `git status` | `GIT_OPTIONAL_LOCKS=0` (no index write), and `-c core.hooksPath=<empty folder>` |
| `log.showSignature` plus `gpg.program`, on a commit that carries a signature | `git log` | `-c log.showSignature=false` |
| a submodule whose own settings have `core.fsmonitor` | `git status` (it runs a child `status` in the submodule) | `-c core.fsmonitor=false` reaches the child; and `--ignore-submodules=dirty` |
| a submodule whose own settings define a clean filter | `git status` (the child) | `--ignore-submodules=dirty`: no child at all |

`git rev-parse` started nothing on any route.

## What the code does now

All four launches (`graph/files.py`, `graph/history.py`, `evidence/snapshot.py` twice) go through one function, `graph/gitenv.py::run_git`:

- **`-c core.hooksPath=<an empty folder>`**: git looks for hooks there and finds none. One folder per process, removed at exit.
- **`-c core.fsmonitor=false`**: the command a repository names is not started.
- **`-c log.showSignature=false`**: `git log` does not start a signature program.
- **`-c core.quotepath=false`**: file names come back as written (this one was already there).
- **`GIT_OPTIONAL_LOCKS=0`** in the environment: git does not refresh the index. This also means **a read never writes into your `.git/index`** (before, `git status` did: a test shows the bytes changed).
- the existing `GIT_CEILING_DIRECTORIES` rule for folders inside the data folder (`git_env`) is unchanged.

A `-c` on the command line reaches the git processes that git itself starts (measured: it stopped the submodule's child), and it beats the repository's own settings.

### The one thing a switch cannot do: clean filters

A clean filter's name is chosen by the repository, so no fixed switch can turn it off. Only `git status` can reach it (it has to read a file through the filter to know whether the file changed).
So `git_dirty` first asks git, with names only and no program started (`git config --show-scope --name-only --get-regexp ^filter\.`), whether the repository's **own** settings define a filter:

| Answer | `git_dirty` |
|---|---|
| none | runs `git status --porcelain --ignore-submodules=dirty` as before |
| the repository defines one (scope `local` or `worktree`, includes followed) | **`True`, without asking git**: uncommitted changes cannot be ruled out |
| git could not read the settings | `False`, as a failed `status` always gave |
| anything else (an old git, a line this code cannot read, a timeout) | `True`: it fails closed |

The person's own filters (**global** and **system** settings, for example Git LFS installed for them) are trusted and do not count: they do not make every repository look changed.

## Limits (honest)

- **A repository that defines its own filter always reads as having uncommitted changes.** That is the safe direction (the evidence note says "a commit id does not describe a working tree with uncommitted changes"), but the wording "the repository has some now" claims a little more than is known in that rare case.
- **The list of routes is measured, not a proof.** Not covered by a test, and why: a pager needs a terminal and the output here is captured; `diff.external` and text conversion are not used by these four commands; credentials and ssh need a network; `alias` cannot replace a built-in command. A route nobody thought of stays open.
- **No behaviour test can tell the two hook switches apart.** With no index write no hook has a reason to fire, so `GIT_OPTIONAL_LOCKS=0` alone closes that route; `core.hooksPath` is kept as a second layer (as in `conductor/gitrun.py`) and a test checks only that it is on the command line.
- **Needs git 2.28 or newer** for the filter question (`--show-scope`, `--name-only`). An older git answers "unknown" and `git_dirty` says `True` for every repository.
- **Not changed on purpose:** `conductor/gitrun.py` (already has five switches and a cleaned environment) and `conductor/checks.py` (runs `git apply` against a throwaway repository, reviewed in slice AU).
- Other programs (`git` itself is looked up on the PATH as before).

## Tests

- `backend/tests/test_git_reads_helper.py`: the switches are on every command line, one hooks folder per process, the environment, `run_git`'s command line, every branch of `filter_state` (fake git, and real git for global, local, included and broken settings), `GIT_FAILURES`.
- `backend/tests/test_git_reads_routes.py`: seven routes, each with a **control** (if plain git does not start the planted program on this git, the test skips with that reason: a pass would prove nothing) and then the four product calls; `git_dirty` never rewrites the index; a normal repository gives the same answers; a filter in the repository gives `True` without running `status`; a global filter does not; an answer of "not known" gives `True` without running `status`, and "git could not read the settings" still goes on to `status` (both were found by a deliberate break that first survived); **a guard test** that fails when any file in `graph/` or `evidence/` other than `gitenv.py` mentions `subprocess` (a new launch must go through `run_git`).
- They are marked `real_git` by the existing hook (they skip with "git is not on this machine"), so `-m "not real_git"` leaves them out of a quick run and the Linux run includes them.

To add a route: write an arm function in `test_git_reads_routes.py` that plants a marker program and returns the plain git command that starts it; the parametrized test does the rest.
