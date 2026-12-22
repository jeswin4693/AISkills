# Database

What changes while you work lives in a database: **builder sessions** (the conversation, the requirement waiting
for approval, the result) and the **jobs** that serve them. The skill library does **not**: it stays as files with
SHA-256 manifests ([library.md](library.md)), so a file edited behind its back is noticed.

## Where and how

| | |
|---|---|
| Default | SQLite, one file: `%LOCALAPPDATA%\skillforge\skillforge.db` (the per-user data folder: by default never inside a repository or a OneDrive folder). `SKILLFORGE_DATA_DIR` moves it (for `serve` a real environment variable only, not `.env`: [settings.md](settings.md)). |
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

## Back up, restore, move

This is for the owner, on one computer. The data SkillForge makes (the database, your library, your builds) is in **one folder**, the data folder. Copy that folder and you have a backup of it. A few things live outside it: see "What is NOT in a backup" below.

### Where the data folder is

- **Windows:** `%LOCALAPPDATA%\skillforge`, usually `C:\Users\<your name>\AppData\Local\skillforge`. (macOS: `~/Library/Application Support/skillforge`. Linux: `$XDG_DATA_HOME/skillforge`, or `~/.local/share/skillforge`.)
- **Another place:** set the environment variable `SKILLFORGE_DATA_DIR` to a folder. It must be a **real environment variable**, not a line in `.env` (`serve` refuses that: [settings.md](settings.md)). PowerShell, before `python -m skillforge serve`: `$env:SKILLFORGE_DATA_DIR = "D:\skillforge-data"`. It lasts for that window only.
- **To see where it is now**, run this in the `backend` folder: `python -c "from skillforge.graph.store import data_dir; print(data_dir())"`. It shows what that window sees.
- **Do not put it in a synced folder** (OneDrive, Dropbox). A sync program can copy the database file and its `-wal` file at different moments, and then they do not match.
- If you set `SKILLFORGE_DATABASE_URL`, the database is **not** in this folder: back it up with that database's own tools. The rest of this section is then only about the files.

### What is inside

| In the data folder | What it is | Back it up? |
|---|---|---|
| `skillforge.db`, and `skillforge.db-wal` and `skillforge.db-shm` | The database (the tables above): builder sessions, runs, plans, scans, model-call records. SQLite is in WAL mode, so the newest changes can sit in the `-wal` file for a while. After a clean stop only `skillforge.db` is left: the `-wal` and `-shm` files exist while the server runs, or after a crash. | **Yes, every one of them that is there** |
| `library\`, `library-agent\`, `library-plugin\`, `library-mcp\` | Your library: every version of every skill, agent, plugin and MCP server, as files ([library.md](library.md)). | **Yes** |
| `backups\`, `backups-agent\`, `backups-plugin\`, `backups-mcp\` | The old copy that **Install** saves first when it replaces a folder of the same name (`--force` on the command line, **Back it up and replace** in the Install window). | Yes, if you want those old copies |
| `builds\` | The files of each builder session, until you discard the session (`builds\<session id>\`). | Yes |
| `applies\` | The way back of **Apply**: the original files of a change you applied to your own folder, one folder for each apply. It is removed when you press **Undo** or **Keep this change**. | Yes, while a change is applied and not yet kept |
| `users\` | Per-person folders of the hosted version. Not used on your own computer. | Only if it exists |
| `installs\` | Packages saved for **Check the change** (a cache). They are fetched again when needed. About 2 GB at most. | No |
| `checks\`, `commits\` | Working folders that a check or a branch commit leaves while it works. The server removes what is left over when it starts. | No |
| `graphs\` | The graph of each repository you read (a cache, one file for each). Made again when needed. | No |
| `github\` | Copies of public GitHub repositories you read from a link: at most 2 copies for each repository, and at most 12 repositories (a branch counts as another one). | No |
| `server.lock` | The lock that lets only one server use this folder (it says the process id and port of the server holding it). Left in place; it holds no data. | No |
| `skillforge.db.before-<revision>-<UTC time>.bak` | The copy of the database made before an upgrade (see "Restore a copy made before an upgrade"). The newest 3 are kept. | Not needed; keep one if you may go back |
| `llm-cache\` | Remembered model answers. It exists only if `SKILLFORGE_LLM_CACHE=1`. Entries older than 7 days go, at most 500 are kept. | No |

A test (`tests/test_docs_facts.py`) reads the code and fails if the code makes a folder in the data folder that this table does not name.

### Back up

1. **Stop the server first:** press `Ctrl+C` in the window that runs `serve` (a server you started in the background, or whose window you closed, is a Python process: stop that one, for example in Task Manager, and look at its command line to be sure it is the `serve` one). A copy made while the server runs can miss the last changes, because the newest ones may be only in the `-wal` file (and a file can change while you copy it).
2. **Copy the whole folder**, not only `skillforge.db`: `Copy-Item -Recurse "$env:LOCALAPPDATA\skillforge" "D:\backups\skillforge-2026-12-21"` (if you set `SKILLFORGE_DATA_DIR`, copy that folder instead). Use a destination that does **not** exist yet: PowerShell puts the copy **inside** a folder that exists.
3. Start the server again.

### Restore

1. Stop the server (`Ctrl+C`).
2. Do not delete the current folder yet. Rename it: `Rename-Item "$env:LOCALAPPDATA\skillforge" skillforge-old`.
3. Copy the backup back under the old name: `Copy-Item -Recurse "D:\backups\skillforge-2026-12-21" "$env:LOCALAPPDATA\skillforge"`.
4. Start the server. Check the Library and the Builder page. Delete `skillforge-old` when you are sure.

### Move to another computer or folder

1. Stop the server, and copy the whole data folder to the new place.
2. On the new computer, install the code (the same version or a newer one: see "The version rule" below) and make a new `.env` (it is **not** in the data folder).
3. If the folder is not at the default place there, set `SKILLFORGE_DATA_DIR` to it (a real environment variable) before `serve`.
4. A run or a plan that was made for a repository on a folder of the old computer remembers that folder as a path. It cannot read it again unless the folder is at the same path on the new computer. Your library, builds and the old results are not affected.

### What is NOT in a backup (it is outside the data folder)

- **`.env`**: your keys and model settings. It is in the checkout (the top folder of the repository, next to `backend`). Keep a copy somewhere safe and **not synced** ([settings.md](settings.md)).
- **Skills and agents you installed** with Install: `~/.claude/skills`, `~/.claude/agents`, or the folder you chose. The library holds the copy; the installed copy is Claude Code's.
- **Your own projects.** Apply writes into your folder, and it is your folder and your git. The way back is only in `applies\` until you press Keep.
- **The code and its tools:** the checkout itself (git), the Python environment, the web packages (`frontend\node_modules`) and the grammars the `tree-sitter-language-pack` package downloads (it keeps them in its own cache folder, `tree_sitter_language_pack.cache_dir()`).
- **The sandbox:** the WSL distribution that holds Docker, and the Docker images inside it ([sandbox-wsl.md](sandbox-wsl.md)). Without it a script or a project's tests cannot run.

### How big it can grow

- **Model-call records** (counts and timings, never prompts) older than `SKILLFORGE_USAGE_KEEP_DAYS` days are deleted: the default is **90** (`builder/retention.py`, `DEFAULT_KEEP_DAYS`), `0` keeps them for ever. It runs when the server starts and then at most once in 24 hours. Today's records are never deleted. This variable is a real environment variable only.
- **Everything else you make stays until you delete it:** sessions and their `builds\` folder (discard them), plans and task runs with their checks (delete them), and every version in the library (delete the entry: the Testing Lab runs and behaviour scans of that entry go with it). Suggestion runs have no delete: they stay. Nothing deletes them for you.
- **Caches have their own limits** (the table above). `graphs\` has none in code: it holds one small file for each repository you have read.

### Restore a copy made before an upgrade

When the server starts on a database made by an older version, it first makes a consistent copy of `skillforge.db` (SQLite's own backup, which includes what is still in the `-wal` file) in the same folder, named `skillforge.db.before-<old revision>-<UTC time>.bak`, and says so on its start line. The newest **3** copies are kept; older ones are deleted only after an upgrade has finished. No copy is made for a new database, when nothing needs upgrading, or for a database made by a newer version. If the copy cannot be made, the server does not start and nothing is changed. To go back: stop the server, rename `skillforge.db` (and delete `skillforge.db-wal` and `skillforge.db-shm` if they exist), copy the `.bak` file to the name `skillforge.db`, and start the OLD version of the code. Only the database file is copied, not the library or builds.

### The version rule

- **A folder written by an older version** is upgraded **in place** when the server starts (the migrations run, forward only). The upgrade itself cannot be undone, so the server first saves a copy of the database from before the upgrade (see the next section): to go back to the old code, restore that copy.
- **A folder written by a newer version** is **left alone**: the server stops, none of your data is changed, and you get this sentence instead of an error trace: *This data folder was written by a newer version of SkillForge (its database version is not known to this copy), so your data was not changed. Update this copy of the code, or point SKILLFORGE_DATA_DIR at another folder.*

### Two more rules about the server

- **One server for each data folder (slice CP).** `serve` takes a lock on the file `server.lock` in the data folder, after the two quick refusals below and **before it touches anything in the folder**, and keeps it as long as it runs. It is the operating system's own lock, so a server that crashes frees it by itself: there is nothing to clean up. A second `serve` on the same data folder is refused **even on another port**, in these words: *Another SkillForge server is already using this data folder ({data folder}). It is process {process id} on port {port}. Two servers must not share one data folder: the second one would mark the first one's running work as failed and delete its working copies. Close the other server, or point SKILLFORGE_DATA_DIR at another folder.* (The process and port are left out when they cannot be read.) To run two servers at once, give each its own `SKILLFORGE_DATA_DIR`. The lock is on the data folder, not on the database: if `SKILLFORGE_DATABASE_URL` puts the database somewhere else, two servers with different data folders can still share that one database, and nothing refuses the second. Before this, a second server on another port marked the first one's running jobs as "interrupted" and deleted its working copies.
- **A busy port is refused first:** *Port {port} on {host} is already in use. If it is another SkillForge server, close that one (two servers must not use one data folder). If it is another program, pick another port with --port.* If the port is not busy but the system will not open it (on Windows some ports are kept back by the system, and `netsh int ipv4 show excludedportrange protocol=tcp` lists them), it says so instead: *Port {port} on {host} cannot be opened ({what the system said}). Another program may be using it, or the system may keep that port for itself: choose another port with --port.* A port number outside 0 to 65535 is refused in words too.
- **Four server options are real environment variables only for `serve`,** not `.env` (the other commands read `.env` first and would use another folder): `SKILLFORGE_DATA_DIR`, `SKILLFORGE_UI_ORIGINS`, `SKILLFORGE_USAGE_KEEP_DAYS` and `SKILLFORGE_WSL_DISTRO` ([settings.md](settings.md)).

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
- Sessions are kept until discarded; there is no automatic clean-up of them yet (only the model-call records are cleaned by age). How big the data folder can grow, and how to copy it: "Back up, restore, move" above.
