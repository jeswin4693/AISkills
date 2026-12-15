# Database

What changes while you work lives in a database: **builder sessions** (the conversation, the requirement waiting
for approval, the result) and the **jobs** that serve them. The skill library does **not**: it stays as files with
SHA-256 manifests ([library.md](library.md)), so a file edited behind its back is noticed.

## Where and how

| | |
|---|---|
| Default | SQLite, one file: `%LOCALAPPDATA%\skillforge\skillforge.db` (the per-user data folder, never inside a repository or OneDrive). `SKILLFORGE_DATA_DIR` moves it. |
| Another database | Set `SKILLFORGE_DATABASE_URL` to any SQLAlchemy URL, for example `postgresql+psycopg://user:pass@host/db` (install that driver yourself). Nothing else changes. Only SQLite has been run so far. |
| Schema | **Alembic migrations** in `backend/skillforge/db/migrations/`, run when the server starts (`serve`) or the builder is first used. Never `create_all`, so the schema has one history. A test proves the migration creates exactly what the models describe. |
| SQLite settings | Foreign keys on (a deleted session removes its jobs), WAL mode (readers do not block the writer), a 5 second wait on a short lock. |

## Tables

`build_sessions`: id (random 32-hex, also its folder name), status, what the person typed and all of it so far,
the round, the questions being asked, the requirement spec, the result summary (checks, file list, `report.md`
text), the error and whether a retry can help, model calls, notes, and the library name and version once saved.

Migration 0003 added `kind` (a key of the kind registry; `skill` by default, so every earlier session is a skill) and `parent_id`
(for a plugin's child builds, later; no foreign key, because SQLite cannot add one to an existing table). A session whose kind is no
longer registered can still be read, listed and discarded.

Migration 0009 (slice AK) added `partial_spec` (JSON, nullable): the requirement as far as it was answered after a round that still had questions. The next round keeps an item from it that the model
does not repeat and whose quote is still in the person's words ([build.md](build.md)). It is **not** the approved requirement (`spec` is that and is still set only when the checklist is complete), it is never returned by the API,
and a record that cannot be read as a requirement keeps nothing. A plain `ADD COLUMN`; the downgrade is a plain `DROP COLUMN`.

`jobs`: a sequence id (a higher id is a later job), the session, kind (`understand` or `build`), status
(`queued`, `running`, `succeeded`, `failed`), times, the progress events the UI shows, and the error.

`model_calls` (migration 0002): one row per **attempt** at a model for a session: the session and job, the task
(`extract`, `select`, `design`, `suggest`, `code`, `act`), the tier, provider and model, the attempt number, ok or
error and the error kind, the input and output tokens as the provider reported them (null when it gave none) and the
time taken. **Never any prompt or reply text.** Discarding a build **keeps** its rows (their session is emptied): they are the ledger a person's daily allowance on the server's model is counted from ([per-person-keys.md](per-person-keys.md)), so no code may delete them to hand an allowance back. See [ai-engine.md](ai-engine.md).

**Clean-up of old rows (slice AK, `builder/retention.py`).** Because discarded builds keep their rows the table only ever grew. Rows older than `SKILLFORGE_USAGE_KEEP_DAYS` days (default **90**, `0` keeps everything) are deleted once when the server starts and then at most once in 24 hours (checked whenever a build, suggestion run or Testing Lab run picks its model).
The allowance reads only **today's** rows (UTC), and the clean-up's line is never later than today's midnight whatever the number says, so nothing the allowance counts is touched. A value that is not understood (a negative number, a decimal, text) deletes nothing and is logged; a clean-up that fails is logged and never fails a build.

`scan_runs` (migration 0010, slice AK, [canary-scan.md](canary-scan.md)): one row per behaviour scan, the same shape as `eval_runs`: the entry's kind (skill or agent), name and **version** with its content hash, how many times each task is repeated, the most tasks, whether the control and the drafted task were asked for, how many task runs there are and how many are done (the progress the page polls), the result as plain data (the engine's outcome as a code, its verdict, every task run with its steps and findings, the control runs, what did not run; long text cut), the error and whether a retry can help, and the person it belongs to. It is running work (limits, `working_for`, restart recovery), is erased with its person and is removed with its library entry.

`eval_runs` (migration 0005, [testing-lab.md](testing-lab.md)): one row per Testing Lab run: the kind, skill name and **version** it tested with that
version's content hash (a newer version later does not change what a run is about), how many times each case was repeated, whether the same cases were also run
without the skill, how many cases there are and how many are done (the progress the page polls), the result as plain data (the outcome as a code, the counts,
every case with its replies and checks; replies cut at 3,000 characters), the error and whether a retry can help. Not tied to a builder session, so deleting a
session never touches it. A run that was `working` when the server stopped is marked failed and retryable at the next start.

`suggest_runs` (migration 0004, [repository-page.md](repository-page.md)): one row per suggestion run on the Repository page: its status (`working`, `done`, `failed`), the repository's
folder (**never sent back to a page**), its short name, the optional focus folder, whether ideas were asked for, the result as plain data, the error and whether a retry can help, and
the person it belongs to. Like `eval_runs` it is not tied to a builder session.

`plan_sessions` (migration 0011, [plan-approval.md](plan-approval.md)): one row per Task Plan that is kept: its status (`open` or `approved`), the request as planned, the repository's short name,
the mode (`model` or `facts only`), **the plan as the planner made it** (without the Markdown, which is written again each time the plan is read), the person's answers, a revision number
that moves with every change, when it was approved and **the approval** (the fingerprint of the plan and the answers it covered, the tier, the revision), the events (made, answers saved,
approved, reopened) and, for a plan made again from an earlier one's answers (migration 0012), where it came from. Deleting the earlier plan leaves the new one whole: the link is a plain id.

`task_runs` (migrations 0013 and 0014, [runner.md](runner.md)): one row per in-app run of an approved plan: the plan it was started from and **the approval's fingerprint at that moment**, the tier, the
request, the repository's short name and (never returned) its place, the status (`working`, `paused`, `done`, `stopped`, `failed`) and the outcome code its verdict is written from, a revision that
moves with every person action and every pause (so a click can only act on the state the person saw), the reading and model-token budgets, the run's state, the pause (a question or a budget) while
it waits, the error and whether a retry can help, whether the person asked it to stop, the most lines it may change and, from migration 0016, what the person chose for checks.

`task_checks` (migrations 0015 and 0017, [check-the-change.md](check-the-change.md)): one row per "Check the change" of a run: its run (deleted with the run), the status (`working`, `done`, `failed`), the
outcome code the headline is written from, which tests were chosen, the result as plain data, the error and a fingerprint of the proposals it was made for (so Apply can say what the last check found
about **this** change, and notice a change made after it).

`task_applies` (migrations 0017 and 0018, [apply-change.md](apply-change.md), [branch-commit.md](branch-commit.md)): one row per Apply of a run's change to the person's folder: its run (deleted with the
run), the status (`applying`, `applied`, `interrupted`, `restore_failed`; `undone`, `failed`, `kept` once finished), the files and folders it wrote, a fingerprint of the change, the error and, once a branch
commit was made from it, the commit's state (`committing`, `committed`, `interrupted`), branch name, full commit id, time and error.

`users` and `user_models` (migrations 0006, 0007 and 0008, [accounts.md](accounts.md), [per-person-keys.md](per-person-keys.md); the hosted version, not in use): `users` is one row per person who signed in with
Google: **a random 32-hex id this server made** (never the email, never Google's own id, so a folder named after it can hold nothing odd), Google's stable id (unique: the identity, since an email can change),
the email, name and picture, the first and last sign-in and whether the owner has turned them off. `user_models` is one row per person who brought their own model: provider, model and **the key as
ciphertext with its nonce, never in the clear**, deleted with the person. Since migration 0006 the rows a person makes carry their `user_id`; anything made before, or without a sign-in, belongs to the owner.

Generated files of a session are in `<data folder>\builds\<session id>\<skill name>\` until the session is
discarded; **saving** copies a checked version into the library.

## Changing the schema

The migrations are configured in code (`Database.migrate`), and there is no `alembic.ini`, so there is no ready-made
`alembic revision` command. To change a table: edit `models.py`, then add a file next to
`versions/0001_build_sessions_and_jobs.py` with the next revision id and `down_revision`. Add a column with a plain `op.add_column` and take it away with a plain
`op.drop_column`, as `0006` and every migration after it do: `op.batch_alter_table` rebuilds the table, and with foreign keys on, rebuilding `build_sessions` cascade-deletes
the jobs and usage rows that point at it (see the comments in `0006_accounts.py`). The test
`test_the_migration_creates_exactly_what_the_models_describe_and_is_safe_to_repeat` fails if the models and the
migrations drift apart (and lists the tables it expects, so it changes when a table is added). The migrations are the files in
`versions/`, numbered in order; the folder is the list, and this page states no count of them, because the count is wrong with the next one. In-place changes
of an existing table are done and tested: only `0003` and `0004` use `batch_alter_table`; from `0006` on a change is a plain `ADD COLUMN` or `DROP COLUMN`, and `0009` and the
downgrade of `0006` have tests of their own.
`tests/test_docs_facts.py` fails when a table has no paragraph on this page.

## Limits

- Sessions hold what the person typed, which can be private. The file is only as private as your user account.
- One writer at a time (SQLite). Signing in with Google exists ([accounts.md](accounts.md)), but the hosted version is not in use, and a shared one would need PostgreSQL.
- Not tried on PostgreSQL.
- Sessions are kept until discarded; there is no automatic clean-up yet.
