# Developer guide

For a person who wants to change SkillForge AI, not only use it. Short on purpose: every part points at the
document that holds the detail. To run the app, start with [../README.md](../README.md).

## The layout of the Python package

Everything is in `backend/skillforge/`. Each folder does one job:

| Folder | What it does |
|---|---|
| `graph/` | Reads a repository into a graph (files, imports, calls). **No AI here**: it is plain code, so the same input gives the same graph ([graph.md](graph.md)). |
| `suggest/` | Asks a model for ideas, using only facts the graph computed ([suggest.md](suggest.md)). |
| `guide/` | "How does this project work?", read from its README and docs, every quote checked ([how-it-works.md](how-it-works.md)). |
| `build/` | The requirement checklist and the build of a skill ([build.md](build.md)). |
| `builder/` | The sessions behind the Builder page, the runs and the checks (the service layer the API calls). |
| `kinds/` | The kinds of thing that can be built and kept: skill, agent, plugin, MCP server ([component-factory.md](component-factory.md)). |
| `validate/` | Static checks on generated files ([validate.md](validate.md)). |
| `sandbox/` | Runs generated code in a Docker container on Linux; with no container engine it does not run ([sandbox-wsl.md](sandbox-wsl.md)). |
| `canary/` | The behaviour scan: what a model does with a skill, on fake tools ([canary-scan.md](canary-scan.md)). |
| `hookcatalog/` | The catalogue of hooks a plugin can carry ([hook-catalogue.md](hook-catalogue.md)). |
| `evaluate/` | Runs a skill's test cases and grades the replies with code ([evaluate.md](evaluate.md)). |
| `library/` | The stored versions, the risk diff, the re-check ([library.md](library.md)). |
| `evidence/` | Quotes of code that a skill cites, and the check that they still match ([evidence.md](evidence.md)). |
| `conductor/` | The Task Conductor: plan, approval, suite, runner, check, apply, branch commit ([task-conductor.md](task-conductor.md)). |
| `ai/` | The one door to a model: retries, budget, usage rows, redaction ([ai-engine.md](ai-engine.md)). |
| `providers/` | One small adapter for each model company ([ai-engine.md](ai-engine.md)). |
| `settings/` | What the Settings page reads and writes ([settings.md](settings.md)). |
| `db/` | The SQLite database and its upgrades ([database.md](database.md)). |
| `api/` | The local web API (FastAPI) the pages call ([api.md](api.md)). |

The web pages are in `frontend/src/app` (one folder for each page) and `frontend/src/components`; how they are built is in
[ui.md](ui.md). Tests are in `backend/tests/` and `frontend/src/**/*.test.ts(x)`; the real-browser test is in `frontend/e2e/`.

## Run the tests

Run the Python commands from `backend/` with the virtual environment's Python (set up in the README).

```powershell
python -m pytest -n 6                      # all backend tests on 6 workers: the check before a commit
python -m pytest -n 6 -m "not real_git"    # the quick loop: leaves out the tests that start a real git
python -m pytest tests\test_languages.py   # one file, one after another
```

From `frontend/`:

```powershell
npm run typecheck     # TypeScript, no emit
npm test              # unit tests, no browser
npm run build         # then:
npm run e2e           # a real Edge browser against the real API (a scripted fake model: no key needed)
```

`-n` is typed on the command line and is never put in `pyproject.toml`. Tests are offline (see the rules below).

**Every gate in one run** (types, web tests, backend, browser, Linux git; one table at the end):

```powershell
python scripts\gates.py                 # everything that can run on this computer
python scripts\gates.py --quick         # types, web tests and the backend without the real-git tests; not the full check before a commit
python scripts\gates.py --live          # also the opt-in live tests (the real Docker sandbox and the real network: no model and no key)
python scripts\gates.py --only a,b      # only the gates you name
python scripts\gates.py --fail-fast     # stop at the first gate that fails
```

A gate that did not run is shown as "not run", never as passed. How long a run takes, what each gate needs and how to read
the table: [run-every-gate.md](run-every-gate.md).

## The rules, in plain words

The full list is in [../CLAUDE.md](../CLAUDE.md). The ones you will meet first:

- **The graph has no AI.** A link is proven (`resolved`) or a name-only `guess`; guesses never count toward risk or coverage.
- **Models see only facts that code computed.** An idea must cite graph nodes that exist. Existence is checked; the reasoning is not.
- **Code judges, models answer.** A skill's test replies are graded by the checks in `evaluate/grade.py`, never by asking a model.
- **Generated code is untrusted.** It runs only through `skillforge.sandbox`, which fails closed: no Linux container engine means it does not run.
- **Git is started in three places only**: `conductor/gitrun.py`, `graph/gitenv.py` (read-only questions) and `conductor/checks.py`.
  A test that starts a real git uses `isolate_git` from `tests/gitkit.py`, so it never reads your own git settings.
- **Every model call names its task and goes through `skillforge.ai`**, never straight to a provider. Settings are read only in
  `service_from_env`. Which model a call uses is decided in one place, `ModelAccess.provider_for`.
- **A check is "passed" only if it ran.** Every report lists what did not run.
- **Tests are offline.** They use `MockProvider`, never a hosted model, and never read the real `.env`.
- **Keys** come only from the environment or the git-ignored `.env`. Never commit, print or document one.
- **After each change:** tests pass, README and [roadmap.md](roadmap.md) and the feature's own document are updated.

## Add something

**A model provider.** Add a row to `SUPPORTED` in `providers/factory.py` (the name of its key variable and its base URL) when the company
speaks the common OpenAI style of API. The Settings page learns the new key from `key_variables()` in `settings/catalogue.py`.
A company with its own style needs a small adapter class next to the others in `providers/`, wired in `build_provider`
(look at the Anthropic one). Never hard-code a model name: test a model with a real call (`python -m skillforge models --test`).

**A Python package.** Put it in `backend/requirements.txt` with an exact version (`name==version`), install it with the README's command (it ends with `-c backend\constraints.txt`), run the gates, then make `backend/constraints.txt` again with `uv pip freeze` (its header says how): a test fails when the file and the installed packages differ.

**A language for the graph.** Add its file endings to `EXTENSIONS` in `graph/languages.py` (the grammar must exist in `tree-sitter-language-pack`). That alone gives the honest level `basic`:
definitions and duplicate detection. To read it at `standard`, add a spec to `SPECS` in `graph/extract_generic.py` and tests in `tests/test_languages.py`, and only then its name to `STANDARD_LANGS`
(a name there without a spec claims more than the code gives; a test keeps the two lists the same). Say the honest level in [languages.md](languages.md).

**A kind of thing to build.** Add an entry to `KINDS` in `kinds/__init__.py`, with a class that extends `Kind` in `kinds/base.py`. A kind
writes four things: `name_of`, `personal_dir`, `understand` and `build`. Details: [component-factory.md](component-factory.md).

**A page.** Add a folder with a page file (named page.tsx) under `frontend/src/app`, a row in the menu list in `frontend/src/components/AppShell.tsx`,
and a section in [ui.md](ui.md). Call the API only through `frontend/src/lib/api.ts`.

## The data folder

Everything the app stores is in one folder: `%LOCALAPPDATA%\skillforge` on Windows. Set `SKILLFORGE_DATA_DIR` to use another one.
Back it up before you update (docs/database.md#back-up-restore-move, [database.md](database.md#back-up-restore-move)). What is in it:

| Name | What it holds |
|---|---|
| `skillforge.db` | The database: sessions, runs, plans, scans, records of model calls. (SQLite also makes `skillforge.db-wal` and `skillforge.db-shm` beside it.) |
| `skillforge.db.before-<revision>-<UTC time>.bak` | The copy of the database made before an upgrade; the newest 3 are kept. Keep one if you may go back ([how](database.md#restore-a-copy-made-before-an-upgrade)). |
| `server.lock` | The lock that lets only one server use this folder. Left in place; it holds no data. |
| `library` | Every stored version of every skill, as files. Agents, plugins and MCP servers are in `library-agent`, `library-plugin` and `library-mcp`. |
| `backups` | The old copy that Install saves before it replaces a folder (and `backups-agent`, `backups-plugin`, `backups-mcp`). |
| `builds` | The files of each Builder session, until you discard it. |
| `applies` | The way back of an applied change, until you press Undo or Keep this change. |
| `graphs` | A cache: the graph of each repository you read. Made again when needed. |
| `github` | Copies of public GitHub repositories you read from a link. |
| `installs` | A cache of packages saved for "Check the change". |
| `checks` | Working folders of a check, removed when the server starts. |
| `commits` | Working folders of a branch commit, removed when the server starts. |
| `llm-cache` | Remembered model answers. Exists only if `SKILLFORGE_LLM_CACHE=1`. |
| `users` | Per-person folders of the hosted version. Not used on your own computer. |

The full table, with what is safe to delete, is in [database.md](database.md).

## Where to read next

- What exists and what is next: [roadmap.md](roadmap.md) (the source of truth).
- The development machine's notes: [environment-notes.md](environment-notes.md).
- The API in full: [api.md](api.md). The pages: [ui.md](ui.md).
