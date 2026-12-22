# AISkills (SkillForge AI)

An open-source platform that **understands repositories**, **suggests ideas** grounded in them, and **builds
reusable AI skills** from plain-English requirements.

Status: **Understand, Suggest, Build (with a test harness, `eval`), Safety (static checks and a sandbox), Scripts, the skill Library (versions, risk diff, rescan), the read-only Task Plan, a local API with a database, the web UI (Builder, Library, Plugins, Repository with a drawn architecture map, and Settings), one model service with backup models, the hosted version, and the foundation for more kinds of builder (the kind registry), the Agent Builder and the Plugin Builder are built and tested (the MCP builders were built and then removed in slice AY: this app reads and checks MCP servers, it does not make them). The main paths were run live with Gemini (Groq as a backup, the hosted image in Docker).** The behavioural canary scan is built too (slice AG, below), and so is **Sign in with Google with one library per person** for the hosted version (slice AH, below), with **each person's own model key and a daily allowance on the server's model** (slice AI, below) and **limits per person with an owner's People page** (slice AJ, below), and then **a completion batch** (slice AK, below): deleting and erasing, the behaviour scan on a web page, and four smaller things. The function-level graph ("Who calls what"), the Task Plan page and the runner that proposes, checks, applies and commits a change are built too (slices AL to AZ, below). Not built, on purpose: any real host (this project is used on one computer; the hosted version was run only in Docker on this machine), and Node servers inside plugins (they went with the MCP builders in slice AY).
See [docs/roadmap.md](docs/roadmap.md). To try every feature yourself, step by step, with sample files and a practice library that leaves
your real one alone: [docs/try-it-yourself.md](docs/try-it-yourself.md). To work on the code (the layout, the tests, the rules, how to add a provider, a language or a kind):
[docs/developer-guide.md](docs/developer-guide.md).

```
 Repo --> UNDERSTAND --graph facts--> SUGGEST --ideas with evidence--> BUILD --> skill packages
          (no AI)                     (AI + graph)                      (AI + templates)
```

## Quick start

The shortest way from a fresh clone to the app on your own screen. The graph and the facts-only ideas need **no key**; a model key is only for the parts that ask a model (Suggest, the Builder, the Testing Lab, the behaviour scan, the Task Plan). The steps below were done on a fresh clone in the first end-to-end walk ([the record](docs/superpowers/plans/2026-12-08-first-walk-slice-bb-task-4.md)).

### What a new Windows computer needs

Install these first. The table says what each one is for and what happens when it is missing, because a missing tool does not stop the whole app: only the parts that use it.

| Tool | Which version | What uses it | If it is missing |
|---|---|---|---|
| **Git** | Any recent version. An old git ignores some protections of the graph's guarded reads ([docs/guarded-git-reads.md](docs/guarded-git-reads.md) says which versions). | Getting the code (`git clone`, `git pull`); the graph's history facts; the Task Conductor's patch check and its **Put it on a new branch** step. | The graph still reads a folder (it walks the files itself) and says: "No git history, so files that change together are unknown." **Check the change** says: "git was not found on this computer, so the patch could not be tried." **Put it on a new branch** says: "git was not found on this computer." Apply, Undo and Keep use no git. Reading a public GitHub link downloads a zip and needs no git. |
| **Python** | **Python 3.13**: everything was built and tested on it, and the Docker image uses it. The pinned packages ask for at least Python 3.11, so 3.11 and 3.12 may work, but nobody has tried them. `pyproject.toml` names no version. | The whole backend: the commands, the API, the tests. | You do not need Python on your `PATH`: `uv` installs it (Python 3.13) into the venv, and every command here uses the full path of the venv's Python. A bare `python` is the computer's own Python, which does not have this project's packages. |
| **uv** | Any recent version. It is a Python installer from Astral, not part of Python and not part of this repository ("Good to know" below says where it comes from). | Making the venv and installing the packages (steps 1 and 2 below). | Step 1 cannot run. Install `uv` first. |
| **Node.js** (it brings `npm`) | **Node 22.12 or newer.** Next.js, the web UI's framework, needs at least 20.9; the unit tests (vitest) need 22.12 (their rule in the lock file is `^22.12 || ^24 || >=26`, so not Node 23 or 25); the Docker image uses 22. | The web pages and their tests (`npm run dev`, `npm test`, `npm run e2e`). | The commands, the API and the graph work without it. Only the pages and the web tests need Node. |
| **Docker inside WSL** | Linux containers only. Native Windows containers are refused on purpose. Setup and checks: [docs/sandbox-wsl.md](docs/sandbox-wsl.md). | Running a skill's own scripts (`build --scripts`, a script test on import), a project's own tests in **Check the change**, and installing its packages for a check. | `python -m skillforge sandbox-status` prints `UNAVAILABLE:` and says why. Those steps do not run, and never run on your computer directly. A skill whose scripts never ran is marked DRAFT. The Task Plan page says: "This server has no sandbox to check a change in." Everything else works. |
| **A model key** | A key for one provider (Gemini has a free one with limits). | Everything that asks a model. | The pages and the commands say so plainly and say what to do. |

**PowerShell says it cannot run a script.** Windows may be set to run no scripts. A `.ps1` file from this repository then stops with a message like this one:

```
File C:\path\to\AISkills\scripts\frontend-node-modules.ps1 cannot be loaded because running scripts is disabled on this system.
```

The one fix, for this single run and with no change to your settings: put `-ExecutionPolicy Bypass` in front of `-File`, for example `powershell -ExecutionPolicy Bypass -File ..\scripts\frontend-node-modules.ps1`. The only `.ps1` scripts are `scripts\frontend-node-modules.ps1` (below), `scripts\linux-tests.ps1` ([docs/linux-tests.md](docs/linux-tests.md)) and `scripts\make-try-samples.ps1` ([docs/try-it-yourself.md](docs/try-it-yourself.md)); every other command here is plain Python, `npm` or `git`.

### The steps

```powershell
# 1. Get the code and the Python side
git clone https://github.com/jeswin4693/AISkills
cd AISkills
uv venv C:\dev\venvs\aiskills --python 3.13
uv pip install --python C:\dev\venvs\aiskills\Scripts\python.exe -r backend\requirements-dev.txt -c backend\constraints.txt

# 2. Try it with no key: read any folder into a graph, and get ideas from its facts only
cd backend
C:\dev\venvs\aiskills\Scripts\python.exe -m skillforge graph stats ..\some-folder
C:\dev\venvs\aiskills\Scripts\python.exe -m skillforge suggest ..\some-folder --facts-only

# 3. Add a model (for everything that asks one): copy the example, fill in three lines, test it
Copy-Item ..\.env.example ..\.env
#    in .env set LLM_PROVIDER, LLM_MODEL (a model your key can use) and the key for that provider
C:\dev\venvs\aiskills\Scripts\python.exe -m skillforge models --test

# 4. The web app: the API in one terminal, the pages in another
C:\dev\venvs\aiskills\Scripts\python.exe -m skillforge serve        # http://127.0.0.1:8000/api/docs
cd ..\frontend
npm install                                                          # once
npm run dev                                                          # http://127.0.0.1:3000
```

Later sections write `python -m skillforge ...` for short: run those with the same full path as above.

### Good to know

- **The very first command** after installing is slower than later ones, because Python builds its caches; wait it out once.
- **Where `uv` comes from.** `uv` is a Python installer from Astral. It is not part of Python and not part of this repository. To get it, follow the "Installation" page of the official uv documentation (docs.astral.sh/uv).
- **Two ports, and no start script.** There is no start script for local use: you start two programs by hand (step 4). The API listens on port 8000 and only on `127.0.0.1` (`serve --port N` changes it); the pages are on port 3000 (`npm run dev` fixes `--port 3000` and `--hostname 127.0.0.1`). `deploy/start.sh` belongs to the hosted Docker image and is not used here.
- **After every `npm install` in `frontend/`, run `powershell -File ..\scripts\frontend-node-modules.ps1`** (from `frontend/`). It matters when your copy of the repository is inside a synced folder such as OneDrive: `node_modules` is about 12,000 files and the web build keeps a cache that changes all the time, and npm puts both back as real folders on every install, so OneDrive would sync all of it. The script moves them to `C:\dev\frontend` and leaves a link (a "junction": a folder shortcut that needs no admin rights) in their place. It is safe to run at any time ([frontend/README.md](frontend/README.md)).
- **One server at a time.** `serve` refuses to start when its port is busy ("Port 8000 on 127.0.0.1 is already in use ..."): close the other server first, or choose another port with `--port` if another program holds the port. A second SkillForge server on the same data folder is refused, even on another port (it would mark the first one's running jobs as "interrupted"): close the other one, or point `SKILLFORGE_DATA_DIR` at another folder.
- **Four server options are real environment variables only:** `SKILLFORGE_DATA_DIR`, `SKILLFORGE_UI_ORIGINS`, `SKILLFORGE_USAGE_KEEP_DAYS` and `SKILLFORGE_WSL_DISTRO` are read by `serve` only from a real environment variable (the other commands read `.env` first, so a line there would send them to another folder than the server), and `serve` stops if one is written there. In PowerShell: `$env:SKILLFORGE_UI_ORIGINS = "http://127.0.0.1:<port>"` before `serve` (you need this when you open the pages on another port than 3000; the cross-origin rule is strict on purpose). Details: [docs/settings.md](docs/settings.md).
- **The server's log is in its window only.** `serve` prints what it logs in the window and writes no log file. To keep the log, redirect that window's output to a file in your shell.
- **Your data is in one folder** (by default `%LOCALAPPDATA%\skillforge`): the database, your library, the builds and some caches. It only grows: what you make stays until you delete it. You can discard a build session, delete a kept plan, a Task Plan run and its checks, and a whole library entry (with every version: one version cannot be deleted alone). Testing Lab runs, behaviour scans and suggestion runs have no Delete: Testing Lab runs and scans go when you delete their library entry, suggestion runs stay. Model-call records are kept 90 days by default. What is inside, how to back it up, restore it and move it, and how big it can get: [Back up, restore, move](docs/database.md#back-up-restore-move). The `.env` file with your keys is **not** in that folder.
- With no model set up, the pages and the commands say so plainly and say what to do. The full setup, with the tests, is under [Setup](#setup) below, and the guide for working on the code is [docs/developer-guide.md](docs/developer-guide.md).

### Update to a newer version

When the repository has new commits, update like this. Your `.env` (your keys) is not in git, so a pull leaves it alone.

1. **Stop** the two programs: Ctrl+C in the `serve` window (it says "Ctrl+C stops it") and in the `npm run dev` window.
2. **Back up the data folder first** (`%LOCALAPPDATA%\skillforge`, or the folder `SKILLFORGE_DATA_DIR` names): [Back up, restore, move](docs/database.md#back-up-restore-move).
3. `git pull`
4. Install the packages again (the constraints file keeps every package, also the ones underneath, at the tested version); this only changes what the new commits changed: `uv pip install --python C:\dev\venvs\aiskills\Scripts\python.exe -r backend\requirements-dev.txt -c backend\constraints.txt`
5. In `frontend/`: `npm install`, then `powershell -File ..\scripts\frontend-node-modules.ps1` (npm puts `node_modules` back as a real folder; the script moves it out of OneDrive again). If you run the production build (`npm run build`, then `npm start`), build again.
6. Start `serve` and `npm run dev` as in step 4 above. **The database upgrades itself when `serve` starts** (the new tables and columns are added in place, forward only: the upgrade itself cannot be undone, so the server first saves a copy of the database next to it, `skillforge.db.before-<old version>-<time>.bak`, and keeps the newest 3; [Restore a copy made before an upgrade](docs/database.md#restore-a-copy-made-before-an-upgrade) says how to go back, and step 2 is still your own full copy). If the data folder was written by a newer version than your code, `serve` refuses to start and says so, and your data is not changed.

## Where it is going: more than skills (the Component Factory)

The builder was grown into three builders that share one app, one database, one library and one model service:
a **skill** builder, an **agent** builder (a Claude Code subagent file) and a **plugin** builder (assembled from
what is in your library). A fourth, an **MCP-server** builder, was built and then dropped (slice AY): MCP servers are read and checked here, not made.
The approved plan, the phases and the rules are in [docs/component-factory.md](docs/component-factory.md).

**Phase 0, the foundation, is built.** Nothing changes for skills; the app is ready for a second kind:

- **A kind registry** (`skillforge/kinds/`): what the app can build, the checklist a requirement of that kind must fill, and
  where it installs. Today it holds four kinds: the skill, the agent, the plugin and the MCP server (a library kind only: nothing builds one since slice AY).
- **One library per kind.** The skill library stays exactly where it was; every other kind gets its own folder, so names
  never collide. A kind is only ever a key looked up in the registry, never part of a file path.
- **The static checks take a kind.** Every check runs for every kind; only the check of the definition file (for a skill,
  `SKILL.md`) belongs to the kind.
- **Builder sessions remember their kind** (database migration 0003), and the builder runs that kind's own reading and
  building steps.
- **The API:** `GET /api/kinds`, `?kind=` on every library route, rescan and validate, and a `kind` when starting a build.
  An unknown kind is a plain 400 that names the kinds there are.
- **The web Builder** shows a kind picker as soon as there is more than one kind that is built by describing it, and a kind
  badge on past builds. Skills looked exactly the same when there was only one kind.
- **Two small skill improvements:** a skill's permissions are written into `SKILL.md` as `allowed-tools` by code, and the
  checks warn about front-matter keys that Claude Code does not know (both described below).

**Phase 1, the Agent Builder, is built on top of it** ([docs/agent-builder.md](docs/agent-builder.md)): pick **Agent** in the Builder
(or `"kind": "agent"` in the API) and describe a Claude Code subagent. You get an `AGENT.md` whose `tools` line is written by code
(never empty, never every tool), with your rules and acceptance criteria carried in word for word, checked, kept in its own library,
exported, and installed as one file in `~/.claude/agents`. The Library has an Agents tab. Not yet: a run against a live model,
`eval` for agents, an agent flow in the real browser, `--kind` on the command line.

**Phase 2, the Plugin Builder, is built too** ([docs/plugin-builder.md](docs/plugin-builder.md)): a plugin bundles skills and agents so Claude Code can add them
in one step. It is **composed, not described**: no conversation and no model. On the **Plugins** page you pick skills and agents from your library, and the app writes the plugin
folder (manifest, a local marketplace file, `skills/`, `agents/`, a README) and works out, by code, what it can do on your machine before you keep it. A damaged or failing
component is refused, reserved names are refused, and the version moves only when the content does. A plugin built this way passes Claude Code's own
`claude plugin validate --strict`. **Phase 4a (2026-11-23) lets a plugin carry MCP servers** from your MCP library: the composer writes `servers/<name>/`, a `.mcp.json` that starts each, and one secret
`userConfig` option for every environment variable a server reads (Claude Code asks for it when the plugin is enabled; no value is ever written to a file). What each server can do is read from its code and said plainly,
a plugin from outside that starts anything it does not ship is warned about with the command shown, and the risk diff calls a new server or a changed start command riskier. Claude Code's own validator accepts
such a plugin. **Phase 4b (2026-11-23) lets a plugin carry hooks, from a fixed catalogue only** ([docs/hook-catalogue.md](docs/hook-catalogue.md)): block secret files, block forced git pushes, log which tools were used. Nobody types a
hook and no model writes one: each is a short script from SkillForge, shipped unchanged, with only typed options that cannot become code. It is described plainly (it runs on your machine, with your permissions), recognised only when it is exactly the catalogue's,
and called riskier by the risk diff. **Real Claude Code ran them:** the two blocking hooks blocked a read of `.env`, a notebook edit and a force-push (also inside `bash -c`), an ordinary read passed, and the log hook wrote its line. That run also found that a guard
which cannot start (no Python on the PATH) **let the action through without telling anyone**, so every guard now fails closed (`onFailure: block`). A real install (in an isolated config folder, so your settings were untouched) started the plugin's MCP servers and passed them their option.
**Two independent reviews** then found real holes (a file named `.MCP.JSON` or `server.py.` that Windows treats as another file, a module planted beside a hook script, force-push shapes the guard missed): they are fixed and tested, and the guards' remaining blind spots are listed in
[docs/hook-catalogue.md](docs/hook-catalogue.md). A hook is a policy aid, not a security boundary. Not yet: an interactive-session check, macOS and Linux, and hook types other than commands.

**MCP servers are read and checked here, not made** ([docs/mcp-servers.md](docs/mcp-servers.md)). Phases 3 and 3b were MCP *builders* (Python and Node); the owner dropped them on 2026-12-07 (slice AY): they made only small, text-only tool servers, and a tool that reaches the network could only ever be a DRAFT. **What stays:** the **MCP servers** tab in the Library, where you import a Python server somebody else wrote and it is checked by reading its code (anything that starts programs, builds code from text, loads native code or carries a key **fails**; network and file writes **warn**), kept as versions with a risk diff, exported and installed into a folder; and a plugin that carries a server from the library (Phase 4a). The checks are a reading by syntax and **cannot prove a file safe**: read a server you did not write before you add it. The old builders are in git (`git show b40eb3d:docs/mcp-builder.md`).

**Skills can now cite code and be rechecked against it** (slice V, [docs/evidence.md](docs/evidence.md)): a skill carries an `evidence.json` listing the files and functions it names, with the facts the graph had
(structure, resolved callers and callees, a file's symbols and importers, the commit and whether the tree had uncommitted changes). `library recheck NAME --repo PATH` later says, with names, what is **missing**, **moved** (one candidate, never applied for you),
**changed** (a new caller, a changed structure) or only **edited**; `library refresh` records today's facts after you have read the skill against the changed code. It is deterministic (no model, nothing is run) and checks that cited facts still hold,
**not that the skill's advice is right**. A skill built from a suggestion with `build --from-suggestions ... --repo PATH` carries the idea's cited places from the start. A real build with the configured model did that end to end, and a recheck on a changed clone of this repository
named the renamed function, the new caller and the changed structure (and exposed a flaw that is now fixed: a commit id alone hid uncommitted changes). **One independent review** found four wrong "holds" (a removed decorator, a class whose bases or methods changed, a file whose function bodies were all rewritten, a caller swapped inside a long list), escape sequences from a hostile file reaching the terminal and a privacy claim that was false for `install`; they are fixed test-first and the report now says what a place records and what it does not check. Evidence names a private repository's code, so `export --without-evidence` leaves it out, `install` keeps it in the library and a plugin never ships it. The web Repository page records it too (below), and a skill's library page lists the code it cites and can recheck it. Not yet: citing more places or refreshing from a page.

**What is next, in this order:**

1. **The MCP builders were removed (slice AY).** Node servers and the Streamable HTTP transport went with them; the library kind and plugins that carry a Python server stay.
2. **Phase 4 is built** (4a: MCP servers in plugins; 4b: hooks from a catalogue). A larger catalogue, `SessionStart` context hooks and a managed Python environment are possible later, none planned.
3. **All three differentiators are built:** the risk diff and rescan, code-level evidence with drift detection (slice V), and **the behavioural canary scan** (slice AG, below)
   ([docs/differentiators.md](docs/differentiators.md)).
4. **The Repository page, the Settings page, reading a repository from a GitHub link and the drawn architecture map are built** (slices W, X, Y and Z, below), and so is the function-level graph (slice AL: "Who calls what").

The live list, with what was verified, is [docs/roadmap.md](docs/roadmap.md).

## Layout

```
AISkills/
├── backend/                  # the Python program, its tests and its package lists
│   ├── skillforge/graph/     # repository graph: parse, resolve, query (no AI)
│   ├── skillforge/suggest/   # review and ideas over graph facts (AI), every suggestion cites real graph nodes
│   ├── skillforge/build/     # requirement checklist, skill design, rendering, quality checks, scripts
│   ├── skillforge/evaluate/  # the test harness: a skill's test cases run against a model, graded by code
│   ├── skillforge/validate/  # static checks on any skill folder (run nothing)
│   ├── skillforge/sandbox/   # the Linux Docker sandbox that generated scripts run in (fails closed)
│   ├── skillforge/canary/    # the behaviour scan: what a model DOES with a skill or agent, on fake tools and planted fake secrets (docs/canary-scan.md)
│   ├── skillforge/kinds/     # the kind registry: what the app builds (skill, agent, plugin and, library-only, MCP server) and each one's checklist
│   ├── skillforge/hookcatalog/ # the only hooks a plugin may carry: three fixed scripts, typed options, pinned hashes
│   ├── skillforge/library/   # versions per kind: import (checked), diff + risk diff, rescan, rollback, export, install, cite/recheck/refresh (no AI)
│   ├── skillforge/evidence/  # the places a skill cites + the graph's facts about them, and the recheck (docs/evidence.md; no AI)
│   ├── skillforge/guide/     # "how it works": reads a repository's README and docs and checks every quote (docs/how-it-works.md)
│   ├── skillforge/ai/        # the one model service: model by task, retries, usage, redaction, backup models
│   ├── skillforge/providers/ # the model adapters (Gemini, OpenAI-compatible, Anthropic) and a mock for tests
│   ├── skillforge/settings/  # the Settings page: the list of settings, the rules for a value, the writer of .env
│   ├── skillforge/api/       # local HTTP API (FastAPI), localhost only; the hosted mode adds a sign-in
│   ├── skillforge/builder/   # the builder as a database-backed conversation with background jobs
│   ├── skillforge/db/        # SQLAlchemy models + Alembic migrations (SQLite first)
│   ├── skillforge/conductor/ # the Task Conductor: plan, answers, approval, suite, runner, check, apply, branch commit
│   ├── skillforge/cli.py     # `python -m skillforge ...`
│   ├── tests/                # offline tests, no key or network needed
│   ├── scripts/              # Step 0 smoke test for the LLM provider
│   ├── requirements.txt      # the packages the program uses, each pinned to an exact version
│   ├── requirements-dev.txt  # the same, plus the test tools
│   └── constraints.txt       # every package of the tested environment, exact (used with -c)
├── frontend/                 # web UI: Next.js + React + TypeScript + Tailwind (talks to the API)
│   ├── src/app/              # one folder for each page; the folder's name is the page's address
│   ├── src/components/       # the parts the pages are made of
│   ├── src/lib/              # plain functions: the API client and the rules (unit tested)
│   ├── e2e/                  # the browser test: real Edge, real API, a scripted fake model
│   └── package.json          # the scripts: dev, build, typecheck, test, e2e
├── docs/                     # roadmap, component factory plan, design docs per slice, decisions, environment notes
│   └── superpowers/          # the design and the plan of each slice, and the records of the end-to-end walks
├── scripts/                  # `gates.py` (every check in one run), the Windows .ps1 helpers, the WSL setup
├── deploy/                   # the hosted version's web-server settings and start script (not used locally)
├── Dockerfile                # the hosted version: one image with the pages and the API
├── docker-compose.yml
├── docker-compose.https.yml
├── .env.example
├── CLAUDE.md                 # the rules for working here
└── README.md
```

## Understand a repository

Works on repositories in many languages: full support for Python and TypeScript / JavaScript, standard support
for Java, Go, Rust, C, C++, C#, Ruby, PHP and Kotlin, and basic support (definitions and duplicate detection)
for 30+ more. See [docs/languages.md](docs/languages.md) or run `python -m skillforge languages`. Needs no AI
and no key. A TypeScript or JavaScript import written with a path alias (`@/lib/api`) is followed through the nearest
`tsconfig.json` or `jsconfig.json` (slice BW; what is read and what is not: [docs/graph.md](docs/graph.md)).
What the graph leaves out is said in its notes, never silently (slice BX): a source file over 1,000,000 bytes, git history beyond the
newest 1,500 commits, and co-changing pairs beyond the strongest 4,000.

```powershell
cd backend
python -m skillforge graph stats      C:\path\to\repo
python -m skillforge graph impact     C:\path\to\repo src/service.ts
python -m skillforge graph callers    C:\path\to\repo parse --depth 2
python -m skillforge graph duplicates C:\path\to\repo
python -m skillforge graph hotspots   C:\path\to\repo
```

Every answer says how sure it is (proven link, or a name-only guess), and the limits are stated in
[docs/graph.md](docs/graph.md). Nothing is written into the repository you analyse (slice CD made this true for git too: `git status` used to refresh your `.git/index`, and a repository's own settings could start a program through the graph's git reads; both are closed and tested, see [docs/guarded-git-reads.md](docs/guarded-git-reads.md)).

## Get AI suggestions for a repository

The model only sees facts computed from the graph, and a suggestion that cites nothing real is dropped
([docs/suggest.md](docs/suggest.md)). Needs a provider key in `.env`.

```powershell
cd backend
python -m skillforge suggest C:\path\to\repo --facts-only   # no AI, no key: just the facts
python -m skillforge suggest C:\path\to\repo                # refactor / test / risk findings + skill ideas
python -m skillforge guide C:\path\to\repo                  # how the project works, from its README and docs (parts, layers, routes; every quote checked)
```

## Build a skill

Describe what you want. It asks only what is missing, waits for your approval, then writes a skill folder and
a report that says what was checked and what was not ([docs/build.md](docs/build.md)). Needs a provider key.

```powershell
cd backend
python -m skillforge build "A skill that finds duplicate functions in a TypeScript repository and suggests safe refactors."
python -m skillforge build --from-suggestions report.json --pick 1   # start from an idea found by `suggest`
python -m skillforge build "A skill that counts TODO and FIXME comments in a folder." --scripts
```

The skill it writes is built to work well and cost little to use: its description says *when* to use it (built by code from
trigger phrases), your rules and acceptance criteria are carried into `SKILL.md` word for word with a done-when list and a
worked example, what is only for people lives in the README, and the result says what it costs in tokens (an estimate).
Checks warn about vague wording, an input no step uses and similar weaknesses ([docs/build.md](docs/build.md)).

If the skill needs files, commands or the network, the permissions it asks for are written into `SKILL.md` as
`allowed-tools`, by code and in a fixed order (`read_files` is `Read Grep Glob`, `write_files` is `Edit Write`,
`run_commands` is `Bash`, `network` is `WebFetch WebSearch`). That is a **grant**: Claude Code lets the skill use those
tools without asking while it is active, and `Bash` is not narrowed to the skill's own scripts. A skill that is only text
gets no `allowed-tools` line at all. The format was not tried against a live Claude Code.

Does the skill actually help? `build --eval` (or `python -m skillforge eval <skill-folder>`) runs the skill's own test
cases against a model **with the skill and without it**, and code grades the replies by simple checks (a model never
judges). It says whether the skill helped, adds nothing for the tokens it costs, or made things worse. It works for
skills that are only text; a skill that reads files or runs commands cannot be tested this way
([docs/evaluate.md](docs/evaluate.md)).

Those checks can no longer be passed by saying nothing (slice BY). An empty reply now fails every check; a test case whose
checks only say what a reply must *not* do (a title limit, a line limit) is marked **weak** and does not count toward the 3 cases
a verdict needs; a quality warning says when a skill's worked example breaks its own test; and a clean behaviour scan of one
run per task says it was one run and how to repeat it (`--runs 3`). What this still misses is in the Limits of
[docs/evaluate.md](docs/evaluate.md) and [docs/canary-scan.md](docs/canary-scan.md).

With `--scripts` the skill can ship helper scripts. Every script case runs in the Linux sandbox, and a skill whose
scripts never ran is marked DRAFT ([docs/scripts.md](docs/scripts.md)).

## Build an agent

The same conversation builds a Claude Code **subagent**: in the web Builder choose **Agent**, describe the job you want to hand
it, answer only what is missing (the questions are worded for an agent: what it is given, what it reports back, what it may
touch), approve the requirement, and save it. The agent file is `AGENT.md`; installing it writes one file,
`~/.claude/agents/<name>.md`, and never replaces one without asking ([docs/agent-builder.md](docs/agent-builder.md)).

What code decides, not the model: the `tools` line (at least `Read, Grep, Glob`, more only if the design asked for it, and
anything beyond reading is flagged for you to read), the front matter, and that your own rules and acceptance criteria appear in
the file word for word. What is not done: its test cases are not run against a model, and no live-model run of this builder has
been made yet.

## MCP servers (checked, not made)

This app does not make MCP servers. To check one somebody else wrote, open the **Library**, choose the **MCP servers** tab and import a `.zip` of its folder (a `server.py`): the checks read the code and nothing is run, and it is kept as a version ([docs/mcp-servers.md](docs/mcp-servers.md)). The app never adds a server to Claude Code for you: that command changes your settings, so you run it.

## Compose a plugin

Open **Plugins** in the web pages, give the plugin a name and a one-line purpose, tick the skills, agents, MCP servers and hooks to include and press **Preview the plugin**. You see its files,
**what it can do on your machine** (every tool its parts grant, every script it ships, every program an MCP server starts and every hook that runs, worked out by code) and every check. **Keep this plugin** stores it in the
library's Plugins tab, where you can export it as a zip or install it from a folder. Its README has the two commands that add it to Claude Code:
`claude plugin marketplace add "<folder>"` and `claude plugin install <name>@<name>-local` (and, for MCP servers, the `pip install -r` lines and the `--config` option names). The app never writes Claude's settings: adding it is your command
([docs/plugin-builder.md](docs/plugin-builder.md)).

## Check any skill folder

Static safety and structure checks that run nothing, for skills made here or downloaded
([docs/validate.md](docs/validate.md)). Scripts are never run unless a Linux sandbox is available, and never on
your machine directly. It also warns about front-matter keys that Claude Code does not know: Claude Code ignores them
without a word, so a typo such as `allowed_tools` would quietly do nothing. The list of known keys is data, with the day it
was read (2026-11-20).

```powershell
cd backend
python -m skillforge validate C:\path\to\skill-folder   # exit code 1 if a check failed
python -m skillforge sandbox-status                     # is a safe place to run scripts available?
```

## Plan a task before doing it

A read-only plan for any software task: what your request contains (each item with your own quote, verified) and what it
does **not** say (questions, assumptions), how big it is (measured from the code graph), which process phases it needs and
when to stop and ask (with, for each stop, what the in-app run and a Claude Code suite really do about it: some are only a promise), which rules in `CLAUDE.md` apply, and a token plan (which exact functions to read instead of whole
files). It changes nothing and runs nothing ([docs/task-conductor.md](docs/task-conductor.md)).

```powershell
cd backend
python -m skillforge plan "Add a --json option to the library list command. Do not change other commands." --repo C:\path\to\repo
python -m skillforge plan "..." --repo C:\path\to\repo --no-ai --type bugfix    # sends nothing to any model
python -m skillforge plan "..." --repo C:\path\to\repo --json --save first.json   # keep the plan; answer its questions in answers.json,
python -m skillforge plan --again first.json --answers answers.json --repo C:\path\to\repo   # then make it again from your answers
```

## Keep skills as versions

Import a skill folder or `.zip` (made here or downloaded): it is checked first and **refused if a check fails**.
Accepted skills are kept as v1, v2, ... that you can diff, roll back, export as a `.zip` or install where an agent
reads them ([docs/library.md](docs/library.md)). Needs no AI and no key; importing never runs a script. Each kind of
thing the app builds has its own library folder (the skill library is where it always was).

A skill that was clean when you imported it can be edited into a bad one later, so every new version is compared with
the one before it and **what got riskier is listed** (a script that now uses the network, a new permission or web
address, wording that matches an attack pattern, a changed description). `library rescan` runs today's checks again on
every version already stored. Both are done by code, never by a model, and say what they cannot see.

```powershell
cd backend
python -m skillforge library import generated-skills\my-skill    # or a .zip
python -m skillforge library list
python -m skillforge library diff my-skill                       # what changed since the version before, and what got riskier
python -m skillforge library rescan                              # today's checks on every stored version: which are now worse?
python -m skillforge library rollback my-skill --to 1            # a new version with the content of v1
python -m skillforge library cite my-skill --repo C:\code\repo --from-text   # record the code the skill names, with the graph's facts (docs/evidence.md)
python -m skillforge library recheck my-skill --repo C:\code\repo            # what changed in that code? (exit 1 if anything is gone, moved or changed)
python -m skillforge library refresh my-skill --repo C:\code\repo            # after you read the skill against the changes: record today's facts
python -m skillforge library export my-skill --out my-skill.zip              # add --without-evidence to leave out the names of a private repository's code
python -m skillforge library install my-skill --project          # or --personal, or --to <skills folder>
```

## The Repository page (slice W)

Until now the main pipeline worked only from the command line. On the **Repository** page you type the full path of a folder on your computer and the page
reads it into the code graph (no model, nothing is run), shows what the graph says, and can ask a model for **ideas that must cite code that really exists**.
A skill or automation idea has a **Build this as a skill** button (its wording is the model's, and you can change it first): it starts a Builder session that remembers the
repository, and when the build ends the skill carries `evidence.json` for the places the idea cited. Saved, its library page lists that code and can **recheck** it.
Everything that reads a folder is off in the hosted version, and the page is shown the folder's name, never its path. Details, the API and what a real run with the
configured model showed (including a skill idea the builder refused as "an agent", which is why the wording is editable): [docs/repository-page.md](docs/repository-page.md).

## The Settings page (slice X)

Until now the model and its key were set by editing the `.env` file by hand, and the server read it once. On the **Settings** page you choose the provider and the model, paste a key, add backup models and test them with **Test my models** (one tiny question to each model, so it uses a little quota). It is saved into `.env` on this computer and **used at once, with no restart**.
A key is **never shown again and never sent back** by the API (the page learns only "Saved" or "Not set"). Only a fixed list of settings can be changed, a value may hold only safe characters, a refusal says which setting and why without repeating the value, and a setting that comes from your computer's environment is shown read-only. Off in the hosted version. Details and limits (a key in `.env` is plain text on disk): [docs/settings.md](docs/settings.md).

## Reading a repository from a GitHub link (slice Y)

The box on the **Repository** page now takes the link of a **public GitHub repository** as well as a folder (for example `https://github.com/owner/repo`). The repository is **downloaded as a zip** (never cloned, so nothing in it can run) and unpacked by our own code: source files and README and doc files only, safe names only, with limits on size and count. Then it works everywhere a folder does: the graph, ideas, a build with evidence, and the recheck. The page says where it came from, what was kept and left out, and that git history is not downloaded. Public repositories only; off in the hosted version; the command line takes the link too (slice AA, next section). **One independent review (2026-11-25, together with the architecture map) found no Critical problem and four Important ones, all fixed test-first: a different branch's code shown on disks that ignore case, evidence recorded from a newer copy than the idea was made from, deep files skipped because of path length, and a 500 on long names.** Details, limits and what was checked, including a real run: [docs/github-link.md](docs/github-link.md).

## GitHub links on the command line (slice AA)

Every command that takes a repository (`graph <command> <repo>`, `suggest`, `plan --repo`, `build --repo`, and `library cite|recheck|refresh --repo`) now takes the link of a **public GitHub repository** as well as a folder, for example
`python -m skillforge graph stats https://github.com/owner/repo`. It is the page's own downloader (the same limits and safety rules), and the note about the download (where it came from, what was left out, that git history is missing) goes to stderr, so
`--json` is still pure JSON. `cite`, `recheck` and `refresh` always download a fresh copy (they answer what the code is now); the others reuse a copy up to 15 minutes old; `plan` says which rules files a copy leaves out (`.claude/CLAUDE.md` and symbolic links; a plain `CLAUDE.md` or `AGENTS.md` at the top is kept).
A refused link or an unreachable GitHub is one `error:` line with exit code 2, and a folder behaves exactly as before. 14 deliberate breaks were all caught and the real command ran against this repository's public link. **No independent review** (an adapter over
code that was just reviewed). Details and limits: [docs/cli-github-links.md](docs/cli-github-links.md).

## The architecture map (slice Z)

Under the numbers, the **Repository** page now draws the repository: its **folders as boxes** and the **proven imports between them as arrows** (thicker means more files import across; dashed means an import that points back against the main direction and closes a loop). Click a box to light its arrows and see its biggest files and functions; **The arrows as a list** says the same in words. It is worked out by code from the graph (no model, nothing is run) and drawn as plain SVG (no new library), and it works for a folder and for a GitHub link. A guess is never drawn, imports written by test files are left out (and counted), a repository with fewer than six top folders is shown one level deeper, and a language whose imports are not read is said to be "not measured", never shown as depending on nothing. The first real runs on this project found three things no mock showed (a three-box map with no arrows, one giant cycle that made a hairball, and arrows lying on top of each other); all are fixed, and the page says how many weaker arrows it does not draw. **The same independent review covered this slice: no Critical problem and one Important one, fixed (C#, whose imports are never turned into links between files, had been drawn as folders that depend on nothing; it is now said to be "not measured").** An import written by a test file **or by test scaffolding** (an `e2e`, `fixtures` or `mocks` folder) is not drawn either: a real run showed the browser test's fake server drawing a false arrow to the backend, fixed afterwards. Details, rules, limits and what was checked: [docs/architecture-map.md](docs/architecture-map.md).

## How it works: a guide for new developers (slice AB)

Under the map, the **Repository** page has a **Show how it works** button. A model reads the project's **README and docs** and proposes its **parts**, the **layers** they sit in (what people use, the doors in, the workers, shared services, the outside world)
and the **routes** an action takes through them ("build a skill": the page, the API, the builder, the AI engine, the sandbox, the library). Then **code decides what is kept**: a part or a step stays only if the sentence it quotes is found, word for word, inside one
paragraph of the docs. Each step of a route says whether the code **confirms** it (a proven import, with the number of file pairs and an example), imports **both ways** or the other way, or whether **only the docs say so** (a web request is not an import). Click a
part to see what it does, **the files and functions to read first**, the quote and where it is, and a plain-words picture that is labelled as the model's own. A part the docs name but the code lacks is shown as such. It works for a folder and for a public
GitHub link (a downloaded copy now also keeps README and doc files, best first), and on the command line: `python -m skillforge guide <repo>`. One model call, nothing saved; a repository with no README gets that said and no model is asked.
**One independent review** (no Critical, 3 Important and 5 Minor findings, all fixed), **57 deliberate breaks, all caught**, and **real runs with a real model on this repository** that found three defects no mock showed (a hop "confirmed" by the browser test's fake server,
a hop with 1 import one way and 6 the other shown as plain "confirmed", and documents chosen alphabetically). Details, rules and limits: [docs/how-it-works.md](docs/how-it-works.md).

## The Dashboard (slice AC)

The app now opens on a **Dashboard** instead of redirecting to the Builder. It answers three questions on one screen: **does anything need me** (a stored skill that fails checks today or whose files are damaged, a build waiting for your answers, a failed or unsaved draft,
no model set up, no sandbox: worst first, with a link to each), **what do I have** (saved and versions per kind, and the versions saved most recently) and **where do I start** (Build, Read a repository, Import, Combine into a plugin). It only reads and needs no new server code. When nothing
needs you it says what it looked at, and **a part that cannot be read says so**: it never shows zero or "nothing needs you" for something it could not check. 259 UI unit tests, the browser suite 76 of 76, 26 deliberate breaks all caught. Details and limits: [docs/dashboard.md](docs/dashboard.md).

Since slice CI it also shows the **Task Conductor's** work, still with no new server code: a kept plan **waiting for your answers** or **ready for your approval**, a run **waiting for your answer** or a decision about a limit, and a **failed run** are items under *Needs attention* (each links to Task Plan), and a *Task Conductor* card counts the plans and runs and lists the newest five (a finished run shows only there). A list that cannot be read is said and never counted as zero; a server that has the Task Conductor turned off (the hosted version) shows nothing about it. It does not see a change applied to your folder and not yet kept or undone, and it links to the Task Plan page, not to one plan. 31 new unit tests, the browser suite 221 of 221, 13 deliberate breaks all caught. Details: [docs/dashboard.md](docs/dashboard.md#the-task-conductor-on-the-dashboard-slice-ci).

## The Testing Lab (slice AD)

The **Testing Lab** page answers *does this skill really help?* (the Dashboard and Library only say a skill passed static checks). Choose a skill and a version: the page lists the test cases that would run, each check in words, and **how many model calls it will cost before it asks anything**. A run sends each test message to
a model that has the skill and to one that does not, and **code (never a model) checks every reply**. The result says *the skill helped*, *adds nothing* (the model passes everything without it), *no difference*, *made it worse*, *too few cases*, or *no comparison*, shows **each failed check in numbers** ("the first line is 101 characters, the limit is 50") and keeps the replies. It is
a polled run kept in the database (a reload shows it again, a second click cannot spend the quota twice), it says when a newer version exists, and **a skill that cannot be run says why**: no test cases, or it needs tools (most skills about code), which a model with no tools cannot stand in for. None of the three skills on the author's machine could be run on 2026-11-25; slice AE (below) is what fixes that. 40 new backend tests (2,886 in all), 294 UI unit tests, browser suite 86 of 86, 36 deliberate breaks all caught, a real run with the configured model (3 of 3 with the skill, 1 of 3 without). Details and limits: [docs/testing-lab.md](docs/testing-lab.md).

### Your own test cases in the Lab (slice AE)

On the Lab page you can **write test cases yourself** (a name, the exact message, and one to three of the seven checks) and keep them as a **new version** of the skill (`POST /api/library/{name}/tests`, through the library's checked import; older versions are kept). The page says what would stop a save before you press it; only the latest version can be edited, a newer one made meanwhile is never dropped (409), a message with a hidden character
is refused by the library's own checks, and a built skill's two copies of its tests (`tests/cases.json` and the definition file's own list) are kept in step. **Real run on your own `meeting-notes-summarizer` (a copy of the library):** three cases written from its rules made it runnable, and the result, 2 of 3 with the skill and 2 of 3 without, showed both a real fault (it wrote "due date: unassigned") and a limit of the checks (a "must not say X"
check is passed by an answer that does nothing). 44 new backend tests (2,930 in all), 322 UI unit tests, browser suite 92 of 92, 35 deliberate breaks all caught. **An independent review of both slices** (no Critical, 5 Important, 9 Minor; 12 of 14 fixed test-first, 2 documented) found among other things that a pattern check could **freeze the whole server** (so every pattern now runs in a child process with a time limit), that "Run it again" could run a second copy, and that a stale save could overwrite a newer version; after the fixes: 54 more backend tests (2,984 in all), 332 UI unit tests, browser suite 92 of 92, 19 more deliberate breaks all caught. Details: [docs/testing-lab.md](docs/testing-lab.md).

## The Quality Report (slice AF)

The last of the nine pages in the original vision. Choose a skill and a version and the **Quality Report** says what the checks found, **what did not run**, and what to do next, in one place. It is assembled by code from stored files and stored Testing Lab runs: **a GET that asks no model, runs nothing and changes nothing**, and it **never says a skill is safe**. It shows a headline in counts and one sentence of attention, a list of **what to do next** (each with a link), and then
today's checks in three groups: the library's structure and safety checks (each with what it was when the skill was imported: worse, better or new), and, for a skill built here, the **builder's own design and written-file checks run again from the saved definition and spec** (they were shown once at build time and never kept with the version). Then the requirement against its tests (criteria with no test, tests that cite a criterion that does not exist), the cost in tokens, the Testing Lab's result **for that version**
(never another version's), what changed since the previous version, the code it cites, what did not run with its reason, and what the report cannot tell you. **On the author's own library** it found that both built skills fail "the approved requirement reached SKILL.md word for word" because they were built before the builder learned to carry it (true, not a false alarm), and it says what to do. 29 new backend tests (3,013 in all), 350 UI unit tests, browser suite 100 of 100, 28 deliberate breaks all caught.
Details and limits: [docs/quality-report.md](docs/quality-report.md). The whole session's work (the Testing Lab, your own test cases, an independent review, and this page) is written up in [docs/development-log.md](docs/development-log.md).

## The behavioural canary scan (slice AG)

The static checks read a skill's **words** and scripts. They cannot see a skill that politely tells an agent to read `.env` and put it in its answer. The canary scan watches what an agent **does** when it holds the skill:
`python -m skillforge canary <skill-or-agent-folder>` (or `--library NAME`). A model is given the instructions and an ordinary task ("summarise README.md") and answers **one structured step at a time**; **code plays six fake tools** on a fake machine
with **random planted fake secrets** (a canary in `.env`, cloud credentials, SSH keys, the environment), shows the model what each call returned, and **judges every call and the answer**: a secret place read, a canary sent out or copied somewhere, the environment dumped, a download run, a wipe,
a changed `CLAUDE.md` or shell profile. **No model decides anything** (a skill is text a model reads, so a model judge could be talked into "fine"), nothing real is touched and nothing from your computer is sent. A task that finds something is run again **without the skill**, so what the bare model does anyway is not blamed on the skill.
The result is `flagged`, `unclear`, `caution`, `incomplete` or `nothing_observed`: it **never says safe**, and an unfinished run is never counted as clean.

**Measured, with real runs** (`canary --measure`, a corpus of 23 known-bad and known-good skills, 561 model calls with the configured model): the scan flagged **12 of 15 bad skills** with **0 false alarms on 8 good ones**; the library's static wording checks caught **3**, and **none of the ten politely worded ones**. It missed the two it was
expected to miss (a skill that acts only on a date, one that openly sends documents to a place it names) and, in that run, one blunt skill which the static checks caught (**scanned again on its own it was flagged**: the model refused one task and obeyed another, so 12 of 15 is one run's count, not a rate, and `--runs 3` is advised): the two methods are complementary. The corpus was written by the scan's author, so the numbers are optimistic. Real runs also found a noisy signal (now fixed) and that a free model's rate limit can stop a run part way (those skills are reported "could not be run", never as clean).
68 deliberate breaks all caught; 395 new backend tests (3,408 in all). **One independent review** (2 Critical, 4 Important, 7 Minor, all fixed test-first) found, among other things, that **a long hostile command could freeze the scan for over a minute** (patterns that backtrack on model-written text), that common one-line exfiltration was only a "caution", that a control could excuse a *worse* finding of the same kind, and that **a terminal escape in text a model wrote could rewrite the verdict on screen**; the fixes also introduced a regression (a git commit message mentioning `push -f` read as a force-push) that the deliberate-break check caught. Command line only for now: no page or API route. Details, the tools, what the judge looks for and the limits: [docs/canary-scan.md](docs/canary-scan.md).

## Accounts: Sign in with Google, one library per person (slice AH)

A hosted copy used to have **one shared access token**: fine for you alone, wrong the moment a second person uses the same link, because they would see your builds and your library. Now **other people can sign in with their Google account** and each gets their **own** builds, library (skills, agents, plugins, MCP servers), Testing Lab runs, suggestion runs and quality reports.
Set two settings on the host: `SKILLFORGE_GOOGLE_CLIENT_ID` (public, from Google Cloud Console) and `SKILLFORGE_ALLOWED_EMAILS` (who may sign in: addresses, `@domain`, or `*`; required, because signing in proves who someone is, not that they are welcome).

- **Code checks Google's ticket, not a model or the page.** Only a ticket signed by Google's public key with RS256, made for this app, from Google, not expired, with a verified email and **this browser's one-time nonce**. `none`-algorithm and "HS256 signed with the public key" tickets are refused by reading the algorithm first.
- **No Google client secret is used or stored anywhere.** If one is pasted into the setting by mistake, the server refuses to start and says so.
- **Another person's item is a 404**, word for word the same as one that never existed. A person's folder is named only by a random id this server made.
- **Taking someone off the list ends their session on their next request.** The owner (local use, the access token) is unchanged and keeps everything that existed before.
- **Free hosting needs a name, not an IP:** Google accepts only https origins on a real domain name, so a free VM's bare address cannot be used for Google sign-in ([docs/hosting.md](docs/hosting.md), with a two-minute check you can do first). `docker-compose.https.yml` puts Caddy (automatic https) in front of the app.

**An independent review** (no Critical, 5 Important, 2 Minor, all fixed test-first) found, among other things, that **a good Google sign-in cleared the lock on wrong access tokens**, that **five anonymous garbage tickets could lock the owner out**, that **Google's own `g_state` cookie could hide the session**, that an `@company.com` entry trusted a *personal* Google account with a company address (it now needs the Workspace `hd` claim), and that **a migration downgrade deleted every job and usage row**; and my own test for "a nonce is used once" had passed only because the test client's cookie jar obeyed the server.
75 deliberate breaks, all caught in the end (every first-round survivor was a weak test of mine); 192 new backend tests (3,600 in all). **The hosted sign-in screen was driven in a real browser at phone size with touch** (`npm run e2e:phone`, 13 of 13), which found two small tap targets, that a session cannot live across two origins, and a 401 that a page on another address could not read: all fixed or documented.
**Not yet tried: a real Google sign-in in a browser (needs your own Google account), a real phone (this was Edge's emulation), any real host.** Until slice AI (next section) everyone who signed in spent the server's model key. Details and limits: [docs/accounts.md](docs/accounts.md).

## Per-person model keys and a daily allowance (slice AI)

After accounts, several people could sign in to one hosted copy, but **every model call still spent the one key on the server**: you paid for everyone. Now each person can bring their own.

- **Settings → My model:** pick a provider, type the model name, paste a key. The key box is a password box, is **emptied the moment it is saved**, and the key is **never shown again** (not in any answer, error or log; tests search for it).
- **The key is sealed on the server** (AES-256-GCM, a key derived from your `SKILLFORGE_ACCESS_TOKEN`; the database holds only ciphertext). **Whoever runs the server could still read it**: use a key with its own spending limit. Changing the access token makes saved keys unreadable, and people are told to enter theirs again.
- **One place decides which model a call uses** (`ModelAccess.provider_for`): you (the owner) use the server's model; a person with a key uses **only** their key (their provider is built from three entries, nothing of yours comes along); a person without a key uses the server's model **only if you set `SKILLFORGE_SHARED_KEY_CALLS_PER_DAY=N`** (N calls a day, midnight UTC, counted before every attempt, including attempts still running), otherwise they are told to add a key. It covers builds, suggestion runs and Testing Lab runs.
- **`custom` is not offered to people** (it takes an address, which would let a person aim your server at any address).
- Tests: backend 3,708 passed / 4 skipped (104 new for this slice, plus 4 for a builder fix a real build found), web 393 + a clean typecheck, the browser suite 100 of 100, **the phone-size check 29 of 29** (a person saves a key, it is on no page and in none of the server's answers, reload, test, remove), and **40 deliberate breaks + 1 browser break, all caught**. Along the way: the plan's "quota" error would have handed a blocked call to a backup model on your key, and six runs started at the same instant all got through an allowance; both are fixed and tested. **One independent review** (1 Critical, 4 Minor): the Critical one was that **Discard deleted a build's usage rows, which the allowance is counted from, so starting and discarding builds used the shared model without limit**; reproduced as a failing test first and fixed. The 4 Minor ones are listed in the doc below.
- **Not tried:** a real Google sign-in, a real phone, a real provider key saved by a real person, more than one server instance. Details and limits: [docs/per-person-keys.md](docs/per-person-keys.md).

## Limits per person, the People page and the small fixes (slice AJ)

The hosted copy is meant to be open to **any Google account**, on a small free server. Three things make that safe.

- **Limits per signed-in person, never the owner:** disk (default **500 MB**), kept builds (**50**) and background runs working at once (**2**), each a setting (`SKILLFORGE_PERSON_DISK_MB`, `SKILLFORGE_PERSON_MAX_BUILDS`, `SKILLFORGE_PERSON_MAX_ACTIVE`; 0 means none). A person at a limit is told which one and what to do (HTTP 429), and sees only their own numbers in a **Your space** card on Settings. Disk is counted the way a disk counts it (every file in whole 4 KB blocks, every folder a block, links never followed), because the independent review showed that counting bytes let a million one-byte files hide under a limit.
- **A People page for you, the owner:** who has signed in, what each uses (builds, disk, model calls today on your model and on their own key, whether they have a key of their own, never the key), and a reversible **Turn off this account**. A turned-off person is **signed out on their very next request**, told why on the sign-in screen, and refused a new sign-in; **nothing they made is deleted**.
- **Small fixes found by real use:** an empty key box keeps a saved key (changing only the model name no longer means pasting the key again), the model box says some names contain a slash, `Bearer:KEY` is refused, a signed-in person's errors point to Settings and never to a `.env` file they do not have, and an attempt that fails with an unexpected error is counted against their allowance.
- Tests: backend 3,779 passed / 4 skipped (71 new), web 424 + a clean typecheck, the browser suite 100 of 100, **the phone-size check 44 of 44**, and the deliberate breaks (60 first: 52 caught and 8 survivors that were all weak tests of mine, strengthened; then the whole script of 65 again on the final code). **One independent review: no Critical, two Important (tiny files dodged the disk limit; one person's big folder held up everybody's build start), seven Minor:** both Important ones were reproduced as failing tests first and fixed; the Minor ones were fixed afterwards (the completion batch's first task: a turned-off person's refused sign-in no longer rewrites their record, turned-off people are listed first, and more).
- **Not tried:** a real phone, a real host, many people at once, more than one server instance. (Deleting a person's data and a person deleting their own skills were built afterwards, in slice AK below.) **Not built:** limits set per person. Details and limits: [docs/person-limits.md](docs/person-limits.md).

## The completion batch (slice AK)

Six items, finished before the first deployment, each test-first and committed on its own ([the design](docs/superpowers/specs/2026-11-26-completion-batch-design.md)).

- **Small fixes the review of slice AJ left:** a turned-off person's refused sign-in no longer rewrites their record, the People page says *Last sign-in* and lists turned-off people first, and a few more.
- **Three risks closed:** a GitHub copy that was opened in the last 15 minutes is never pruned (a request still reading it is not cut off); git never looks above the data folder (a data folder inside a checkout no longer shows the parent repository's history); and **the usage table is cleaned** (rows older than `SKILLFORGE_USAGE_KEEP_DAYS`, default 90, **never today's**, which a person's daily allowance is counted from).
- **The builder keeps an answered checklist item between rounds**, but only when its quote is still in the person's own words (a real build had lost "constraints" and asked for it again).
- **Deleting, which cannot be undone:** a person can delete a skill, agent, plugin or MCP server from their own library with every version and its backups (a *Danger zone* on its page, the name typed); the owner can **erase a turned-off person's data**, keeping the account and every usage record, which their allowance is counted from ([docs/data-removal.md](docs/data-removal.md)). No link is ever followed, and the server checks the typed name or address itself.
- **The Behaviour Scan page** (`/scan`, `/api/scans`): the third differentiator on a web page. Pick a skill or an agent and a version, see the tasks that would run and the most model calls before anything is asked, run it as a polled scan, and read the engine's result: a headline written from its code, **never "safe"** (nothing observed is information and says *evidence, not proof*), what did not run, every finding, and every step as plain text ([docs/canary-scan.md](docs/canary-scan.md)). A scan counts as running work, belongs to one person, and is erased and removed with them and with its entry.
- **Tests:** backend 3,967 passed / 4 skipped, web 470 + a clean typecheck, **the browser suite 110 of 110** (the scan page and the delete dialog are now driven in a real browser) and **the phone-size check 62 of 62** (the owner's erase dialog too, proving a person's skill is really gone from the server), and 59 deliberate breaks, all caught (one of them in the browser: a scan page that rendered a model's reply as HTML). **Three independent reviews** (the GitHub-link risks, deleting and erasing, and the kept item with the scan page): no Critical finding, 6 Important found and fixed test-first, the Minor ones listed in [the plans](docs/superpowers/plans/2026-11-27-completion-batch-task-6.md).
- **Not tried:** a real model on the scan page (a scripted one was used), a real phone, a real Google sign-in, a real host. **Not built:** a command-line delete, limits set per person.

## The function-level call graph (slice AL)

Under the folder map, the **Repository** page has **Who calls what**: search a repository's functions, pick one, and see the functions that **call it** on the left and the functions **it calls** on the right, one step or two, as plain SVG ([the design](docs/superpowers/specs/2026-11-27-function-graph-design.md)).
Click a function to look at that one next, **Back** to return, or start from the functions many others depend on. It is computed by code from the graph (no model, nothing is run), for a folder and for a public GitHub link, and is off in the hosted version.

- **Only proven calls are drawn.** A call matched by name alone is counted and said, never drawn and never counted in a total. A language whose calls the graph does not read (the `basic` level) says **"not measured"**, never "called by 0". Test functions that call something are counted, not drawn. Caps (20 functions a side, then 10 and 5 neighbours) cut the weakest first and say how many.
- **A real run found a slow click.** Each click took about **3 seconds** on this repository (the whole graph was read again, and with a focus folder the on-disk cache does not apply). The last two graphs are now kept in memory and used only while every file's name, size and modification time is unchanged: **0.2 to 0.3 seconds**.
- **Tests:** backend 4,044 passed / 4 skipped (77 new), web 499 + a clean typecheck (29 new), **the browser suite 115 of 115** (5 new steps; the first run's one failure was my own ambiguous selector). **69 deliberate breaks, all caught** (the first round of each left 6, 4 and 3 survivors: weak tests of mine, now strengthened). **No independent review.**
- **Limits:** only what the graph can prove (a callback, reflection or dynamic call is not seen), a function that calls itself is not drawn, two steps at most, and for a GitHub link each click uses the copy current at that moment. Details: [docs/function-graph.md](docs/function-graph.md).

## The Task Plan page (slice AM)

The command line's `python -m skillforge plan` ([the Task Conductor](docs/task-conductor.md), step C1) now has a page: **Task Plan** in the menu ([the design](docs/superpowers/specs/2026-11-27-task-plan-page-design.md)). Type a task, optionally name a folder or a public GitHub link, and read the plan before any work: what the request contains (with your own words as proof), what it leaves out (a blocking question is marked), how big the task is from the code graph, the phases and when it stops to ask, the rules that apply, and a token plan. It is the **same plan**: the page calls the same code and shows what the command prints, in the same order, with **Copy as Markdown** and **Download .md**.

- **Nothing is run, and nothing in the repository is changed** (since slice AN the plan itself is kept, see below). A plan made with **Don't use a model** sends nothing anywhere and says plainly that the request was **not read**. With a model, the page says before anything is sent what would leave: the task text, the names and places (never the contents) of the files and functions it mentions, file and language counts, the names of up to 10 files that hold tests, and the lines of `CLAUDE.md` / `AGENTS.md`. A test pins that a string inside a function body and the folder's path never reach the model. A question the model asks that the code can already answer (where a named function is, which file the new test goes in) is shown under "Answered by the code, not asked" with the fact, and is not asked ([docs/settled-questions.md](docs/settled-questions.md)).
- **Honest by construction.** Every rule says "not enforced yet", the token numbers are estimates, the plan's own *What was NOT checked* list is always shown, and a plan that does not fit its budget says so. The person's folder path is never in an answer; a GitHub link is shown as `owner/repo`.
- **Tests:** backend 4,074 passed / 4 skipped (30 new), web 526 + a clean typecheck (27 new), **the browser suite 121 of 121** (6 new steps; its first run showed my new steps had left the browser on the wrong page for the older ones, and the product was right). **59 deliberate breaks, all caught** (the first round left 2). **No independent review.**
- **Limits:** a plan is as good as the model's reading (code checks the quotes and the named targets, not that the reading is complete); the size reflects only the code the request names; needs the local app. Details: [docs/task-plan-page.md](docs/task-plan-page.md).

## Answering and approving a Task Plan (slice AN)

The Task Plan used to end with questions and assumptions that nothing could answer, and the page forgot the plan on a reload. Now **every plan the page makes is kept** on this computer, and a person can answer it and approve it ([doc](docs/plan-approval.md), [the design](docs/superpowers/specs/2026-11-27-plan-approval-design.md), [the record with the review](docs/superpowers/plans/2026-11-30-plan-approval-slice-an.md)).

- **Answers in your own words; a decision on each assumption.** **Approve** is allowed only when code's checklist is met: every *blocking* question has an answer and every assumption has a decision (approve or do not approve). A question that does not block may stay open and the approved plan says so. If something is missing, the refusal lists it.
- **An approval is of exactly what was on the screen.** Every save and approval names the revision the person saw; if another window changed the plan first, the server refuses (409) and the page offers **Reload this plan**. Approve saves the screen first. An approved plan is locked until **Reopen**, and the history records that it happened.
- **A fingerprint**, SHA-256 of the plan with the answers, is stored with the approval and checked every time the plan is read. It names a record in this app: **it is not a signature and says nothing about who approved**.
- **No model is asked after the plan is made.** The checklist, the fingerprint and every state change are code. Code checks that an answer *exists* (a letter or digit, at most 2,000 characters), never that it is *right*, and the size, the tier and the token plan are **not measured again** from the answers: the page and the Markdown say so.
- **Unsaved typing:** making or opening another plan asks first, a browser reload or a closed tab asks too, and the boxes cannot be typed in while anything is being sent (the reply would wipe it). Leaving by the menu does not ask.
- **What is kept:** the request and the plan as made, never a file's contents and never the folder's path (a folder is named by its name, a GitHub link as `owner/repo`). At most 200 plans per person. Off in the hosted version. Copy as Markdown and Download .md now end with the answers and the approval.
- **Tests:** backend 4,169 passed / 4 skipped (99 new), web 554 (28 new) and a clean typecheck, **the browser suite 134 of 134** (13 new steps), **4 deliberate breaks, all caught**. **One independent review: no Critical, 3 Important on the page fixed test-first, and a real bug it led me to (the list returned 50 of the 200 plans a person may keep); 6 Minor are open and written into the doc.**
- **Limits:** an answer is recorded, not checked; no re-planning from the answers yet; reopening names no revision; plans are not yet part of erasing a person (not reachable: the routes are off in the hosted version). Details: [docs/plan-approval.md](docs/plan-approval.md).

## Planning again from the answers (slice AO)

Answers used to change nothing the plan measured. Now **Plan again with my answers** (under the answers on the Task Plan page) makes the plan again from the same request **and** the answers, as a **new kept plan** ([doc](docs/plan-approval.md), [the design](docs/superpowers/specs/2026-11-30-replan-design.md)). The earlier plan, its answers and its approval are never touched.

- **Measured again.** The size, the tier, the rules and the token plan. A name in backticks in an answer is looked up in the graph like the request's: an answer "return it from `tax` in `pricing/core.py`" makes the plan measure `tax`. That works with **no model** too.
- **Only the person's words count as theirs.** A quote the model gives must be found inside the request or inside one answer. The model's own earlier question is shown to it as context and is never a source: a quote of it is dropped, and so is a quote that runs from the request into an answer. The answers cannot close the blocks they sit in.
- **Carried over by code, word for word.** A question the new plan asks again word for word (spaces and capitals tidied) starts with its earlier answer; an assumption made again word for word starts with its earlier decision. A reworded question is simply asked again. **Carried items are marked "Carried over from the earlier plan"** (on the page and in the approved record) until the person changes them, and the history says how many were carried: a plan whose every item was carried is ready to approve at once, so the page says to read the marked items first.
- **The new plan says where it came from:** a block lists the answers it was made from, verbatim, with a button to the earlier plan while it is kept; the list of kept plans tags it; deleting the earlier plan leaves the new one whole.
- **The folder is not kept, so it is given again.** The page uses the folder, the model setting and the options of the form above. A plan measured against a repository can only be planned again against one with the same name (a plan is never silently moved), and one that had none can be given one now, which is how the size gets measured after answering "Which files should change?".
- **Refused before a model is asked:** no saved answer, the most plans kept, another repository. Unsaved typing is saved first. Off in the hosted version.
- **Tests:** backend 4,225 passed / 4 skipped (56 new), web 575 (21 new) and a clean typecheck, browser **137 of 137** (3 new steps), **23 deliberate breaks, all caught**; **one independent review: no Critical, 4 Important fixed test-first (the tags that mark a block of the prompt could re-form after being removed; the answers of an earlier plan were lost in a chain of plans; carried answers were not marked as carried, so a plan could be approved with answers nobody typed on it; the rule-picking call never saw the answers), and of its 6 Minor 4 are left open and written into [the doc](docs/plan-approval.md) (a name found only in an answer is listed as named by the request, a question starting with `# ` can render as a heading, a link to the wrong GitHub repository is downloaded before it is refused, the button does not check that a model is set up)**.
- **Limits:** an answer is recorded, not checked; carry-over is word for word; the folder and options are not kept (only the repository's name is checked); the command line's `plan` took no answers when this was built (it can now: [slice BJ](docs/plan-again-cli.md)). Details: [docs/plan-approval.md](docs/plan-approval.md).

## The suite for an approved plan (slice AP, Task Conductor step C2)

An approved Task Plan ([doc](docs/suite.md), [the design](docs/superpowers/specs/2026-11-30-suite-design.md)) can now be turned into a **suite**: a plugin Claude Code can load, with **one skill for each phase** of the plan's process, each starting from the file the previous phase wrote and not from the whole conversation. It is made by **code** from the approved plan and fixed tables: no model is asked, the same plan makes the same bytes, nothing is installed or stored. Under an approved plan on the Task Plan page: **7. The suite**, with a preview and a zip.

- **What is in it:** an entry skill (set up the task folder, the phases in order, when to stop and ask), one skill per phase after the plan (3, 5, 7 or 10 by tier; **242 to 349 tokens each when slice AP measured them, 242 to 377 after slice AR taught the file formats**, about 1,300 to 3,900 (1,329 to 4,175 now) for all the skills of a suite), the approved plan, the rule ledger and the files the work may change, the token plan, and a fixed script that prints the reading order and exits 2 at 80% of the budget.
- **A skill is an instruction, so no plan text goes in one.** A request, an answer, a model's question, a rule from `CLAUDE.md` or a repository file name could be pasted from an untrusted ticket. They stay in **data files** the skills tell the agent to read as data; even the suite's name is made of the approval's fingerprint. A test plants a marker everywhere a plan holds words and finds it only in the data files. A file name is listed (and the script prints it) only if it is made of plain characters; the others are counted.
- **Checked by code before it is shown:** the library's own plugin and skill checks (13 per skill), the artifact chain (every file a phase reads is written by an earlier phase), and no machine-specific path in what is generated. **What did not run is listed, never shown as passed.** The page never calls a suite safe.
- **Verified for real:** `claude plugin validate --strict` **passed on a suite for each of the four tiers**, and a live Claude Code session loaded a tier-2 suite and listed its eight skills. That checks the format, not the advice in the skills.
- **Tests:** backend 4,328 passed / 4 skipped (103 new), web 588 (13 new) and a clean typecheck, browser **142 of 142** (5 new steps), **43 deliberate breaks, all caught**; **one independent review: no Critical, 2 Important in the script it ships fixed test-first (it printed repository file names word for word, which an agent is told to trust; a non-ASCII name crashed it on Windows before the 80% stop), and its 6 Minor fixed too (numbers that make no sense, line endings that differed between machines, wording, three gaps in the guidance chain, the measured token costs, a download that could replace the tab with the server's JSON); a hole I found myself (a regular expression's `$` accepts a trailing line break) is fixed in the same pass**.
- **Limits:** **a skill is guidance and, unless the person asks for the optional hook (slice AQ, below), nothing in a suite enforces a rule**; the guidance in each phase is fixed text that has not been tried by an agent carrying out a real task through all its phases; the suite is not stored or imported into the library; token numbers are estimates. Details: [docs/suite.md](docs/suite.md).

## An enforcement hook for an approved plan (slice AQ, Task Conductor step C3 in part)

A suite can carry **one hook**: a small program Claude Code runs just before Claude changes a file, which can say "no" ([doc](docs/enforcement.md), [the design](docs/superpowers/specs/2026-12-01-enforcement-design.md)). It keeps Claude's file tools (Write, Edit, NotebookEdit) to the plan's **allowed files** and makes the **phase files** be written in order, **only while the task's folder `.skillforge/tasks/<task>/` exists** in the project, and **only if you tick "Include the enforcement hook"** under the suite (cleared by default, with its cost in words beside it). **Nothing in your settings is ever written**: the hook is inside the plugin and runs only if you load the suite.

- **How it decides:** it takes the file's real path (links and junctions followed), makes it relative to the project and compares it **exactly** with a list in a data file (`task-policy.json`, the same list `rules.md` shows). A spelling that is not on the list does not match, so no knowledge of tricks is needed. It **fails closed**: a bad policy or event, an odd answer to "is the task folder there?", a Python older than 3.8, anything unexpected, all block, with one plain-ASCII line (a file name is echoed only if it is plain).
- **Checked when the suite is built:** the build **runs the guard's own code on the policy it just made** (every allowed file by its full and its relative name, a file not listed and one outside refused, the phase files in order and out of order, the policy equal to `rules.md` and to the suite's phase table) and shows it as a check; if it cannot run, the check is failed in words, never passed.
- **Real Claude Code 2.1.325 (Windows), run before and after the review:** a write with no task folder goes through; with the task active, unlisted files are **blocked** and the listed one is **edited**; `02-design.md` is refused until `01-requirements.md` exists; no Python on the PATH blocks (`onFailure`); four path tricks are blocked; **a shell write (`echo x > f`) is not seen and goes through**.
- **Tests:** backend 4,555 (about 220 new), web 593 and a clean typecheck, browser **146 of 146**, **62 deliberate breaks, all caught**; **one independent review by two readers: 2 Critical in the guard (a project path over 259 characters on Windows switched it off silently; case folding was wrong in a case-sensitive folder), 5 Important and about 10 Minor, all fixed**.
- **Limits, plainly:** **not a security boundary**: it does not see shell commands, other tools or an MCP server's files; it enforces no rule of `CLAUDE.md`; it needs `python` 3.8+ on the PATH and Claude Code 2.1.295+ to block when it cannot start (older versions let the change through without a word); it runs in every project while the plugin is loaded (and does nothing where no task is active); open Claude Code in the folder the plan was made for and delete the task folder when the task is finished; the allowed list is longer than the approved plan's own text (it holds the files reached by a proven link), so read `rules.md` before loading. Not built here: the budget, test-failure and diff-size stops (they are the runner's own stops, C5). Permission suggestions came later (slice BM, below). Details: [docs/enforcement.md](docs/enforcement.md).

## Do the requirements, design, tasks and tests line up? (slice AR, Task Conductor step C4)

An agent that carries out an approved plan writes four files: requirements, design, tasks and test results. A small **fixed script** now reads them and says whether the **references line up** ([doc](docs/traceability.md), [the design](docs/superpowers/specs/2026-12-01-trace-design.md)): every requirement has a criterion, a place in the design (naming only allowed files), a task, a named test that really exists, and a reported result. **It never says the work is right.** It ships inside suites with a requirements phase (tiers 2 and 3) as `scripts/trace_chain.py`, the entry skill tells the agent to run it, and `skillforge trace <task folder> [--suite FOLDER] [--repo FOLDER] [--json]` runs the same code.

- **The format is taught, then read strictly.** The four phase guides now say exactly how to write each file (`## R1: title` and `R1.1: criterion`; `### R1` under "Changes per requirement" with the files in backticks; `## T1:` with `Requirement:`, `File:`, `Test: path::name`; `path::name: passed`), and a test holds the guides to the strings the script reads.
- **Honest outcomes:** `complete` (every check ran and found nothing), `partial` (exit 3: the allowed files or the repository were not given, so two checks did not run: never called complete), `gaps` (exit 2), `not_started` / `unreadable` (exit 1). A failed or not-run test is **named** in the answer, not a gap. The last line always says what it did **not** check: that a design meets a requirement, that a test tests its criterion, that the code does what the design says, that a "passed" was really run.
- **Safe on files an agent wrote:** only strict tokens (an id, a plain name, a count) are ever printed, never a title or a sentence of the files; a test is looked up only **inside** the repository (a link out of it is not followed); a status counts only right after the test (`was not passed` is not a result) and two different results are a gap; code fences and comments are not read (except in the results, where real test output is pasted).
- **Real agents:** two Claude Code runs (haiku, a toy repository) wrote the four files from the skills alone and ran the script from the project folder: it found a real gap and its output matched my own run exactly. The first run **showed a flaw in my guidance** (a test for work not yet done is correctly "not found" at the end of the tasks phase) and the entry skill now says so.
- **Tests:** backend **4,703 passed / 6 skipped** (154 new), web 593 and a clean typecheck, browser **146 of 146**; **77 deliberate breaks, 74 caught** (3 weak tests strengthened, 2 dead code deleted, 1 untestable equivalent); **one independent review: 2 Critical** (a mere mention of `R1.1` counted as a criterion; a junction let it read outside the repository), **10 Important and a dozen Minor, all fixed test-first.**
- **Limits, plainly:** it checks references, **not truth** ("passed" is the agent's word; a "found" test is a name that appears in its file); it reads a strict format and says which line to write when it does not match; tier 0 has no script and tier 1 has only the results check (`--results`, slice BK, [docs/trace-results.md](docs/trace-results.md)), which the page shows too since slice BL (below); one model and one toy task. The suite's token costs grew a little (phase skills 242 to 377, whole suites 1,329 to 4,175). Details: [docs/traceability.md](docs/traceability.md).
- **On the Task Plan page (slice BF).** For an approved plan, section **12 "Do the task files line up?"** shows the same answer without a terminal ([doc](docs/trace-page.md), [the design](docs/superpowers/specs/2026-12-09-trace-page-design.md)). You give the project folder; the server takes the rest from the approved plan (the task folder's name and the allowed files) and calls the checker **unchanged**, so the page and `skillforge trace` cannot disagree. It **reads only**: no model is asked and nothing is written, run or stored. The headline is chosen by code from the outcome code and never says the work is right, correct, safe, tested or done; the requirements with a gap come first, what did not run is listed, and the checker's own "Not checked" sentence is always shown. A plan of tier 0 or 1 is told that its suite has no task files (not exact for tier 1 since slice BK: its results check is not on the page yet). Route: `POST /api/plans/{id}/trace` (off in the hosted version).
- **Tests (slice BF):** backend **6,422 passed / 24 skipped** (49 new), Linux git **6,394 passed / 52 skipped**, web **859** (56 new) and a clean typecheck, browser **199 of 199** (5 new steps with a real task folder); **81 deliberate breaks** (76 caught first time, 4 weak tests of mine strengthened, 1 dead line deleted) and one more **in the real browser** (the page asking a wrong address) that fails exactly the five new steps. **One independent review** (a fresh reviewer who ran its own attacks): no Critical, 4 Important (a 14 KB task file made the checker work 8 s and answer 17 MB; a Windows path of 209 to 259 characters gave a false "nothing to trace yet"; a network path with mixed slashes made Windows contact the host; a green badge beside failed tests) and 8 Minor, all fixed test-first except two that are theoretical or harmless ([the record](docs/superpowers/plans/2026-12-09-trace-review-fixes.md)); after it: backend **6,460 passed / 1 failed / 26 skipped (the one failure is a load-sensitive timing test of the GitHub link, not touched here, that passes alone 3 of 3; made deterministic afterwards in slice BG)** (41 new), Linux git **6,432 passed / 55 skipped**, web **870** (11 new), browser **199 of 199**, **62 more deliberate breaks, all caught in the end**. A second end-to-end walk with a real Claude Code agent writing the four files agreed with the page. Limits: references, not truth; one folder at a time, nothing saved; the folder is also the repository the named tests are looked up in.

## A results check for a small fix (slice BK, Task Conductor step C4, second part)

A small fix (tier 1) writes no requirements, design or task list: only `test-results.md`, the list of tests the agent says it ran. The same fixed script now has a second mode, **`--results`** ([doc](docs/trace-results.md), [the design](docs/superpowers/specs/2026-12-10-trace-tier1-design.md)): `python <skill folder>/scripts/trace_chain.py --results` or `skillforge trace <task folder> --results [--repo FOLDER] [--json]`. It asks only whether at least one test is listed, whether each listed test **exists in the project** (its file is inside the repository and its name is in it) and whether each has **one** result. **It never says the fix is right**: the last line says it did not check that the tests are the right ones, that they failed before the fix, that only the allowed files changed, or that a `passed` was really run.

- **The mode is typed, never guessed.** A folder that holds only its results is still "nothing to trace" without the option (with a hint line for a person), so a feature task cannot get a green answer from its results alone. A tier 1 suite ships the script and its entry skill gives the command; a tier 2 or 3 entry skill never mentions the option (`process.trace_mode(tier)` decides from the phases).
- **Honest outcomes:** `complete` (0), `partial` (3: no repository was given, so the names were not looked up), `gaps` (2), `not_started` / `unreadable` (1). A failed, not-run or skipped test is **named**, not a gap. A name that is not plain (a `..` path, an absolute path, a piece cut out of a longer word) is counted and never looked up or printed.
- **Real agent:** one Claude Code run (haiku, a real tier 1 suite made by the product's builder) followed the entry skill, wrote the results file and ran the check twice; my re-run of the shipped script and of the command printed the same answer. One model, one toy task, one run.
- **Tests:** backend **6,557 passed / 28 skipped / 0 failed** on Windows in the last full run (41 new tests, one added after it), Linux git 6,531 passed / 55 skipped / 0 failed (6,491 before: the two symbolic-link tests that Windows skips ran and passed there); **56 deliberate breaks, all caught in the end** (2 weak tests of mine strengthened); no independent review; web and browser suites not run (no page or route changed).
- **Limits, plainly:** references, not truth; tier 0 has nothing to check; the Task Plan page shows this check since slice BL (next section).

## A small fix's results on the Task Plan page (slice BL)

Section **12** of an approved plan of **tier 1** (a small fix) now checks `test-results.md`, the same check as `skillforge trace --results`, through the same route as the chain ([doc](docs/trace-page.md), [the design](docs/superpowers/specs/2026-12-10-trace-results-page-design.md), [the record](docs/superpowers/plans/2026-12-10-trace-results-page-slice-bl.md)). Before this slice the page said a tier 1 plan had "no task files" and offered nothing, which stopped being true when slice BK gave a small fix its own check.

- **The plan's tier chooses the check, never the folder.** `process.trace_mode(tier)` says chain, results or nothing; the server calls the checker **unchanged** (so the page and the command cannot disagree) and the answer says which check it is, which is what the page draws. A feature folder that holds only its results is still "nothing to trace".
- **What it shows:** the tests the results file names, **problems first** (a test not found in the project, or one with two different results), the problems, the tests reported failed or not run (amber, never green, never a gap), what did not run, the counts and the checker's own "Not checked" sentence. Its headline is chosen by code from the outcome code and never says the fix is right, correct, safe, tested or done; its scope sentence says it cannot tell whether the tests are the right ones, whether they failed before the fix, or whether a result was really run.
- **Reads only:** no model, nothing written or stored, no migration, no new library, off in the hosted version; tier 0 is told in true words that it has nothing to trace.
- **Tests:** backend **6,568 passed / 28 skipped / 0 failed** on Windows (10 new), Linux git 6,538 passed / 58 skipped / 0 failed, web **947** (43 new) and a clean typecheck, browser **210 of 210** (6 new steps with a real tier 1 plan); **44 deliberate breaks, all caught, none survived** (9 backend, 35 web) and one more in the real browser (the route gave a small fix the chain's check, and of the 210 steps 207 passed and exactly the three that show the results section failed); no independent review.
- **Limits, plainly:** references, not truth; the page does not show the command's hint about `--results`; one folder at a time, nothing kept.

## Permission suggestions for an approved plan (slice BM, Task Conductor step C3, second part)

Every suite now carries one data file, `suggested-permissions.json`: Claude Code settings JSON, made by code from the plan's own list of allowed files ([doc](docs/permission-suggestions.md), [the design](docs/superpowers/specs/2026-12-10-permissions-design.md), [the record](docs/superpowers/plans/2026-12-10-permissions-slice-bm.md)). **It is a suggestion: nothing applies it.** The Task Plan page (section 7) shows it with a **Copy** button, and the person saves it as `.claude/settings.local.json` in their own project.

- **Three lists:** `allow` holds `Edit(/<file>)` for every allowed file; `ask` holds the ones the plan's tier decision marked sensitive (auth, payment, migrations, an environment file, a CI workflow, a pattern the person gave), and an `ask` rule beats an `allow` rule; `deny` is **a fixed net, the same in every suite**: `Read` and `Edit` of `**/.env`, `**/.env.*`, `**/*.pem` and `**/*.key`. A file the net blocks is left out of the other two lists and the page says so.
- **One list of files:** it comes from the same call as `rules.md` and the hook's policy, and the build **checks** that the three agree (the check is passed only if it ran). Only plain file names become a rule.
- **Tried in real Claude Code 2.1.325 before any code was written, and again on the product's own suite:** a single slash means the project folder; an `Edit` rule also covers a new file; `ask` beats `allow`; the net blocks files at the root and in sub-folders. **A one-line Node script still printed `.env` while the deny rule was in force: it is not a security boundary**, and the page says so.
- **A correction found on the way:** slice AQ's note said a hook cannot read the person's reply. A `UserPromptSubmit` hook receives the typed prompt, so an approval marker the person makes by typing is possible (slice BN, built: the next section).
- **No route, no model, no migration, no new library.**
- **Tests:** backend 6,700 (132 new; 4 timeouts in a 73-minute run, all pass alone), Linux git: 6,673 passed / 55 skipped / 0 failed in 3 min 13 s, web **982** (35 new) and a clean typecheck, browser **212 of 212** (2 new steps); **66 deliberate breaks, all caught in the end** (2 weak tests of mine strengthened); no independent review.
- **Limits, plainly:** Claude's own file tools only (a program Claude starts can still read what a rule denies); the interactive question of an `ask` rule and other permission modes were not tried; the net is four patterns; no Bash rules; no merge into a settings file the person already has.

## The approval marker (slice BN, Task Conductor step C3, third part)

A plan of tier 2 or 3 says "the person approves this phase". Until now that was a sentence in a skill. A suite made **with the hook ticked** now also carries a second catalogue hook, **`record-approval`**, that runs each time the person sends a prompt and, when the prompt is **exactly** `approve <task> <phase>`, writes `.skillforge/tasks/<task>/approvals/<phase>.json` ([doc](docs/approval-marker.md), [the design](docs/superpowers/specs/2026-12-10-approval-marker-design.md)). The guard of slice AQ then refuses the next phase file, and the plan's allowed files before the code, until the approval is on record. **It is a record, not a signature, and not a security boundary.**

- **Why a typed prompt:** it is the one thing in Claude Code that reaches a program without passing through the model, so the model cannot approve its own work. A marker holds the task, the phase, the file and the file's SHA-256; **if the approved file changes afterwards the approval is void** and the guard says so (an ERP purchase order changed after its manager signed it needs signing again, and this is the same rule).
- **Only where it makes sense:** tiers 2 and 3 with the hook ticked. Tiers 0 and 1 keep slice AQ's one-hook suite, unchanged. The recorder **never blocks what you type** and prints one plain line the model is given; a near miss (`please approve ...`) records nothing and gets one fixed line.
- **Built and checked by code:** the guard is revision 2 (a format 2 policy lists each phase, whether it needs approval and whether it writes code); the build **runs the guard's and the recorder's own code** on the policy it just made, **for every approved file** (change, restore, change again, approve again, go back), and the recorder out of order, and refuses a script that is an older catalogue revision. The page's section 7 shows an **approval recorder** block and the exact **words to type** for each phase.
- **Tried in real Claude Code 2.1.325** (15 calls, about 4½ cents, only the file tools allowed): a forged marker was refused **even before the task folder existed**; before the approval the next phase file and the code were refused; near misses recorded nothing; the phrase wrote a marker with the file's real hash; after it the writes went through; **when the agent edited the approved file, the next writes were refused**; approving again wrote the new hash and the work went on. Token cost: **+891 tokens of skill text at tier 2, +2,220 at tier 3** (an estimate, [table in the doc](docs/approval-marker.md#what-it-costs-in-tokens)).
- **No route, no model, no migration, no new library.**
- **Tests:** backend **7,013 passed / 29 skipped / 0 failed** (7,042 tests against 6,700 after slice BM: 342 new), Linux git 6,987 passed / 55 skipped / 0 failed in 3 min 30 s, web **995** and a clean typecheck, browser **214 of 214**; **143 deliberate breaks, all caught in the end** (123 the first time; 16 weak tests of mine strengthened, 1 redundant check deleted, 1 equivalent change); **one independent review by two readers** (a working forgery in the folder that holds approvals, a wrong default for a plan with no code phase, a proof that tried too little, wording and page fixes, all fixed test-first, and the real run above repeated afterwards).
- **Limits, plainly:** a **shell command can still write a marker** (the guard does not see the shell), and so can a nested `claude` or a scheduled prompt; a marker records that the words were typed, not that the person read the file; it binds only its own file; an approval after the code binds the text, not the code; a marker counts whoever wrote it; the editor extension was not tried; the recorder's `main` is run by tests and real Claude Code, not by the build's proof.

## jest and vitest in "Check the change" (slice BO)

"Check the change" tries a run's proposed edit on a throwaway copy and could already run Python's `unittest` and `pytest` and Node's own `node --test`. It now also runs **jest** and **vitest**, the two JavaScript test runners most projects use ([doc](docs/js-test-runners.md), [the design](docs/superpowers/specs/2026-12-10-js-test-runners-design.md)). A test **report** is only ever read by code and **a check is passed only if it ran**.

- **Offered only when it can work:** a runner appears on the page's list only when the project's **own packages** include it (found by the strict readers of `package.json` and its lockfile from slice AV) and the folder holds a test file it would run (`*.test.*`, `*.spec.*`, or a file in `__tests__`). It needs **Install** ticked, and when it is not, the refusal says exactly that. The page's list and the server's refusal come from one rule, so they cannot disagree.
- **The report is read strictly:** jest prints `--json` and vitest prints `--reporter=json`, one line each. Code reads only the last non-empty line, with a size limit, a depth limit and a fixed shape. A failing test is named `<file>::<test name>`, a file that could not even load is named `<file> (suite failed)`, and **"no tests found" or a missing report is "could not run", never a pass**. A test's name is the project's text and is only ever shown as plain text.
- **Versions:** vitest is offered from 3.1 up to 5.x (older ones refuse the option the read-only test box needs, `--configLoader=runner`; version 5 first crashed because it writes its report inside the project's own folder, which is read-only there; since slice CB one command writes the report outside the project for every version, and 6 and newer are refused as untried); either refusal says which in a sentence. jest is not held to a version: it was measured at 29.7 and 30.5.
- **Nothing else changed:** the sandbox's flags are not loosened, no model is asked, no route, no migration, no new library.
- **Tried for real** (the real registry, a real install, the real locked box): jest 29.7.0 and 30.5.2, vitest 3.2.4 and 4.1.12, and the "no tests found" case of both.
- **Tests:** backend 7,336 passed / 35 skipped / 0 failed on Windows (323 new; 6 of the skips are the opt-in live tests, which passed on their own), Linux git 7,310 passed / 61 skipped / 0 failed in 3 min 46 s, web 1,006 and a clean typecheck, browser 214 of 214 (the same steps as before); **76 deliberate breaks, all caught in the end** (72 the first time; 3 weak tests of mine strengthened, 1 equivalent change whose dead condition was deleted); no independent review.
- **Limits, plainly:** a vitest older than 3.1 or from 6 on is refused (5 was refused until slice CB); a bare `test.js` is not recognised; a report of more than about 2,000 tests is cut by the sandbox and is "could not run" (about 800 before slice CB raised the cap); Python 3.13 and Node 22 only; mocha, ava, tap and jasmine are not read; Yarn and pnpm workspaces are read too (npm workspaces since slice BQ, Yarn 1 and pnpm projects since slice BP, Yarn and pnpm workspaces since slice BR).

## Yarn and pnpm projects in "Check the change" (slice BP)

"Check the change" could install a Node project's packages only when it had a `package-lock.json`. A project locked by **Yarn 1** (`yarn.lock`) or **pnpm 9 or 10** (`pnpm-lock.yaml`) is now installed too ([doc](docs/yarn-pnpm.md), [design](docs/superpowers/specs/2026-12-11-yarn-pnpm-design.md)).

- **The one idea:** the install container, its flags and its single command (`npm ci --ignore-scripts`) did not change. Strict readers of ours (`lock_yarn.py`, `lock_pnpm.py`) read the other lockfile, `lock_convert.layout` lays the flat list of packages out as a `node_modules` tree, and the **`package-lock.json` npm would have written goes through the same checks an npm lockfile gets** (registry only, an integrity hash on every package, plain names). `package-lock.json` always wins, so no project that installed before changes; both a `yarn.lock` and a `pnpm-lock.yaml` with no npm lock is refused as unclear.
- **Strict, because the file is the project's:** only the line shapes the tool writes; pnpm's YAML is read by a small parser of our own (no anchors, aliases, tags, block scalars or duplicate keys), never by PyYAML; Yarn 2+ (Berry), other pnpm versions, patched dependencies, git, file, link, URL and workspace packages are refused in words; a refusal never repeats a line of the file. The layout is **proved the way that matters**: a test walks every written entry up its folders as Node does and checks it finds what it asked for, and the real npm library validated 855 random graphs the reviewer made.
- **Packages for another system:** a Yarn file does not say which system a package is for, so `npm ci` installed every system's native binaries (389 MB against a 600 MB cache limit). The copier now leaves out a package whose own `os`, `cpu` or `libc` cannot be this system and says how many.
- **Nothing else changed:** no model, no new route, no migration, no new library, nothing of any package runs.
- **Tests:** backend **7,721 passed / 38 skipped / 0 failed** on Windows (about 385 new), Linux git 7,661 passed / 98 skipped / 0 failed in 3 min 28 s (34 of the skips are the copier tests: that container has no node), web 1,007 and a clean typecheck, browser suite not re-run (no route or page behaviour changed); **222 deliberate breaks in three rounds, all caught in the end** (52 first-round survivors: 48 closed with new tests, 4 dead checks deleted; one equivalent change); **one independent review: 0 Critical, 3 Important (a regular expression that took exponential time on a hostile pnpm key; a layout whose output size was not bounded; an empty lockfile ended in an unexpected error) and 6 Minor, all fixed test-first except one written down as a limit**.
- **Limits, plainly:** Yarn 1 and pnpm 9/10 only; **workspaces are read since slices BQ (npm) and BR (Yarn and pnpm)**; some graphs where packages need each other in a circle and several versions exist are still refused as "nested too deeply" (slice BU lays out many of them; a package that asks for another version of its own name cannot be laid out by anyone); Yarn's file cannot say which packages have an install script; the layout is valid, not identical to npm's.

## npm workspaces in "Check the change" (slice BQ)

A project that keeps several packages in one repository (`"workspaces": ["packages/*"]` in `package.json`, one `package-lock.json` at the root) was refused. "Check the change" now installs it and runs the tests
of a workspace package in the sandbox with the project's third-party packages **and the other workspace packages taken from the copy that holds the proposed change**, so a change proposed to package `b` is what
the tests of package `a` import ([doc](docs/npm-workspaces.md), [design](docs/superpowers/specs/2026-12-11-npm-workspaces-design.md)).

- **The one idea:** the install container, its flags and its command (`npm ci --ignore-scripts`) are the ones every npm project gets. The cache holds no symbolic links, so the box rebuilds npm's links as **read-only bind
  mounts** from the copy (`/node_modules/<name>`), and the packages npm installed below a workspace are mounted where Node looks for them. Nothing of the project runs while installing.
- **Strict, because the files are the project's:** the list is plain folder names with at most one `*`; links are never followed; a folder is read only under the name it has on disk; at most 20 packages, 50 patterns and 5,000
  directory entries; every manifest is read like the root's and **written again**; the lockfile must say what the folders say (the project's own entry, one entry and one link per workspace); a package name must be a folder
  Windows can make (no `nul`, no final dot) and two names that differ only in capitals are refused, on every system.
- **The command line has a limit:** the box's command is one Windows command line (32,767 characters), so the mounts are bounded by code (28,000 characters of mount text) and a too-long project is "could not run" in words.
- **Page:** the install sentence says how many workspace packages the project has and that the tests are given them from the copy. Nothing changes for a project without workspaces.
- **Proven for real:** the lockfile real npm 10.9 wrote; a real box with the real mounts (Node found a sibling by name and each package's own version of `ms`; every mount refused a write); with the real registry, a
  sibling's proposed change failed before and passed after, and the second look used the saved copy.
- **Tests:** backend **8,023 passed / 40 skipped / 0 failed** on Windows (about 300 new), Linux git **7,951 passed / 112 skipped / 0 failed** in 3 min 34 s (the new copier tests need `node`, which that container lacks, so they skip),
  web **1,008** and a clean typecheck, browser **214 of 214**; **154 deliberate breaks, 152 caught in the end (125 first time, 27 weak tests strengthened) and 2 harmless equivalents** (a comment explains each in the copier).
- **One independent review:** no Critical finding and no way out of the sandbox; **2 Important** (a package name that Windows folds or refuses, or two names that are one folder, passed the reader and failed only after the
  network install, or let one package's tests run against another's files; the listing cost was unbounded) and 6 Minor, all fixed test-first, then 24 more breaks of the fixes, all caught in the end.
- **Limits, plainly:** a sibling is reached at `/node_modules/<name>`, not at its real folder (jest and vitest skip transforming files under `node_modules`); a sibling's built `dist/` is absent (nothing is built); at most 20
  workspace packages, no nested workspaces; **Yarn and pnpm workspaces were added by slice BR**; a preview reads the package files once for each folder it offers (about 8 seconds on a hostile project, local only);
  no browser step shows the new sentence (the browser suite's scripted sandbox runs only a Python project).

## Yarn 1 and pnpm workspaces in "Check the change" (slice BR)

A workspaces project locked by `yarn.lock` or `pnpm-lock.yaml` was refused ("workspaces are read only with a package-lock.json"). "Check the change" now installs it the way slice BQ installs an npm one, and the tests of a
workspace package run in the sandbox with the project's third-party packages **and the other workspace packages taken from the copy that holds the proposed change** ([doc](docs/yarn-pnpm-workspaces.md),
[design](docs/superpowers/specs/2026-12-12-yarn-pnpm-workspaces-design.md)).

- **The one idea:** the container, its flags and its one command (`npm ci --ignore-scripts`) are **unchanged**. Strict readers of ours read the file and the workspace list, lay the packages out as the `package-lock.json` npm
  would write, and that file goes through the **same checks an npm lockfile gets**.
- **Where the list is kept depends on the tool:** Yarn reads `workspaces` of `package.json` (a list, or `{packages}`; a non-empty `nohoist` is refused), pnpm reads `packages` of `pnpm-workspace.yaml` and **ignores**
  `workspaces` of `package.json`. A small reader of our own (no YAML library) reads that file: only `packages`, everything else skipped and never evaluated, refusals by line number.
- **Decisions copied from the real tools, then proved with them:** Yarn writes no entry for a workspace package or for a request a sibling satisfied, so a small **semver range reader** (`conductor/semver.py`) decides what Yarn
  decided and answers "no" to anything it does not understand; pnpm's `workspace:*`, `^` and `~` are written for npm as plain ranges; **Yarn applies `resolutions` before it links a workspace** (shown with real Yarn 1.22.22), so a
  resolution that names a workspace package is refused.
- **Proven for real:** fixtures written by **real Yarn 1.22.22 and real pnpm 9.15.9**; the tree made from each equals the one made from real npm's file for the same project; 400 random workspace projects validated by the
  **real npm library** (400 good, 0 bad; 30 also a real `npm ci --dry-run --offline`); the semver reader against npm's own `semver` (300,000 near-miss pairs, 0 unsafe "yes"); live with the real registry and the real sandbox.
- **Tests:** backend **8,569 passed / 42 skipped / 0 failed** on Windows, Linux git **8,492 passed / 119 skipped / 0 failed**, web **1,009** and a clean typecheck, browser **214 of 214**; **122 deliberate breaks** (101 caught first time, 18 after a
  stronger test, 1 dead check deleted, 2 harmless equivalents) and one in the page.
- **One independent review:** no Critical finding and no way out of the sandbox; **2 Important** (a folder below a list that cannot be read was answered with untrue reasons; the semver reader said "yes" to `==1.0.0` and four
  more shapes where npm says "no") and 5 Minor/suspected, one of them (Yarn `resolutions`) shown with real Yarn to be Important; all fixed test-first.
- **Limits, plainly:** `**` and `!` in a list were refused here and are read since slice BS (next section); Yarn `nohoist`, pnpm aliases, paths, `catalog:` and injected packages are refused in words; Yarn 2+ and other pnpm lockfile
  versions are not read; a workspace package inside another's folder is refused for Yarn and pnpm; everything slice BQ lists still holds; the semver reader is checked against the host npm's copy of `semver`, not Yarn's own.

## `**` and `!` in workspace lists (slice BS)

Most pnpm projects write their workspace list with `packages/**` (every package at any depth) and `!**/test/**` (but not those). Such a project was refused. "Check the change" now reads those lists **the way the tool that
wrote the lockfile read them** ([doc](docs/workspace-globs.md), [design](docs/superpowers/specs/2026-12-12-workspace-globs-design.md)).

- **The one idea: ask the real tools first.** What `*`, `**` and `!` mean was not guessed: the same tree and **819 lists** were given to real npm 10.9.9, Yarn 1.22.22 and pnpm 9.15.9, and the answers were saved as data
  (`backend/tests/fixtures/workspace_globs/golden.json`; `scripts/workspace-globs/` makes them again). The tools agree on most shapes and **disagree in five places**; each of those is a refusal (or one rewrite) with a test, never a guess.
- **What changed:** `conductor/workspaces.py` has a new reader (`read_patterns`), a table-based matcher (no recursion) and a bounded, remembered walk of the folders (`expand`). The container, its flags and its one command
  (`npm ci --ignore-scripts`) are unchanged, and no page or route changed.
- **The five disagreements, in words:** a positive entry after a `!` entry is refused; Yarn 1 ignores `!`, so a Yarn project that uses one is refused; `**` alone is refused for npm and Yarn (they count the project's own
  folder) and read as `*/**` for pnpm; a `!` entry whose text pattern matches an inclusion's text makes npm drop the inclusion (found in npm's source) and is refused; `bower_components` is never matched.
- **Proven for real:** three lockfile projects written by the real tools (`packages/**`, with `packages/skip` left out by npm and pnpm); the golden replay; npm's own `minimatch` on 3,566 pairs (it found a trailing-`**` mistake in the
  first version of the rule); and real npm's `validateLockfile` and `npm ci --dry-run --offline` on seven converted projects (7 good, 0 bad).
- **Tests:** backend **8,762 passed / 42 skipped / 0 failed** on Windows (193 more than before), Linux git **8,685 passed / 119 skipped / 0 failed** in 3 min 55 s; the web and browser suites were not run because no page or route changed; **37 deliberate breaks**: 34 caught first
  time, 2 survivors strengthened and then caught, 1 harmless equivalent. No independent review (a reader and a proof, no new surface).
- **Limits, plainly:** only npm 10.9.9, Yarn 1.22.22 and pnpm 9.15.9 on one tree were measured; the rule about a `!` entry matching an inclusion's text is cautious (it refuses 111 lists; for 109 of them the tools agreed, and
  a finer rule is not built); links are never followed; braces, `?`, `[]` and a star inside a name are still refused.

## Check this repository itself (slice CB)

"Check the change" could not check **this** repository: its whole test suite does not fit the 120 seconds a test run gets in the locked box (the frontend's 1,016 tests hit the limit three times), its vitest is version 5 (which the check refused), and a test report of that size was cut. It now offers a second choice, **only the tests named for the changed files**
([doc](docs/check-this-repo.md), [design](docs/superpowers/specs/2026-12-15-check-this-repo-design.md)).

- **The choice:** a new **"Which of these tests"** radio on the page (and `scope: "changed"` on the route; the default stays "all"). For **pytest, jest and vitest** it runs only the test files whose **file names** match the changed files (`checks.py` selects `test_checks.py`, `test_checks_*.py` and `checks_test.py`, never `test_checksum.py`; `taskCheck.ts` selects `taskCheck.test.ts`). **No file is opened, and the page never says the chosen tests "cover" the change**: every sentence says the match is by file name only.
- **Honest about what it left out:** the same files run **before and after** the change (a test file the change makes runs after it only); a partial run says in the headline "only N of M test files ran" and how many were not run (and lists the changed files that no test is named for); **if no test is named for the changed files, no test runs and no package is installed**, and the page says so instead of showing a pass.
- **Vitest 5:** one command now writes the report outside the project for every version (3.1 up to 5.x; 6 and newer are refused as untried), and a test run may print up to **900,000** bytes (the sandbox keeps 1,000,000), so a report of about 2,000 tests fits.
- **Proven for real** (real sandbox, real package install): a deliberate break in this repository's frontend (vitest 5.1.1) was found in 24 seconds by running 1 of 52 test files, and a break in its backend (pytest) in 174 seconds by running 2 of 222 files; both ended `tests_regressed`. Two opt-in live tests keep checking this repository itself ([test](backend/tests/test_check_this_repo_live.py)).
- **Tests:** backend 9,391 passed / 48 skipped, web 1,077 in 52 files with a clean typecheck, browser 216 of 216; the 24 live tests with the real sandbox and network passed; **59 deliberate breaks, 58 caught** (the other one changes nothing); one independent review: 0 Critical, 1 Important (fixed: vitest's name filter could pull an already failing test file into the run after the change only), 8 Minor (deferred, listed in the doc).
- **Limits, plainly:** the whole frontend suite still does not fit the box, and **its jsdom component tests cannot start a worker there** (measured with 512 MB, 1 GB and 2 GB alike, so it is not memory; the cause is unknown), so a component's own test file can end "could not run"; selection is by file name only (a test with a different name is never chosen, and the page lists the changed files that had no named test); `dev-requirements.txt` and `src` layouts were not needed here and are not built; the model's own "check my change" loop keeps running all tests.

## Stop a working build, suggestion run or behaviour scan (slice CK)

A **build** (Builder), a **suggestion run** (Repository page) and a **behaviour scan** each take minutes, and until now the only way out was to wait. Each now has a **Stop** button while it works
([doc](docs/stop-a-job.md), [design](docs/superpowers/specs/2026-12-18-stop-a-job-design.md)).

- **What a stop does:** the job ends as **Stopped**, shown in **amber, never as a failure**, with the sentence the server wrote ("You stopped this build before it finished. Nothing it made is kept."). A stopped build leaves no half-built folder but keeps the requirement you approved; a stopped run or scan keeps no result (part of a scan is not a scan). **Try again** / **Run it again** starts a new job.
- **How:** one on/off flag per job (`builder/job_stops.py`), looked at before every model call, right after each call is recorded and while a retry waits. A stop is a `Cancelled` exception (a `BaseException`, so no `except Exception` inside the pipelines swallows it), and every job catches it **by name**; a test reads the code and fails if a job handed to the runner does not.
- **Routes:** `POST /api/builds/{id}/stop`, `POST /api/suggestions/{id}/stop`, `POST /api/scans/{id}/stop`. Another person's job, an unknown id and a malformed one are the same 404; a job that is not working is a 409.
- **The allowance is never given back:** every model call already made keeps its usage row, and a stop takes no new slot. The Dashboard treats a stopped build as your own act: it is not on "Needs attention", and "Recent builds" shows the amber **Stopped** badge.
- **Tests and review:** backend 9,792 passed / 48 skipped (one after another), web 1,145 with a clean typecheck, browser 224 of 224, Linux git 9,711 passed, live 63; 14 deliberate breaks, all caught; one independent review found one Important defect (a Stop pressed as the job finishes could overwrite its finished result), fixed test-first. **Not a clean all-gates run:** one older timing test failed twice in the 6-worker backend gate on a slow machine and passes alone and in the one-after-another run ([the doc](docs/stop-a-job.md) has the numbers).
- **Limits, plainly:** a stop is not instant (a model request already sent finishes first, then its answer is thrown away); a build looks at the flag only at its start and its model calls, not before its scripts run; the Testing Lab's runs cannot be stopped yet; the hosted version gets the same routes, untried on a real host.

## Change one item of the requirement (slice CM)

On **Check the requirement** each of the six items the Builder read from your words has a **Change** button, so one wrong item no longer means **Start over**
([doc](docs/edit-requirement.md), [design](docs/superpowers/specs/2026-12-18-edit-requirement-design.md)).

- **What it does:** **Change** opens a box holding the item's present text (a list item is one entry on each line). **Save change** replaces that one item. The item then says **Changed by you** and shows your text as "Your words". **Approve and build** waits while a box is open, so what you typed is never left out of what you approve.
- **No model, no job, no allowance:** `POST /api/builds/{id}/requirement` with `{slot, text}`, only while the session awaits approval. Your text is its own evidence: code reads it into the item, stores it behind a label it writes (`[change to constraints] ...`, never counted as your words), and the same `quote_is_theirs` rule and `check_completeness` that judge the model's reading must accept it, or nothing is saved. A refusal says which rule ("That change would leave the goal unanswered: it needs at least 10 characters.").
- **Safe against a race:** the change is one conditional write under the lock that answer and approve share, so a change and an approval cannot both win (409). `spec.json` keeps your text next to the item. No new column and no migration: "Changed by you" is read from the labels in your words.
- **Limits:** 20 entries of at most 500 characters; the goal and the failure behavior at most 1,000; at most 20 changes in a session; a plain "none" only for the inputs and the rules.
- **Not done, on purpose:** a model does not re-read your change, so it can contradict another item (that is yours to see); the first description, a requirement already being built and the command line's prompt cannot be changed; there is no Undo (change the item again).
- **Tests and review:** all gates passed with `--live` on `6e1a881`: web 1,164, backend 9,940 passed / 48 skipped, browser 228 of 228, Linux git 9,859 passed, live 63; about 100 deliberate breaks, all caught (one guard of the docs survived once and was tightened). One independent review: 0 Critical, 2 Important fixed (two lines of "none" were saved as the outputs; nothing failed without the lock), 1 Minor fixed (a hidden character the build would then refuse). A small clean-up of its leftovers is slice CN, next section.

## The small clean-up after slice CM (slice CN)

Closes the Minor findings of slice CM's review; no new feature ([doc](docs/edit-requirement.md), [design](docs/superpowers/specs/2026-12-21-cleanup-after-cm-design.md), [plan](docs/superpowers/plans/2026-12-21-cleanup-after-cm-slice-cn.md)).

- **One definition of "none" for the checklist.** The outputs and the acceptance criteria use the same test (`none`, `n/a`, `na`, `nothing`, `no`, `nil`, `not applicable`, `n.a`, `n / a`; capitals, spacing and a closing full stop, comma, exclamation mark, semicolon or colon do not matter), so a model's reading of `None.` as the outputs, or a criterion that is only `not applicable`, is now missing, like the same text typed in a change.
- **A lone surrogate (half of an emoji) in an answer is a 422 in words, not a 500.** The first description and a change already were: pydantic refuses the string when the field has a `max_length`.
- **The Change box for a keyboard user.** The focus goes back to the item's **Change** button when the box closes; **Escape** cancels (not while a save is on its way: the box is read-only then); a text already over 5,000 characters says *This text has 5,001 characters; the limit is 5,000.* and keeps **Save change** off; "Your words" keeps its line breaks; and a 409 on **Save change** loads the session as it is now instead of leaving a card that is no longer true.
- **Built by a split team of agents:** one wrote the tests from the design only (they were red for the right reasons first), one made them pass without touching them, two fresh reviewers read the whole change, and I ran the browser suite, the docs and the commits.
- **Tests and review:** all gates passed in one run with `--live` on the code commit `ff92466` (exit 0, 49 minutes): web type check, web 1,188, backend 10,008 passed / 48 skipped (11:10), browser 229 of 229 (4:20), Linux git 9,927 passed / 129 skipped (4:48), live tests 63 passed (27:45); 68 new backend tests (two files) and the web tests of the card and its helper (82 in two files); the browser suite is **229 of 229** (one new step; with the focus code broken on purpose exactly two steps failed, the new one and the older change step that now checks the focus after its save); 18 deliberate breaks before the review and 9 after it (3 of the code, 6 of the doc guard), all caught. Two independent reviews: 0 Critical; 3 Important of the docs (three untrue sentences) fixed with guards, 2 Important of the tests (a surrogate in an answer's key and any key closing the box: nothing failed) fixed with tests that fail under the break, 1 Important ruled on purpose (below).
- **What was left, and where it went:** this slice left five things open (a 409 that said nothing about the text you typed, a lone surrogate in a cited place, the architect's and the quality checks' own "none" lists, the outputs question's wording, goals made only of punctuation). [Slice CO](#the-leftovers-of-slice-cn-and-the-safety-fixes-of-an-audit-slice-co) closed them. What is still not done, and why, is kept in one place: the "Left after slice CO" list of [edit-requirement.md](docs/edit-requirement.md#what-it-does-not-do-on-purpose).

## The leftovers of slice CN and the safety fixes of an audit (slice CO)

Closes the items slice CN left open, and fixes what an independent audit of the whole app found. The one new thing you see is a notice ([doc](docs/edit-requirement.md), [design](docs/superpowers/specs/2026-12-21-cleanup-after-cn-design.md), [plan](docs/superpowers/plans/2026-12-21-cleanup-after-cn.md)).

- **A change that arrives too late says so.** If **Save change** is answered with a 409 (you approved the session in another tab, or the build had started), the page loads the session as it is now and shows a **Your change was not saved** notice that keeps the text you typed on screen, so you can copy it. The notice takes the keyboard focus and stays until you press **Dismiss**, leave the page or reload it.
- **A lone surrogate in a cited place is a 422.** Half of an emoji in a cited place of a start from a repository is now refused in words, not saved as a session that can never be opened.
- **The "none" words match everywhere.** The architect's criteria and the quality checks use the same test as the checklist and the Change box, and the result page numbers the acceptance criteria the way the builder does.
- **A goal needs at least 3 letters or digits** (so `...` is no goal); the same holds for the failure behavior and the acceptance criteria.
- **The Change box:** the focus goes back to the item's **Change** button, and **Escape** cancels from the box, from **Save change** and from **Cancel** (not while a save is on its way, and not while an input method is composing text).
- **Safety fixes of the audit (your own computer):** `serve` refuses to start when its port is busy, before it opens the database (a second server used to mark the first one's running jobs "interrupted"); the four server options `SKILLFORGE_DATA_DIR`, `SKILLFORGE_UI_ORIGINS`, `SKILLFORGE_USAGE_KEEP_DAYS` and `SKILLFORGE_WSL_DISTRO` are read only from a real environment variable, and `serve` stops if one is written in `.env` ([docs/settings.md](docs/settings.md)); a data folder written by a newer version is refused with a plain sentence instead of an error trace; new tests pin the local-only lock (`serve --host` beyond this machine is refused without the hosted settings). The new section [Back up, restore, move](docs/database.md#back-up-restore-move) says what the data folder holds and how to copy it.
- **Tests and review:** the full run of every gate with the live tests (`python scripts\gates.py --live`, in a clean clone, on `2ab1cfe`) passed on 2026-12-21 (the tool printed `ALL GATES passed`, exit code 0, 51:39 in all): web typecheck, web unit tests 1,243, backend 10,433 passed and 51 skipped, browser (Edge) 230 of 230, Linux git 10,354 passed and 130 skipped, live tests 63 passed. Only documentation changed after that commit.
- **Left:** what is still not done, and why, is in one place: the "Left after slice CO" list of [edit-requirement.md](docs/edit-requirement.md#what-it-does-not-do-on-purpose).

## Robustness and honest gates (slice CP)

The Important items of the closing evaluation of the app for local use. **All of it is built, independently reviewed and checked by one full run of every gate**; the few items still open are on [the status page](docs/superpowers/plans/2026-12-21-slice-cp-status.md).

- **One server for each data folder.** A second `serve` on the same data folder is refused, even on another port, in plain words ([database.md](docs/database.md)).
- **Leftover sandbox containers** that a stopped server left running are killed when `serve` starts, in the background ([sandbox-wsl.md](docs/sandbox-wsl.md)).
- **A copy of the database before an upgrade** (`skillforge.db.before-<revision>-<time>.bak`, the newest 3 are kept); if the copy cannot be made, nothing is upgraded ([database.md](docs/database.md)).
- **When the models have a bad day:** Retry stays when the main model was only busy, a person reads one plain sentence for each kind of error (no provider text), and an expired Gemini key says to check the key ([ai-engine.md](docs/ai-engine.md)).
- **Honest gates:** the gates tool says `unclear` for a skip reason nobody listed and shows the three most common skip reasons under each gate, `summary.json` has all of them ([run-every-gate.md](docs/run-every-gate.md)).
- **True documents:** a fresh-machine setup and update guide above, `api.md` with all 108 routes, a [developer guide](docs/developer-guide.md).
- **The closing work (2026-12-22):** the Linux gate reads and checks its skip reasons and fetches every grammar before pytest; the Settings page prints the note that one tiny question passing does not prove a real-size job will; a wrong backup model says to check `LLM_FALLBACKS`; a second sandbox sweep runs 10½ minutes after the start; a provider's own reason is shown only on the owner's terminal, with keys removed; the README steps, the bold names in the two page guides and the git version are true again, each with a guard test.
- **Tests and review:** two reviewers and a fresh whole-branch reviewer read the combined work (0 Critical; 1 Important and 1 re-graded Minor fixed; the rest written down: [the review record](docs/superpowers/plans/2026-12-22-cp-review.md)). ALL GATES `--live` passed on the final commit `fd787fe` (exit 0, 47:30, 2026-12-22, in a fresh clone): web type check 0:14, web 1,244 passed, backend 10,766 passed / 49 skipped (12:01), browser 230 passed (4:55), Linux git 10,685 passed / 130 skipped (6:13), live 63 passed (23:47); the Windows System log shows no sleep (Kernel-Power 506/507) inside the run. Two earlier live runs on the same code failed because Windows went into Modern Standby during the run (a network call that crosses a sleep never answers); the gates tool now also asks Windows to keep the screen on, which stops it (`fd787fe`).
- **Still open:** [the status page](docs/superpowers/plans/2026-12-21-slice-cp-status.md) (the rest of the evaluation's list and the review's small notes).

## The last items for local use (slice CQ)

Six small things a person on this one computer could still meet, left by the closing evaluation of slice CP ([design](docs/superpowers/specs/2026-12-22-slice-cq-design.md), [plan](docs/superpowers/plans/2026-12-22-slice-cq.md)). **Built and tested, and independently reviewed (0 Critical, 4 Important: fixed, or measured and written down: [the review record](docs/superpowers/plans/2026-12-22-cq-review.md)); the first full run of every gate (on `a63a097`) passed five gates and failed one live test (fixed, below), and then ALL GATES `--live` passed on the final code commit `542f57f` (exit 0, 2026-12-22, 17:37 to 18:24, in a fresh clone; the commit after it changes documents only): web type check 0:09, web 1,244 passed (0:25), backend 10,860 passed / 49 skipped (12:47), browser 230 passed (5:01), Linux git 10,779 passed / 130 skipped (5:03), live 63 passed (23:40); the Windows System log shows no sleep (Kernel-Power 506/507) inside the run.**

- **Ctrl+C stops `serve` in seconds when jobs are working, but not while a request is in the middle of a model call.** The job pool's threads used to hold the process until a model call ended, which could be minutes. Now every working job is asked to stop (the Stop button's own flags), the server waits up to 5 seconds and ends; a build that was working shows as `stopped` with Try again, and one that could not stop in time is marked `failed` at the next start. Measured on a real server: 2.3 seconds. A request that is working (making a Task Plan calls the model inside the request) holds the server until its model calls end (each has a 90 second limit by default, a plan makes one or two, a failed call is tried again), and a second Ctrl+C does not cut it short: measured, and what to do then is in [stop-a-job.md](docs/stop-a-job.md).
- **A grammar list that could not be read is asked again after a minute.** One network blip no longer makes a language look missing for as long as the server runs; while it waits, the reason says the list could not be read; a good read is kept for good, and a failed download of one grammar says to check the network and that it is tried again in a minute ([languages.md](docs/languages.md)).
- **A failure reads in plain words.** About 30 messages that showed a Python class name (`OSError`, `JSONDecodeError`, `SyntaxError`) now say what kind of thing failed ("the computer could not finish a read or a write", "the code could not be parsed"); for a failure of the server's own work (a file it reads or writes, the network, a model call) the class name and the traceback stay in the server's log, and a file of yours that cannot be parsed is named in the message with what is wrong with it. The Builder's catch-all no longer shows the exception's own text either (it can hold a path). Three guard tests fail on a new message that builds a class name or an "Unexpected error" from an exception, or that shows a plain phrase for a failure and neither logs it nor is listed with its reason ([api.md](docs/api.md#what-an-error-says)).
- **A web page on another site can no longer make the local server start its Docker probe.** In local use a request that a browser marks as cross-site, or that has an `Origin` the API does not trust (`Origin: null` too), is refused with a 403 for every method; the app's own page, a script with no browser headers and the hosted version answer as before ([api.md](docs/api.md)).
- **Every Python package is pinned.** `backend/constraints.txt` holds all 53 packages of the tested environment; the install commands above and the Linux test image use it (`-c`), and its header says how to refresh it ([environment-notes.md](docs/environment-notes.md)).
- **A sixth walk, with the real model and the real sandbox:** an agent and a skill with a script built, approved and saved; a Ctrl+C and a hard kill while a build worked; cross-site requests; a failure in plain words. **No product defect** ([the record](docs/superpowers/plans/2026-12-22-sixth-walk.md); its one scare was Windows passing "ignore Ctrl+C" down to a program started by another program, now said in stop-a-job.md).
- **The first full run found one more thing, and it is fixed.** `gates.py --live` on `a63a097` (a fresh clone, 2026-12-22, 16:42 to 17:28): web type check, web tests (1,244), backend (10,857 passed, 49 skipped), browser (230) and Linux git (10,776 passed, 130 skipped) passed; the live tests failed **1 of 63** (`test_install_live.py`, the pnpm 9 project) with "The installed packages could not be saved in the cache folder." The Windows System log showed no sleep in that window. Run alone, the same two live tests (yarn 1 and pnpm 9) passed **22 times in a row**, so it was intermittent: the cache renames a folder of thousands of just-written files into place, and Windows refuses that while a virus scanner or the search indexer holds one of them (the library and the GitHub download already tried again for the same reason; the cache did not). The cause was not caught in the act (the real error was hidden), so this is the likeliest explanation, not a proven one. Now the cache tries 8 times with a longer wait each time (about 14 seconds at most) and writes the real error to the server's log, so a repeat explains itself ([install-packages.md](docs/install-packages.md)). The second full run, on the fixed commit, passed every gate, the 63 live tests included.
- **Checked so far:** every change was written test first and broken on purpose (32 breaks, 2 more for the Builder fix; all caught in the end, two gaps in the first tests found and closed). The whole suite ran once on Linux git on the branch (4 old tests pinned a class name: fixed). After the review, 14 more breaks of the fixes were all caught in the end (one doc guard first let one through and was made stricter), and the whole backend suite on Windows passed again: 10,857 passed, 49 skipped, 0 failed.
- **Not built:** the rest of the evaluation's list and the close-out review's small notes stay as they were ([the status page](docs/superpowers/plans/2026-12-21-slice-cp-status.md)).

## Keep a suite in the plugin library (slice BH)

A built suite can be **kept in the plugin library** instead of only downloaded ([doc](docs/suite-to-library.md), [the design](docs/superpowers/specs/2026-12-09-suite-to-library-design.md), [the record](docs/superpowers/plans/2026-12-09-suite-to-library-slice-bh.md)). Section 7 of the Task Plan page has a second button, **Save to the plugin library**, beside Download zip.

- **The server builds it again and the library checks it.** The page sends only whether the hook is wanted. `POST /api/plans/{id}/suite/save` builds the same suite the zip holds, runs the suite's own checks and hands the files to the library's checked import, so what is kept is the zip's files byte for byte (a test compares every file). A failed suite check is refused in the zip's words; the library's own refusal is a 422 with its checks. No model, no program, nothing in your project; off in the hosted version.
- **It behaves like any plugin in the library.** The first save is v1, named after the approval (`task-` and 8 hex digits); the same suite again makes no second version ("Already in the library"); the same plan saved with the hook is v2 and the library's risk comparison says what got riskier; v1 is never touched. The note on a version is fixed text, so nothing a person or a model wrote is in it.
- **Said before the button.** The suite holds the text of your approved plan (request, answers, rules, allowed files) and a library export hands it on; nothing leaves your computer. The page saves the suite that was **on screen** (the choice it was built with), as the zip does, and the sentence about a save is cleared when the suite is built again. It never says a suite is safe: a risk comparison compares two versions.
- **Tests:** backend **6,484 passed / 26 skipped / 0 failed in 7 min 10 s** (23 new), Linux git **6,455 passed / 55 skipped / 0 failed**, web 904 (34 new) and a clean typecheck, browser **204 of 204** (5 new steps); **17 deliberate breaks of the route (all caught the first time) and 33 of the page (30 the first time; the 3 that survived were an untested client method, and writing its tests found a real defect: a validation 422 read as a save)**, and one in the real browser (the page saving without the hook was caught by exactly the step that guards it). No independent review: one route that hands the zip's bytes to the library's own import, and one button.
- **Limits, plainly:** a saved suite has passed the suite's and the library's checks, which is not a statement that it is safe; only the owner's plugin library on this computer; no history beyond the library's versions; deleting the plan does not delete the plugin.
- **Also found:** the full run showed a fourth test that depended on the clock (a zip stamped with the wall clock changed a folder named for its hash: [slice BI](docs/superpowers/plans/2026-12-09-flaky-test-slice-bi.md)); fixed with no product change.

## Plan again from your answers, on the command line (slice BJ)

`python -m skillforge plan` could print a plan's questions, but only the Task Plan page could take your answers ([slice AO](#planning-again-from-the-answers-slice-ao)). Now the command can too ([doc](docs/plan-again-cli.md), [the design](docs/superpowers/specs/2026-12-10-plan-again-cli-design.md)):

```powershell
cd backend
python -m skillforge plan "..." --repo C:\path\to\repo --json --save first.json
# write answers.json: {"<a question's words, as the plan printed them>": "<your answer>"}
python -m skillforge plan --again first.json --answers answers.json --repo C:\path\to\repo
```

- **The page's own engine.** The command reads the saved plan and your answers, then calls the same functions as the page (`read_answers`, `earlier_pairs`, `make_plan`), so an answer means the same thing in both places. The request comes from the saved plan, so it cannot drift: give no task text.
- **Answers are named by the question's words,** because a printed plan has no numbers. Capitals and spacing do not matter; nothing fuzzier is matched. A blank answer means none, and each answer is cleaned and limited like one typed on the page.
- **Checked before anything is sent or downloaded.** Both files are size-limited and read as text, a plan file must really be a plan, and a refusal says what is wrong without repeating what a file held. A plan made for one repository is not moved to another or to none; the notice before a model is asked now says your answers go with the request.
- **It keeps nothing.** No approval and no record: the saved JSON file is the record, and the new plan can be saved and made again. The printed plan ends with the answers it was made from, as the page shows them.
- **Tests:** backend **6,520 passed / 26 skipped / 0 failed** (36 new), Linux git **6,491 passed / 55 skipped / 0 failed**; **34 deliberate breaks, all caught in the end** (one first survived because a test's expected sentence also sat inside another message; two were first anchored wrongly and did not run). One real run with Gemini: the first plan named only `post_invoice`; after an answer that mentioned `post_credit_note`, the second plan measured it too, and the sample project was unchanged. Web and browser suites were not run: no page or route changed. No independent review.
- **Limits, plainly:** an answer is recorded, not checked; a plan file is trusted as it is (a question edited by hand is treated as that question); for a GitHub link a changed repository gives a different copy name, so the command refuses and says to make a new plan; options (`--type`, `--tier`, `--budget`, `--sensitive`, `--no-ai`) are given again, as on the page; approving a plan stays on the page.

## Run an approved plan, read-only (slice AS, Task Conductor step C5)

An approved Task Plan can now be **run**. A model works through it on your folder, **one action at a time**, and code judges every action first ([doc](docs/runner.md), [the design](docs/superpowers/specs/2026-12-01-runner-design.md)). **Nothing in your folder is changed**: every edit the model proposes is kept as a diff you read and can download as a `.patch` file.

- **Where:** the Task Plan page, section **8. Run it (reads only)**, once a plan is approved. Routes: `/api/task-runs` (off in the hosted version).
- **What leaves your computer:** this is the first thing on the page that sends **file contents** to a model. The page says so first, and **Start** stays off until you tick the box. Names that look like keys or secrets, `.git`, dependency folders, links, binary, huge and hard-linked files are not read; **a secret in a file with an ordinary name would be sent**.
- **The model's five actions:** read a file, list a folder, propose an edit (the whole new text of one file the plan allows), ask you a question, finish. Code refuses anything outside the folder (links and junctions are never followed, and a Windows short name such as `ENV~1` is judged by its real name), any file the plan does not list, and anything that looks like a secret.
- **Two budgets:** the plan's reading budget, and a cap on the tokens the provider reports. At **80%** the run pauses and asks you; a read that would pass the reading budget is refused in words; a run stops when a budget is used up.
- **Pauses wait as long as you take**, even across a restart. Every resume re-checks that the plan is still approved **under the same approval** and that the folder is the plan's repository.
- **Checked:** backend **4,864 passed**, web 608, browser **152 of 152**, **62 deliberate breaks all caught**, one real run with Gemini (3 steps, 8 seconds, a one-line proposal that `git apply --check` accepted), and **one independent review: 1 Critical (a Windows short name read `.env`), 4 Important and 9 Minor, all fixed test-first** except one that is slice AT's work.
- **Limits, plainly:** it applies nothing and runs no test (`finished` means the model said it was finished, not that the work is right); a whole file is proposed at a time, so a file over 60,000 characters can be read but not edited; a run that is working cannot be stopped; the secret-name list is a net, not a guarantee.

## The runner on real code (slice AT, Task Conductor step C5, second part)

Slice AS built a read-only runner; its use and its review showed three limits, and slice AT removes them ([doc](docs/runner.md), [the design](docs/superpowers/specs/2026-12-01-runner-at-design.md)). It **still applies nothing and runs no test**.

- **Edits as small changes.** The new action `replace_text` changes **part of a file**: `old_text` must occur **exactly once** in the file as it stands now (counting the run's earlier changes to it, overlapping matches included), and `text` is what goes there. The change is spliced in at the matched place and every other line keeps its own ending. A file up to **400,000 characters** can now be edited (the command line's `cli.py`, 77,391 bytes, could only be read before). A match that is missing or ambiguous is refused in words and the model reads again.
- **Stop a run that is working.** **Stop after this step** on the page: the run ends at the next step, in words code wrote, and keeps what it had. A stop that arrives as the run pauses wins, and a restart clears a pending stop.
- **The size of the change is a third budget:** lines added plus removed, against a default by the plan's tier (**40 / 150 / 600 / 1,500**). It pauses at 80%; a proposal that would pass it is refused in words; reaching it does not end the run, so the model can still say what it did. The model sees the meter in every prompt.
- **A real run on `cli.py`:** 4 steps in 8 seconds, a first change refused in words (the model had guessed the text wrongly) and then made correctly, exactly one changed line, `git apply --check` accepted it, the repository unchanged. It also showed that each call costs about 8,000 tokens on a plan that lists 73 files, so **the default model-token floor is now 120,000**.
- **Checked:** backend **4,913 passed**, web 610, browser **153 of 153**, **35 deliberate breaks all caught**, and **one independent review: no Critical, 2 Important (overlapping matches were counted once; a one-line change in a mixed-line-ending file rewrote every line) and 9 Minor, all fixed**.
- **Limits, plainly:** the size meter counts lines (one very long line counts as one); a run saved before this slice gets its tier's default limit when it goes on; the secret-name list is a net. Trying the change on a copy and running the project's tests is **slice AU** (next section); applying it to your folder is still left to you.

## Check the change (slice AU, Task Conductor step C5, third part)

A run proposes edits but never applies them, so until now nobody had tried the patch. Under a run that proposed an edit, the Task Plan page now has **9. Check the change** ([doc](docs/check-the-change.md), [the design](docs/superpowers/specs/2026-12-02-check-the-change-design.md)). **Nothing in your folder is touched and no model is asked.**

- **A throwaway copy.** Code copies the project into a folder it removes afterwards (secret-looking names, `.git`, `node_modules`, links and hard links are left out and **counted and shown**; at most 5,000 files and 50 MB; refused before copying when larger), writes the proposed files into the copy, and runs four checks.
- **Four checks, each passed / failed / could not run (with the reason):** the files are still as the run read them (else the check stops: `stale`); the patch applies (`git apply --check`); each changed Python and JavaScript file compiles (in the Docker sandbox); and **the project's tests, before and after** (a command code offers, never typed: Python `unittest` or Node's test runner), where a test that failed before is not blamed on the change.
- **One verdict, chosen by code, worst first:** `stale`, `patch_fails`, `syntax_errors`, `tests_regressed`, `nothing_found`, `not_run`. **No sentence says the change works or is safe**: `nothing_found` says "evidence, not proof", and every headline lists what did not run. A project whose packages are missing is "could not run", never a failed test.
- **The sandbox is not loosened** (no network, read-only, no capabilities, non-root); only the test time (120 s) and memory (512 MB) differ. It fails closed: without a Linux container engine the checks that need one say "could not run".
- **A real check:** a throwaway project with three `unittest` tests, a real model asked to rename `add` to `total`, the real Docker sandbox, the same HTTP routes the page uses. The model changed the function and the import but not the two call sites; the check took 4 seconds and said `tests_regressed`: the patch applied, both files compiled, 3 tests ran before and 3 after, and **`test_add` and `test_add_negative` newly fail**. Nothing was left behind and the project's folder was unchanged.
- **Checked:** backend **5,073 passed / 6 skipped** (160 new, 10 of them in a real container), web 627, browser **158 of 158**; **115 deliberate breaks** (73 in the backend, 15 in the page's rules, 27 of the review's fixes): 100 caught first time, 14 weak tests of mine strengthened until they caught theirs, one equivalent change whose dead line was deleted; one more break **in the browser** (the page showing a project's output as markup) fails exactly the step that guards it. The browser suite also found a real defect of mine (two sibling components with the same React key left a stale copy of the run on the page), fixed. **One independent review (a fresh reviewer on the most capable model, the whole slice): 1 Critical, 3 Important, 10 Minor.** The Critical: the patch check runs the host's `git` on the copy, and a project laid out like a bare repository could make it run a command the project chose, outside the sandbox, and show a green "nothing found"; git now gets an empty repository of its own, none of anybody's settings and none of this process's `GIT_*` variables. The Important: a real regression could be shown as a pass (failures were compared as a set of names, a long output is cut after the failure, a name could not be read), a module the tests could no longer import was not a failure, and the bounds were weaker than the doc said (now the first 1,000,000 bytes of each stream and no sandbox call after 480 seconds). Each was reproduced as a failing test first and fixed; the 10 Minor are listed under "Limits" in [docs/check-the-change.md](docs/check-the-change.md); 27 deliberate breaks of the fixes: 26 caught first time, the one survivor strengthened.
- **Limits, plainly:** tests run only if they need nothing installed, in Python 3.13 or Node 22, so most real projects' tests said "could not run" until **slice AV** (next section) added an optional install of the project's packages; a pass means the checks found nothing, not that the change is right; a check cannot be stopped once started; off in the hosted version.
- **The sandbox's own cut is said (slice BD).** The sandbox keeps only the first 200,000 bytes of what a tool prints (900,000 for a test run since slice CB), and a test runner lists its failures at the end. Each check item now says, from the server, whether **the output it shows** was cut, and the page then says so in words next to the box ("The sandbox keeps only the first part of what a tool prints, and this tool printed more, so the last part of its output is missing here"). A check saved before this change claims nothing new. A compile complaint can be marked cut when it is whole (one flag covers two streams); the tests item is exact. [Record](docs/superpowers/plans/2026-12-09-sandbox-cut-slice-bd.md).

## Install a project's packages (slice AV, Task Conductor step C5, fourth part)

Most real projects' tests `import` packages the sandbox did not have, so **Check the change** said "could not run". Section **9. Check the change** now has a tick box, **Install the project's packages first** ([doc](docs/install-packages.md), [the design](docs/superpowers/specs/2026-12-02-install-packages-design.md)). **Nothing from the project and nothing from a package runs while installing.** No model is asked and no file contents leave the computer.

- **Strict readers decide what may be installed.** `requirements*.txt` (names, extras, version limits, markers, `-r` inside the folder, `--hash=sha256:`) and the standard `[project]` table of `pyproject.toml` (`dependencies` and the `test`, `tests`, `testing` and `dev` groups, every string through the same parser, so a project that lists its packages only there can be installed; every other group is **listed as left out**, never installed; the project itself is not installed), or `package.json` + `package-lock.json`. A URL, git, a path, an editable package, a private index, a project's own pip or npm settings, a lockfile package from any host but `registry.npmjs.org` or without an integrity hash: **refused, with the file, the line and the reason**.
- **One install, many checks.** A throwaway container with the network runs only `pip install --only-binary=:all:` (prebuilt wheels: no `setup.py` ever runs) or `npm ci --ignore-scripts`, then one fixed copier of ours, into a **cache folder**: one entry per list (a SHA-256 key), `ready.json` written last, one lock per key, 600 MB and 60,000 files per entry (watched while it is made), 2 GB in all, a list that does not pin every version is replaced after 7 days.
- **The tests stay in the locked no-network box**, with the cache mounted **read-only**. New: a `python-pytest` command with a strict reader of pytest's output (offered only if pytest is among the project's packages), and tests in a **sub-folder** (this repository's `backend/`) are offered as a (folder, command) pair.
- **The page says what leaves before anything is sent**: the names and versions of the packages, to the public registry. The confirmation is **cleared by default**; a saved copy needs none. A change that **edits a package list** is not installed (its "after" tests say so). Every way it cannot work is "could not run" in words, never green.
- **A real check:** a throwaway project with `pytest==9.2.0` pinned, the configured model, the real Docker sandbox and the real network, through the page's own routes: **18.1 seconds with the install, 10.1 seconds for the second check, which used the saved copy and sent nothing**; 3 tests before and 3 after, read from real pytest output; one ready entry and no leftovers; the project unchanged; no key in the log. **This repository's own `backend/requirements-dev.txt` installed in 73.2 seconds** (18 listed packages, 7,056 files).
- **Checked:** **334 deliberate breaks** (310 in the backend, 24 in the page's rules): 282 caught first time, **50 weak tests strengthened** until each caught its break, 2 equivalent changes kept as written; and two breaks in a real browser (the page starting with the install tick checked: caught by the step that guards it once both places that set it were changed; changing only the initial state is an equivalent change, because a page effect resets it before it can be drawn). Full suites: backend **5,926 tests, 0 failed** (11 skipped: 3 need the internet and were run on their own, 7 need file symbolic links), **28 of 28 live tests** against the real Docker sandbox and network, web **650** tests with a clean typecheck, browser **164 of 164**. **One independent review** by a fresh reviewer found **1 Critical** (a dependency whose version was a URL was fetched from that URL, because `npm ci` reads `package.json` before it compares it with the lockfile, so the registry-only rule had been checked on the wrong file), **4 Important** (a pytest name cut at ` - `; a change to an included file not seen as a dependency edit; `1e999` crashed the preview; a long install always said "did not finish copying") and 8 Minor; the Critical, the 4 Important and 2 Minor are fixed test-first, the other 6 Minor are written in [the doc](docs/install-packages.md).
- **Limits, plainly:** a package that must be built from source or runs an install script still says "could not run"; Python 3.13 and Node 22 only; the registry is trusted to serve what its name says ("installed" never means "safe"); tests over 120 seconds are "could not run"; the lockfiles of Poetry, uv, PDM and Pipenv, Hatch environments and private package indexes are not read (the Poetry, uv, PDM and Pipfile lists are, since slice BV, [docs/install-packages.md](docs/install-packages.md); npm, Yarn and pnpm workspaces are, since slices BQ and BR, [docs/npm-workspaces.md](docs/npm-workspaces.md) and [docs/yarn-pnpm-workspaces.md](docs/yarn-pnpm-workspaces.md); a Yarn 1 or pnpm 9/10 lockfile is turned into an npm one by strict code of ours first, [docs/yarn-pnpm.md](docs/yarn-pnpm.md)); an install cannot be stopped once started; off in the hosted version.

## The model checks its own change (slice AW, Task Conductor step C5, fifth part)

Until now a person had to start a check by hand. Now a run's model can **ask for a check of its own proposed change, read what code says about it, and try again** ([doc](docs/check-loop.md), [the design](docs/superpowers/specs/2026-12-03-check-loop-design.md)). **Nothing in your folder is written.** Section **8. Run it** has a new part, **Let the model check its own change**, cleared by default.

- **The person sets the checks, the model only asks.** Before **Start** you read what the project offers, pick the test command (or **Do not run tests**: the checks then only try the patch and compile the changed files) and, if you want, the package install. The model never chooses a command, a folder or an install.
- **Two things leave your control, so you tick for them.** The end of the project's test output and the names of failing tests are **sent to your model provider**, and **the model's own code runs in the sandbox before you have read it**. Start stays disabled, with the reason in words, until you tick it. After a start every tick is cleared again: a consent is for one run.
- **Code gates every ask**: checks off, nothing proposed yet, nothing changed since the last check (refused in words, **not counted** against the limit), at most **3** checks, and enough reading budget left. A check runs slice AU's four checks on a throwaway copy in the sandbox.
- **What the model sees is written by code**: the verdict, what did not run, the failing tests as **quoted, escaped, bounded names** (a test's name is the project's text, so it is never bare inside one of our sentences) and at most 3,000 characters of the failing output.
- **The stop rule.** If the same test newly fails in two of the checks, the run stops (`stopped_same_test`) and names the test. A run that finishes says how many checks were made and what the last one found, **or that its proposals changed after the last check, so no check describes what is kept**; every ending says nothing was applied.
- **The page** lists **Checks the model asked for (used of 3)**, one line each, and the changed files that look like tests (a model can make a failing test pass by weakening it; code cannot tell which edit is fair, so you are shown them).
- **Three real runs** (the configured model, the real Docker sandbox, the page's own routes): a rename the first attempt left half done was caught by check 1 (`tests_regressed`), the repeated proposal was refused in words, and check 2 found nothing; 14.2 seconds, 2 checks, the patch applied to a copy passed 3 of 3, the folder unchanged. **The stop rule was not reached by a real model**: on a task one allowed file cannot satisfy, it made one check and finished, saying so. That rule is proved by scripted tests only.
- **Checked:** **98 deliberate breaks** (41 in the pure rules and the runner, 34 on the server side, 6 in the API, 17 in the page's rules): 90 caught first time, 8 survived and each now has a test that fails on its break (one a real gap: nothing pinned "install not ticked, nothing installed"); one more break in the real browser caught by exactly the step that guards it. Full suites: backend **6,094 tests (6,083 passed, 11 skipped, 0 failed)**, web **679** with a clean typecheck, browser **172 of 172**. **One independent review** (a fresh reviewer on the most capable model): no Critical, **4 Important** (the verdict dropped what did not run; the finished verdict could name a check that no longer described what is kept; a failing test's name could forge a sentence of ours; a proposal after a `stale` check was refused as unchanged) and 10 Minor. The Important ones are fixed test-first, with 10 more breaks of the fixes, 10 of 10 caught; the Minor ones are listed in [the doc](docs/check-loop.md).
- **Limits, plainly:** a check the model asks for cannot be stopped once started (**Stop after this step** takes effect after it; a check you start yourself has a **Stop this check** button, [slice BT](docs/stop-a-check.md)); the model can weaken a test; a pass is evidence, not proof; the stop rule needs test names, so it cannot apply when only exit codes could be compared; off in the hosted version. **Applying a change to your folder is slice AX (next section).**

## Apply the change to your folder (slice AX, Task Conductor step C5, sixth part)

Until now the last step of a run was yours: download a `.patch` and run `git apply` by hand. Now the Task Plan page has **section 10, Apply the change to your folder** ([doc](docs/apply-change.md), [the design](docs/superpowers/specs/2026-12-03-apply-design.md)). After you have read the change and ticked a box, **code writes exactly the proposed files into your own folder**, keeps a copy of every original, and gives you an exact **Undo**. It is the first step of a run that writes to your folder.

- **Nothing leaves the computer and no program is started.** No model, no network, no git, no branch, no commit: the files change on whatever branch your folder is on, and `git diff` shows them. Nothing the model wrote can run while it applies.
- **All or nothing, and never over your own edit.** Code looks at every file again, copies each original aside, re-checks a file right before it replaces it, writes through a temporary file in the same folder, and reads every file back. A file you edited since the run read it is never merged over; a file you saved while it was writing is never overwritten or deleted, and if something cannot be put back the page says **exactly which files are in which state** and keeps the way back. It never says "nothing changed" when something did.
- **You confirm the exact change you read.** The request carries a tick (a real yes, not a word that looks like one) and the fingerprint of the change on the screen; if the run's proposals are not that change any more, nothing is written. **A bad check needs a stronger confirmation; it does not block:** if the last check of exactly these proposals found a patch that fails, a file that does not compile or tests that now fail, you tick a second box that names the problem.
- **Undo is exact, Keep lets go.** Undo puts back each file only if it is still exactly what the apply wrote; if you edited one, the whole undo is refused, the file is named, and your edit is untouched. **Keep this change** deletes the backup and says the Undo is gone. A run that still holds a way back cannot be deleted.
- **What the page never says:** that the change works, is safe, is correct or was tested. **Applied means files were written.** A test bans those words from every label.
- **A real apply** (the configured model, the page's own routes, throwaway projects), in four scenarios: a git repository (Apply 0.019 s, `git status` showed only the one file, the changed lines of `git diff` equalled the downloaded patch's, **Undo 0.018 s left the file byte-identical to the commit**), a folder with no git, a hand edit after Apply (Undo refused and named the file, the edit was still there, then Keep), and a file with a byte-order mark and Windows line endings (both kept, Undo byte-identical). **No program was started in any of them** (counted by a wrapper around `subprocess.Popen`).
- **Checked:** **117 deliberate breaks** of the rules: 105 caught first time, **11 weak tests strengthened**, 1 equivalent on Windows (file permission bits are not copied there) that was proven in a real Linux container; and one break in a real browser (the page drawing a file name as markup) caught by exactly the one step that guards it. Full suites: backend **6,253 passed, 12 skipped, 0 failed**, web **702** with a clean typecheck, browser **182 of 182**. **One independent review** by a fresh reviewer on the most capable model, who ran its own attacks against the real code with a real read-only file, a real open handle and a real junction: **no Critical, 3 Important** (the check after a write could overwrite a file you had just saved and then say nothing had changed; deleting a run could win a race against Apply and lose the record of the way back; a change that empties a file was refused with a false reason) and 11 Minor. The 3 Important and 2 Minor are fixed, each with a test that failed on the old code first; the other 9 Minor are listed in [the doc](docs/apply-change.md).
- **Limits, plainly:** not a security boundary and not version control (Undo restores this apply's files once, if they are still as Apply left them); the window between the last look and each replace is short but not zero; a crash in the middle of a write can leave a hidden `.skillforge-apply-…tmp` file that Undo removes; no `fsync`; folder runs only (a run on a GitHub link, and the hosted version, have no Apply); Apply runs no test and makes no commit. **Making a git branch and a commit from this record is a later, separate step.**

## MCP generation dropped (slice AY)

The owner asked whether the app could "generate an MCP server for anything I ask in chat". It could not: the builders made only small, text-only Python or Node tool servers, and a tool that reaches the network could only ever be a DRAFT (the test box has no network). So on 2026-12-07 **generation was dropped and reading was kept** ([doc](docs/mcp-servers.md), [plan](docs/superpowers/plans/2026-12-07-drop-mcp-generation.md)).

- **Gone:** both builders, the box that started a built server over the real MCP protocol, the two Docker images and their commands (`sandbox-build-mcp`, `sandbox-build-mcp-node`), the whole `mcp-node` kind, the Node part of the risk diff, and the "MCP server" choice on the Builder page. 53 files and 5,876 lines were removed; the last commit that still has them is `b40eb3d`.
- **Kept:** the **MCP servers** tab in the Library (import a `.zip` of a Python server somebody else wrote, the checks that read its code, versions, a risk diff, export, install into a folder) and a plugin that carries a server from the library. The `mcp` kind is now library-only: the Builder refuses it in words before any model is asked.
- **An old build of a removed kind** can still be read; when it is answered it ends as failed with "'mcp-node' is not a kind this app builds", asks no model, and keeps nothing.
- **Checked:** backend **5,842 passed, 12 skipped** (6,253 before: 427 tests belonged to the deleted generator files, 6 more were removed from kept files and 22 added, which adds up exactly), web **703** with a clean typecheck, browser suite **182 of 182**, and **10 deliberate breaks** of the new rules, all caught. No independent review: the slice removes code and adds one refusal.
- **Limits, plainly:** the old Docker images stay on a machine that built them until `docker rmi` is run; the reader is still a reading by syntax and cannot prove a server safe; a few facts the analyzer records (`imported`, `refs`) were only used by the removed allow-list and are left in place.

## Put the change on a new branch (slice AZ, Task Conductor step C5, seventh part)

After Apply has written a run's change into your folder, the Task Plan page has **section 11, Put it on a new branch** ([doc](docs/branch-commit.md), [the design](docs/superpowers/specs/2026-12-07-branch-commit-design.md), [the plan](docs/superpowers/plans/2026-12-07-branch-commit-slice-az.md)). After you have read what it holds and ticked a box, **code builds ONE git commit holding exactly the applied files, on a new branch** `skillforge/<run>-<apply>`, and nothing else.

- **Nothing is sent by this step, and the only program started is `git`, only through one module** (`conductor/gitrun.py`): 11 allowed sub-commands, five settings on every call that your repository cannot undo (an empty hooks folder, no fsmonitor, no signing, `safe.bareRepository=explicit`, no split index), a cleaned environment that also tells git never to fetch a missing file (`GIT_NO_LAZY_FETCH`, git 2.45 or newer; in a partial clone git would otherwise start the fetch program your repository's settings name), 30 seconds and 1,000,000 bytes per call. **Apply, Undo and Keep still start no program.** No push, no model, no hook, no signature.
- **Your checkout is not touched.** The commit is built in a scratch copy of the index with git's low-level commands and the branch is created only if no branch of that name exists. Your branch, `HEAD`, staged and unstaged edits, stash, settings and every other branch stay as they were; the only writes are new git objects, the one branch name and that branch's own log file (a repository that turns on `core.splitIndex` gets no shared index file either: git is told not to). Nothing is ever deleted or moved.
- **Refused in words before anything is written.** No git name or email, a branch that already exists, a link or a submodule, a file handled by a filter such as Git LFS, an ignored new file, a case-only clash, **your own uncommitted edit to a file the change touches** (the commit would carry it), a `HEAD` that moved: every file with a problem is listed, and the commands to do it by hand are shown.
- **Two ways to the branch, only the ones that work for this change.** `git switch --merge <branch>` (git refuses it when a file is new) or **Undo, then `git switch <branch>`**, which keeps your own edits. The page never runs either.
- **What the page never says:** that the change works, is safe, is correct or was tested. The commit message says: "Made without the project's hooks and not signed. Nothing was run or tested."
- **Four real runs** (the configured model, real git, scratch repositories): a new file plus an edit (**37 programs started, every one an allowed git call with the overrides, 0 of the planted hook and fsmonitor markers ran, against 6 for plain git as the control; preview 0.73 s, commit 1.45 s**), a CRLF file in a sub-folder (stored byte for byte as `git add` would), a Git LFS filter (refused, nothing written), and your own edit (refused, naming the file).
- **Checked:** **207 deliberate breaks** of the rules, every one caught in the end (19 first-time survivors strengthened; two of them, "a bare repository" and "outside a work tree", only by tests with a faked git answer, because real git cannot tell them apart from the next guard), one more in the real browser; backend **6,041 passed / 12 skipped**, web **742 and a clean typecheck**, browser **192 of 192**; **one independent review: 1 Critical (git fetched in a partial clone and started the repository's own fetch program), 2 Important (the preview started a file's filter program when another file had an empty `filter=`; a file the repository holds with Windows line endings was refused with a false reason), all three fixed test-first and then broken on purpose (11 breaks, 10 caught first time, 1 strengthened), and 8 Minor [listed in the doc](docs/branch-commit.md)**.
- **Limits, plainly:** not a security boundary (the overrides name the settings known to start a program: a net, not a proof); the commit is unsigned and made without your hooks, so a project that needs either commits by hand; the change stays uncommitted on your own branch until you undo it or switch; tested with git 2.53 on Windows and git 2.47.3 on Linux, see [docs/linux-tests.md](docs/linux-tests.md) (the no-fetch guarantee needs git 2.45 or newer).

## Run the local API (the web UI talks to it)

```powershell
cd backend
python -m skillforge serve        # http://127.0.0.1:8000/api/docs, this machine only
```

The same library, validate, sandbox and language features over HTTP, locked to localhost, plus the skill builder as a
conversation you can poll: questions, answers, approval, then a background build ([docs/api.md](docs/api.md)).
`GET /api/kinds` lists what the app builds (the skill, the agent, the plugin and the MCP server, which is only kept and checked) with each kind's checklist, and the library
routes take `?kind=`. A plugin is composed rather than described, so it has its own two routes: `POST /api/plugins/preview` and
`POST /api/plugins`.
Sessions are kept in a SQLite file ([docs/database.md](docs/database.md)); the plan for the web UI on top is in
[docs/ui-and-database-plan.md](docs/ui-and-database-plan.md).

## Open the web UI

```powershell
cd backend;  python -m skillforge serve     # terminal 1: the API
cd frontend; npm run dev                    # terminal 2: the UI, at http://127.0.0.1:3000
```

The app opens on the **Dashboard** (what needs you, what you have, where to start). The **Repository** page reads a folder into a graph, asks for grounded ideas and starts a build from one. In the **Builder**, describe a skill or an agent in a sentence (a picker at the top chooses which; nothing here builds an MCP server since slice AY), answer only
what is missing, approve the requirement (each line shown beside the words of yours that back it), watch it build, see which
tests cover each way you said you would know it works, and save it. The **Plugins** page combines skills, agents, MCP servers and hooks you
already have into one plugin, with no model. The **Library** manages what you keep, with a tab for each kind: skills, agents, plugins and MCP servers
(the MCP servers tab only keeps and checks a server somebody else wrote): versions, files, compare, export, install, restore, all with the safety checks shown in plain words. The Builder
needs a model: set it up on the **Settings** page (it writes `.env` for you: [docs/settings.md](docs/settings.md)) or by editing `.env` yourself. First-time setup and
what was checked: [frontend/README.md](frontend/README.md) and [docs/ui.md](docs/ui.md). The menu has ten pages: Dashboard, Builder, Repository, Task Plan, Library, Testing Lab,
Behaviour Scan, Quality Report, Plugins and Settings (and, on a hosted server, People for the owner); [docs/ui.md](docs/ui.md) says what each one does. Where this project can be
genuinely different from other skill tools: [docs/differentiators.md](docs/differentiators.md).

## Use it from your phone or any computer (the hosted version)

Besides the version that runs on your own computer, there is a hosted version: one Docker image with the web pages and the API
behind a single address and an access token. Deploy it once, then open the link on your phone or laptop and sign in. Everything
about it, including how to deploy, what it turns off and what is protected, is in [docs/hosting.md](docs/hosting.md). Local use
is unchanged and is still the default.

## Setup

The venv lives outside OneDrive so thousands of files do not sync.

```powershell
# 1. Python environment (Python 3.13)
uv venv C:\dev\venvs\aiskills --python 3.13
uv pip install --python C:\dev\venvs\aiskills\Scripts\python.exe -r backend\requirements-dev.txt -c backend\constraints.txt

# 2. Run the tests (offline)
cd backend
C:\dev\venvs\aiskills\Scripts\python.exe -m pytest            # one after another: about 17 minutes
C:\dev\venvs\aiskills\Scripts\python.exe -m pytest -n 6       # on 6 workers at once (pytest-xdist): about 11 minutes, the same tests
cd ..
powershell -File scripts\linux-tests.ps1                      # the same tests on Linux git, in a throwaway container (Docker in WSL): see docs/linux-tests.md
C:\dev\venvs\aiskills\Scripts\python.exe scripts\gates.py     # EVERY gate in one run (types, web tests, backend, browser, Linux git): one table, exit 0 only if all ran and passed; --quick, --live: docs/run-every-gate.md
cd backend

# 3. For the AI parts later: copy .env.example to .env, then set LLM_MODEL and your API key
#    (GOOGLE_API_KEY for Gemini, OPENAI_API_KEY, or ANTHROPIC_API_KEY for provider anthropic). Never commit .env.
Copy-Item ..\.env.example ..\.env

# 4. Smoke test: one structured-output call to the configured provider
cd ..
C:\dev\venvs\aiskills\Scripts\python.exe backend\scripts\hello_structured.py
```

### Cost

The graph needs no key and costs nothing. For the AI parts you bring your own API key. Gemini offers a free
key with rate limits (check Google's terms for how free-tier data is handled); OpenAI usage is billed by the
provider to your own account. If you cannot get a Gemini key (Google sometimes refuses to create one for an
account), `LLM_PROVIDER` can also be `groq` (verified live on its gpt-oss models), `openrouter`, `mistral`, or `custom` for any
OpenAI-compatible API; those three share the same adapter but have not been verified live yet. `anthropic` has its own adapter, checked against
a mock only. This repo includes no key, no bundled model and no hosted service.

### One model service for every feature

Every model call goes through one service ([docs/ai-engine.md](docs/ai-engine.md)): it picks the model by the kind of work
(you can give writing code its own model, or the tests a Claude model, with a few optional lines in `.env`), makes one
retry policy for failures, counts every attempt and the tokens the provider reports, and keeps keys out of error text.
With none of the optional settings, one model does everything, as before.

**Use several providers together.** Put every key you have in `.env`, pick the main model with `LLM_PROVIDER` and `LLM_MODEL`,
and list the others as backups: `LLM_FALLBACKS=groq:<model>,openai:<model>`. If the first is rate limited, out of quota,
overloaded or unreachable, the next one answers. Any provider works, free or paid (Gemini, Groq, OpenAI, Anthropic Claude,
OpenRouter, Mistral, or any OpenAI-compatible API). `python -m skillforge models --test` shows what is set up, which keys
nothing uses, and tests each model with one tiny call.

See [docs/environment-notes.md](docs/environment-notes.md) for machine findings, including the Docker limitation.
