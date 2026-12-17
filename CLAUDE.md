# CLAUDE.md: SkillForge AI (AISkills)

An open-source platform that understands repositories (a graph it remembers), suggests ideas grounded in them,
and builds reusable AI skills from plain-English requirements, with a safety layer. Python backend in
`backend/skillforge`, web UI in `frontend/`.

**Status and plan: [docs/roadmap.md](docs/roadmap.md) is the source of truth. Read it (and the docs it links)
before asking what exists or what is next.** Each slice's details, test counts and review results live in its own
doc under `docs/` (the roadmap lists them). Do not copy slice history into this file: it is loaded on every turn.

**Scope (owner, 2026-12-08): LOCAL use only, on the owner's own computer: no deployment and no use by others.**
"Complete" means the whole product works together locally. Deployment is on hold (a free host needs a card;
[docs/hosting.md](docs/hosting.md)); the hosted version, Google accounts, per-person keys and limits are built but
untried on a real host and stay as they are. Usage rows are the daily allowance's ledger: never delete today's.

## Where things are (`backend/skillforge/`)

- **Understand** (deterministic repository graph, function-level call graph): `graph/`, [graph](docs/graph.md), [function-graph](docs/function-graph.md), [languages](docs/languages.md)
- **Suggest**: `suggest/`, [suggest](docs/suggest.md)
- **Build** (skills, agents, plugins; the `mcp` kind is library-only, MCP generation was dropped in slice AY): `build/`, `builder/`, `kinds/`, [build](docs/build.md), [component-factory](docs/component-factory.md), [agent-builder](docs/agent-builder.md), [plugin-builder](docs/plugin-builder.md), [mcp-servers](docs/mcp-servers.md)
- **Safety**: `validate/`, `sandbox/` (fail-closed Docker), `canary/` (behaviour scan), `hookcatalog/`, [validate](docs/validate.md), [canary-scan](docs/canary-scan.md), [hook-catalogue](docs/hook-catalogue.md)
- **Test and quality**: `evaluate/`, [evaluate](docs/evaluate.md), [testing-lab](docs/testing-lab.md), [quality-report](docs/quality-report.md)
- **Library** (versions, risk diff, cited evidence): `library/`, `evidence/`, [library](docs/library.md), [evidence](docs/evidence.md)
- **AI engine**: `ai/`, `providers/`, `settings/`, [ai-engine](docs/ai-engine.md), [settings](docs/settings.md)
- **API, database, web UI**: `api/`, `db/`, `frontend/`, [api](docs/api.md), [database](docs/database.md), [ui](docs/ui.md)
- **Task Conductor** (plan, answers, approval, suite, enforcement hook, trace, runner, check the change, apply, branch commit): `conductor/`, `builder/`, [task-conductor](docs/task-conductor.md); the roadmap lists the doc of every step
- **Hosted version, accounts, limits** (not in use): [hosting](docs/hosting.md), [accounts](docs/accounts.md), [per-person-keys](docs/per-person-keys.md), [person-limits](docs/person-limits.md)

## Commands (run from `backend/`)

```powershell
python -m pytest -n 6                                 # all tests, offline, on 6 workers at once (pytest-xdist): the check before a commit, about 11 minutes (10:58 measured on 2026-12-16; a few need a Linux Docker and skip without one)
python -m pytest -q                                   # the same tests one after another, the reference run, about 17 minutes
python -m pytest -n 6 -m "not real_git"               # the quick loop: leaves out the tests that start a real git, about 7 minutes (7:14 measured on 2026-12-16; the older "12 minutes one after another" was not measured again)
python -m pytest -m real_git                          # only the tests that start a real git: 232 run on Windows (about 5 minutes one after another), 10 more run only on Linux
powershell -File ..\scripts\linux-tests.ps1           # the whole suite on LINUX git in a throwaway container (Docker in WSL), about 6 minutes (5:53 measured on 2026-12-16); tests the LAST COMMIT (docs/linux-tests.md)
python ..\scripts\gates.py [--quick|--live|--only a,b|--fail-fast]   # EVERY gate in one run (types, web tests, backend, browser on side ports, Linux git): one table, exit 0 only if all ran and passed (docs/run-every-gate.md)
python -m skillforge graph <stats|callers|impact|duplicates|...> <repo>
python -m skillforge suggest <repo> [--facts-only]    # AI parts need a provider key in .env
python -m skillforge guide <repo> [--json]            # how the project works, from its README and docs; every quote checked (docs/how-it-works.md)
python -m skillforge build "<what the skill should do>"
python -m skillforge validate <skill-folder>
python -m skillforge eval <skill-folder> [--runs 3]   # run its test cases against a model, with and without the skill (docs/evaluate.md)
python -m skillforge canary <skill-or-agent-folder>   # behaviour scan: what a model DOES with it, on fake tools and planted fake secrets (docs/canary-scan.md); --measure scans the built-in corpus
python -m skillforge sandbox-status
python -m skillforge library <import|list|versions|diff|rescan|rollback|export|install|cite|recheck|refresh> ...   # cite/recheck/refresh: docs/evidence.md
python -m skillforge serve [--port 8000]              # local API, 127.0.0.1 only (hosted version: docs/hosting.md)
python -m skillforge models [--test]                  # which models and keys are set up; --test asks each model one tiny question
python -m skillforge plan "<task>" --repo <path> [--no-ai]   # read-only task plan (docs/task-conductor.md); with --json --save F, then plan --again F --answers A.json: the plan again from your answers (docs/plan-again-cli.md)
python -m skillforge trace <task folder> [--suite F] [--repo F] [--results] [--json]   # do the requirements, design, tasks and test results line up? references only, never "right" (docs/traceability.md); --results: a small fix's test-results.md only (docs/trace-results.md); exit 0 complete, 2 gaps, 3 partial, 1 nothing to trace
```

The web UI is in `frontend/` (run from there; `node_modules` and `.next` are junctions to `C:\dev\frontend`, see
[frontend/README.md](frontend/README.md)): `npm run dev` (UI at http://127.0.0.1:3000), `npm run typecheck`,
`npm test` (unit: `*.test.ts` plain functions in Node, `*.test.tsx` components and hooks in jsdom), `npm run build` then `npm run e2e` (real Edge browser against the real API; needs ports 3000 and 8000, or side ports set with `E2E_UI_PORT`/`E2E_API_PORT`),
and `npm run e2e:phone` (the HOSTED sign-in screen at phone size with touch, against a throwaway hosted server with no model: it needs the UI built the way the Docker image builds it,
`NEXT_PUBLIC_API_URL=same-origin SKILLFORGE_PROXY_API=http://127.0.0.1:8100 npm run build`, which replaces the build `npm run e2e` needs; see [docs/accounts.md](docs/accounts.md)).
Run `scripts\frontend-node-modules.ps1` after every `npm install`.

Setup, the layout and what each part does are in [README.md](README.md). The development machine notes are in
[docs/environment-notes.md](docs/environment-notes.md) and [docs/sandbox-wsl.md](docs/sandbox-wsl.md).

## Rules for working here

- **The graph is deterministic.** No AI in `backend/skillforge/graph`. A link is `resolved` (proven) or `guess`
  (name only); guesses never count toward risk or test coverage; built-in method names (`get`, `push`, ...) are
  never matched by name; an ambiguous call makes no edge.
- **Models see only facts that code computed.** A suggestion must cite graph nodes that exist, and numbers it
  mentions are checked against the facts. Existence is checked, correctness of the reasoning is not: say so.
- **Completeness is a checklist in code, not the model's opinion.** A requirement slot counts as answered only
  with a quote that code verified appears in the person's own words (one unbroken piece, or a run of their whole sentences: every sentence must be theirs, word for word). Never ask a model for JSON Schema or front
  matter: code builds schemas from field lists and writes YAML with a library. Model text is data and is never
  evaluated as a template.
- **Be honest about language depth.** Every language has a level (full / standard / basic, in
  `graph/languages.py` and [docs/languages.md](docs/languages.md)); never claim more than the level gives. A new
  language needs a grammar name that exists in `tree-sitter-language-pack`, a level, and, above `basic`, a spec in
  `graph/extract_generic.py` with tests. A missing grammar must degrade that one language, never the run.
- **A check is "passed" only if it ran.** Every report lists what did not run. Heuristics (wording, markup)
  warn; structural problems fail.
- **Models answer, code judges.** A skill's test replies are graded by the seven checks in `evaluate/grade.py`, never
  by asking a model whether a reply is good (a judge model can be talked into anything by the text it judges). A
  pattern is length-limited, refused if a repeat contains a repeat or a choice between alternatives, and run in a child process that is killed after a time limit, because Python's `re` has no time limit and holds the interpreter while it runs.
- **Generated code is untrusted.** Validate it statically, and run it ONLY through `skillforge.sandbox`, which
  fails closed: no Linux container engine means it does not run, never on the host. Windows containers are
  refused on purpose.
- **Git is started in three places only: `conductor/gitrun.py` (the Task Conductor), `graph/gitenv.py::run_git` (the graph's and the evidence's read-only questions) and `conductor/checks.py` (`git init` and `git apply --check` on an empty throwaway repository, never the person's).** `gitrun.py` has a short fixed list of sub-commands, five `-c` overrides on every call (hooks, fsmonitor, signing, bare repositories, split index), a cleaned environment, a `git` named `.cmd` or `.bat` refused (Windows would start `cmd.exe`), never `safe.directory`, never a push or a write to the person's branch, index or files. Apply, Undo and Keep (`conductor/apply.py`, `builder/task_applies.py`) start no program at all (two tests make `subprocess.Popen` and `os.system` fail while a real apply and undo run). No test may read the machine's real git settings (use `isolate_git` in `tests/gitkit.py`), and what git printed is never shown to a person (it can hold a path). A test that starts a real git says so by skipping itself with `git is not on this machine` (`needs_git`, or a `pytestmark`): that marks it `real_git` (one hook in `tests/conftest.py`), so `-m "not real_git"` can leave it out of a quick loop while a plain run still runs it; a guard test fails on a new wording. `run_git` reads only: five `-c` switches (an empty hooks folder, fsmonitor off, no signature program, no path quoting, a bare repository only when named), `GIT_OPTIONAL_LOCKS=0` so git never writes the person's index, `GIT_NO_LAZY_FETCH=1` so a missing object is never fetched from a remote the repository names, the variables git itself calls local to a repository (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_CONFIG`, `GIT_SHALLOW_FILE` and ten more: `git rev-parse --local-env-vars` minus the two that inject settings) are removed (not every `GIT_*`: the tests rely on `GIT_CONFIG_NOSYSTEM`), no input; a filter or a Git LFS extension in the repository's own settings makes `git_dirty` answer True without asking git; a guard test (it reads the code, not the word) fails on any other way to start a program in `graph/` or `evidence/` ([docs/guarded-git-reads.md](docs/guarded-git-reads.md)).
- **Tests must be safe to run side by side** (`python -m pytest -n 6`, [design](docs/superpowers/specs/2026-12-08-parallel-tests-design.md)): workers are separate processes, so only what lives outside the process can clash. A test never listens on a fixed port, never writes to a fixed place outside `tmp_path`, never reads the machine's real settings, and never relies on another test having run first. If a parallel run fails, run that test alone before looking for a bug (a timing test can fail on a busy computer). `-n` is typed, never put in `addopts`.
- **Tests are offline.** Use `MockProvider`. No test may read the real `.env` or call a hosted model (a conftest
  fixture enforces it). Tests that need a Linux Docker (`test_sandbox_live.py`) skip when none exists.
- **Keys** come only from the environment or the git-ignored `.env`. Never commit, print or document one. Do not
  hardcode model names: models get retired for new keys while still listed, so test a model with a real call.
- **Every model call names its task** (`generate_with_retry(..., task=Task.X)`, `skillforge.ai`) and never calls a
  provider directly, so the model, the retries, the budget, the usage rows and the redaction apply to it. Settings are read
  only in `service_from_env`, and `ai/` never calls `load_dotenv` (the test fixture blocks the two loaders that do).
- **The API has no sign-in locally, so it never listens beyond this machine without one.** `serve --host` anything but loopback
  is refused unless `SKILLFORGE_MODE=hosted` with a strong `SKILLFORGE_ACCESS_TOKEN`. Anything that writes on the server's own disk
  (install into a folder) is off in the hosted version. A backup model never hides a mistake: a bad key or a bad request is raised,
  not passed to a fallback.
- **A person's data is reached only through the person the request names, and a forgotten person means the owner, never everybody.** Services take
  `user` (default: the owner) and look a row or a library up by it; another person's item is a 404 identical to a missing one; a person's folder is named only by
  a random 32-hex id this server made, never by an email, a name or anything Google sent. Google's ticket is judged by code (`api/google_auth.py`); no
  client secret is ever stored; a person's session carries their email and the allow-list is checked on every request.
- **A person's own model key is sealed, never returned, and the server's model is never borrowed.** Which model a call uses is decided in one place, `ModelAccess.provider_for`; a person's provider is built from exactly three entries (provider, model, their key) and never from the server's environment or backups; only `key_source = "server"` rows count toward an allowance; a person never gets the `custom` provider (an address a person could aim the server at); no route, error, log or test output holds a key.
- **A hosted person is limited and can be turned off; the owner is never limited and cannot be.** Limits are checked by code before the action (never while holding the lock that guards the counts), the block is checked on every request, and neither ever shows one person another's numbers.
- **No new library without clear value.** Do not add or reintroduce Ollama.
- **After each slice:** tests pass, README, `docs/roadmap.md` and the slice's doc are updated, then commit and push.
