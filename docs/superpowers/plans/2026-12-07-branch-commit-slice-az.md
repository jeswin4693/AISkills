# A branch and a commit from an apply record (slice AZ) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After an apply, one confirmed step makes one commit holding exactly the applied files on a new branch, without touching the person's branch, staging area or files, and without starting any program except `git` under a fixed isolation.

**Architecture:** A new `conductor/gitrun.py` is the only place git is started (allow-listed sub-commands, cleaned environment, fixed `-c` overrides). `conductor/commit.py` holds the rules (names, message, reading the files, the read-only look at the repository, the by-hand commit). Five columns on `task_applies` (migration 0018) and a service `builder/task_commits.py` (preview, commit, start-up sweep). Two routes under `/api/task-runs/{id}/apply/commit`. A page section **11. Put it on a new branch** whose rules are plain functions in `lib/commitBranch.ts`.

**Tech Stack:** Python (FastAPI, SQLAlchemy, Alembic, pytest), real `git` in scratch repositories for the tests, Next.js/React/TypeScript (vitest), the Playwright browser suite. No new library.

**Spec:** [docs/superpowers/specs/2026-12-07-branch-commit-design.md](../specs/2026-12-07-branch-commit-design.md) (approved by the owner 2026-12-07). Read it with this plan; its "What was found" table (12 git facts) is the evidence for the rules below.

## Global Constraints

- **Only `git` is ever started, and only by `conductor/gitrun.py`.** Sub-commands, exactly: `rev-parse`, `check-attr`, `check-ignore`, `ls-tree`, `read-tree`, `hash-object`, `update-index`, `write-tree`, `commit-tree`, `update-ref`, `check-ref-format`, plus `config --get` through `Git.config_value` only. `conductor/apply.py` and `builder/task_applies.py` stay free of `subprocess` (Task 5 only adds a view and three guards to the second); their existing Popen tests stay green.
- Every call: `git -C <folder> -c core.hooksPath=<an empty folder in the data folder> -c core.fsmonitor=false -c commit.gpgsign=false -c safe.bareRepository=explicit <sub-command> …` (the last override is this plan's call, from the project's earlier finding that a project's own files can be laid out like a repository; more keys are added only when a marker test shows a program starting). Environment: this process's `GIT_*` variables removed, then `GIT_TERMINAL_PROMPT=0`, `GIT_OPTIONAL_LOCKS=0`, and for every call **except** `config_value`: `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=<os.devnull>`, `HOME`/`USERPROFILE`/`XDG_CONFIG_HOME` = the scratch folder. 30 s a call, output at most 1,000,000 bytes.
- The few settings that decide stored text and ignoring (`core.autocrlf`, `core.eol`, `core.safecrlf`, `core.excludesFile`, `core.longpaths`) are read once with `config_value` and passed by `-c` to the isolated calls. `safe.directory` is **never** passed through.
- **Every file path goes to git after `--` or inside a `name=value` argument**; the project's paths are data (a name may start with `-`, hold spaces or Unicode).
- Branch name `skillforge/<run id first 8 hex>-<apply id first 8 hex>`, made by code, never taken from a request. Subject: the person's, one line, 1 to 100 characters after trimming, no control or format characters, default `SkillForge: apply task run <run id first 8 hex>`. The body is made by code (Task 2).
- **Create-only**: `update-ref refs/heads/<branch> <commit> <zero id of the same length>`. Nothing deletes or moves a ref, ever. Objects go into the person's repository; the ref is the only other write. The person's `HEAD`, index, working files, stash, config and other branches stay byte for byte as they were.
- The bytes committed are the ones **already read and checked against `after_sha`**, fed to `hash-object -w --stdin --path=<repo-relative path>`; an existing file's repository version must equal the **backup's original** hashed the same way. New file mode `100644`; an existing file keeps `HEAD`'s mode (`100644` or `100755`; a link or submodule is refused).
- A commit is allowed only for an apply with `status == "applied"`, `commit_state` in `""` or `interrupted`, a local folder run, not hosted. `commit_state` strings: `""`, `committing`, `committed`, `interrupted`. At most one `committed` per apply.
- Confirmation: `confirm_commit` a `StrictBool`; `digest` the proposals fingerprint (`^[0-9a-f]{16}$`); `branch` must equal the one the preview names; `acknowledge` is `""` or one of `conductor.apply.ACK_CODES`, decided by the same `TaskApplies._check_of` as section 10 (not copied); bodies forbid extra fields.
- No push, no fetch, no network, no model, no signing, no new library. **No sentence says the change works, is safe, is correct, was tested, verified, reviewed or approved**; "committed" means a commit exists on a branch.
- Hosted: nothing (the routes sit in the task-runs router, off there). A GitHub-link run has no commit step.
- Tests are offline. Tests that need git carry `@pytest.mark.skipif(not HAS_GIT, ...)`; no test reads the machine's real git config (every git test runs under `isolate_git`); stored-text checks compare with `git add` in a copy under the same settings, never with a fixed id.
- **Never run the browser suite or a build on ports 3000/8000**: side ports 3100/8100 only, after `netstat` shows them free; `SKILLFORGE_PYTHON="C:/dev/venvs/aiskills/Scripts/python.exe"`. Watch every background run with a Monitor.
- Working-copy line endings: code files CRLF, docs LF, never mixed in one file (check a neighbour with `git ls-files --eol`). Write escapes as visible `\u...` text and byte-scan new files for invisible characters.
- Commands run from `backend/` with `PY=/c/dev/venvs/aiskills/Scripts/python.exe` (Git Bash); the pytest `addopts` already has `-q`. Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Commit on `main`; push only at the end (Task 13).

## Review Focus

Each line has a test named in the owning task.

1. **Where the folder sits in the repository:** a project that is a **subfolder** of a repository (paths are relative to the project, git needs them relative to the top), a folder whose own files look like a repository (`HEAD`, `config`, `objects/`), an **empty** repository, a **detached** `HEAD`, a linked work tree. (Tasks 1, 3, 4)
2. **The person's other work:** an uncommitted or staged edit to the **same** file before Apply is refused naming it; an edit to **another** file stays out of the commit and stays where it was; index, `HEAD` and every working file are byte for byte unchanged afterwards. (Tasks 3, 4)
3. **Stored text equals `git add`'s:** LF, CRLF, mixed endings, no final newline and a byte-order mark under `core.autocrlf` `true`, `false` and `input`, with the setting only in the person's global or system config (which the isolated calls ignore). (Task 4)
4. **Odd names and entries:** a file named `-n.txt` or `--help.txt`, with spaces, in Unicode; a tracked path that differs only by case; a link or submodule in `HEAD`; an executable file; a new file in an ignored folder; a file behind a `filter` (LFS). (Tasks 3, 4)
5. **Two clicks, a crash, a retry:** exactly one commit wins; Undo, Keep, Delete and a check's start refuse while `committing`; a restart makes `interrupted`; a retry that finds the branch is refused in words and never stuck; the scratch folder is always removed. (Tasks 5, 6)

---

### Task 1: The only place git starts (`conductor/gitrun.py`) and the test kit

**Files:**
- Create: `backend/skillforge/conductor/gitrun.py`, `backend/tests/gitkit.py`
- Test: `backend/tests/test_gitrun.py`

**Interfaces:**
- Produces (`gitrun.py`): `ALLOWED: tuple[str, ...]` (the eleven sub-commands); `TIMEOUT_S = 30`; `OUTPUT_CAP = 1_000_000`; `class GitRefused(Exception)` (plain words, never a path); `@dataclass(frozen=True) class GitResult: code: int; out: bytes; err: str`; `git_environment(scratch: Path, *, read_config: bool = False) -> dict[str, str]`; `class Git` with public attributes `folder`, `scratch`, `index` and `__init__(self, folder: Path, scratch: Path, *, index: Path | None = None, exe: str | None = None)` (`exe` defaults to `shutil.which("git")`; none found is a `GitRefused` at the first `run`: "git was not found on this computer"), `with_index(self, index: Path) -> Git`, `run(self, sub: str, *args: str, stdin: bytes | None = None, author: tuple[str, str] | None = None) -> GitResult` (never raises for a non-zero exit; raises `GitRefused` for a sub-command not in `ALLOWED`, git missing, a timeout, output over the cap, an `OSError`, or stderr containing "dubious ownership" (words: git does not trust this folder's owner; mark it safe in your own git settings; no path)), `config_value(self, key: str) -> str | None`. `author` sets `GIT_AUTHOR_NAME/EMAIL` and `GIT_COMMITTER_NAME/EMAIL` for that call. `run` adds `-c <key>=<value>` for each of the five stored-text settings of the Global Constraints that `config_value` finds, read once per `Git` and kept.
- Produces (`gitkit.py`, test helper imported like `test_builder`): `HAS_GIT: bool`; `isolate_git(monkeypatch, tmp_path) -> Path` (HOME, USERPROFILE, XDG_CONFIG_HOME → a temp home with a `.gitconfig` holding `user.name = Pat` and `user.email = pat@example.com`; returns the home); `make_repo(root: Path, files: dict[str, bytes], *, config: dict[str, str] | None = None) -> None` (init, local config, write, `git add`, one commit); `install_markers(repo: Path, marker: Path) -> list[str]` (installs `pre-commit`, `commit-msg`, `post-commit`, `reference-transaction`, `post-index-change` hooks in `.git/hooks`, a `core.fsmonitor` script, `commit.gpgsign=true` with a `gpg.program` script and a `core.editor` script, each appending its own name to `marker`; returns the names); `snapshot(repo: Path) -> dict[str, str]` (SHA-256 of `.git/HEAD`, `.git/index`, every file under `.git/refs` and `.git/config`, and every working file, **excluding** `.git/objects`, plus `objects` as a count of files so a test can tell nothing was written).

- [ ] **Step 1: Write the failing tests** in `test_gitrun.py`:
  - `test_only_the_listed_subcommands_are_started`: with `subprocess.run` and `Popen` patched to raise, `Git(...).run("status")`, `run("commit")`, `run("config", "--get", "user.name")`, `run("push")` raise `GitRefused` and nothing started.
  - `test_the_environment_is_cleaned`: with `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_EXTERNAL_DIFF`, `GIT_CONFIG_COUNT` set in `os.environ`, `git_environment(scratch)` holds none of them, has `GIT_CONFIG_GLOBAL == os.devnull`, `GIT_CONFIG_NOSYSTEM == "1"`, `GIT_TERMINAL_PROMPT == "0"`, `GIT_OPTIONAL_LOCKS == "0"` and `HOME == str(scratch)`; with `read_config=True` it has neither `GIT_CONFIG_GLOBAL` nor `GIT_CONFIG_NOSYSTEM`.
  - `test_a_program_of_the_repository_never_starts` (git): a repository with every `install_markers` vector; run the whole by-hand sequence and the read calls through `Git` (`rev-parse`, `check-attr`, `check-ignore`, `ls-tree`, `read-tree`, `hash-object -w`, `update-index`, `write-tree`, `commit-tree`, `update-ref`); the marker file is **empty**. Control in the same test: the same sequence through plain `subprocess` git (no overrides) leaves at least `fsmonitor`, `post-index-change` and `reference-transaction` in the marker (so the markers are proven to work).
  - `test_config_reads_see_the_persons_global_settings_and_writes_do_not`: `config_value("user.name") == "Pat"` and `config_value("no.such.key") is None`.
  - `test_the_stored_text_settings_are_passed_to_the_isolated_calls`: `core.autocrlf = true` only in the person's global config; the recorded argv of a `hash-object` call holds `-c` `core.autocrlf=true` and never `safe.directory`.
  - `test_git_missing_is_a_refusal_in_words` (patch `shutil.which` to return `None`): the first `run` raises `GitRefused` saying git was not found.
  - `test_dubious_ownership_is_refused_in_words` (patch `subprocess.run` to answer code 128 with the usual stderr): the message mentions "trust", names no path.
  - `test_a_hung_git_and_too_much_output_are_refused` (patch `subprocess.run` to raise `TimeoutExpired`, then to return 2,000,000 bytes).
  - `test_a_folder_that_looks_like_a_repository_starts_nothing` (git): inside a real repository, a sub-folder holds files `HEAD`, `config` (with a `core.fsmonitor` marker script), `objects/`, `refs/`; `Git(sub, ...).run("rev-parse", "--show-toplevel")` either answers the real top or is refused, and the marker is empty.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_gitrun.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `gitrun.py` and `gitkit.py` to the interfaces. `run` builds `[exe, "-C", folder, *overrides, sub, *args]` with `subprocess.run(..., capture_output=True, timeout=TIMEOUT_S, env=...)`; the overrides' empty hooks folder is `scratch/"nohooks"`, made on first use; `config_value` runs `config --get <key>` under `git_environment(..., read_config=True)` and returns `None` for exit 1.
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit** `feat(conductor): the one place git is started, isolated`.

### Task 2: Names, message and reading the files (`conductor/commit.py`, first half)

**Files:**
- Create: `backend/skillforge/conductor/commit.py`
- Test: `backend/tests/test_commit_rules.py`

**Interfaces:**
- Consumes: `apply.PlannedFile`, `apply._state(root, f) -> "applied" | "original" | "changed"`, `apply.sha256_hex`.
- Produces: `BRANCH_PREFIX = "skillforge/"`; `SUBJECT_MAX = 100`; `class CommitRefused(Exception)` with `.problems: list[str]`; `branch_name(run_id: str, apply_id: str) -> str`; `default_subject(run_id: str) -> str`; `check_subject(subject: object) -> str` (the trimmed subject, or `CommitRefused`); `message_of(subject: str, run_id: str, apply_id: str, files: Sequence[PlannedFile]) -> str`; `@dataclass(frozen=True) class Staged: path: str; new: bool; after: bytes; original: bytes | None; added: int; removed: int`; `read_files(root: Path, files: Sequence[PlannedFile], backup: Path) -> tuple[list[Staged], list[str]]` (the files read once, and every problem, each naming its file).

- [ ] **Step 1: Write the failing tests:**
  - `test_names`: `branch_name("a"*32, "b"*32) == "skillforge/aaaaaaaa-bbbbbbbb"`; `default_subject("a"*32) == "SkillForge: apply task run aaaaaaaa"`.
  - `test_the_subject_rules`: returns the trimmed text for `"  Add a trigger  "`; accepts exactly 100 characters and Unicode letters; refuses `""`, `"   "`, 101 characters, `"a\nb"`, `"a\x00b"`, `"a\u202eb"` (bidi control), `"a\u200bb"` (zero width), and `None`/`5` (not text).
  - `test_the_message_is_made_by_code_and_exact`: `message_of("Add it", "a"*32, "b"*32, [edited(+1 -1) "src/util.py", new "src/new.py" +3 -0])` equals `"Add it\n\nMade by SkillForge from task run aaaaaaaa, apply bbbbbbbb.\n\nFiles:\n  src/util.py (+1 -1)\n  src/new.py (new file, +3 -0)\n\nMade without the project's hooks and not signed. Nothing was run or tested.\n"` (files in the order given).
  - `test_read_files_returns_what_apply_wrote_and_the_originals`: after a real `write_all` of an edit and a new file (use `plan_apply`/`write_all` as `test_apply_write.py` does), `read_files` returns `Staged` with `after` equal to the proposal bytes, `original` equal to the backup bytes (`None` for the new file) and no problems.
  - `test_every_problem_is_listed_naming_its_file`: a file edited by hand after Apply, a deleted file, and a damaged backup (hash differs) give three problems in path order, each starting with the file's name in single quotes; a link in a file's path (skip when links cannot be made, as `test_runner_actions.link_to` does) is a problem too.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_commit_rules.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces. `check_subject` rejects any character whose Unicode category starts with `C` and any line break. `read_files` treats `_state != "applied"` as "changed since Apply" and reads the backup at `backup / str(index)` only for an existing file, accepting it only if `sha256_hex` equals `before_sha`.
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit** `feat(conductor): commit names, message and reading the applied files`.

### Task 3: The read-only look at the repository (`commit.py`, second half)

**Files:**
- Modify: `backend/skillforge/conductor/commit.py`
- Test: `backend/tests/test_commit_look.py`

**Interfaces:**
- Consumes: `Git`, `GitRefused`, `Staged`, `branch_name`.
- Produces: `@dataclass(frozen=True) class RepoLook: problems: list[str]; head: str; prefix: str; author: tuple[str, str] | None; blobs: dict[str, str]; modes: dict[str, str]` (`blobs` and `modes` keyed by the project-relative path); `look_at_repository(git: Git, staged: Sequence[Staged], branch: str) -> RepoLook`. It **writes nothing**: no `-w`, no scratch index; a `GitRefused` becomes a problem in its words.

**Problems (all listed, each naming its file where it is about one):** not inside a work tree; a bare repository; no commit yet; `rev-parse HEAD:<prefix+path>` of an existing file missing, or of a new file present, or a **tracked path equal to a new file's only by case** (compare the casefolded names in the parent folder's `ls-tree` listing); an entry that is a link (`120000`) or a submodule (`160000`) or inside one; a `filter` attribute that is set for a file (`check-attr filter`; any value but `unspecified`); a **new** file ignored by the repository's rules (`check-ignore -q`, exit 0); an existing file whose `HEAD` blob differs from the **original** hashed with `hash-object --stdin --path=<prefix+path>` (no `-w`) (the person's own earlier edit); every file's new blob equal to `HEAD`'s (`HEAD already holds this change`); no `user.name` or `user.email` (`config_value`); the branch invalid (`check-ref-format --branch`) or already existing (`rev-parse --verify --quiet refs/heads/<branch>`).

- [ ] **Step 1: Write the failing tests** (git; scratch repository from `make_repo` under `isolate_git`; `Staged` built by hand; each asserts a substring of the one problem and that the others are absent):
  - `test_a_good_change_has_no_problems_and_blobs_equal_git_add`: an edit and a new file; `problems == []`; `blobs[path]` equals the id `git add` gives in a copy under the same config; `modes` are `100644`; `author == ("Pat", "pat@example.com")`; `head` equals `rev-parse HEAD`.
  - `test_the_look_writes_nothing`: `snapshot(repo)` (objects count included) is equal before and after.
  - `test_not_a_repository_bare_or_empty_are_refused`; `test_dubious_ownership_is_a_problem` (patch `Git.run` to raise `GitRefused`).
  - `test_the_persons_own_edit_to_the_same_file_is_refused_naming_it`: HEAD's file differs from the original; also when that edit was **staged**; an edit to **another** file raises nothing.
  - `test_a_link_a_submodule_and_a_case_collision_are_refused_naming_the_file`; `test_a_filter_attribute_is_refused` (`.gitattributes` `*.bin filter=lfs`; `-text` and `eol=crlf` are accepted); `test_a_new_ignored_file_is_refused_but_a_tracked_one_that_matches_a_pattern_is_not`.
  - `test_head_already_holding_the_change_is_refused`; `test_no_identity_is_refused` (empty home config); `test_branch_invalid_or_existing_is_refused`.
  - `test_a_subfolder_of_a_repository`: project folder `repo/sub`; `prefix == "sub/"`, `blobs` keyed by the project-relative path, no problems.
  - `test_odd_names`: `-n.txt`, `--help.txt`, `a b.txt`, `é.txt` are looked up without any being read as an option.
  - `test_a_detached_head_is_fine_and_an_unborn_one_is_refused`.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_commit_look.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `look_at_repository`: one `rev-parse` call for work tree, bare, prefix; every later call keyed by `prefix + path` after `--`; the original is fed through stdin to `hash-object --stdin --path=...`.
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit** `feat(conductor): look at the repository before a commit, writing nothing`.

### Task 4: Make the commit by hand (`commit.py`, third part)

**Files:**
- Modify: `backend/skillforge/conductor/commit.py`
- Test: `backend/tests/test_commit_make.py`

**Interfaces:**
- Consumes: `Git.with_index`, `RepoLook`, `Staged`.
- Produces: `class CommitFailed(Exception)` with `.started_ref: bool` (True only when `update-ref`'s outcome is unknown: a timeout or crash during it; a clean non-zero exit means no ref was made); `make_commit(git: Git, staged: Sequence[Staged], look: RepoLook, *, message: str, branch: str) -> str` (the commit id). Order: confirm `rev-parse --verify HEAD^{commit}` still equals `look.head` (else `CommitFailed`, nothing written), `read-tree HEAD` into the scratch index `git.scratch/"index"` (never inside the repository), per file `hash-object -w --stdin --path=<prefix+path>` of `staged.after` then `update-index --add --cacheinfo <mode>,<blob>,<prefix+path>` (mode from `look.modes`), `write-tree`, refuse if the tree equals `HEAD^{tree}`, `commit-tree <tree> -p <head>` with the message on stdin and `author=look.author`, then create-only `update-ref`.

- [ ] **Step 1: Write the failing tests** (git, `isolate_git`):
  - `test_the_commit_holds_exactly_the_files_and_nothing_else`: an edit, a new file, and a **dirty other file** in the work tree: `git show --stat --format=` lists exactly the two; the parent is the old `HEAD`; the message equals `message_of(...)`; the author and committer are `Pat <pat@example.com>`.
  - `test_the_persons_checkout_is_untouched`: `snapshot` before and after are equal (index, `HEAD`, refs except the one new, config, every working file); `git branch --show-current` unchanged; the objects count grew; a **staged** change to another file is still staged.
  - `test_stored_text_equals_git_add` parametrized over LF, CRLF, mixed, no final newline, byte-order mark and over `autocrlf` `true`, `false`, `input` (set once in the person's **global** config and once only in the repository): the committed blob equals the id `git add` makes in a copy.
  - `test_nothing_of_the_repository_starts`: every `install_markers` vector installed; the marker file is empty after the whole commit.
  - `test_a_branch_that_exists_is_never_moved`: pre-created branch still points at its commit and `CommitFailed.started_ref is False`.
  - `test_head_moving_after_the_look_is_refused_and_nothing_is_written`: a commit made between look and make; no branch; objects count equal.
  - `test_the_bytes_committed_are_the_bytes_that_were_checked`: change the file on disk after `read_files`, before `make_commit`: the commit still holds `staged.after`.
  - `test_modes`: an existing file stored as `100755` stays `100755`; a new file is `100644`.
  - `test_a_failure_before_update_ref_leaves_no_branch` (patch `Git.run` to raise at `commit-tree`: `started_ref is False`); a timeout at `update-ref` gives `started_ref is True`.
  - `test_only_allowed_git_calls_are_started`: record every argv from `subprocess.run`: `argv[0]` is git, and each sub-command is in `ALLOWED`.
  - `test_a_subfolder_project_and_odd_names_commit_correctly`.
  - `test_a_detached_head_commits_on_the_detached_commit` (the parent is the detached commit; the detached `HEAD` is unchanged); `test_a_linked_work_tree_commits` (`git worktree add` in the setup; the project folder is inside the linked tree; the branch is created in the shared refs and the main work tree is untouched); `test_a_path_over_259_characters_commits` (Windows; skipped where such a path cannot be made).
- [ ] **Step 2: Run** `$PY -m pytest tests/test_commit_make.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `make_commit` and `CommitFailed`; every `GitRefused` becomes `CommitFailed` with `started_ref` set only for the `update-ref` call.
- [ ] **Step 4: Run** the file and `tests/test_gitrun.py tests/test_commit_*.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(conductor): make a commit by hand into a new branch`.

### Task 5: The columns, the migration and what a commit in progress blocks

**Files:**
- Create: `backend/skillforge/db/migrations/versions/0018_task_apply_commit.py`
- Modify: `backend/skillforge/db/models.py` (`TaskApply`), `backend/skillforge/db/database.py` (`recover_interrupted`), `backend/skillforge/builder/task_applies.py` (`apply_view`, `_live`), `backend/skillforge/builder/task_checks.py:183`, `backend/skillforge/builder/service.py:133-144` (`working_for`)
- Test: `backend/tests/test_task_commits_db.py`

**Interfaces:**
- Produces: `TaskApply` columns `commit_state: str(16) = ""`, `commit_branch: str(120) = ""`, `commit_id: str(64) = ""`, `committed_at: str(32) = ""`, `commit_error: Text = ""` (all `server_default ""`, plain `ADD COLUMN`/`DROP COLUMN`, never a batch rebuild: see 0006); `commit_view(row: TaskApply) -> dict[str, Any] | None` in `task_applies.py`: `None` only when state and error are both empty, else `{"state", "branch", "commit_id" (first 12), "committed_at", "error"}`; `apply_view(row)` gains `"commit": commit_view(row)`.

- [ ] **Step 1: Write the failing tests:** `test_migration_0018_adds_the_columns_and_keeps_rows` (upgrade a 0017 database holding an apply row; the row survives with empty defaults; downgrade drops the five columns and keeps the table), `test_recovery_marks_a_committing_apply_interrupted` (`recover_interrupted` turns `committing` into `interrupted` with words naming the branch, counted in its return; `applying` still works), `test_apply_view_carries_the_commit_and_never_a_path`, `test_working_for_counts_a_committing_apply`, `test_a_check_cannot_start_while_a_commit_is_being_made` (`WrongState`, "A commit of this change is being made right now. Wait for it to end, then check it."), `test_undo_and_keep_refuse_while_committing` ("A commit of this change is being made right now. Wait for it to end."), `test_delete_of_the_run_is_refused_while_committing`, `test_undo_after_a_commit_still_works_and_its_view_names_the_branch` (and the branch still exists afterwards: nothing deletes it), `test_erase_of_a_person_still_works`.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_task_commits_db.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the model, the migration (`revision "0018"`, `down_revision "0017"`), the SQL in `recover_interrupted` (same shape as the `applies` update), and the three guards.
- [ ] **Step 4: Run** the file, then `tests/test_task_applies*.py tests/test_task_checks*.py tests/test_database*.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(db): record a commit on an apply, and let nothing change it while it is made`.

### Task 6: The service (`builder/task_commits.py`)

**Files:**
- Create: `backend/skillforge/builder/task_commits.py`
- Modify: `backend/skillforge/builder/service.py` (property `task_commits`; call `builder.task_commits.sweep()` at start, beside `task_applies.sweep()`)
- Test: `backend/tests/test_task_commits.py`

**Interfaces:**
- Consumes: `TaskApplies._look`, `TaskApplies._check_of`, `TaskApplies._folder`, `TaskApplies.root`, `task_runs.CLAIM`, Tasks 1 to 5.
- Produces: `class TaskCommits` with `__init__(self, db: Database, runs: TaskRuns, applies: TaskApplies, work_root: Path)` (`work_root` is `builds_root.parent / "commits"`, one folder per apply, never named by the project); `preview(self, rid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]` with keys `run_id, allowed, reasons, branch, subject, author ({"name","email"} or None), files, digest, check, apply_status ("" when none), commit (the commit view or None), local`; `commit(self, rid: str, *, digest: str, confirm_commit: bool, branch: str, subject: str, acknowledge: str = "", user: str = LOCAL_USER_ID) -> dict[str, Any]` (returns `apply_view` of the apply as it ended); `sweep(self) -> int` (removes every folder in `work_root`: at start none is anybody's).

**Behaviour:** `preview` is a read: service reasons (no apply, not `applied`, `commit_state` committing or committed, a check of this run still working, GitHub link, the folder is not the plan's repository) plus the look's problems, all listed; it starts git read-only and writes nothing to the repository. `commit` order: strict `confirm_commit is True` else `BadRequest`; `digest` equals `_look(...).digest` else `WrongState`; `branch` equals `branch_name(...)` else `WrongState`; `check_subject` else `BadRequest`; a bad check needs `acknowledge` equal to its code, as Apply; then under `CLAIM` a conditional update sets `commit_state = "committing"` and `commit_branch` (remembering the earlier state; `rowcount == 0` is `WrongState`); **outside** `CLAIM`: `read_files`, `look_at_repository`, `make_commit` in a scratch folder removed in `finally`. A refusal found after the claim restores the earlier state and raises `WrongState` listing every problem; a `CommitFailed` with `started_ref False` sets the state back to `""` with `commit_error` in words; with `started_ref True`, or any unexpected error (logged, text not recorded), the state becomes `interrupted` with "the branch `<name>` may exist: look at it with `git log`; if you do not want it, delete it with `git branch -D <name>` and try again, or commit by hand."; success records `committed`, the full id and the time.

- [ ] **Step 1: Write the failing tests** (the `checking(make, root)` lab, `root` made a real repository with `make_repo`, git):
  - `test_preview_of_an_applied_change_is_allowed_and_names_branch_subject_author_files`; `test_preview_reasons_are_all_listed` (never applied; `kept`; already committed; `committing`; link run; folder is another project; the person's own edit to a touched file) and `test_preview_writes_nothing_to_the_repository` (`snapshot` equal).
  - `test_a_commit_makes_the_branch_and_records_it`: the branch exists with one commit holding the applied files, the row is `committed` with the id and time, the returned view carries `commit`, and `git status` of the person's folder is as before.
  - `test_without_the_exact_confirmation_nothing_happens`: `confirm_commit` `"yes"`/`1`/`False` → `BadRequest`; a wrong digest, a wrong branch name → `WrongState`; a bad subject → `BadRequest`; none of them starts git or changes the row.
  - `test_a_bad_check_needs_the_named_second_confirmation` (same codes as Apply); `test_a_working_check_blocks_the_commit` (a reason in the preview, a `WrongState` at the claim).
  - `test_two_clicks_make_one_commit` (two threads, as the Apply tests do): exactly one succeeds, the other `WrongState`.
  - `test_a_refusal_after_the_claim_restores_the_earlier_state` (an `interrupted` apply stays `interrupted`; a `""` one stays `""`).
  - `test_a_failure_before_the_branch_exists_allows_a_retry`; `test_a_failure_after_it_is_interrupted_and_a_retry_with_the_branch_there_is_refused_in_words` (patch `make_commit` to raise `CommitFailed(started_ref=True)` after creating the ref by hand); `test_the_scratch_folder_is_always_removed`; `test_sweep_removes_leftovers`.
  - `test_the_commit_after_keep_or_undo_is_refused_in_words`; `test_another_persons_run_is_a_404` (`SessionNotFound`); `test_the_applies_modules_still_start_no_program` (the existing Popen tests for Apply, Undo, Keep still pass: run `tests/test_task_applies*.py`).
  - `test_no_answer_holds_a_path_or_a_git_variable` (the `leaks` helper of `test_plan_api`).
- [ ] **Step 2: Run** `$PY -m pytest tests/test_task_commits.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `TaskCommits` and the `Builder.task_commits` property; `Git(folder, scratch)` is built per call from `applies._folder(run)` and `work_root / apply_id`.
- [ ] **Step 4: Run** the file and `tests/test_task_applies*.py tests/test_builder.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(builder): put an applied change on a new branch`.

### Task 7: The routes

**Files:**
- Modify: `backend/skillforge/api/task_runs.py` (a `CommitBody`, two routes after `keep_apply`)
- Test: `backend/tests/test_task_commits_api.py` (pattern: `test_task_applies_api.py`)

**Interfaces:**
- Produces: `class CommitBody(BaseModel)` (`extra="forbid"`): `digest: str = Field(pattern=r"^[0-9a-f]{16}$")`, `confirm_commit: StrictBool`, `branch: str = Field(max_length=120)`, `subject: str = Field(max_length=300)`, `acknowledge: Literal["", "syntax_errors", "tests_regressed", "patch_fails"] = ""`; `GET /api/task-runs/{rid}/apply/commit` → `task_commits.preview`; `POST /api/task-runs/{rid}/apply/commit` (status 201) → `task_commits.commit`. Both call `_off(request)` first.

- [ ] **Step 1: Write the failing tests:** GET returns the preview keys; POST returns 201 with the apply view; `confirm_commit` as `"yes"`, `1` or missing is 422; an extra field is 422; a digest that is not 16 hex is 422; a refusal is 409 carrying every reason; an unknown run and another person's run are 404; hosted is 403 on both; `test_the_acknowledge_list_equals_ACK_CODES` (as the Apply body's test does); no answer holds a path.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_task_commits_api.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the body and the two routes.
- [ ] **Step 4: Run** the file and `tests/test_task_applies_api.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(api): preview and make a commit from an apply`.

### Task 8: The page's rules, types and client

**Files:**
- Create: `frontend/src/lib/commitBranch.ts`
- Modify: `frontend/src/lib/types.ts` (after `TaskApplyBody`), `frontend/src/lib/api.ts` (after `keepTaskApply`)
- Test: `frontend/src/lib/commitBranch.test.ts` (pattern: `applyChange.test.ts`)

**Interfaces:**
- Produces (`types.ts`): `TaskApplyCommit { state: "" | "committing" | "committed" | "interrupted"; branch: string; commit_id: string; committed_at: string; error: string }`; `TaskApply` gains `commit: TaskApplyCommit | null`; `TaskCommitPreview { run_id; allowed; reasons: string[]; branch; subject; author: { name: string; email: string } | null; files: TaskApplyFile[]; digest; check: TaskApplyCheck | null; apply_status: TaskApplyStatus | ""; commit: TaskApplyCommit | null; local: boolean }`; `TaskCommitBody { digest; confirm_commit: boolean; branch; subject; acknowledge: "" | TaskApplyAck }`. `api.ts`: `taskCommitPreview(run)` (GET), `commitTaskApply(run, body: TaskCommitBody)` (POST, returns `TaskApply`).
- Produces (`commitBranch.ts`): `COMMIT_CONFIRM = "I have read this change and I want it put on a new branch."`; `COMMIT_WILL_NOT: readonly string[]` = `["Nothing is pushed.", "Your current branch, your staging area and your files are not changed.", "Your project's hooks are not run and the commit is not signed.", "Nothing is run or tested."]`; `subjectProblem(subject: string): string` (`""` when fine; the server's rules); `canCommitNow(p: TaskCommitPreview, confirm: boolean, ack: boolean, subject: string): { ok: boolean; why: string }`; `commitBody(p: TaskCommitPreview, subject: string, confirm: boolean, ack: boolean): TaskCommitBody`; `switchHelp(p: Pick<TaskCommitPreview, "files" | "branch">): { label: string; command: string }[]` (`git switch --merge <branch>` **only when no file is new**; always "Undo this change in section 10, then" `git switch <branch>`); `commitLine(c: TaskApplyCommit): string`; `byHandCommands(p: Pick<TaskCommitPreview, "files" | "branch">): string[]` (the fallback when the commit is refused or after Keep: `git switch -c <branch>`, `git add -- <the paths>`, `git commit`; **`[]` when any path is not made only of letters, digits, `_`, `.`, `-` and `/` or starts with `-` or `.`**, because a copied command must never hold a project's text that a shell would read as code); `undoBranchNote(c: TaskApplyCommit): string` (shown in the Undo box when a commit exists: the branch stays, and `git branch -D <branch>` removes it if unwanted); `showCommit(run: Pick<TaskRun, "proposed"> & { status: string }, p: TaskCommitPreview | null): boolean` (a local ended run with proposals whose `apply_status` is `applied`, or that holds a commit record).

- [ ] **Step 1: Write the failing tests:** `canCommitNow` (every server reason first; then the tick; then the second tick when `check.needs_acknowledge`; then `subjectProblem`), `commitBody` (`acknowledge` is the check's code only when needed and ticked; `confirm_commit` exactly what was ticked), `subjectProblem` (empty, 101 characters, a newline, a bidi control), `switchHelp` (a new file hides `--merge`, no new file shows both), `byHandCommands` (plain names give the three commands; a name with a space, a quote, `$`, a backtick, a leading `-` or `.` gives `[]`), `undoBranchNote` (names the branch and `git branch -D`), `showCommit` cases, and `test_no_label_claims_the_change_works` (a regular expression `/\b(works|safe|correct|verified|approved|reviewed)\b/i` over every exported string and every function's output).
- [ ] **Step 2: Run** `npm test -- commitBranch` from `frontend/`. Expected: FAIL.
- [ ] **Step 3: Implement** the types, the client calls and `commitBranch.ts`.
- [ ] **Step 4: Run** `npm test` and `npm run typecheck`. Expected: PASS, clean.
- [ ] **Step 5: Commit** `feat(ui): the rules of the commit step`.

### Task 9: The page section **11. Put it on a new branch**

**Files:**
- Create: `frontend/src/lib/useTaskCommit.ts`, `frontend/src/components/plan/PlanCommit.tsx`
- Modify: `frontend/src/components/plan/PlanRun.tsx:222-223` (a counter `applyChanged`; `<PlanApply refresh={checksChanged + applyChanged} onChanged={() => setApplyChanged((n) => n + 1)} />`; `<PlanCommit key={`commit:${run.id}`} run={run} refresh={applyChanged} onChanged={same} />` after it), `frontend/src/components/plan/PlanApply.tsx` (an optional `onChanged` called after each apply, undo or keep; `undoBranchNote` in the Undo box when `a.commit` holds a commit)

**Interfaces:**
- Produces: `useTaskCommit(runId: string | null, refresh = 0)` returning `{ preview, error, actionError, busy: "" | "commit", commit(subject, confirm, ack): Promise<boolean>, reload }` (same shape and rules as `useTaskApply`: read once, read again after every action whether it worked or was refused, one request at a time); `PlanCommit({ run, refresh, onChanged }: { run: TaskRun; refresh?: number; onChanged?: () => void })`.

- [ ] **Step 1: Implement** the hook and the component after `PlanApply.tsx`: the heading, the code-made branch name (read only), the subject box (default from the preview, `subjectProblem` shown at once), the author line, `COMMIT_WILL_NOT`, the check words as in section 10, the server's reasons in a list, one sentence saying that reading what a commit would do **starts git (read only, nothing is written)**; the first tick (cleared by default; every tick cleared when `digest`, check or apply/commit state changes) and the second tick named by `ACK_LABEL`, the button; when the commit is refused, or the apply was kept, `byHandCommands` as the fallback (or "use your own tools" when it is empty); after a commit `commitLine`, `git log <branch>`, and `switchHelp` as two copy-ready commands; an `interrupted` commit shows the server's words. Everything the server or the project said is plain text.
- [ ] **Step 2: Run** `npm run typecheck` and `npm test` from `frontend/`. Expected: clean, PASS.
- [ ] **Step 3: Commit** `feat(ui): section 11, put the applied change on a new branch`.

### Task 10: The browser suite

**Files:**
- Modify: `frontend/e2e/mock_server.py` (the two routes with simple state), `frontend/e2e/run.mjs`

- [ ] **Step 1: Add steps** (real Edge, the mock's real routes): (a) an applied run shows section 11 with the branch, the subject, the author, the four "will not" lines and a button disabled until the tick; (b) commit: the branch and short id appear, `git log <branch>` is shown, and the two ways to switch (a change with a **new file** shows only the Undo way); (c) a server refusal shows its words, keeps the ticks, changes nothing; (d) a run whose check found `tests_regressed` needs the second tick; (e) a subject with a line break or over 100 characters keeps the button off with the reason; (f) no apply, or an apply that was **kept** with no commit, shows no button (kept shows the hint to commit by hand); (g) an `interrupted` commit shows the server's words and no automatic retry; (h) phone width: no horizontal scroll; (i) a branch name, an author or an error holding markup is shown as characters.
- [ ] **Step 2: Build** the UI (`NEXT_PUBLIC_API_URL=http://127.0.0.1:8100 npm run build`), check `netstat` for 3100/8100, then run `SKILLFORGE_PYTHON="C:/dev/venvs/aiskills/Scripts/python.exe" E2E_UI_PORT=3100 E2E_API_PORT=8100 npm run e2e` in the background with a Monitor. Expected: the previous 182 steps plus the new ones all pass, 0 failed.
- [ ] **Step 3: Commit** `test(ui): the browser suite drives putting a change on a branch`.

### Task 11: Deliberate breaks, then strengthen the tests

**Files:**
- Create (scratchpad, not committed): `breaks_az.py` (the harness of the earlier `breaks_*.py`: exact-text replace, focused tests, restore)
- Modify: tests that let a break survive

- [ ] **Step 1: Write at least 60 breaks**, each one exact change: a sub-command added to `ALLOWED`; `core.hooksPath`, `core.fsmonitor`, `commit.gpgsign` or `safe.bareRepository` removed from the overrides; the `GIT_*` scrub removed; the isolated config removed; `safe.directory` passed through; a path passed without `--`; `--path` dropped; the stdin bytes replaced by a re-read of the file; `-w` used in the look; the original-versus-`HEAD` comparison removed; the filter, ignore, link, submodule or case checks removed; the "tree equals `HEAD`" check removed; `read-tree` from the person's real index; `GIT_INDEX_FILE` dropped; the create-only zero id replaced by a plain update; the `HEAD`-moved check removed; the mode rule changed; `check_subject` accepting a newline or a bidi control; the branch name editable; `confirm_commit` read as truthy; the digest, branch or acknowledge check removed; the claim not conditional; the earlier state not restored; `started_ref` always False; the `committing` guard removed from check start, Undo, Keep, `working_for` or recovery; the scratch folder not removed; the page's tick inverted; `--merge` shown for a new file; "works" in a label.
- [ ] **Step 2: Run** the harness (background, Monitor). Expected: every break fails a named test. Each survivor gets a test that fails on its break, then the break is re-run; record the counts (caught first time, strengthened, equivalent).
- [ ] **Step 3: One break in the real browser** (the page drawing a branch name as markup): the one step that guards it fails. Commit `test: strengthen tests after the deliberate breaks`.

### Task 12: A real commit

- [ ] **Step 1: Real run** with the configured model, through the page's own routes in a scratch data folder, on scratch repositories, with a shim `git` first on `PATH` that appends every argv to a log and then runs the real git: (A) a repository with two files and a commit: a run proposes an edit and a new file; the person has a dirty third file and a staged fourth; Apply, then Put it on a new branch; the log holds only allowed sub-commands, each with the overrides; `git log <branch>` shows one commit with exactly the two files; `snapshot` of the checkout is unchanged; `git switch --merge` is refused for the new file and Undo then `git switch <branch>` works; (B) the repository has a `pre-commit`, a `reference-transaction` hook and `core.fsmonitor` markers: none runs; (C) a project that is a subfolder; (D) the person's own edit to a touched file: refused naming it; (E) a `filter=lfs` attribute: refused; (F) a CRLF file stored equal to `git add`'s. Record times and results in the ledger and the doc. A real defect is fixed test-first before Task 13.
- [ ] **Step 2: Commit** any fix (`fix(...)`), otherwise nothing.

### Task 13: Docs, the full suites, the one independent review, push

**Files:**
- Create: `docs/branch-commit.md`
- Modify: `docs/apply-change.md` (lines 22 and 109: Apply still makes no commit; point to the new step), `docs/task-conductor.md` (the "not built" lines for a branch and commit, and the slice list), `docs/roadmap.md` (row AZ; "Next"), `README.md` (a slice AZ section), `CLAUDE.md` (a slice AZ paragraph, "Next", and one rule: the only program the product starts for git is `conductor/gitrun.py`, and Apply, Undo and Keep start none), the memory file `slice-az-branch-commit.md` and its line in `MEMORY.md`

- [ ] **Step 1: Write `docs/branch-commit.md`** in plain words (what it is, what leaves the computer (nothing), what runs (only `git`, isolated), the reasons, the statuses, the two ways to the branch, what was measured in Task 12, what was checked, limits) from **measured numbers only**.
- [ ] **Step 2: Full suites**: backend (`$PY -m pytest` in the background; the final summary line is hidden by `-qq`, so count the progress marks and `--collect-only -qq`), `npm test`, `npm run typecheck`, the browser suite on 3100/8100.
- [ ] **Step 3: One independent review** by a fresh agent on the strongest model, with this plan's Review Focus verbatim, the ledger's `Ruling:` lines and a review package; fix Critical and Important findings test-first in one pass; Minor go to the ledger as `minor (deferred)` and into the doc.
- [ ] **Step 4: Update** the docs listed above with the final numbers; commit in logical commits; `timeout 75 git push origin main`; `git fetch`; compare `git rev-parse HEAD origin/main`.
- [ ] **Step 5: Final message** with "Rulings I made" and "Deferred minors" from the ledger.
