# Apply a run's change to the person's folder (slice AX) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (the owner chose native, inline execution plus one independent review at the end). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a person has read a finished run's change and confirmed, code writes exactly the proposed files into their local folder, keeps a backup of every original, and offers an exact Undo. No git, no project code, no model, no network.

**Architecture:** Pure file rules in a new `conductor/apply.py` (plan from proposals, write all or nothing, undo). A new table `task_applies` (one row per attempt, at most one live per run, enforced by a partial unique index) and a service `builder/task_applies.py` (preview, apply, undo, keep, start-up sweep). Four routes under `/api/task-runs/{id}/apply`. A page section **10. Apply the change to your folder** whose rules are plain functions in `lib/applyChange.ts`.

**Tech Stack:** Python (FastAPI, SQLAlchemy, Alembic, pytest), Next.js/React/TypeScript (vitest), Playwright browser suite. No new library.

**Spec:** [docs/superpowers/specs/2026-12-03-apply-design.md](../specs/2026-12-03-apply-design.md) (approved by the owner 2026-12-03). Read it with this plan.

## Global Constraints

- **No `git` and no subprocess of any kind** in `conductor/apply.py` or `builder/task_applies.py`. A test makes `subprocess.Popen` and `os.system` raise while a real apply and a real undo run.
- Files are written as **bytes**: `proposal.text.encode("utf-8")` in binary mode, never translated (the file's own line endings and byte-order mark are already inside the text). Hashes are **full SHA-256 hex** (64 characters) of bytes. The proposal's own `base` (16 hex of `actions._digest`) is the "as the run read it" test; it equals the first 16 characters of the SHA-256 of the file's bytes for any file `actions._file_text` accepts.
- At most **20** files (`actions.MAX_PROPOSALS`); each file as `_file_text` accepts it (UTF-8, at most 1,000,000 bytes, not hard-linked, not binary).
- A write is: temp file in the **same folder** named `.skillforge-apply-<apply id>-<n>.tmp`, permission bits copied from the original (POSIX; Windows: not set), then `os.replace`. Backups: `<data>/applies/<apply id>/<n>` (`n` = the file's index in path order; never a path from the project). Both are removed on every ending of their own.
- Statuses (exact strings): live = `applying`, `applied`, `interrupted`, `restore_failed`; history = `undone`, `failed`, `kept`. A run **ended well enough** = status `done` or `stopped`. `ACK_CODES = ("patch_fails", "syntax_errors", "tests_regressed")`.
- Confirmation fields are `StrictBool`; the proposals fingerprint is `loop_check.digest_of(...)` (16 hex); `acknowledge` is `""` or one of `ACK_CODES`; bodies forbid extra fields.
- **No sentence anywhere says the change works, is safe, is correct or was tested**; "applied" means files were written. A test scans every string the service and the page rules produce.
- Hosted version: nothing (the routes sit in the task-runs router, which is off there). A GitHub-link run is never applied.
- Old rows keep working: a run saved before proposals kept `text` is refused **in words**, never crashes; `task_checks.proposals_digest` NULL means "made before checks recorded what they were for".
- **Never run the browser suite or a build on ports 3000/8000**: side ports 3100/8100 only, after `netstat` shows them free; `SKILLFORGE_PYTHON="C:/dev/venvs/aiskills/Scripts/python.exe"`.
- Working-copy line endings: code files CRLF, docs LF, never mixed in one file (check a neighbour with `git ls-files --eol`). Write escapes as visible `\u...` text and byte-scan new files for invisible characters.
- Commands run from `backend/` with `PY=/c/dev/venvs/aiskills/Scripts/python.exe` (Git Bash); the pytest `addopts` already has `-q`. Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Commit on `main`; push only at the end (Task 12).

## Review Focus

Each line has a test named in the owning task.

1. **A file changes after the guard and before its write** (an editor, OneDrive): the write re-checks each file's hash right before its replace, stops, restores, and never overwrites the person's edit. (Task 2)
2. **Windows reality**: a replace refused (read-only, open in an editor) is a failure in words with a clean restore, never a crash; a file with CRLF, a byte-order mark or no final newline is written byte for byte. (Tasks 1, 2)
3. **The server stops half way**: files in a mix of old and new state; the record is `interrupted` after a restart; Undo accepts any mix of old and new and refuses only a file that is neither. (Tasks 2, 3, 5)
4. **Two requests at the same moment** (double click; Apply while Delete; Apply while a check works): exactly one wins, the others are 409; Delete of a run is refused while an apply is live. (Task 5)
5. **A plan or a path that changed after the run** (plan reopened, a link made where a folder was, a file turned into a folder, a secret-looking name listed): refused in words, nothing written. (Tasks 1, 4)
6. **Old and odd runs**: no proposal text kept, a failed run, a GitHub-link run, a run with a live apply. (Tasks 1, 4, 5)

---

### Task 1: Plan an apply from proposals (`conductor/apply.py`, read only)

**Files:**
- Create: `backend/skillforge/conductor/apply.py`
- Test: `backend/tests/test_apply_plan.py`

**Interfaces:**
- Consumes: `actions.Proposal`, `actions.check_edit`, `actions._load`, `actions._digest`, `actions.Refused`, `actions.MAX_PROPOSALS`.
- Produces (all in `apply.py`):
  - constants `MAX_FILES = 20`, `LIVE`, `HISTORY`, `ACK_CODES` (values in Global Constraints); `sha256_hex(data: bytes) -> str`.
  - `@dataclass(frozen=True) class PlannedFile`: `path: str`, `new: bool`, `before: bytes | None`, `after: bytes`, `before_sha: str` (`""` for a new file), `after_sha: str`, `added: int`, `removed: int`; `as_record(self) -> dict` = `{"path","new","before_sha","after_sha","added","removed"}` (never bytes).
  - `class ApplyRefused(Exception)` with `.problems: list[str]`; `str()` is the first problem plus " (and N more)".
  - `plan_apply(root: Path, proposals: Sequence[Proposal], allowed: Sequence[str]) -> list[PlannedFile]`: sorted by path; raises `ApplyRefused` listing **every** problem in path order.
  - `missing_dirs(root: Path, files: Sequence[PlannedFile]) -> list[str]`: relative folders (`/`-paths) that new files need and that do not exist yet, shallowest first, unique.

**Problems, each in words that say what to do:** more than 20 proposals; a proposal with no kept text (a run from before runs kept it); a path that fails `check_edit` (not on the plan's list, secret name, link, outside); an existing file whose `_digest(text)` is not the proposal's `base` ("changed since the run read it"); a proposal that is `new` while the file exists; a proposal that is not `new` while the file is gone; a path that is a directory; and whatever `_load` refuses (binary, not UTF-8, too large, hard link).

- [ ] **Step 1: Write the failing tests** in `test_apply_plan.py` (build a folder in `tmp_path`, proposals with `actions.make_proposal(root, rel, new_text)`, `allowed` = the paths):
  - `test_a_good_change_is_planned_byte_for_byte`: an LF file, a CRLF file with a byte-order mark, a file with no final newline, and a new file in a new folder → `after == proposal.text.encode("utf-8")` for each; `before_sha == sha256_hex(old bytes)`; the new file has `before is None`, `before_sha == ""`; `as_record` has exactly the six keys and no bytes; the list is in path order.
  - `test_every_problem_is_listed_not_only_the_first`: three bad files → `len(exc.problems) == 3`, in path order; `str(exc)` ends with "(and 2 more)".
  - `test_a_file_that_changed_since_the_run_read_it_is_refused`, `test_a_new_file_that_now_exists_is_refused`, `test_a_file_that_vanished_is_refused`, `test_a_path_that_became_a_folder_is_refused`.
  - `test_a_path_not_on_the_plans_list_is_refused_even_though_it_was_proposed`; `test_a_secret_looking_name_listed_by_the_plan_is_still_refused` (`.env`); `test_a_link_in_the_path_is_refused` (skip when links cannot be made, as `test_runner_actions.link_to` does).
  - `test_a_proposal_that_kept_no_text_is_refused_in_words` (`dataclasses.replace(p, text="")`).
  - `test_more_than_twenty_files_is_refused`.
  - `test_planning_changes_nothing_and_runs_no_process`: a hash of the whole tree before and after is equal; `subprocess.Popen` made to raise does not matter.
  - `test_missing_dirs_lists_only_what_new_files_need_shallowest_first`: `a/b/new.py` and `a/c/new2.py` where `a` exists → `["a/b", "a/c"]`; an existing folder is not listed; a changed existing file adds nothing.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_apply_plan.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the interface. Per proposal: `check_edit` for the path rules, then `_load(root, rel)` for the text (its refusals become problems, `str(Refused)`), compare `_digest(before)` with `base`. `before` bytes are `before_text.encode("utf-8")` (exact for text `_file_text` accepted).
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit** `feat(conductor): plan an apply from a run's proposals`.

### Task 2: Write all or nothing, and undo (`conductor/apply.py`)

**Files:**
- Modify: `backend/skillforge/conductor/apply.py`
- Test: `backend/tests/test_apply_write.py`

**Interfaces:**
- Consumes: Task 1.
- Produces (in `apply.py`):
  - `class ApplyFailed(Exception)`: `.restored: bool`, `.left: list[str]` (paths not in their original state; empty when `restored`); the message says in words what happened and, when `not restored`, which files are in which state and that the backup was kept.
  - `class UndoRefused(Exception)`: `.changed: list[str]` (files that are neither the applied nor the original text); message lists them (at most 10 and "and N more").
  - `write_all(root: Path, files: Sequence[PlannedFile], dirs: Sequence[str], backup: Path) -> None`: (a) create `backup` and copy each existing original to `backup/<n>`; (b) create `dirs`; (c) for each file in order, **re-hash the file as it is now** (must equal `before_sha`, or be absent for a new file, else fail), write the temp file in its folder, copy permission bits, `os.replace`; (d) read every file back and compare with `after_sha`. Any failure runs the restore (originals back from `backup`, new files and created folders removed, temp files removed) and raises `ApplyFailed`. Never leaves a temp file.
  - `undo_all(root: Path, files: Sequence[PlannedFile], dirs: Sequence[str], backup: Path) -> None`: first classify every file (disk equals `after_sha`, equals the original (`before_sha`, or absent for a new file), or neither); any "neither" → `UndoRefused` **before changing anything**. Otherwise put originals back / delete new files, then remove `dirs` deepest first when empty. A restore step that fails raises `ApplyFailed(restored=False, left=[...])`.
  - `files_from_records(records: Sequence[dict]) -> list[PlannedFile]`: a record without bytes becomes a `PlannedFile` with `before=None`, `after=b""` (undo and keep only need hashes; originals come from the backup).

- [ ] **Step 1: Write the failing tests** in `test_apply_write.py` (use Task 1's `plan_apply` to make the files):
  - `test_write_all_writes_exact_bytes_and_keeps_every_original_aside`: disk equals `after` for each file, `backup/0..` equals the originals, new folders exist, no `.skillforge-apply-*.tmp` anywhere.
  - `test_an_executable_file_stays_executable` (skip on Windows): mode bits kept.
  - `test_a_failure_in_the_second_file_restores_the_first_and_says_so`: `monkeypatch.setattr(os, "replace", ...)` raising `PermissionError` on the 2nd call → `ApplyFailed` with `restored is True`, `left == []`, every file equals its original, the new file and its folders are gone, no temp file.
  - `test_when_the_restore_also_fails_it_says_exactly_which_files_are_not_original_and_keeps_the_backup`: replace fails always after the first write → `restored is False`, `left` names the path(s), `backup` still exists.
  - `test_a_file_edited_between_the_plan_and_its_write_stops_the_apply_and_keeps_the_edit`: change a file after `plan_apply`, before `write_all` → `ApplyFailed`, that file still holds the person's edit, earlier files restored.
  - `test_the_read_back_catches_a_write_that_did_not_hold`: wrap `os.replace` to corrupt the target after replacing → `ApplyFailed(restored=True)`.
  - `test_undo_puts_originals_back_exactly_removes_new_files_and_their_folders` (round trip: bytes equal the originals).
  - `test_undo_refuses_a_file_edited_since_and_changes_nothing`: one of three edited → `UndoRefused`, its path in `changed`, the other two still applied.
  - `test_undo_accepts_a_half_written_apply`: file 1 applied, file 2 original, new file absent → all original afterwards, no error.
  - `test_undo_leaves_a_file_that_is_already_original_alone` (mtime unchanged).
  - `test_no_git_and_no_process_is_ever_used`: `subprocess.Popen` and `os.system` raise; `write_all` and `undo_all` still succeed.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_apply_write.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the interface (temp name and backup layout as in Global Constraints). Hash with `sha256_hex` of the file's bytes.
- [ ] **Step 4: Run** `tests/test_apply_write.py tests/test_apply_plan.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(conductor): write an apply all or nothing, and undo it exactly`.

### Task 3: The table, the migration and restart recovery

**Files:**
- Modify: `backend/skillforge/db/models.py` (class `TaskApply`; `TaskCheck.proposals_digest`), `backend/skillforge/db/__init__.py` (export `TaskApply`), `backend/skillforge/db/database.py` (`recover_interrupted`)
- Create: `backend/skillforge/db/migrations/versions/0017_task_applies.py`
- Test: `backend/tests/test_task_applies_db.py`

**Interfaces:**
- Produces: `TaskApply` with columns `id` (32, pk), `created_at`, `updated_at`, `user_id` (index, default `local`), `run_id` (FK `task_runs.id` ON DELETE CASCADE, index), `status` (16, index), `files` (JSON list of `PlannedFile.as_record()` dicts), `dirs` (JSON list of str), `digest` (16), `error` (Text, default ""). A **partial unique index** `ux_task_applies_live` on `(run_id)` where `status IN ('applying','applied','interrupted','restore_failed')` (in the model with `sqlite_where` and in the migration). `TaskCheck.proposals_digest: Mapped[str | None]` (String 16, nullable, no index), added by plain `ADD COLUMN`.
- `recover_interrupted` also sets every `applying` row to `interrupted` with the error "The server stopped while this was writing. Some files may already be changed. Use Restore the originals." and its count is part of the returned total.

- [ ] **Step 1: Write the failing tests** (same helpers as `test_task_checks.py`: `database(tmp_path)`, `raw_row`):
  - `test_a_database_from_before_this_slice_upgrades_with_an_empty_task_applies_table_and_a_null_digest_column`.
  - `test_the_migration_goes_back_down_without_touching_runs_or_checks` (plain drops; read rows back with raw SQL as `test_task_checks.py` does).
  - `test_two_live_rows_for_one_run_are_refused_by_the_database` (`IntegrityError`) and `test_many_history_rows_for_one_run_are_fine`; `test_a_second_live_row_is_fine_for_another_run`.
  - `test_deleting_a_run_deletes_its_applies`.
  - `test_a_restart_turns_applying_into_interrupted_and_leaves_every_other_status_alone` (all seven statuses) and `test_the_restart_count_includes_it`.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_task_applies_db.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** model, export, migration 0017 (`down_revision = "0016"`; create the table and its three indexes plus the partial unique index; plain `add_column` on `task_checks`; downgrade drops them in reverse order, plain `drop_column`), and the `recover_interrupted` update.
- [ ] **Step 4: Run** the new file, `tests/test_task_checks.py`, `tests/test_task_runs.py`. Expected: PASS (any test that pins the migration head or the restart count is updated in this task, and a `Ruling:` line says so).
- [ ] **Step 5: Commit** `feat(db): task_applies, the one live apply per run, and restart recovery`.

### Task 4: The service, read side: preview, and what a check says about these proposals

**Files:**
- Create: `backend/skillforge/builder/task_applies.py`
- Modify: `backend/skillforge/builder/task_checks.py` (`start` stores the digest), `backend/skillforge/builder/service.py` (property `task_applies`)
- Test: `backend/tests/test_task_applies.py`

**Interfaces:**
- Consumes: Tasks 1 to 3; `TaskRuns._row/_ready`-style helpers; `loop_check.digest_of`; `checks.OUTCOMES`; `builder.repository.resolve_repo`.
- Produces:
  - `TaskChecks.start` stores `proposals_digest=digest_of(proposals)` on the new row (`TaskCheck.proposals_digest`).
  - `apply_view(row: TaskApply) -> dict`: `{"id","status","live": bool,"created_at","updated_at","files":[{"path","new","added","removed"}],"error","can_undo": bool,"can_keep": bool}` (`can_undo`/`can_keep` true for `applied`, `interrupted`, `restore_failed`); never a hash, never a path.
  - `worst_outcome(outcomes: Iterable[str]) -> str`: the worst of `patch_fails, syntax_errors, tests_regressed, nothing_found, not_run` present, else `""` (`stale` and a model's `not_made` are ignored).
  - `class TaskApplies(db, runs: TaskRuns, root: Path)` with `preview(rid: str, user: str = LOCAL_USER_ID) -> dict`:
    `{"run_id","allowed": bool,"reasons": [str],"files": [{"path","new","added","removed"}],"run_status","verdict": str (the run's words),"digest": str,"check": {"outcome","words","needs_acknowledge": bool} | None,"changed_tests": [str],"apply": apply_view | None,"local": bool}`.
    `reasons` holds **every** reason apply is refused now: not a local folder; not ended well enough (`done`/`stopped`); no proposals; a working check; a live apply; the plan no longer approved under the same approval or the folder not the plan's repository; and each `ApplyRefused` problem. `check` is the worst outcome among: manual checks of the run whose `proposals_digest` equals the current digest, and model records in `RunState.checks` whose `digest` equals it (words from `headline`). Reads the disk each time; asks no model; no path in the answer. `apply` is the latest row.

- [ ] **Step 1: Write the failing tests** in `test_task_applies.py` (`Checking`/`checking` of `test_task_checks.py` gives a finished run with one edit to `src/util.py`; import it):
  - `test_preview_of_a_finished_local_run_is_allowed_and_lists_the_files_and_a_fingerprint`: `allowed`, no reasons, files, `digest == digest_of(proposals)`, no folder path (`leaks(root, view)` is empty).
  - `test_preview_lists_every_reason`: a working check + a changed file + a live row together → three reasons, not one.
  - `test_a_github_link_run_is_not_local_and_cannot_be_applied`; `test_a_failed_a_paused_and_a_working_run_cannot_be_applied` (statuses by `raw_row`); `test_a_run_without_proposals_has_nothing_to_apply`.
  - `test_a_plan_that_was_reopened_after_the_run_refuses_in_words`; `test_a_folder_that_became_another_repository_refuses_in_words`.
  - `test_preview_says_not_checked_when_no_check_was_made_for_these_proposals`; `test_a_manual_check_of_these_proposals_is_shown_and_one_of_another_change_is_not` (`proposals_digest` differs/None); `test_a_model_check_of_these_proposals_counts_and_a_not_made_one_does_not`; `test_the_worst_outcome_wins_and_stale_is_ignored`; `test_only_patch_fails_syntax_errors_and_tests_regressed_need_acknowledgement`.
  - `test_the_manual_check_stores_the_fingerprint_of_what_it_checked`.
  - `test_changed_test_files_are_listed` (reuse `loop_check.changed_tests`).
  - `test_another_persons_run_is_a_404_like_a_missing_one`; `test_no_string_says_the_change_works_is_safe_is_correct_or_was_tested` (regex over the whole preview JSON for each verdict).
- [ ] **Step 2: Run** `$PY -m pytest tests/test_task_applies.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** as above; `Builder.task_applies` builds `TaskApplies(self.db, self.task_runs, self.builds_root.parent / "applies")`.
- [ ] **Step 4: Run** `tests/test_task_applies.py tests/test_task_checks.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(builder): preview what applying a run's change would do`.

### Task 5: The service, write side: apply, undo, keep, the rules around a live apply

**Files:**
- Modify: `backend/skillforge/builder/task_applies.py`, `backend/skillforge/builder/task_runs.py` (`delete`), `backend/skillforge/builder/task_checks.py` (`start`), `backend/skillforge/builder/service.py` (`working_for`, `default` sweep), `backend/skillforge/builder/erase.py`
- Test: `backend/tests/test_task_applies_write.py`

**Interfaces:**
- Produces (on `TaskApplies`):
  - `apply(rid: str, *, digest: str, confirm_apply: bool, acknowledge: str = "", user: str = LOCAL_USER_ID) -> dict` (the new row's `apply_view`). Refusals: `confirm_apply` not exactly `True` → `BadRequest`; `digest` differs from the run's now → `WrongState` ("the change you saw is not the change the run holds"); any reason in the preview's list → `WrongState` carrying every reason (at most 10 and "and N more"); the worst outcome is in `ACK_CODES` and `acknowledge` is not exactly it → `BadRequest` naming the problem. Then, in one claim (module lock + a conditional insert; the unique live index is the backstop): insert the row `applying` with the planned files' records and `dirs`; `write_all`; on success set `applied`; on `ApplyFailed(restored=True)` set `failed` with the error and delete the backup; on `ApplyFailed(restored=False)` set `restore_failed` and keep the backup. A unique-index collision is `WrongState` (another apply is going).
  - `undo(rid, *, confirm_undo: bool, user=...) -> dict`: allowed for `applied`, `interrupted`, `restore_failed`; `UndoRefused` → `WrongState` listing the files and saying nothing was changed; success → `undone` and the backup removed; an `ApplyFailed` → `restore_failed`.
  - `keep(rid, *, confirm_keep: bool, user=...) -> dict`: allowed for `applied`, `interrupted`, `restore_failed`; sets `kept`, removes the backup.
  - `sweep() -> int`: removes folders under `root` whose name is not the id of a live row (never follows a link; uses `library.remove.remove_tree`). `Builder.default` calls it once after `recover_interrupted`.
- `TaskRuns.delete` refuses (`WrongState`, "Undo it, or choose Keep this change, first") while the run has a live row. `TaskChecks.start` refuses (`WrongState`) while the run has an `applying` row. `Builder.working_for` counts `applying` rows. `erase.py` deletes the person's `TaskApply` rows (a person has none: task runs are off in the hosted version; said out loud like the check rows).

- [ ] **Step 1: Write the failing tests** in `test_task_applies_write.py` (use `checking`; read the file back from the `root` fixture):
  - `test_apply_writes_the_proposed_text_and_records_it`: file bytes equal the proposal text; row `applied`; `files` have counts; backup folder exists; nothing but the proposed file changed in the tree.
  - `test_apply_needs_the_confirmation_the_fingerprint_and_the_acknowledgement`: no/false/`"yes"`-like confirm → 400, nothing written; a wrong digest → 409, nothing written; a worst outcome of `tests_regressed` (a manual check row made for these proposals) needs `acknowledge="tests_regressed"` (missing or another code → 400), and with it the apply goes through; `stale`/no check needs none.
  - `test_a_file_changed_since_the_run_read_it_is_refused_in_words_and_nothing_is_written`.
  - `test_two_applies_at_the_same_moment_write_once` (two threads; one `applied`, the other `WrongState`); `test_a_second_apply_while_one_is_live_is_refused`; `test_a_run_with_a_working_check_cannot_be_applied`; `test_a_check_cannot_be_started_while_an_apply_is_writing`.
  - `test_a_failed_write_is_failed_with_a_clean_restore_and_no_backup_left` (monkeypatch `os.replace`); `test_a_failed_restore_is_restore_failed_with_the_backup_kept_and_undo_is_offered`; `test_a_new_apply_is_refused_while_restore_failed_exists`.
  - `test_undo_restores_the_original_bytes_and_the_run_can_be_applied_again`; `test_undo_refuses_after_an_edit_names_the_file_and_changes_nothing`; `test_undo_works_after_the_person_committed_the_change` (file content equals applied text; no git needed: simply unchanged); `test_undo_of_an_interrupted_apply_is_the_restore` (row made `interrupted` by `recover_interrupted`, files half written by hand).
  - `test_keep_drops_the_backup_and_the_run_can_then_be_deleted`; `test_a_run_with_a_live_apply_cannot_be_deleted_and_one_with_only_history_can`; `test_deleting_a_run_leaves_no_apply_backup_folder`.
  - `test_working_for_counts_an_applying_row_and_erase_waits`; `test_erasing_a_person_removes_their_apply_rows`.
  - `test_sweep_removes_a_backup_folder_no_live_row_owns_and_keeps_a_live_ones`.
  - `test_apply_and_undo_never_use_git_or_any_process` (patch `subprocess.Popen`/`os.system` to raise, run both through the service).
  - `test_another_persons_run_is_a_404_for_apply_undo_and_keep`.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_task_applies_write.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** as above. Backups live in `<root>/<apply id>`.
- [ ] **Step 4: Run** the new file plus `tests/test_task_applies.py tests/test_task_runs.py tests/test_task_checks.py tests/test_erase_person.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(builder): apply a run's change to the folder, undo it, keep it`.

### Task 6: The routes

**Files:**
- Modify: `backend/skillforge/api/task_runs.py`
- Test: `backend/tests/test_task_applies_api.py`

**Interfaces:**
- Produces: `GET /task-runs/{rid}/apply` (preview), `POST /task-runs/{rid}/apply` (201, body `ApplyBody`), `POST /task-runs/{rid}/apply/undo` (body `UndoBody`), `POST /task-runs/{rid}/apply/keep` (body `KeepBody`). `ApplyBody(digest: str = Field(pattern=r"^[0-9a-f]{16}$"), confirm_apply: StrictBool, acknowledge: Literal["", "syntax_errors", "tests_regressed", "patch_fails"] = "")`; `UndoBody(confirm_undo: StrictBool)`; `KeepBody(confirm_keep: StrictBool)`; all `extra="forbid"`; `confirm_*` has no default. Each route calls `_off(request)` first and acts for `user_id(request)`. Errors map as the file's other routes do (`WrongState` 409, `BadRequest` 400, `SessionNotFound` 404).

- [ ] **Step 1: Write the failing tests** (patterns of `test_task_checks_api.py`: `make`, `root`, a hosted client):
  - `test_the_acknowledge_list_matches_the_service_constant` (the `Literal` equals `apply.ACK_CODES` plus `""`).
  - `test_a_full_apply_undo_cycle_over_http`: preview → apply (201) → preview shows the record → undo → file back.
  - `test_confirmations_must_be_real_booleans_and_the_digest_a_fingerprint` (a string `"true"`, `1`, a short digest → 422; an unknown field → 422; nothing written).
  - `test_conflicts_are_409_bad_requests_400_each_with_words` and `test_the_static_apply_paths_are_not_read_as_a_check_id`.
  - `test_every_route_is_403_in_the_hosted_version` and `test_every_route_acts_for_the_person_the_request_names`.
  - `test_no_answer_holds_the_folders_path`.
- [ ] **Step 2: Run** `$PY -m pytest tests/test_task_applies_api.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the routes after the checks routes.
- [ ] **Step 4: Run** the file and `tests/test_task_runs_api.py tests/test_task_checks_api.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(api): preview, apply, undo and keep a run's change`.

### Task 7: The page's rules, types and client

**Files:**
- Create: `frontend/src/lib/applyChange.ts`, `frontend/src/lib/applyChange.test.ts`
- Modify: `frontend/src/lib/types.ts`, `frontend/src/lib/api.ts`

**Interfaces:**
- Types: `TaskApplyFile {path,new,added,removed}`, `TaskApply {id,status,live,created_at,updated_at,files,error,can_undo,can_keep}`, `TaskApplyCheck {outcome,words,needs_acknowledge}`, `TaskApplyPreview {run_id,allowed,reasons,files,run_status,verdict,digest,check: TaskApplyCheck|null,changed_tests,apply: TaskApply|null,local}`.
- Client: `taskApplyPreview(run)`, `applyTaskRun(run, body)`, `undoTaskApply(run, confirm_undo)`, `keepTaskApply(run, confirm_keep)` (bodies as the routes).
- `applyChange.ts`: `APPLY_WARNING` (the plain sentence: writes into your folder, nothing is committed or run, `git diff` or your editor shows it, Undo is offered while the files are still as Apply left them); `ACK_LABEL(code)` (the second tick's sentence naming the problem, for the three codes); `canApplyNow(p: TaskApplyPreview, confirm: boolean, ack: boolean): {ok: boolean, why: string}` (every reason of the preview in words, then the tick rules; `ack` needed only when `p.check?.needs_acknowledge`); `applyBody(p, confirm, ack)` (`acknowledge` is `p.check.outcome` only when ticked and needed, else `""`; `confirm_apply` is exactly what was ticked); `statusLabel(s)`; `appliedLine(a: TaskApply)` ("Applied at ..., N files", never "works/safe/correct/tested"); `showApply(run: {status, proposed}, p)`: true only for `done`/`stopped` runs with proposals whose preview says `local`.

- [ ] **Step 1: Write the failing tests** (`applyChange.test.ts`): every reason is shown; confirmation off blocks; the second tick blocks only when needed; `applyBody` sends the code only when ticked and needed, never `true` unless ticked; `showApply` false for working, paused, failed, no proposals, not local; **no string says works, safe, correct or tested** (a regex over every label and line for every status and code); `appliedLine` with 1 and 3 files.
- [ ] **Step 2: Run** `npm test -- applyChange` from `frontend/`. Expected: FAIL.
- [ ] **Step 3: Implement** types, client and rules. **Step 4: Run** `npm test` and `npm run typecheck`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(ui): the rules of applying a run's change`.

### Task 8: The page section (**10. Apply the change to your folder**)

**Files:**
- Create: `frontend/src/components/plan/PlanApply.tsx`, `frontend/src/lib/useTaskApply.ts`
- Modify: `frontend/src/components/plan/PlanRun.tsx` (mount under `PlanCheck`, `key={`apply:${run.id}`}`)

**Interfaces:**
- `useTaskApply(runId)`: reads the preview on mount and again after every action; `{preview, error, busy, apply(confirm, ack), undo(), keep()}`; a failed action keeps the person's ticks and shows the server's words; nothing is polled (an apply is one request).
- `PlanApply({run})`: renders only when `showApply`; shows the warning, the files (new files marked) with added/removed counts, the run's verdict words, the check words or "not checked", the changed test files, the confirmation tick (cleared by default), the second tick when needed, the button disabled with `canApplyNow`'s reason; after an apply: the record line, **Undo** and **Keep this change** (each with its own tick; Keep says the Undo goes away); `interrupted`/`restore_failed` say so and offer "Restore the originals" (the Undo). Everything from the server is plain text; ticks return to cleared after an action.

- [ ] **Step 1: Write the failing check** by extending the typecheck: a small component test is not used in this repo; the behaviour is pinned by the browser suite (Task 9). Add to `applyChange.test.ts` any rule found missing while drawing.
- [ ] **Step 2: Implement** hook and component; the mount renders nothing for a run that does not qualify.
- [ ] **Step 3: Run** `npm run typecheck` and `npm test`. Expected: PASS.
- [ ] **Step 4: Commit** `feat(ui): section 10, apply the change to your folder`.

### Task 9: The browser suite

**Files:**
- Modify: `frontend/e2e/mock_server.py` (the four routes and a scripted run), `frontend/e2e/run.mjs` (new steps)

- [ ] **Step 1: Add steps** (real Edge, real routes of the mock server; the mock keeps simple state: files, a record): (a) a finished run shows section 10 with the warning, files and "not checked"; the button is disabled until the tick; (b) apply: the record line, Undo and Keep appear, the file list is unchanged, the warning stays; (c) undo restores and the section offers Apply again; (d) a run whose check found `tests_regressed` needs the second tick naming the problem; (e) a run that is working, failed, or on a GitHub link shows no Apply (and says why for the link); (f) an apply refused by the server (a changed file) shows the server's words, keeps the ticks, and nothing in the list changes; (g) Keep says the Undo goes away, then the run can be deleted; deleting a run with a live apply shows the server's 409 words; (h) phone width: no horizontal scroll; (i) a project's text in a file name or an error is shown as characters, never markup.
- [ ] **Step 2: Build** the UI (`NEXT_PUBLIC_API_URL=http://127.0.0.1:8100 npm run build`), check `netstat` for 3100/8100, then run `SKILLFORGE_PYTHON="C:/dev/venvs/aiskills/Scripts/python.exe" E2E_UI_PORT=3100 E2E_API_PORT=8100 npm run e2e` in the background with a Monitor. Expected: the previous 172 steps plus the new ones all pass, 0 failed.
- [ ] **Step 3: Commit** `test(ui): the browser suite drives applying a change`.

### Task 10: Deliberate breaks, then strengthen the tests

**Files:**
- Create (scratchpad, not committed): `breaks_ax.py` (the harness of `breaks.py`: exact-text replace, focused tests, restore)
- Modify: tests that let a break survive

- [ ] **Step 1: Write the breaks** (at least 60), each an exact one-place change: the base comparison removed; the allowed list not re-checked; the link/secret rule skipped; the re-hash before each replace removed; the backup not made; the read-back skipped; the restore not run on failure; a temp file left behind; permission bits not copied; undo without the conflict check; undo deleting a file that is not the applied one; the `applying`-to-`interrupted` update removed; the unique live index removed; the live check in `delete` removed; `confirm_apply` read as truthy; the digest not compared; the acknowledgement not required; the check outcome ranked wrongly; a check of another change counted; `stale` counted; a manual check's digest not stored; `keep` not removing the backup; `sweep` removing a live backup; the page's tick rules inverted; the page sending `true` unticked; a reason dropped from the list; "works" in a label.
- [ ] **Step 2: Run** the harness (background, Monitor). Expected: every break fails a named test. Each survivor gets a test that fails on its break, then the break is re-run; record counts for the doc (caught first time, strengthened, equivalent).
- [ ] **Step 3: One break in the real browser** (the page drawing a file name as markup): the one step that guards it fails. Commit `test: strengthen tests after the deliberate breaks`.

### Task 11: A real apply

- [ ] **Step 1: Real run** with the configured model, through the page's own routes in a scratch data folder: (A) a scratch **git repository** with two files and a commit: a run proposes a one-line change; **put a fake `git` first on `PATH` that logs every call** and check it is called **0 times**; Apply; the file's bytes equal the proposal; `git status --porcelain` shows only that file modified and `git diff` equals the downloaded patch; Undo; the file is byte-identical to the commit; (B) a **folder with no git**: the same; (C) apply, then **edit the file by hand**, then Undo: refused, the edit still there; then Keep; (D) a CRLF file with a byte-order mark. Record times and results in the ledger and the doc. A real defect found is fixed test-first before Task 12.
- [ ] **Step 2: Commit** any fix (`fix(...)`), otherwise nothing.

### Task 12: Docs, the full suites, the one independent review, push

**Files:**
- Create: `docs/apply-change.md`
- Modify: `docs/runner.md`, `docs/check-the-change.md` (its "does not apply" limit now points here), `docs/check-loop.md` (the last Limits line), `docs/task-conductor.md`, `docs/roadmap.md` (row AX; D2's "Next"), `README.md` (a slice AX section), `CLAUDE.md` (a slice AX paragraph; "Next"), the memory file `slice-ax-apply.md` and its line in `MEMORY.md`

- [ ] **Step 1: Write `docs/apply-change.md`** (in plain words, what leaves the computer (nothing), the guards, the statuses, Undo and Keep, what was measured in Task 11, what was checked, limits) from **measured numbers only**.
- [ ] **Step 2: Full suites**: backend (`$PY -m pytest` in the background; the final summary line is hidden by `-qq`, so count the progress marks and `--collect-only -qq`), `npm test`, `npm run typecheck`, the browser suite on 3100/8100.
- [ ] **Step 3: One independent review** by a fresh agent on the strongest model, with this plan's Review Focus verbatim, the ledger's `Ruling:` lines and a review package (`review-package`); fix Critical and Important findings test-first in one pass; Minor go to the ledger as `minor (deferred)`.
- [ ] **Step 4: Update** the docs listed above with the final numbers; commit in logical commits; `timeout 75 git push origin main`; `git fetch`; compare `git rev-parse HEAD origin/main`.
- [ ] **Step 5: Final message** with "Rulings I made" and "Deferred minors" from the ledger.
