# Guarded git reads (slice CD) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline) to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** the four read-only git launches of the graph and the evidence code (`rev-parse`, `ls-files`, `log`, `status`) never start a program that a repository's own files name, and never write into the person's `.git`.

**Architecture:** one helper `run_git` in `graph/gitenv.py` puts fixed `-c` switches and `GIT_OPTIONAL_LOCKS=0` on every call; `git_dirty` does not run `status` when the repository's own settings define a clean filter (answer `True`). One test per measured route, each with a control.

**Tech Stack:** Python standard library only, real `git` in throwaway repositories (tests marked `real_git` by the existing hook).

**Spec:** [2026-12-16-guarded-git-reads-design.md](../specs/2026-12-16-guarded-git-reads-design.md)

## Global Constraints

- No new library; no AI in `graph/`; `git_env` keeps its behaviour (`tests/test_git_ceiling.py` pins it); `conductor/gitrun.py` and `conductor/checks.py` are not touched.
- Tests are offline and safe side by side (`tmp_path` only, no fixed port, no real settings): every test that starts git calls `isolate_git` and skips itself with the reason `git is not on this machine`.
- Marker scripts are `#!/bin/sh` with LF line endings and the execute bit, so the same test runs in the Linux container.
- A check is "passed" only if it ran: a route test whose control (plain git) does not start the marker SKIPS with a reason, it never passes by doing nothing.
- Models see only facts code computed: nothing here touches a model.

## Review Focus

1. A repository whose `.git` is a FILE (`gitdir: ...`) must get the same switches (one route test uses it).
2. A normal repository must give the same answers as before: file list, history count, `git_dirty` False when clean and True when changed (tests in Task 2).
3. `git config` exits: 1 (no filter) is "none", 128 is "unreadable" (the answer stays `False`, as a failed `status` gave), anything else fails closed with `True` (unit tests with a fake runner).
4. The hooks folder is made once per process, is empty, and is a real folder when git is given it (argv test).
5. A global filter (the person's own, such as Git LFS) must NOT make every repository "dirty" (test with a filter in the isolated global file).

---

### Task 1: the helper and the filter question

**Files:**
- Modify: `backend/skillforge/graph/gitenv.py`
- Create: `backend/tests/test_git_reads_helper.py`

**Interfaces:**
- Consumes: `git_env(root) -> dict[str, str] | None` (unchanged).
- Produces (used by Task 2): `guarded_args() -> list[str]`; `guarded_env(root) -> dict[str, str]`; `run_git(root, *args: str, timeout: float) -> subprocess.CompletedProcess[bytes]`; `filter_state(root) -> str` returning one of the constants `NO_FILTERS`, `HAS_FILTERS`, `UNREADABLE`, `UNKNOWN` (named `NOT_A_REPOSITORY` when this plan was written; `git config --get-regexp` works outside a repository, so exit 128 means "git could not read the settings", see the ledger).

- [ ] **Step 1: Write the failing tests** in `test_git_reads_helper.py`:
  - `test_the_switches_are_on_every_command_line`: `guarded_args()` holds, as `-c` pairs, `core.hooksPath=<folder>` (the folder exists, is a directory and is empty), `core.fsmonitor=false`, `log.showSignature=false`, `core.quotepath=false`.
  - `test_the_hooks_folder_is_one_folder_for_the_whole_process`: two calls give the same folder.
  - `test_the_environment_never_takes_an_optional_lock`: `guarded_env(tmp)["GIT_OPTIONAL_LOCKS"] == "0"`; with the data folder set and the folder inside it the ceiling is still there.
  - `test_run_git_puts_the_switches_before_the_command` with a fake `subprocess.run` (monkeypatched in `skillforge.graph.gitenv`): argv starts `["git", "-c", ..., "-C", str(root), *args]`, and `timeout` and `env` are passed on.
  - `filter_state` with a real repository (`gitkit.make_repo`, `isolate_git`): no filter gives `NO_FILTERS`; `git config filter.x.clean cat` in the repository gives `HAS_FILTERS`; the same filter in the isolated GLOBAL file gives `NO_FILTERS` (a person's own filter is trusted); a folder that is not a repository gives `NOT_A_REPOSITORY`.
  - `filter_state` with a fake runner returning exit 129 (an old git) gives `UNKNOWN`.
- [ ] **Step 2: Run them, expect FAIL** (`cannot import name 'guarded_args'`): `python -m pytest tests/test_git_reads_helper.py -q`.
- [ ] **Step 3: Implement the four names in `gitenv.py`.** The empty folder is `tempfile.mkdtemp(prefix="skillforge-nohooks-")` made on first use and removed with `atexit`. `filter_state` runs `run_git(root, "config", "--show-scope", "--name-only", "--get-regexp", r"^filter\.", timeout=30)`: exit 1 is `NO_FILTERS`; exit 0 reads each line as `scope TAB name` and is `HAS_FILTERS` when any scope is `local` or `worktree`, else `NO_FILTERS`; exit 128 is `NOT_A_REPOSITORY`; anything else, and an `OSError` or timeout, is `UNKNOWN`.
- [ ] **Step 4: Run them, expect PASS**, then `tests/test_git_ceiling.py` (unchanged `git_env`).
- [ ] **Step 5: Commit** `feat: one guarded way to run read-only git (slice CD, 1/3)`.

### Task 2: the four launches and the five routes

**Files:**
- Modify: `backend/skillforge/graph/files.py` (`_git_files`), `backend/skillforge/graph/history.py` (`collect_with_notes`), `backend/skillforge/evidence/snapshot.py` (`git_head`, `git_dirty`)
- Create: `backend/tests/test_git_reads_routes.py`

**Interfaces:**
- Consumes: Task 1's `run_git`, `filter_state` and the four constants.
- Produces: `git_dirty(root) -> bool` (unchanged type): `True` for `HAS_FILTERS` and `UNKNOWN` without running `status`, `False` for `UNREADABLE`, else the result of `status --porcelain --ignore-submodules=dirty -- .`.

- [ ] **Step 1: Write the failing route tests** in `test_git_reads_routes.py`. One parametrized test `test_a_repository_cannot_start_a_program_through_the_products_git_calls[route]` for the routes `fsmonitor`, `clean_filter`, `post_index_hook`, `signature_program`, `submodule_fsmonitor`, plus the same for `fsmonitor` with `.git` as a file (`gitdir:` pointer). Each route plants a marker script (harmless: appends its name to a marker file) and makes the route armed; the test first runs PLAIN git (`gitkit.git`) and `pytest.skip`s with the reason `this git does not start the marker by itself on this route` if the control does not start it, then deletes the marker and calls `git_dirty`, `git_head`, `_git_files` and `history.collect_with_notes` and asserts the marker file does not exist. The signature route builds its commit object from bytes (a text pipe breaks it on Windows).
  Also: `test_git_dirty_never_rewrites_the_index` (same content written again so the index needs a refresh; the bytes of `.git/index` are equal before and after); `test_a_normal_repository_gives_the_same_answers` (`_git_files` lists the files, `history.collect` counts the commit, `git_dirty` False when clean and True after a change and after an untracked file); `test_a_filter_in_the_repository_makes_git_dirty_true_without_running_status` (marker absent, answer `True`); `test_a_filter_in_the_persons_own_global_settings_does_not_make_every_repository_dirty` (clean repository gives `False`).
- [ ] **Step 2: Run them, expect FAIL**: the five routes start the marker, the index is rewritten, the filter case runs the filter. Read each failure: it must be the marker or the index, not a typo.
- [ ] **Step 3: Switch the four launches to `run_git`** (keep every result, timeout and `OSError`/`SubprocessError` handling as it is; the `rev-parse` in `files.py` was `text=True` and now decodes its bytes). Add the filter question to `git_dirty` as the Interfaces block says.
- [ ] **Step 4: Run them, expect PASS**, then the files that use these calls: `tests/test_git_ceiling.py`, `tests/test_graph_caps.py`, the evidence tests (`pytest -k "evidence or history or graph" -n 4`).
- [ ] **Step 5: Commit** `fix: the graph and evidence git reads cannot start a repository's own programs (slice CD, 2/3)`.

### Task 3: the rule, the docs, the breaks, the gates

**Files:**
- Modify: `CLAUDE.md` (the git rule), `docs/graph.md` (the git paragraph), `docs/roadmap.md` (D2 row: the false "nothing audited is left", slice CD), `docs/superpowers/plans/2026-12-14-limits-audit.md` (row 8), `README.md` (docs list, if it has one)
- Create: `docs/guarded-git-reads.md`

- [ ] **Step 1: Write the doc**: the five measured routes, what each switch does, the filter rule and its limit (a repository with its own filter always reads as having uncommitted changes), the routes reasoned away, what is not covered (`conductor/checks.py`, `gitrun.py`), minimum git, the test names.
- [ ] **Step 2: Fix the rule** in `CLAUDE.md` so it says: `gitrun.py` is the only program for git that runs in a person's repository for a change; the read-only calls of the graph and the evidence code go through `graph/gitenv.py::run_git`, one place, four switches and no optional lock (`docs/guarded-git-reads.md`).
- [ ] **Step 3: Deliberate breaks**, one at a time, each run against `test_git_reads_helper.py` and `test_git_reads_routes.py` and restored by `git checkout`: remove each of the four `-c` pairs; drop `GIT_OPTIONAL_LOCKS`; drop `--ignore-submodules=dirty`; make `git_dirty` run `status` for `HAS_FILTERS`; map `UNREADABLE` to `True`; map `UNKNOWN` to `False`; count a `global` scope as local; make `filter_state` read only `local`; use a new hooks folder per call; switch one launch back to plain `subprocess.run`. A break that survives is a missing test: add it, then re-run.
- [ ] **Step 4: The checks.** `python -m pytest -n 6` (the whole backend), web typecheck and tests untouched, then `python scripts\gates.py --live` on the clean committed tree: expect `ALL GATES passed`.
- [ ] **Step 5: Result** appended to this plan, the roadmap and audit rows updated with the real numbers, memory entry, commit. **Ask the owner before any push.**

## Result

(filled in by Task 3, step 5)
