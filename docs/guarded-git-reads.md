# Guarded git reads: a repository cannot start a program just by being read

Slice CD (2026-12-16), item 8 of the [limits audit](superpowers/plans/2026-12-14-limits-audit.md). Design: [guarded-git-reads-design](superpowers/specs/2026-12-16-guarded-git-reads-design.md). Plan and its real runs: [slice CD](superpowers/plans/2026-12-16-guarded-git-reads-slice-cd.md).

## The problem in plain words

To understand a repository the product asks git four small questions: *which files are here* (`ls-files`), *what is the history* (`log`), *which commit is this* (`rev-parse`) and *has anything changed* (`status`).
Git is helpful, and a repository can tell it to start programs of the repository's own: inside `.git/config` or `.git/hooks`. If the folder came from somebody else (a zip, a copy), reading it could run their program **as you**.

ERP example: it is like opening a customer's zipped project in your editor, and the editor quietly runs a script they hid in the project settings.

A normal `git clone` does not bring the other side's settings over, so this needs a folder that includes someone's `.git` (a zip, a copy), or a folder laid out like a bare repository (an "embedded bare repository" does arrive with an ordinary clone). It is rare. The harm is large, and the project's own rule (it then said "the only program the product starts for git is `conductor/gitrun.py`") said it must not happen. The rule now names the two places that start git and what the second one does.
The audit said whether it could happen was not tested. **It was tested on 2026-12-16, and it could.**

## What was measured

For each route a harmless program (it only writes a marker file) was planted in a throwaway repository, and **plain git was run first as a control**: if plain git does not start the program, the probe says nothing.
Then the product's own calls were run. Seven routes were found by the author; **a fresh reviewer found three more the same day** (the last three rows), and the first fix made without them was not enough.

| Route: what the repository holds | Product call that started it (before the fix) | What closes it now |
|---|---|---|
| `core.fsmonitor` in `.git/config` | `git status`, `git ls-files` | `-c core.fsmonitor=false` |
| the same, with `.git` as a FILE pointing elsewhere | the same | the same switch |
| a clean filter (`.gitattributes` plus `filter.X.clean` in `.git/config`) | `git status` | `git_dirty` does not run `status` when the repository's own settings define a filter |
| a `post-index-change` hook in `.git/hooks` (fired because `git status` refreshes, and so writes, the index) | `git status` | `GIT_OPTIONAL_LOCKS=0` (no index write), and `-c core.hooksPath=<empty folder>` |
| `log.showSignature` plus `gpg.program`, on a commit that carries a signature | `git log` | `-c log.showSignature=false` |
| a submodule whose own settings have `core.fsmonitor` | `git status` (it runs a child `status` in the submodule) | `-c core.fsmonitor=false` reaches the child; and `--ignore-submodules=dirty` |
| a submodule whose own settings define a clean filter | `git status` (the child) | `--ignore-submodules=dirty`: no child at all |
| a partial clone (`extensions.partialClone`, `remote.origin.promisor`) that lacks an old object, with `remote.origin.uploadpack` set to a program | `git log` (git fetches the missing object, and starts the program) | `GIT_NO_LAZY_FETCH=1` |
| the same, with the remote at an `ssh://` address (no network is needed: git starts the "ssh" program first) and `core.sshCommand` set to a program | `git log` | `GIT_NO_LAZY_FETCH=1` |
| the person's own Git LFS filter (it is in Git for Windows' own system settings, so trusted) plus `lfs.extension.<name>.clean` in the repository's settings | `git status` (git-lfs runs the repository's extension command) | `git_dirty` does not run `status` when the repository's own settings hold an `lfs.extension.*` key |

`git rev-parse` started nothing on any route.

## What the code does now

All four launches (`graph/files.py`, `graph/history.py`, `evidence/snapshot.py` twice) go through one function, `graph/gitenv.py::run_git`:

- **`-c core.hooksPath=<an empty folder>`**: git looks for hooks there and finds none. One folder per process, removed at exit.
- **`-c core.fsmonitor=false`**: the command a repository names is not started.
- **`-c log.showSignature=false`**: `git log` does not start a signature program.
- **`-c core.quotepath=false`**: file names come back as written (this one was already there).
- **`-c safe.bareRepository=explicit`**: a folder that only looks like a bare repository is not taken for one (`conductor/gitrun.py` has the same switch; git older than 2.38 ignores it).
- **`GIT_OPTIONAL_LOCKS=0`** in the environment: git does not refresh the index. This also means **a read never writes into your `.git/index`** (before, `git status` did: a test shows the bytes changed).
- **`GIT_NO_LAZY_FETCH=1`** in the environment: a missing object is never fetched from a remote the repository names (git older than 2.44 ignores it). To keep a person's own partial clone readable, the history call asks git for `--no-renames`: it reads names only and never needs a file's content (measured: without it `git log --name-only` failed with exit 128 on a `--filter=blob:none` clone as soon as a commit renamed and edited a file). A renamed file now shows in the log as the old name deleted and the new name added; the graph only counts files that exist now, so churn and co-change are the same except that a repository's own `diff.renames` setting can no longer change them.
- the existing `GIT_CEILING_DIRECTORIES` rule for folders inside the data folder (`git_env`) is unchanged.

A `-c` on the command line reaches the git processes that git itself starts (measured: it stopped the submodule's child), and it beats the repository's own settings.

### The one thing a switch cannot do: clean filters

A clean filter's name is chosen by the repository, so no fixed switch can turn it off. Only `git status` can reach it (it has to read a file through the filter to know whether the file changed).
So `git_dirty` first asks git, with names only and no program started (`git config --show-scope --name-only --get-regexp "^(filter\.|lfs\.extension\.)"`), whether the repository's **own** settings define a filter, **or an `lfs.extension.*` setting** (the person's trusted LFS filter runs the command a repository names there; the other `lfs.*` keys that git-lfs itself writes into every LFS repository do not count):

| Answer | `git_dirty` |
|---|---|
| none | runs `git status --porcelain --ignore-submodules=dirty` as before |
| the repository defines one, or an `lfs.extension.*` key (scope `local` or `worktree`, includes followed) | **`True`, without asking git**: uncommitted changes cannot be ruled out |
| git could not read the settings | `False`, as a failed `status` always gave |
| anything else (an old git, a line this code cannot read, a timeout) | `True`: it fails closed |

The person's own filters (**global** and **system** settings, for example Git LFS installed for them) are trusted and do not count: they do not make every repository look changed.

## Limits (honest)

- **A repository that defines its own filter, or a Git LFS extension, always reads as having uncommitted changes.** That is the safe direction (the evidence note says "a commit id does not describe a working tree with uncommitted changes"), but the wording "the repository has some now" claims a little more than is known in that rare case.
- **A trusted program that reads the repository's settings is a whole class of risk.** The person's own filter is trusted because the person chose it, but a program they installed can still do what a repository's settings tell it to. Git LFS extensions are the member that was measured (and is closed); the keys of any other tool that installs a global filter are not known. `.lfsconfig` was not tried (the reviewer's reading is that git-lfs limits it to a short list of safe keys; not tested here).
- **A submodule with uncommitted edits no longer makes `git_dirty` `True`.** `--ignore-submodules=dirty` is what stops git entering the submodule (and starting its programs). It matches what the graph reads: `ls-files` does not go into submodules either.
- **A folder that only looks like a bare repository reads as "no git"** (`safe.bareRepository=explicit`): the product reads working trees, so this is right, but a person who points it at a bare clone gets no history and no commit id.
- **The list of routes is measured, not a proof.** Not covered by a test, and why: a pager needs a terminal and the output here is captured; `diff.external` and text conversion are not used by these four commands; credentials need a prompt and the input is closed; `alias` cannot replace a built-in command; `git status` was not tried with a lazy fetch (only `git log` was). A route nobody thought of stays open (the first version of this slice missed three, which a fresh reviewer then found).
- **No behaviour test can tell the two hook switches apart.** With no index write no hook has a reason to fire, so `GIT_OPTIONAL_LOCKS=0` alone closes that route; `core.hooksPath` is kept as a second layer (as in `conductor/gitrun.py`) and a test checks only that it is on the command line.
- **Needs git 2.28 or newer** for the filter question (`--show-scope`, `--name-only`). An older git answers "unknown" and `git_dirty` says `True` for every repository. `GIT_NO_LAZY_FETCH` needs 2.44 and `safe.bareRepository` 2.38: an older git ignores them, so the lazy-fetch and bare-layout routes stay open there (the Linux test run uses 2.47.3, this machine 2.53).
- **An inherited `GIT_DIR`, `GIT_WORK_TREE` or `GIT_INDEX_FILE` is removed (slice CG).** A repository cannot set them, but a server started from inside a git hook, or from a shell that has them set, would aim every read at another repository: its files, its head, its history. `guarded_env` removes a fixed list of fifteen names (`AIMING_VARIABLES` in `graph/gitenv.py`). It is **git's own list** of the variables that belong to one repository (`git rev-parse --local-env-vars`: `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_COMMON_DIR`, `GIT_PREFIX`, `GIT_IMPLICIT_WORK_TREE`, `GIT_CONFIG`, `GIT_GRAFT_FILE`, `GIT_SHALLOW_FILE`, `GIT_NO_REPLACE_OBJECTS`, `GIT_REPLACE_REF_BASE`), plus `GIT_NAMESPACE` and `GIT_QUARANTINE_PATH`, **minus** the two that inject settings from the person's own environment (`GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`: trusted like their global settings, left alone). Three of them were found by the independent review, not by the first draft (a hand-made list of ten): `GIT_CONFIG` makes `git config` read another file instead of the repository's settings (so `filter_state` missed a filter that `git status` then ran), and `GIT_SHALLOW_FILE` and `GIT_GRAFT_FILE` cut the history (churn and risk counted one commit instead of three). A test compares the list with the machine's git, so a newer git that adds a variable fails there until it is decided. It is **not** every `GIT_*` as `conductor/gitrun.py` does: the tests keep the machine's real git settings out with `GIT_CONFIG_NOSYSTEM`, and the data folder's `GIT_CEILING_DIRECTORIES` must reach git. Names are compared as they are (measured: Python on Windows already gives every name in capitals, and git on Linux does not read a lower-case one).
- **The guard test sees only direct uses by name.** Not seen: `getattr(os, "system")`, a second name for the module, `from os import *` followed by `system(...)`, `__import__`, `importlib`, `eval`, other ways in (`multiprocessing`, `webbrowser`, `_winapi`), a git library, and a launch through another package of this project. It guards against an accidental new launch, not a hidden one (the Task Conductor's apply tests make `Popen` and `os.system` fail while real code runs, for the paths that matter most).
- **Not changed on purpose:** `conductor/gitrun.py` (already has five switches and a cleaned environment) and `conductor/checks.py` (runs `git init` and `git apply --check` against a throwaway repository, reviewed in slice AU; CLAUDE.md names it as the third place that starts git).
- Other programs (`git` itself is looked up on the PATH as before).

## Tests

- `backend/tests/test_git_reads_helper.py`: the switches are on every command line, one hooks folder per process, the environment, `run_git`'s command line, every branch of `filter_state` (fake git, and real git for global, local, included and broken settings; the include test pins the answer `HAS_FILTERS` and skips on a git older than 2.28), `GIT_FAILURES`, and the fifteen names that aim git at another repository are removed (inside and outside the data folder) while `GIT_CONFIG_NOSYSTEM` and the ceiling stay, and this process's own environment is untouched; a drift test compares the list with `git rev-parse --local-env-vars`; an inherited `GIT_CONFIG` does not hide a repository's own filter (with a control); `parse_git_version`.
- `backend/tests/test_git_reads_routes.py`: ten routes (the git-lfs one skips when `git-lfs` is not installed), each with a **control** (if plain git does not start the planted program on this git, the test skips with that reason: a pass would prove nothing) and then the four product calls; a folder that only looks like a bare repository reads as "no git"; a partial clone keeps its history without a lazy fetch; `git_dirty` never rewrites the index; a normal repository gives the same answers; a filter in the repository gives `True` without running `status`; a global filter does not; an answer of "not known" gives `True` without running `status`, and "git could not read the settings" still goes on to `status` (both were found by a deliberate break that first survived); an inherited `GIT_DIR` and `GIT_WORK_TREE` pointing at another repository do not change what the graph's files, `git_head`, `git_dirty` and the history answer for the folder asked about, and an inherited `GIT_SHALLOW_FILE` or `GIT_GRAFT_FILE` does not cut the history from three commits to one (each with a control: it skips if plain git does not follow the variable here); **a guard test** that reads the code of every file in `graph/` or `evidence/` other than `graph/gitenv.py` (the syntax tree, not the words: `starts_programs`) and fails on an import of `subprocess` or `pty`, `os.system`, `os.popen`, `os.startfile`, `os.exec*`, `os.spawn*`, `asyncio.create_subprocess_*` or `Popen` (a new launch must go through `run_git`), with 16 sample sources the scanner must flag, an ordinary one (the words only in a docstring and a comment) it must leave alone, a file that does not parse (it must raise) and a positive control: the scanner is shown to see the one real call in `gitenv.py`.
- They are marked `real_git` by the existing hook (they skip with "git is not on this machine"), so `-m "not real_git"` leaves them out of a quick run and the Linux run includes them.

To add a route: write an arm function in `test_git_reads_routes.py` that plants a marker program and returns the plain git command that starts it; the parametrized test does the rest.
