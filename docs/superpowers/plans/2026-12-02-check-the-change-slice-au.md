# Check the change (slice AU) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** From a Task Run that proposed edits, a person can press **Check the change**: code makes a throwaway copy of the project, puts the proposed files into it, and runs four checks (same files, the patch applies, compiles, tests before and after) in the Docker sandbox, then shows one verdict that never says "works" or "safe".

**Architecture:** Pure logic in `conductor/` (`check_parse.py` output parsers, `check_copy.py` the copy and the apply, `checks.py` the four checks, the verdict and the sandbox runner). A polled background job in `builder/task_checks.py` over a new table `task_checks` (the same bookkeeping shape as `task_runs.py`). Four routes added to `api/task_runs.py`, a section **9. Check the change** on the Task Plan page. No model is asked. The sandbox's flags are not loosened.

**Tech Stack:** Python 3 (FastAPI, SQLAlchemy, Alembic, pytest), the existing `skillforge.sandbox` (`DockerRunner`, `Limits`, `RunResult`), `git` for `git apply --check`, Next.js/React/TypeScript (vitest, the Playwright suite in `frontend/e2e`).

**Spec:** [docs/superpowers/specs/2026-12-02-check-the-change-design.md](../specs/2026-12-02-check-the-change-design.md). Read it first: this plan only adds names, signatures and tests.

## Global Constraints

- Backend commands run from `backend/` with `C:\dev\venvs\aiskills\Scripts\python.exe -m pytest ...`; frontend commands from `frontend/` (`npm run typecheck`, `npm test`).
- **Tests are offline**: a scripted `CheckRunner` (no container) and no real model; only `tests/test_checks_live.py` may start a container, and it skips without a Linux Docker. Tests that need exact bytes (CRLF, size bounds) write bytes, never `write_text` (the `repo` fixture's files are CRLF on Windows).
- **No sandbox flag is loosened** (`--network none`, read-only root and mount, no capabilities, non-root). Only `Limits` numbers change: tests `Limits(timeout_s=120, memory="512m")`; compile checks keep `Limits()`.
- **Numbers, verbatim**: copy at most **5,000 files and 50,000,000 bytes** after skipping; a file over **1,000,000 bytes** is skipped; shown output is the last **4,000 characters** of a run, control characters other than `\n` and `\t` removed; compile checks cover at most **20** changed files (`MAX_PROPOSALS`).
- **Test commands are a fixed list**, never typed: `none`, `python-unittest` = `python -m unittest discover` in `python:3.13-slim`, `node-test` = `node --test --test-reporter=tap` in `node:22-slim`.
- **Verdict codes** (worst first): `stale`, `patch_fails`, `syntax_errors`, `tests_regressed`, `nothing_found`, `not_run`. **Check statuses**: `passed`, `failed`, `could_not_run`. No sentence anywhere says "works", "safe", "correct" or "tested"; every headline lists what did not run.
- The copy folder is **always removed in a `finally`**. The person's folder is only read. Another person's run or check is a 404 identical to a missing one. All four routes are **off in the hosted version** (403, like the other task-run routes).
- A copy holds nothing the runner would refuse to read: `check_name` (secret-looking names), `SKIPPED_DIRS`, links and junctions (never followed), files with more than one name on disk.
- Commit after each task; end commit messages with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

Failure modes the spec implies that no task would test unless told to; each has its test in the task named:

1. A project with a `.env`, `id_rsa` or `credentials.json` must never reach the copy or the sandbox (Task 2).
2. A junction or symlink in the project pointing outside it must not be followed into the copy (Task 2).
3. A project with only pytest-style tests, or whose packages are missing, must say **could not run**, never "passed" because zero tests ran (Task 3).
4. A project whose tests print terminal escapes or flood the output must show clean, clipped text (Tasks 1 and 3).
5. Pressing Check twice, deleting the run while its check works, a server restart mid-check, and a folder that moved: 409, refused, failed-and-retryable, refused in words, and no copy left behind (Task 5).
6. A proposal on a file with CRLF line endings or a byte-order mark must produce the same file through the copy and a patch that `git apply --check` accepts (Task 3).

## File Structure

| File | Responsibility |
|---|---|
| `backend/skillforge/conductor/check_parse.py` (new) | Pure: clean and clip output; read `unittest` and TAP output; find a missing module |
| `backend/skillforge/conductor/check_copy.py` (new) | The throwaway copy and its rules, the stale test, writing proposals, which test commands to offer |
| `backend/skillforge/conductor/checks.py` (new) | `CheckRunner` and `SandboxCheckRunner`, the four checks, the verdict, the headline |
| `backend/skillforge/builder/task_checks.py` (new) | `TaskChecks`: preview, start, get, list, delete, the background job, the sweep |
| `backend/skillforge/db/models.py`, `db/database.py`, `db/__init__.py`, `db/migrations/versions/0015_task_checks.py` | The `TaskCheck` table, restart recovery |
| `backend/skillforge/builder/service.py`, `builder/task_runs.py`, `builder/erase.py` | Wiring (`Builder.task_checks`, `check_runner`), `working_for`, deleting a run with a working check, erase |
| `backend/skillforge/api/task_runs.py` | The four routes |
| `frontend/src/lib/taskCheck.ts`, `useTaskCheck.ts`, `types.ts`, `api.ts`, `components/plan/PlanCheck.tsx`, `PlanRun.tsx` | The page section |
| `frontend/e2e/mock_server.py`, `run.mjs` | A scripted runner and the browser steps |
| `backend/tests/test_check_parse.py`, `test_check_copy.py`, `test_checks.py`, `test_task_checks.py`, `test_task_checks_api.py`, `test_checks_live.py` | One test file per module above |
| `docs/check-the-change.md` (new), `docs/runner.md`, `docs/roadmap.md`, `docs/task-conductor.md`, `README.md`, `CLAUDE.md` | Documentation |

---

### Task 1: Output parsers (`check_parse.py`)

**Files:**
- Create: `backend/skillforge/conductor/check_parse.py`
- Test: `backend/tests/test_check_parse.py`

**Interfaces:**
- Produces:
  - `OUTPUT_SHOWN = 4_000`
  - `clean_output(text: str, limit: int = OUTPUT_SHOWN) -> str`: keeps the **last** `limit` characters (prefixing `"..."` when cut), removes every control character except `\n` and `\t` (including ESC, so a terminal escape cannot survive), normalises `\r\n` and `\r` to `\n`.
  - `@dataclass(frozen=True) class SuiteResult: ran: int; failed: tuple[str, ...]; missing_module: str; no_tests: bool; parsed: bool` (`parsed` False when the output did not look like the runner's own).
  - `parse_unittest(output: str, exit_code: int | None) -> SuiteResult`, `parse_tap(output: str, exit_code: int | None) -> SuiteResult`.
  - `missing_module(output: str) -> str`: the module name from `No module named 'x'` or `Cannot find module 'x'`, **only if** it matches `^[A-Za-z0-9_.@/-]{1,100}$`, else `""`.

- [ ] **Step 1: Write the failing tests** in `test_check_parse.py` (names and assertions):
  - `test_clean_output_removes_terminal_escapes`: `clean_output("a\x1b[31mred\x1b[0m\x07b\r\nc")` has no `\x1b`, no `\x07`, and keeps `"a"`, `"red"`, `"b\nc"`.
  - `test_clean_output_keeps_the_end_and_says_it_cut`: a 10,000-character text returns a string of at most 4,003 characters that starts with `"..."` and ends with the text's last 4,000.
  - `test_unittest_all_passing`: output `"..\n----\nRan 2 tests in 0.001s\n\nOK\n"`, exit 0 → `ran == 2, failed == (), parsed, not no_tests`.
  - `test_unittest_names_the_failing_tests`: output with `FAIL: test_add (tests.test_a.A.test_add)` and `ERROR: test_b (tests.test_a.A.test_b)` lines, `Ran 3 tests`, exit 1 → `failed == ("tests.test_a.A.test_add", "tests.test_a.A.test_b")` (the dotted name inside the parentheses, sorted).
  - `test_unittest_zero_tests_is_no_tests`: `"Ran 0 tests in 0.000s\n\nNO TESTS RAN\n"`, exit 5 → `no_tests is True`.
  - `test_unittest_import_error_is_a_missing_module_not_a_failure`: output holding `ModuleNotFoundError: No module named 'requests'` → `missing_module == "requests"`.
  - `test_a_missing_module_with_odd_characters_is_not_named`: `No module named 'a b; rm'` → `missing_module == ""`.
  - `test_tap_reads_counts_and_failing_names`: `"TAP version 13\nok 1 - adds\nnot ok 2 - subtracts\n# tests 2\n# pass 1\n# fail 1\n"`, exit 1 → `ran == 2, failed == ("subtracts",)`.
  - `test_tap_cannot_find_module`: output with `Cannot find module 'left-pad'` → `missing_module == "left-pad"`.
  - `test_output_that_is_not_the_runners_is_not_parsed`: `"Segmentation fault"`, exit 139 → `parsed is False`, `failed == ()`.
- [ ] **Step 2: Run them to see them fail.** `python -m pytest tests/test_check_parse.py -q` → `ModuleNotFoundError: skillforge.conductor.check_parse`.
- [ ] **Step 3: Implement the module.** Strict anchored regexes with `re.MULTILINE`; a failing name is the text inside the last pair of parentheses of a `FAIL:`/`ERROR:` line, kept only if it matches `^[A-Za-z0-9_.]{1,200}$`; a TAP name is kept only if it is 1 to 200 printable characters without control characters. Never `eval` or format output into a template.
- [ ] **Step 4: Run them to see them pass.** Same command → all pass.
- [ ] **Step 5: Commit** `git add backend/skillforge/conductor/check_parse.py backend/tests/test_check_parse.py` / `git commit -m "Slice AU: read test output strictly (unittest and TAP), clean and clip it"`.

---

### Task 2: The throwaway copy (`check_copy.py`)

**Files:**
- Create: `backend/skillforge/conductor/check_copy.py`
- Test: `backend/tests/test_check_copy.py`

**Interfaces:**
- Consumes: `actions.check_name(rel: str) -> None` (raises `Refused`), `actions.SKIPPED_DIRS`, `actions.FILE_MAX_BYTES`, `actions._load(root, rel) -> tuple[str, str | None]`, `actions._digest(text) -> str`, `actions.Proposal`, `library.remove.is_link(path) -> bool`.
- Produces:
  - `COPY_MAX_FILES = 5_000`, `COPY_MAX_BYTES = 50_000_000`
  - `@dataclass(frozen=True) class CopyPlan: files: int; bytes: int; skipped: dict[str, int]; refused: str` with `skipped` keys exactly `dependency_folder`, `secret_name`, `link`, `hard_link`, `too_large` (all present, zero when none); `refused` is `""` or a sentence saying which bound was passed.
  - `class CheckRefused(Exception)`: a refusal in words.
  - `survey(root: Path) -> CopyPlan`: reads only; stops walking as soon as a bound is passed.
  - `make_copy(root: Path, dest: Path) -> CopyPlan`: `dest` must not exist; raises `CheckRefused(plan.refused)` before copying anything when `survey` refused.
  - `stale_files(copy_root: Path, proposals: Sequence[Proposal]) -> list[str]`: paths whose file in the copy is not what the proposal was made from (`_digest(_load(...)[1]) != p.base`; a new file that already exists counts; an unreadable file counts).
  - `write_proposals(copy_root: Path, proposals: Sequence[Proposal]) -> None`: writes `p.text.encode("utf-8")` over each file, creating folders.
  - `offered_test_commands(copy_root: Path) -> list[str]`: `"python-unittest"` when any `test*.py` or `*_test.py` file exists; `"node-test"` when any `*.test.js|mjs|cjs` exists or a `test/` folder holds `.js|.mjs|.cjs` files; order python then node; skipped folders are not searched.

- [ ] **Step 1: Write the failing tests** in `test_check_copy.py`:
  - `test_a_secret_named_file_is_not_copied` (Review Focus 1): files `.env`, `id_rsa`, `credentials.json`, `keys/server.pem`, `src/app.py` → the copy holds only `src/app.py`; `plan.skipped["secret_name"] == 4`.
  - `test_dependency_folders_are_not_copied`: `node_modules/x/index.js`, `.git/config`, `.venv/a.py` skipped; `skipped["dependency_folder"] >= 3`.
  - `test_a_junction_to_outside_is_not_followed` (Review Focus 2; use `junction_to`/`link_to` from `test_runner_actions`, skip when none can be made): nothing under the target appears in the copy; `skipped["link"] == 1`.
  - `test_a_hard_linked_file_is_not_copied`: `os.link` a second name; both skipped as `hard_link` (skip when links cannot be made).
  - `test_a_file_over_one_million_bytes_is_skipped`: written with `write_bytes(b"x" * 1_000_001)`; `skipped["too_large"] == 1`.
  - `test_too_many_files_is_refused_before_anything_is_copied`: monkeypatch `COPY_MAX_FILES` to 3 and make 4 files; `make_copy` raises `CheckRefused`, mentions `3`, and `dest` does not exist.
  - `test_too_many_bytes_is_refused`: monkeypatch `COPY_MAX_BYTES` to 100 and make 200 bytes in two files.
  - `test_bytes_are_copied_exactly`: a file with CRLF line endings, a BOM and non-ASCII text is byte-identical in the copy.
  - `test_nothing_in_the_source_changes`: the source tree's bytes and modification times are the same after `make_copy` and `write_proposals` on the copy.
  - `test_stale_files_names_a_file_that_moved`: a proposal built with `make_proposal`, then the copy's file edited → the path is in `stale_files`; an untouched one is not; a proposal for a new file whose path now exists is stale.
  - `test_write_proposals_round_trips_crlf_and_bom`: proposal for a CRLF+BOM file → the copy's bytes equal `p.text.encode("utf-8")`, and `_load` of the copy gives `p.text`.
  - `test_offered_test_commands`: `tests/test_a.py` → `["python-unittest"]`; `a.test.js` → `["node-test"]`; both → both; `node_modules/x/a.test.js` alone → `[]`; none → `[]`.
- [ ] **Step 2: Run to see them fail** (`ModuleNotFoundError`).
- [ ] **Step 3: Implement.** Walk with `os.scandir`, never following links (use `is_link`); count by category in one pass; copy with `shutil.copyfile`; set no new permissions. `survey` and `make_copy` share one walker so they can never disagree.
- [ ] **Step 4: Run to see them pass.**
- [ ] **Step 5: Commit** `git commit -m "Slice AU: the throwaway copy, its rules and the stale test"`.

---

### Task 3: The four checks and the verdict (`checks.py`)

**Files:**
- Create: `backend/skillforge/conductor/checks.py`
- Test: `backend/tests/test_checks.py`

**Interfaces:**
- Consumes: Tasks 1 and 2; `sandbox.Limits`, `sandbox.RunResult`, `sandbox.SandboxUnavailable`, `sandbox.ImageNotPulled`, `sandbox.DockerRunner`, `sandbox.probe_sandbox`; `actions.patch_text`; `graph.gitenv.git_env`; the image names the existing table in `sandbox/images.py` gives for Python and JavaScript.
- Produces:
  - `TESTS = {"none": ..., "python-unittest": ..., "node-test": ...}` and `TEST_LABELS: dict[str, str]`.
  - `class CheckRunner(Protocol)`: `status(self) -> tuple[bool, str]` (available, reason) and `__call__(self, image: str, folder: Path, argv: list[str], limits: Limits) -> RunResult` (raises `SandboxUnavailable`; `ImageNotPulled` when the image is absent).
  - `class SandboxCheckRunner`: the real one, modelled on `build/scripts.py::SandboxScriptRunner` (probes once, exit 125 with "Unable to find image" becomes `ImageNotPulled`, never runs on the host).
  - `@dataclass class CheckResult: id: str; title: str; status: str; detail: str; output: str` with `as_dict()`. Ids exactly `same_files`, `patch_applies`, `compiles`, `tests`.
  - `@dataclass class CheckReport: outcome: str; checks: list[CheckResult]; tests: dict; copy: dict; did_not_run: list[str]` with `as_dict()`; `tests` is `{"command": str | None, "before": dict | None, "after": dict | None, "newly_failing": list[str], "compared_by": "names" | "exit_code" | ""}`.
  - `run_checks(root: Path, proposals: Sequence[Proposal], tests: str, runner: CheckRunner, work: Path) -> CheckReport`: makes the copy in `work` (removed in a `finally`), runs the checks in the spec's order, returns the report. Never raises for a project's problems; raises `CheckRefused` only for a copy that is too big.
  - `verdict_of(checks: Sequence[CheckResult], tests: dict) -> str`.
  - `headline(outcome: str, did_not_run: Sequence[str]) -> str`.

- [ ] **Step 1: Write the failing tests** in `test_checks.py` with a scripted `FakeRunner` (records `(image, argv)`, returns queued `RunResult`s, can raise `SandboxUnavailable`), and a helper that builds a small project and real `Proposal`s with `make_proposal`/`replace_in`:
  - `test_a_stale_file_ends_the_checks_at_once`: the folder's file changed after the proposal → `outcome == "stale"`, the `same_files` result is `failed` and names the path, **the runner was never called**.
  - `test_patch_check_passes_for_a_crlf_and_bom_file` (Review Focus 6): `patch_applies` is `passed` (skip with `pytest.skip` when `git` is not found).
  - `test_patch_check_failing_is_patch_fails_and_the_rest_still_run`: corrupt the patch by monkeypatching `patch_text` to return garbage → `outcome == "patch_fails"` and a `compiles` result still exists.
  - `test_no_git_is_could_not_run_not_failed`: `shutil.which` monkeypatched to `None` → `patch_applies` is `could_not_run`, detail says `git`.
  - `test_a_syntax_error_in_a_changed_python_file`: runner returns exit 1 and a `SyntaxError` stderr for `python -c` → `compiles` is `failed`, detail names the file, `outcome == "syntax_errors"`.
  - `test_compile_covers_python_and_javascript_and_names_the_rest`: changed `a.py`, `b.js`, `c.rs` → the runner saw one `python` and one `node --check` call; `c.rs` is listed in the `compiles` detail as "no checker for this kind of file"; status `passed` only for files that ran; with only `c.rs` changed the status is `could_not_run`.
  - `test_tests_regressed_names_the_newly_failing_test`: unittest before = `ran 3` and `FAIL: test_old`, after = `FAIL: test_old` and `FAIL: test_new` → `newly_failing == ["…test_new"]`, `compared_by == "names"`, `outcome == "tests_regressed"`.
  - `test_a_test_that_failed_before_is_not_a_regression`: same failing set before and after → `outcome == "nothing_found"`, the `tests` result is `passed` with detail "failed before the change too" (never "failed").
  - `test_missing_module_means_could_not_run_and_the_after_run_is_skipped` (Review Focus 3): before output has `No module named 'requests'` → `tests` is `could_not_run`, detail names `requests`, the runner was called **once** for tests.
  - `test_zero_tests_is_could_not_run_not_passed` (Review Focus 3): `Ran 0 tests`/`NO TESTS RAN` → `could_not_run`.
  - `test_timeout_is_could_not_run`: `RunResult(None, "", "", True, False)` → `could_not_run`, detail says it ran out of time.
  - `test_unparsed_failure_compares_by_exit_code_and_says_so`: before exit 0, after exit 1 with unreadable output → `outcome == "tests_regressed"`, `compared_by == "exit_code"`.
  - `test_output_is_clean_and_clipped` (Review Focus 4): the runner returns 100,000 characters with `\x1b[2J` → every `CheckResult.output` has no `\x1b` and is at most 4,003 characters.
  - `test_no_sandbox_everything_that_needs_it_could_not_run`: the runner raises `SandboxUnavailable` → `compiles` and `tests` are `could_not_run` with the runner's reason; `same_files` and `patch_applies` still ran; `outcome` is `nothing_found` if both of those passed, and `did_not_run` lists `compiles` and `tests`.
  - `test_nothing_could_run_is_not_run`: no git, no sandbox, no proposals changed-file kinds → `outcome == "not_run"`.
  - `test_verdict_order`: a table test of `verdict_of` over combinations proves the order `stale > patch_fails > syntax_errors > tests_regressed > nothing_found > not_run`.
  - `test_the_headline_never_claims_more` : for every outcome, the headline contains none of `works`, `safe`, `correct`, `tested`, `verified` (case-insensitive) and for `nothing_found` contains `not proof`; every headline names each `did_not_run` item.
  - `test_the_copy_is_removed_even_when_a_check_raises`: a runner raising `RuntimeError` → `run_checks` raises it, and `work` has no folder left.
  - `test_the_sandbox_is_asked_for_the_changed_copy_after_the_unchanged_one`: the folder passed to the runner for the "before" tests run has the original text; for "after", the proposed text (the fake reads the file at call time).
  - `test_tests_use_the_larger_limits_and_compile_the_defaults`: recorded `Limits` for tests have `timeout_s == 120` and `memory == "512m"`; for compile `Limits()`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement.** Order inside `run_checks`: `make_copy`; `stale_files` (stop here if any); `git apply --check -` with the patch on stdin, `cwd` the copy, `env=git_env(copy)`, 30 s timeout, only if `shutil.which("git")`; the `before` tests run on the copy as it is, before any proposal is written; `write_proposals`; compile each changed `.py` (`python -c` with a snippet that `compile()`s the file's bytes and prints nothing on success) and `.js .mjs .cjs` (`node --check <file>`), one container call per file, after the change; the `after` tests run. One `finally` removes `work`. A missing-module, zero-tests or timeout `before` run ends the tests check as `could_not_run`.
- [ ] **Step 4: Run to see them pass.**
- [ ] **Step 5: Commit** `git commit -m "Slice AU: the four checks, the sandbox runner and the verdict"`.

---

### Task 4: The table, the migration and restart recovery

**Files:**
- Modify: `backend/skillforge/db/models.py` (add `TaskCheck`), `db/__init__.py` (export), `db/database.py` (`recover_interrupted`), `builder/service.py` (`working_for`), `builder/erase.py`
- Create: `backend/skillforge/db/migrations/versions/0015_task_checks.py`
- Test: `backend/tests/test_task_checks.py` (database part)

**Interfaces:**
- Produces: `TaskCheck` with columns `id: str(32) pk, created_at, updated_at: str(32), user_id: str(32) default LOCAL_USER_ID indexed, run_id: str(32) ForeignKey("task_runs.id", ondelete="CASCADE") indexed, status: str(16) indexed (working, done, failed), outcome: str(24), tests_choice: str(24), result: JSON, error: Text`; migration `0015` revises `0014`, creates and drops the table with plain `create_table`/`drop_table`.

- [ ] **Step 1: Write the failing tests** (in `test_task_checks.py`, same style as the first test of `test_task_runs.py`):
  - `test_a_database_from_before_this_slice_upgrades_and_gets_an_empty_task_checks_table`: `migrate("0014")` has no `task_checks`; `migrate()` has it and `select(TaskCheck)` is empty.
  - `test_deleting_a_run_deletes_its_checks`: insert a run and two checks, delete the run → no check rows.
  - `test_a_working_check_is_failed_and_retryable_at_restart`: `Database.recover_interrupted()` turns a `working` check into `failed` with the standard sentence, leaves `done` ones alone, and the returned count includes it.
  - `test_working_for_counts_a_working_check`: `Builder.working_for(user)` is 1 with one working check, 0 with a done one.
  - `test_erasing_a_person_removes_their_checks`: the erase service deletes their `task_checks` rows (and a bystander's survive).
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement.** Mirror `TaskRun`'s style and comments; the migration uses plain `create_table` (never a batch rebuild: see 0006); `working_for` adds `TaskCheck` to its tuple; `erase` deletes by `user_id` next to the `TaskRun` line.
- [ ] **Step 4: Run to see them pass,** plus `python -m pytest tests/test_database.py tests/test_erase.py -q` (whatever the existing suites for those are called: `grep -l recover_interrupted tests/`) to prove nothing regressed.
- [ ] **Step 5: Commit** `git commit -m "Slice AU: the task_checks table, restart recovery, erase and working_for"`.

---

### Task 5: The service (`builder/task_checks.py`) and the Builder wiring

**Files:**
- Create: `backend/skillforge/builder/task_checks.py`
- Modify: `backend/skillforge/builder/service.py` (`check_runner` init argument, `task_checks` property, `sweep` call in `default`), `builder/task_runs.py` (`delete` refuses a run whose check works)
- Test: `backend/tests/test_task_checks.py` (service part)

**Interfaces:**
- Consumes: Task 3's `CheckRunner`, `run_checks`, `headline`; Task 4's `TaskCheck`; `TaskRuns._row`, `TaskRuns._folder`-style repo resolution (`resolve_repo`, `source_of`, `display_name`), `RunState.from_json`, `Proposal`.
- Produces:
  - `Builder.__init__(..., check_runner: CheckRunner | None = None)` (None → `SandboxCheckRunner()`); `Builder.task_checks -> TaskChecks`.
  - `class TaskChecks: __init__(self, db: Database, runner: JobRunner, checks: CheckRunner, runs: TaskRuns, work_root: Path)` with:
    - `preview(self, rid: str, user: str = LOCAL_USER_ID) -> dict`: `{"run_id", "files": [paths], "copy": {"files", "bytes", "skipped", "refused"}, "sandbox": {"available", "reason"}, "tests": [{"id", "label"}], "sends": str, "limits": {"tests_timeout_s": 120, "tests_memory": "512m", "copy_max_files": 5000, "copy_max_bytes": 50000000, "output_chars": 4000}, "not_run": [str]}`; reads the folder (bounded), asks no model; the folder path is never in it.
    - `start(self, rid: str, tests: str, user: str = LOCAL_USER_ID) -> dict`: the check's view; refuses (`BadRequest`) a run with no proposal, a `tests` value not offered by the copy, a refused copy; `WrongState` for a working run or a run that already has a working check; a repository that is not the run's own is `BadRequest`.
    - `get(self, rid: str, cid: str, user: str = LOCAL_USER_ID) -> dict`, `list(self, rid: str, user: str = LOCAL_USER_ID) -> list[dict]` (newest first, at most 10), `delete(self, rid: str, cid: str, user: str = LOCAL_USER_ID) -> None` (a working one is `WrongState`).
    - `sweep(self) -> int`: removes every folder under `work_root` (called once at start, after `recover_interrupted`), never following a link, via `library.remove.remove_tree`.
    - The view: `{"id", "run_id", "status", "outcome", "headline", "tests_choice", "created_at", "updated_at", "error", "result": dict | None}`.

- [ ] **Step 1: Write the failing tests** (the `Lab` helper of `test_task_runs.py` gives a finished run with a proposal; a scripted `FakeRunner` from Task 3's test is reused by import):
  - `test_a_check_of_a_finished_run_runs_and_is_kept`: `start` → inline `JobRunner` → `get` shows `status == "done"`, an `outcome`, `result["checks"]` with the four ids; `list` has it.
  - `test_the_check_needs_a_proposal`: a run with none → `BadRequest` saying so.
  - `test_a_run_that_is_working_cannot_be_checked`: → `WrongState`.
  - `test_a_second_check_while_one_works_is_a_409` (Review Focus 5): a working row inserted by hand → `start` raises `WrongState`.
  - `test_a_run_with_a_working_check_cannot_be_deleted` (Review Focus 5): `TaskRuns.delete` raises `WrongState` saying the check is going.
  - `test_the_folder_having_moved_is_refused_in_words` (Review Focus 5): the folder renamed → `BadRequest`, no row is made.
  - `test_a_failing_job_is_recorded_not_raised_and_leaves_no_copy` (Review Focus 5): a runner raising `RuntimeError` → the check is `failed` with `"Unexpected error (RuntimeError)"` and no text of the exception, and `work_root` is empty.
  - `test_the_preview_names_the_files_the_copy_and_the_tests_and_asks_nothing`: no model call recorded; `files == ["src/util.py"]`; `tests` ids match the folder; the folder's path appears nowhere in the JSON (`str(root) not in json.dumps(view)`).
  - `test_the_preview_says_when_the_copy_would_be_refused`: monkeypatched `COPY_MAX_FILES` → `copy["refused"]` is non-empty.
  - `test_another_persons_run_is_a_404`: a second user id → `SessionNotFound` for preview, start, get, list and delete.
  - `test_sweep_removes_leftover_copies_and_nothing_else`: folders in `work_root` removed; a file next to `work_root` untouched; a link inside it is not followed.
  - `test_builder_default_sweeps_after_marking_interrupted_work` (monkeypatch/spy order): `recover_interrupted` runs before `sweep`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement.** Copy `TaskRuns`' shape: one `_START` lock around the check-then-add; `_row`-style lookup that returns "no such run" for another person's; the job `_execute(cid)` never raises (catch `CheckRefused` → failed with its words, `Exception` → the `Unexpected error (Type)` sentence plus `log.exception`); the work folder is `work_root / cid`; the `result` stored is `CheckReport.as_dict()` and `outcome` its outcome; the preview's `sends` text says nothing leaves the computer, that file contents go only into a local Docker container with no network, and that the copy omits secret-looking names and dependency folders. `Builder.task_checks` passes `self.builds_root.parent / "checks"` as `work_root`.
- [ ] **Step 4: Run to see them pass,** then `python -m pytest tests/test_task_runs.py -q` to prove runs still behave.
- [ ] **Step 5: Commit** `git commit -m "Slice AU: the check as a kept, polled job (TaskChecks) and its wiring"`.

---

### Task 6: The routes

**Files:**
- Modify: `backend/skillforge/api/task_runs.py`
- Test: `backend/tests/test_task_checks_api.py`

**Interfaces:**
- Consumes: `Builder.task_checks` (Task 5).
- Produces (all call `_off(request)` first; the static `preview` path is registered **before** `{cid}`): `GET /api/task-runs/{rid}/checks/preview`; `POST /api/task-runs/{rid}/checks` body `StartCheckBody{tests: Literal["none", "python-unittest", "node-test"]}` with `extra="forbid"`, status 201; `GET /api/task-runs/{rid}/checks`; `GET /api/task-runs/{rid}/checks/{cid}`; `DELETE /api/task-runs/{rid}/checks/{cid}`.

- [ ] **Step 1: Write the failing tests** using the real app and the scripted runner (`make(...)` and `approved(...)` of `test_task_runs.py`):
  - `test_the_four_routes_work_end_to_end`: preview, start (201), get, list, delete → the shapes of Task 5.
  - `test_every_route_is_403_in_the_hosted_version`: hosted app → 403 with the `HOSTED_OFF`-style sentence for all five.
  - `test_a_body_with_an_unknown_field_or_command_is_refused`: `{"tests": "pytest"}` → 422; `{"tests": "none", "extra": 1}` → 422.
  - `test_a_second_person_gets_404_for_everything` (as the owner/other-user pattern of `test_task_runs_api.py`).
  - `test_the_preview_route_is_not_read_as_a_check_id`: `GET .../checks/preview` returns a preview, not 404.
  - `test_a_conflict_is_409_and_a_bad_request_400`.
- [ ] **Step 2: Run to see them fail.**
- [ ] **Step 3: Implement** with the same docstring-per-route style and exception mapping the other routes get from the app's handlers.
- [ ] **Step 4: Run to see them pass,** plus `python -m pytest tests/test_task_runs_api.py -q`.
- [ ] **Step 5: Commit** `git commit -m "Slice AU: routes for the preview, start, list, read and delete of a check"`.

---

### Task 7: A real run in the sandbox (`test_checks_live.py`)

**Files:**
- Test: `backend/tests/test_checks_live.py` (skips when no Linux Docker, like `test_sandbox_live.py`; read that file for the skip marker)
- Possibly modify: `backend/skillforge/conductor/checks.py` for whatever the real run teaches (the Node TAP reporter flags and a read-only mount are the likeliest)

**Interfaces:** consumes `SandboxCheckRunner` and `run_checks` for real.

- [ ] **Step 1: Write the live tests**, each on a tiny project written to a temp folder with `unittest`/`node:test` files using only the standard library:
  - `test_unittest_project_edit_that_breaks_a_test_is_tests_regressed`: baseline passes, the proposal breaks `add()` → `outcome == "tests_regressed"`, `newly_failing` names the test.
  - `test_unittest_project_with_a_missing_package_is_could_not_run`: a test file importing `requests` → `tests` is `could_not_run` naming `requests`.
  - `test_a_python_syntax_error_is_syntax_errors`, `test_a_javascript_syntax_error_is_syntax_errors`.
  - `test_node_test_project_passes_before_and_after_and_is_nothing_found`.
  - `test_a_test_that_writes_into_its_own_folder_fails_visibly`: the mount is read-only, so it fails and the failure is shown.
  - `test_the_secret_file_never_reaches_the_container`: the project holds `.env`; a test that tries to read it reports it missing.
- [ ] **Step 2: Run them** (`python -m pytest tests/test_checks_live.py -q`). Expected: pass, or skip with a clear reason when Docker is absent. **Every failure here is a finding about the real tools:** fix `checks.py` (commands, reporter flag, how a read-only mount behaves) and add an offline test for what it taught, never loosen a sandbox flag.
- [ ] **Step 3: Commit** `git commit -m "Slice AU: the checks run for real in the sandbox (live tests), and what that taught"`.

---

### Task 8: The page section (frontend, unit tests)

**Files:**
- Create: `frontend/src/lib/taskCheck.ts`, `frontend/src/lib/taskCheck.test.ts`, `frontend/src/lib/useTaskCheck.ts`, `frontend/src/components/plan/PlanCheck.tsx`
- Modify: `frontend/src/lib/types.ts` (`TaskCheckPreview`, `TaskCheck`, `TaskCheckResult`), `frontend/src/lib/api.ts` (`taskCheckPreview`, `startTaskCheck`, `taskChecks`, `taskCheck`, `deleteTaskCheck`), `frontend/src/components/plan/PlanRun.tsx` (mount below `RunView`)

**Interfaces (taskCheck.ts):**
- `canCheck(run: Pick<TaskRun, "status" | "proposed">): string | null` (a reason in words, or null when allowed: needs a proposal and a run that is not working).
- `STATUS_LABEL`, `checkStatusLabel(status): string` (`Passed`, `Failed`, `Could not run`); `statusTone(status): "ok" | "bad" | "muted"`.
- `outcomeTone(outcome: string): "ok" | "warn" | "bad" | "muted"` (`nothing_found` is `ok`, never a green "all clear" word; `not_run` is `muted`).
- `pollAfterCheck(status): number | null` (1500 while working, else null).
- `testsLabel(id: string): string`; `startBody(tests: string)`.
- `limitsSentence(preview): string`.

- [ ] **Step 1: Write the failing unit tests** in `taskCheck.test.ts`: `canCheck` refuses a working run and a run with `proposed: 0` with different reasons and allows a paused/done/stopped/failed run with proposals; `outcomeTone("nothing_found")` is not `"bad"` and the label text never contains `safe`/`works`; `pollAfterCheck("working") === 1500` and null otherwise; `statusTone` maps all three statuses; `testsLabel("python-unittest")` mentions `unittest`.
- [ ] **Step 2: Run** `npm test -- taskCheck` → fail.
- [ ] **Step 3: Implement the lib, the hook (poll like `useTaskRun`, five misses then `stalled`) and `PlanCheck`:** a section `id="check"` titled **9. Check the change**, shown only when `canCheck` allows or a check exists; the **preview** list (files that would change, the copy's counts and what was skipped, sandbox ready or not with its reason, **"Nothing leaves this computer"**, the time limit); a radio group of the offered test commands plus **None**, with the sentence that tests run only if they need nothing installed; **Check the change** button; while working a status line; the result: a headline from `outcomeTone`, one row per check with a status chip and detail, the failing test names (newly failing first), each run's output in a `<pre>` as plain text, a **"What did not run"** list, and the limits sentence. Text from a check is rendered as text, never as HTML.
- [ ] **Step 4: Run** `npm test` and `npm run typecheck` → all pass.
- [ ] **Step 5: Commit** `git commit -m "Slice AU: section 9, Check the change, on the Task Plan page"`.

---

### Task 9: The browser suite

**Files:**
- Modify: `frontend/e2e/mock_server.py` (a scripted `CheckRunner` passed as `check_runner=`), `frontend/e2e/run.mjs` (new steps after the existing run steps)

- [ ] **Step 1: Add the scripted runner** to `mock_server.py`: compile calls return exit 0; a `python -m unittest` call returns `Ran 3 tests ... OK` (and, in a second scenario triggered by a marker file in the e2e folder, a `FAIL:` line after the change); `status()` returns available.
- [ ] **Step 2: Add the steps** to `run.mjs` (look at how the existing run steps start a run on the mock repository): press **Check the change** on a finished run with a proposal; wait for the headline; assert it contains `No problem found` and **not** `safe`/`works`; assert the four rows and a **"What did not run"** list are on the page; assert nothing under the run view claims the folder was changed; a second scenario asserts `tests_regressed` shows the failing test's name; a step asserts the check section is absent for a run with no proposal.
- [ ] **Step 3: Build and run the browser suite** (`npm run build` then `npm run e2e`, ports free). Expected: every earlier step still passes (153) plus the new ones.
- [ ] **Step 4: Commit** `git commit -m "Slice AU: the browser suite drives the check, with a scripted sandbox"`.

---

### Task 10: Documentation

**Files:**
- Create: `docs/check-the-change.md`
- Modify: `docs/runner.md` (a short pointer and the limit line "applies nothing, runs no test" becomes true-to-this-slice: the *run* still applies nothing, the *check* tries the patch on a copy), `docs/roadmap.md` (row AU, the "Next" cell now AV/AW), `docs/task-conductor.md` (C5 note: worktree replaced by a copy, the stop moved to AW), `README.md`, `CLAUDE.md` (the slice paragraph and the Next paragraph), `docs/superpowers/specs/2026-12-02-check-the-change-design.md` (a "Changed after the review" section when there is one)

- [ ] **Step 1: Write `docs/check-the-change.md`** in the repository's doc style (what it is, why, how it works, what it checks and how, what was measured, **limits said out loud**, how to try it, files): beginner-friendly English per the owner's standing preference, with a worked example (a `unittest` project, an edit that breaks a test, the verdict `tests_regressed`). Counts are written **only after** the last full runs (Task 11).
- [ ] **Step 2: Update the other documents** as listed; no number goes in before it is measured.
- [ ] **Step 3: Commit** `git commit -m "Slice AU: docs, roadmap row AU, README, CLAUDE.md"`.

---

### Task 11: Verification, review, push

- [ ] **Step 1: Deliberate breaks** (a break is a small wrong change made on purpose; each must make a test fail, otherwise the test is weak and is strengthened): copy `.env` allowed; a junction followed; the file-count bound removed; the copy not removed on error; the stale check skipped; the patch check result ignored; the "before" run skipped; newly failing taken as `after` instead of `after - before`; a missing module counted as a failure; zero tests counted as a pass; output not cleaned; output not clipped; verdict order swapped (`not_run` over `stale`); `nothing_found` returned when nothing ran; `check_name` skipped; the hosted guard removed from one route; another person's run readable; two working checks allowed; deleting a run with a working check allowed; restart recovery skipping checks; `sweep` following a link; the `tests` value not validated against the offered list; a headline containing "safe". Record each in the plan's notes.
- [ ] **Step 2: The full chain** (logs created first, the browser suite only after a rebuild): full backend suite (`python -m pytest -q`), `npm test`, `npm run typecheck`, `npm run build`, `npm run e2e`. Watch each background run with a Monitor.
- [ ] **Step 3: One real check through the page** on a real small project in the real sandbox (the owner-visible proof), and `skillforge`'s own `sandbox-status` before it.
- [ ] **Step 4: Scan for invisible characters** with the scratchpad `find_invisible.py` before committing.
- [ ] **Step 5: One independent review** by a fresh reviewer on the strongest model, given the code and the design but **not** my conclusions; cost said first (about 160,000 tokens). Each finding is reproduced as a failing test before it is fixed; Minor findings that are not fixed are written into `docs/check-the-change.md`.
- [ ] **Step 6: Update the docs' counts and the memory notes**, commit in logical commits, `timeout 75 git push origin main` (exit 124 may still have delivered: `git fetch` before saying it did not), then `git fetch` and confirm `origin/main` equals the local head.

---

## Self-review (done when writing)

- **Spec coverage:** goals 1 to 4 are Tasks 3, 5, 8; the four checks, the copy rules and bounds, the verdict, the limits, the hosted-off rule, the preview and the restart rule each have a task and a test; the non-goals (no apply, no install, no loop, no worktree, no typed command) appear as the fixed list in Global Constraints and as absent code. The spec's "limits said out loud" are written in Task 10 and checked against the finished code there.
- **Names:** `CheckRunner`, `SandboxCheckRunner`, `CheckReport`, `CheckResult`, `CopyPlan`, `CheckRefused`, `SuiteResult`, `offered_test_commands`, `run_checks`, `verdict_of`, `headline`, `TaskChecks`, `TaskCheck` are used identically in every task (`offered_test_commands` is deliberately not named `test_…`, which pytest would collect).
- **Proportion:** the plan holds names, signatures and test assertions; bodies are left to the implementer except where an order or a number is pinned by the spec.
