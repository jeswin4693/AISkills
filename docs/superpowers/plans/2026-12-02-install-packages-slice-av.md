# Install a project's packages (slice AV) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. **This project's owner prefers native (inline) execution with `superpowers:executing-plans` and ONE final whole-branch review** (token cost).

**Goal:** A person can tick "Install the project's packages" before a check, and the check's tests then run with those packages (Python `pytest`/`unittest`, Node `node --test`), without any package's or project's code running during install.

**Architecture:** A cache folder per dependency-list hash, made once by a throwaway networked container that runs only `pip` (wheels only) or `npm ci --ignore-scripts`, then mounted read-only into the existing no-network test box. Strict host-side readers decide what may be installed; the install is a new first step (`packages`) of the existing polled check.

**Tech Stack:** Python 3.13 backend (FastAPI, SQLAlchemy, pytest), Docker in WSL as the sandbox, Next.js/React/TypeScript front end. **No new library.**

**Spec:** [docs/superpowers/specs/2026-12-02-install-packages-design.md](../specs/2026-12-02-install-packages-design.md) (approved by the owner 2026-12-02). Where the real run of Task 0 changes a number or a command, the design is edited first and the later tasks use the edited value.

## Global Constraints

- **Option A, verbatim:** no setup code runs at install. Python: `--only-binary=:all:`. Node: `--ignore-scripts`. Only `pip` or `npm` run in the install container, **followed by one fixed copy program of ours** (`copy_tree.py` / `copy_tree.js`, standard library only; see "Found by running it" in the design: a Windows drive refuses permission changes, so the tool installs on the container's scratch disk and the copier writes the files out).
- **The test box is not loosened.** `--network none`, `--read-only`, `--cap-drop ALL`, `no-new-privileges`, `--user 65534:65534`, `--pids-limit`, `--ipc none`, `--pull never`. Tests: **120 s and 512 MB** (`TEST_LIMITS`). Images: `python:3.13-slim`, `node:22-slim`.
- **The install container has every flag of the test box with exactly three differences:** the network is on, one folder is writable (`/out`), and the numbers are larger (memory **2 GB**, **300 s**, a **1 GB** scratch disk, 2 cpus, 256 processes: settled by Task 0). A test asserts it. The mounts are `/in` (inputs, read-only), `/tools` (the copier, read-only) and `/out` (the entry being made, the one writable folder).
- **Cache bounds:** one entry **600 MB and 60,000 files** (measured every 2 s while it is made; the container is killed and the entry removed when a bound is passed); all entries **2 GB**, least recently used first, never one used in the last **15 minutes** or one an install holds. A **floating** Python list (any line not pinned by `==`, and no hashes) is reinstalled after **7 days**; a pinned list or a lockfile never expires.
- **Deadline:** the install counts toward `CHECK_DEADLINE_S = 480`; a check ends in about ten minutes at most.
- **Public registries only** (`https://pypi.org/simple`, `https://registry.npmjs.org/`); none of a project's own pip or npm settings; a project's `.npmrc` is never copied.
- **Consent:** a cleared tick box, and the server refuses an install that would reach the network unless `confirm_packages_sent` is true. A cache hit needs no consent.
- **A change that edits a dependency file** (`requirements*.txt`, `pyproject.toml`, `setup.py`, `setup.cfg`, `package.json`, a lockfile) gets "could not run" for its tests after the change.
- **No migration.** No new library. Off in the hosted version. No model is asked. Nothing is installed into the person's folder.
- **Tests are offline.** Tests needing a Linux Docker skip without one; tests needing the internet also skip unless `SKILLFORGE_LIVE_NETWORK=1`. Never touch the real `.env`.
- **Honest wording:** no sentence says a package, a change or an install is safe, correct or tested. A check is "passed" only if it ran.
- **Commits** end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Push once, at the end (`jeswin4693/AISkills`, timeout 75, then fetch to confirm).
- Run backend commands from `backend/` with the venv `C:\dev\venvs\aiskills\Scripts\python.exe`; read test counts from `--junitxml` (pytest prints no summary with `-q`). Write multi-line scripts with the Write tool, never a shell heredoc.

## Review Focus

The five inputs the design implies but no single task would think of, most likely first. Each has its test in the task named.

1. **A requirements file written on Windows:** CRLF, a byte-order mark, a trailing backslash continuation, a tab, `pkg==1 # comment`. Expected: read correctly, line numbers in refusals right, never a crash. (Task 3)
2. **An include that points elsewhere:** `-r ../../outside.txt`, `-r` through a link or junction, a loop (`a` includes `b` includes `a`), 4 levels deep. Expected: refused with the line, nothing outside the folder read. (Task 3)
3. **A lockfile built to look public:** `https://registry.npmjs.org.evil.com/x`, `https://registry.npmjs.org@evil.com/x`, a 40 MB file, 100,000 packages, JSON nested 10,000 deep. Expected: refused in words without hanging; host checked by parsing, not by prefix. (Task 3)
4. **Two checks at once, or a server killed mid-install:** the same key installed twice; a `tmp-*` folder and an entry without `ready.json` left behind. Expected: one install, the second waits and finds it ready; leftovers swept at the next start, never used. (Tasks 4, 5)
5. **A bind mount the install box cannot write** (Windows drive seen through WSL) and **a full disk**: Expected: "could not run" with the reason, the entry removed, never a half cache served. (Tasks 0, 5, 9)

---

### Task 0: Run it for real first (no product code)

**Files:**
- Modify: `docs/superpowers/specs/2026-12-02-install-packages-design.md` (the section "What I do not know yet" becomes "Found by running it", with numbers)
- Create (scratch, not committed): scripts in the scratchpad directory

**Interfaces:** Produces the numbers and flags every later task copies: `INSTALL_LIMITS`, the pip and npm argv, the pytest argv, the pytest summary lines.

- [ ] **Step 1: Confirm the sandbox.** Run `python -m skillforge sandbox-status`. Expected: `AVAILABLE`. Confirm both images exist (`wsl.exe -d skillforge-ubuntu --exec docker images`).
- [ ] **Step 2: Can the install box write a bind mount from a Windows drive?** Run a throwaway container with the test box's flags, `--user 65534:65534`, network on, `-v <data-folder>\scratch:/out` through `to_wsl_path`, and `touch /out/x`. Record yes/no. If no, decide the fix (a Linux-side cache folder, or another way) and write it into the design **before any other task**; Tasks 1 and 5 depend on it.
- [ ] **Step 3: Install this repository's `backend/requirements-dev.txt`** in `python:3.13-slim` with `python -m pip install --target /out/site --only-binary=:all: --no-cache-dir --no-input --disable-pip-version-check --no-compile -r /in/requirements.txt` and `PIP_CONFIG_FILE=/dev/null`. Record seconds, bytes, files, scratch and memory used, and any package without a wheel. Then run the test box with `-v <site>:/deps:ro -e PYTHONPATH=/deps` and `python -c "import tree_sitter, pytest, fastapi"`. Record whether native packages import.
- [ ] **Step 4: Settle the pytest command and its output.** On a 3-test sample (one pass, one failure, one collection error naming a missing module) run `python -m pytest -p no:cacheprovider --color=no -rfE -o addopts=` in the test box. Save each full output as a fixture under `backend/tests/fixtures/pytest/` (pass, fail, error, collection error, skipped and xfail, no tests collected with exit code 5). Confirm `-o addopts=` is accepted and check what a forged `FAILED x::y` line printed by a test looks like in the output.
- [ ] **Step 5: npm.** In `node:22-slim` make a lockfile for one tiny dependency (`npm install --package-lock-only --ignore-scripts`), then run `npm ci --ignore-scripts --no-audit --no-fund --registry https://registry.npmjs.org/ --userconfig /dev/null --globalconfig /dev/null --cache /tmp/npm-cache` in a writable `/out`. Record seconds, scratch need and bytes. Then run the test box with `-v <node_modules>:/node_modules:ro` and `node -e "require('<pkg>')"` from `/skill`.
- [ ] **Step 6: Write the numbers into the design** and commit: `git add docs/superpowers/specs/2026-12-02-install-packages-design.md backend/tests/fixtures/pytest && git commit -m "docs: slice AV, what a real run of pip, npm and pytest in the sandbox showed"`.

---

### Task 1: The box's command builders

**Files:**
- Modify: `backend/skillforge/sandbox/docker.py` (`docker_run_args`, `DockerRunner.run`), `backend/skillforge/sandbox/__init__.py` (exports)
- Test: `backend/tests/test_install_sandbox_args.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Mount: host: Path; target: str; writable: bool = False`
  - `INSTALL_LIMITS = Limits(memory="2g", cpus="2", pids=256, timeout_s=300, tmpfs_size="1g")` (settled by Task 0)
  - `docker_run_args(..., *, mounts: Sequence[Mount] = (), env: Mapping[str, str] | None = None, workdir: str = "") -> list[str]` (the three new parameters are keyword-only; none given means the output is exactly today's)
  - `docker_install_args(image: str, mounts: Sequence[Mount], argv: Sequence[str], limits: Limits, name: str, *, workdir: str, env: Mapping[str, str], prefix: tuple[str, ...] = DOCKER, wsl_paths: bool = False) -> list[str]`
  - `DockerRunner.run(skill_dir, argv, stdin=None, *, mounts=(), env=None, workdir="")`

- [ ] **Step 1: Write the failing tests** in `test_install_sandbox_args.py`:
  - `test_no_extras_is_todays_command`: with no new argument the list equals a literal copy of what `docker_run_args` returned before this task (paste it from a run on the old code).
  - `test_read_only_mounts_are_rendered`: `Mount(Path(tmp), "/deps")` becomes `-v <host>:/deps:ro` and `workdir="/skill/backend"` becomes `-w /skill/backend`; `env={"PYTHONPATH": "/deps"}` becomes `--env PYTHONPATH=/deps`.
  - `test_run_args_refuse_bad_input`: a writable `Mount` raises `ValueError`; targets `/`, `/skill`, `/tmp`, `deps`, `/a:b`, `/a,b`, `/a/../b` raise; env names `lower`, `A B`, a value with a newline or NUL raise; workdirs `/etc`, `/skill/../x`, `/skill/a b/..` raise.
  - `test_install_args_differ_in_exactly_three_ways`: build both lists for the same image, argv and limits; after removing the `--network` pair, the one writable `-v ...:/out` pair and the numbers (`--memory`, `--memory-swap`, `--cpus`, `--pids-limit`, `--tmpfs`, `--name`), the remaining lists are equal; `--read-only`, `--cap-drop ALL`, `no-new-privileges`, `--user 65534:65534`, `--pull never`, `--ipc none` are all present; the network flag is not `none`.
  - `test_install_args_allow_one_writable_mount_named_out`: two writable mounts, or a writable one not at `/out`, raise.
- [ ] **Step 2: Run** `python -m pytest tests/test_install_sandbox_args.py -q`. Expected: FAIL (names not defined).
- [ ] **Step 3: Implement** the three keyword-only parameters on `docker_run_args`, `Mount`, `INSTALL_LIMITS` and `docker_install_args` in `sandbox/docker.py`. Share one private builder so the two commands cannot drift apart; validate with the same patterns as `IMAGE` and `NAME` (`^/[A-Za-z0-9_./-]{1,100}\Z` without `..` for targets, `^[A-Z][A-Z0-9_]{0,40}\Z` for env names). `DockerRunner.run` passes the extras through.
- [ ] **Step 4: Run** the new file and `tests/test_sandbox.py tests/test_checks.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(sandbox): extra read-only mounts, env, workdir, and the install container's command`.

---

### Task 2: Reading pytest's output, strictly

**Files:**
- Modify: `backend/skillforge/conductor/check_parse.py`
- Test: `backend/tests/test_check_parse.py` (extend; fixtures from Task 0)

**Interfaces:**
- Consumes: `SuiteResult`, `missing_module`, `NAME_MAX` (same file)
- Produces: `parse_pytest(output: str) -> SuiteResult`

- [ ] **Step 1: Write the failing tests** (one per fixture and per rule):
  - `test_pytest_pass`: `ran` is the sum of every count on the closing line (`passed, failed, error(s), skipped, xfailed, xpassed`), `failed == ()`, `parsed`, not `no_tests`.
  - `test_pytest_failures_named_from_the_short_summary_only`: `FAILED tests/test_a.py::test_x - AssertionError` gives `tests/test_a.py::test_x` (the part before ` - `); `ERROR` lines count too; names are read only between the **last** `short test summary info` header and the closing line, so `FAILED fake::name` printed earlier by a test is ignored.
  - `test_pytest_count_mismatch_is_incomplete`: closing line says 3 failed, 2 names found: `names_complete is False`.
  - `test_pytest_collection_error`: `ModuleNotFoundError: No module named 'six'` in the output sets `missing_module == "six"`; a collection error is an error (counted, named by its path).
  - `test_pytest_no_tests`: `no tests ran` gives `no_tests is True` and `parsed is True`.
  - `test_pytest_not_pytests_output`: arbitrary text, an empty string and a unittest transcript give `parsed is False`.
  - `test_pytest_hostile_names`: a name over 200 characters, with an escape or a right-to-left override, is left out and makes `names_complete False`; skipped and xfailed tests are not failures; xpassed is not a failure.
- [ ] **Step 2: Run** `-k pytest`. Expected: FAIL.
- [ ] **Step 3: Implement `parse_pytest`** with the same shape as `parse_unittest`: anchored patterns, counted, never guessing a name.
- [ ] **Step 4: Run** the whole `test_check_parse.py`. Expected: pass.
- [ ] **Step 5: Commit** `feat(check): read pytest's output strictly`.

---

### Task 3: The strict readers of what may be installed

**Files:**
- Create: `backend/skillforge/conductor/deps.py`
- Test: `backend/tests/test_deps.py`

**Interfaces:**
- Consumes: `plain_relative`, `check_inside`, `_is_link`, `Refused` from `conductor/actions.py` (the runner's own path rules)
- Produces:
  - `class DepsRefused(Exception)` with `reasons: tuple[str, ...]` (each a plain sentence naming file and line; at most 10 kept, the rest counted in the last one)
  - `@dataclass(frozen=True) class PythonDeps: text: str; packages: int; floating: bool; has_pytest: bool; files: tuple[str, ...]`
  - `@dataclass(frozen=True) class NodeDeps: package_json: bytes; lock: bytes; packages: int; install_scripts: int; files: tuple[str, ...]`
  - `read_python(root: Path, folder: str) -> PythonDeps` and `read_node(root: Path, folder: str) -> NodeDeps`, both read from the person's own folder `root` (a lockfile is often over the copy's 1,000,000-byte limit)
  - `edits_dependencies(paths: Iterable[str]) -> list[str]`

- [ ] **Step 1: Write the failing tests** (a table of refused lines is the heart; each row has the line number and a reason in the message):
  - Python accepts: blank lines, comments, `pkg==1.2`, `pkg[extra]>=1,<2 ; python_version >= "3.9"`, `-r other.txt`, a requirement ending `--hash=sha256:<64 hex>`. Every top-level `requirements*.txt` in the folder is read and merged, de-duplicated, sorted; two different pins of one name refuse. `floating` is true iff some line is not `==` and has no hash; `has_pytest` is true iff a requirement's normalised name is `pytest`. **The normalised `text` is what pip receives**, and it contains no comment or option.
  - Python refuses, naming the line: `--index-url`, `--extra-index-url`, `-f`, `-e`, `--trusted-host`, `--pre`, `--no-binary`, any other `-x` option, `https://...`, `pkg @ https://...`, `git+https://...`, `./local`, `../x`, a name with a space or a non-ASCII letter, `pkg===1`, a specifier with a space inside the version, more than 2,000 requirements, a file over 200 KB, more than 20 files.
  - **Review Focus 1:** the same file with CRLF, with a BOM, with a backslash continuation and with a tab reads to the same `text` and reports correct line numbers in a refusal.
  - **Review Focus 2:** `-r ../outside.txt`, `-r` through a link or junction (skip the test where links cannot be made), a loop, a fourth level: refused; nothing outside `root` is opened (assert with a path that does not exist).
  - Node accepts a version 2 and a version 3 lockfile whose every `resolved` is `https://registry.npmjs.org/...` and has `integrity`; reports `packages` and `install_scripts` (packages with `hasInstallScript`).
  - Node refuses: no lockfile; lockfile version 1; `workspaces` in `package.json`; a `resolved` that is `file:`, `git+`, `http:`, or another host; no `integrity`; `link: true`. **Review Focus 3:** `https://registry.npmjs.org.evil.com/x` and `https://registry.npmjs.org@evil.com/x` refused (host compared after parsing); a file over 12 MB, over 20,000 packages, or JSON nested 10,000 deep is refused in words, not a crash or a hang; a `.npmrc` beside them is neither read nor copied.
  - `edits_dependencies`: returns the paths naming `requirements*.txt`, `pyproject.toml`, `setup.py`, `setup.cfg`, `Pipfile`, `poetry.lock`, `package.json`, `package-lock.json`, `npm-shrinkwrap.json`, `yarn.lock`, `pnpm-lock.yaml`, `.npmrc`, `pip.conf` in any folder and any letter case; not `README.md`.
- [ ] **Step 2: Run** `python -m pytest tests/test_deps.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement `deps.py`.** One private bounded reader (`_read(root, rel, limit) -> bytes`: path through `plain_relative`/`check_inside`, not a link, not hard-linked, size checked before reading). Requirement lines are matched by anchored patterns (name `^[A-Za-z0-9][A-Za-z0-9._-]*`, extras, a specifier list of `==|>=|<=|~=|!=|>|<` plus a version token `[A-Za-z0-9.*+!_-]+`, an optional marker kept as text only after it passes a character whitelist). Parse the lockfile with `json.loads` inside a `try` that also catches `RecursionError`.
- [ ] **Step 4: Run** the file. Expected: all pass.
- [ ] **Step 5: Commit** `feat(check): strict readers for requirements files and npm lockfiles`.

---

### Task 4: The cache

**Files:**
- Create: `backend/skillforge/conductor/install_cache.py`
- Test: `backend/tests/test_install_cache.py`

**Interfaces:**
- Produces:
  - constants `KEY_LENGTH = 32`, `ENTRY_MAX_BYTES = 600_000_000`, `ENTRY_MAX_FILES = 60_000`, `TOTAL_MAX_BYTES = 2_000_000_000`, `FLOATING_MAX_AGE_S = 7 * 86400`, `IN_USE_S = 15 * 60`
  - `class InstallFailed(Exception)` (a plain reason for the person)
  - `cache_key(kind: str, image: str, flags: str, payload: bytes) -> str` (first 32 hex of SHA-256 over the four parts, length-prefixed)
  - `@dataclass(frozen=True) class Entry: key: str; path: Path; installed_at: str; floating: bool; packages: int`
  - `measure(path: Path) -> tuple[int, int]` (bytes, files; never follows a link)
  - `class InstallCache` with `__init__(self, root: Path, *, clock: Callable[[], float] = time.time)`, `find(key: str, *, floating: bool) -> Entry | None`, `make(key: str, *, floating: bool, packages: int, build: Callable[[Path], None]) -> Entry`, `sweep() -> int`, `prune() -> int`

- [ ] **Step 1: Write the failing tests:**
  - `cache_key`: a different kind, image, flags or payload gives a different key; the key is 32 hex; two parts that concatenate alike (`"ab","c"` and `"a","bc"`) give different keys.
  - `make` then `find`: `ready.json` is written last (a build that raises leaves no entry and no `tmp-*`); a second `make` of the same key with the first ready calls `build` zero times.
  - **Review Focus 4:** two threads calling `make` for one key run `build` once and both get the entry; an entry folder without a valid `ready.json` (missing, damaged, wrong key, wrong version) is not found, and `sweep` removes it and any `tmp-*`.
  - Expiry with a fake clock: a floating entry older than 7 days is not found (and is replaced by the next `make`); a pinned one is found at 400 days.
  - `find` touches the entry (its last-used time moves with the clock).
  - `prune`: over 2 GB the least recently used entries go first; an entry used in the last 15 minutes and an entry being made are never removed; nothing is removed under the bound. Use `measure` through an injectable size function to avoid writing gigabytes.
  - `measure` counts bytes and files and does not follow a link (skip where links cannot be made).
  - A `key` that is not 32 lowercase hex characters raises `ValueError` before any path is made (no path trick through a key).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** with one `threading.Lock` per key (a dict guarded by a lock), builds in `root/tmp-<random 16 hex>`, an atomic rename, `ready.json` `{"v": 1, "key", "installed_at", "floating", "packages"}` read with strict types, and `prune` after every successful `make`. Removal uses `library/remove.py::remove_tree` (never follows a link).
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `feat(check): a bounded, expiring cache of installed packages`.

---

### Task 5: The installer

**Files:**
- Create: `backend/skillforge/conductor/install.py`
- Modify: `backend/skillforge/sandbox/docker.py` (add `run_install`), `backend/skillforge/conductor/checks.py` (the `CheckRunner` protocol gains `install`; `SandboxCheckRunner.install`; `_Deadline.install`; `__call__` gains the keyword-only `mounts`, `env`, `workdir` passed through only when given)
- Test: `backend/tests/test_install.py`; extend `backend/tests/test_install_sandbox_args.py`

**Interfaces:**
- Consumes: Tasks 1, 3, 4
- Produces:
  - `@dataclass(frozen=True) class Watch: measure: Callable[[], tuple[int, int]]; max_bytes: int; max_files: int`
  - `@dataclass(frozen=True) class InstallRun: result: RunResult; killed_for: str` (`""`, `"size"` or `"files"`)
  - `run_install(image, mounts, argv, limits, *, workdir, env, watch, probe=probe_sandbox, runner=bounded_run, poll_s=2.0, sleep=time.sleep) -> InstallRun` in `sandbox/docker.py`: runs the container in a thread, polls `watch.measure`, kills the named container when a bound is passed, kills it at `limits.timeout_s`
  - `CheckRunner.install(self, image: str, mounts: Sequence[Mount], argv: Sequence[str], limits: Limits, *, workdir: str, env: Mapping[str, str], watch: Watch | None) -> InstallRun`
  - `@dataclass(frozen=True) class InstallPlan: kind: str; files: tuple[str, ...]; packages: int; install_scripts: int; floating: bool; refused: tuple[str, ...]; cached: Entry | None`
  - `@dataclass(frozen=True) class InstallResult: status: str` (`"passed"` or `"could_not_run"`), `detail: str; mounts: tuple[Mount, ...]; env: dict[str, str]; info: dict[str, Any]`
  - `class PackageInstaller` with `__init__(self, cache: InstallCache, runner: CheckRunner)`, `plan(self, kind: str, root: Path, folder: str) -> InstallPlan` (no network, no container), `install(self, kind: str, root: Path, folder: str) -> InstallResult` (never raises for a project's problem)
  - `PY_INSTALL_SCRIPT`, `NODE_INSTALL_SCRIPT` (strings) and `INSTALL_FLAGS_VERSION = "1"`. The container's argv is `("sh", "-c", SCRIPT)` where `SCRIPT` is a **constant of ours**: for Python `python -m pip install --target /tmp/site <flags> -r /in/requirements.txt && python /tools/copy_tree.py /tmp/site /out/site`; for Node `mkdir /tmp/work && cp /in/package.json /in/package-lock.json /tmp/work/ && cd /tmp/work && npm ci <flags> && node /tools/copy_tree.js /tmp/work/node_modules /out/node_modules`. **No project text ever reaches the shell string** (a test pins that the string is exactly the constant, for any dependency file). The exact flags are in the design, "Found by running it", item 4.
  - `conductor/install_assets/copy_tree.py` and `copy_tree.js` (create them in this task, after a failing test): plain writes only; links and non-regular files skipped and counted; print `COPIED <n> SKIPPED <m>`.

- [ ] **Step 1: Write the failing tests** (a scripted runner records every call):
  - `test_python_install_runs_only_pip_with_wheels_only`: the recorded argv is `("sh", "-c", PY_INSTALL_SCRIPT)` and the script contains `--only-binary=:all:`; the env holds `PIP_CONFIG_FILE=/dev/null` and the default index; `/in` holds only the normalised `requirements.txt` and is read-only; exactly one mount is writable, at `/out`.
  - `test_node_install_runs_only_npm_ci_with_scripts_off`: argv contains `--ignore-scripts`, `--userconfig /dev/null`, the registry flag; the staged folder holds only `package.json` and `package-lock.json` (a project's `.npmrc` beside them is not there).
  - `test_result_mounts_for_the_tests`: Python gives a read-only mount of the entry's `site` at `/deps` and `PYTHONPATH=/deps`; Node gives `<entry>/work/node_modules` at `/node_modules`.
  - `test_second_install_of_the_same_list_uses_the_cache`: the runner is called once; `info["from_cache"]` is true the second time; a different list installs again.
  - `test_every_problem_is_could_not_run_never_an_exception`: `DepsRefused` (reasons in `detail`), `InstallFailed`, `SandboxUnavailable`, `ImageNotPulled` (with its pull command), a non-zero exit (the last 1,000 cleaned characters of pip's or npm's output), a timeout (300 s), a bound passed (`killed_for`), no network ("could not reach"), each leaves no cache entry and no `tmp-*`.
  - **Review Focus 5:** a runner whose `/out` is not writable (scripted exit with the permission message) is "could not run" and leaves nothing; a full disk (scripted `OSError`) likewise.
  - `test_plan_uses_no_runner`: `plan` calls the runner zero times, reports refusals and the cached entry.
  - In `test_install_sandbox_args.py`: `run_install` with a fake runner and a fake clock kills the container (a `kill <name>` call) when `watch.measure` first reports a bound passed, and does not when it never does; `InstallRun.killed_for` says which.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `run_install`, the `CheckRunner.install` method on `SandboxCheckRunner` (builds `docker_install_args`, maps `ImageNotPulled` as `__call__` does) and `_Deadline.install` (counts the same deadline), then `PackageInstaller`. The key is `cache_key(kind, image, INSTALL_FLAGS_VERSION, payload)` where the payload is the normalised text (Python) or `package.json + b"\0" + package-lock.json` (Node). Output text shown is `clean_output(..., 1000)`.
- [ ] **Step 4: Run** the two files and `tests/test_checks.py -q` (the scripted runners there need no change: extras are passed only when given). Expected: pass.
- [ ] **Step 5: Commit** `feat(check): install a project's packages into a cached folder, wheels only and scripts off`.

---

### Task 6: Wiring into the checks

**Files:**
- Modify: `backend/skillforge/conductor/checks.py`
- Test: `backend/tests/test_checks.py` (extend)

**Interfaces:**
- Consumes: Tasks 2 and 5
- Produces: `SuiteCommand.kind: str` (`"python"` or `"node"`); the suite `python-pytest` (argv from Task 0, `parse_pytest`); `TEST_CHOICES`/`TEST_LABELS` include it; `TITLES["packages"] = "The project's packages"`; `run_checks(root, proposals, tests, runner, work, *, folder: str = "", installer: PackageInstaller | None = None, deadline_s=..., clock=...) -> CheckReport`

- [ ] **Step 1: Write the failing tests** (scripted runner and a scripted installer):
  - With `installer` given, a `packages` result follows `same_files`: `passed` with the count and whether it came from the cache, or `could_not_run` with the reason; it is **not** in `FINDING_CHECKS` and never changes the verdict by itself; a run in which only the install passed is still `not_run`.
  - When the install could not run, the tests are `could_not_run` with "the packages could not be installed" plus the reason, and no test command is called.
  - The suite runs with the installer's `mounts` and `env` and with `workdir="/skill/<folder>"` (the runner is called with them); with no installer and no folder the calls are exactly as before.
  - `test_change_that_edits_a_dependency_file`: with the installer on, a proposal for `backend/requirements.txt` (or `package.json`, `pyproject.toml`) makes the tests after the change `could_not_run` with a sentence naming the file; the "before" run still happens; the verdict cannot be `tests_regressed`.
  - `_baseline_problem` with an installer names the likely reasons for a missing module (a private index, a package that needs compiling, a package the project did not list) and no longer says installing "is not built yet".
  - `python-pytest`: a regression is `tests_regressed` by names; a pytest run that printed nothing of its own is not parsed (exit-code comparison, said).
  - A `folder` that does not exist in the copy or is not plain raises `ValueError`.
  - The report's `info` carries `packages` (the installer's `info`) and `folder`; a report without an installer has neither key changed from today.
- [ ] **Step 2: Run** `-k "package or pytest or folder or dependency"`. Expected: FAIL.
- [ ] **Step 3: Implement** in `run_checks`: after `same_files` passes, `installer.install(suite.kind, root, folder)` (read from the person's folder: the bytes read are the bytes installed and the key's payload, so nothing can change between reading and installing); pass `mounts`, `env`, `workdir` to `_run_suite`; add the `edits_dependencies` rule to `blocked` for the "after" run.
- [ ] **Step 4: Run** `tests/test_checks.py tests/test_check_parse.py -q`. Expected: pass.
- [ ] **Step 5: Commit** `feat(check): the packages step, pytest, and the folder tests run from`.

---

### Task 7: Which tests are offered, and from where

**Files:**
- Modify: `backend/skillforge/conductor/check_copy.py` (replace `offered_test_commands`)
- Test: `backend/tests/test_check_copy.py` (extend)

**Interfaces:**
- Produces: `@dataclass(frozen=True) class TestOffer: command: str; folder: str` (set `__test__ = False` so pytest does not collect it) and `offered_tests(root: Path) -> list[TestOffer]`. `folder` is `""` for the root or a plain relative path with `/`. Offers `python-unittest`, `python-pytest` and `node-test` for each candidate folder with test files in its tree. Candidate folders: the root, and any folder up to 3 levels deep that holds `requirements*.txt`, `package.json`, `pytest.ini`, `pyproject.toml` or `setup.cfg`. At most 12 offers, sorted by folder then command; the walk shares `SEARCH_MAX`.

- [ ] **Step 1: Write the failing tests:** this repository's layout (`backend/requirements.txt`, `backend/tests/test_x.py`, a root with no Python files) offers `backend` and also the root (its tree holds the tests); a project with tests at the root and no marker offers the root only; `node_modules`, a link and a folder 4 deep are not offered; more than 12 are cut and the cut is deterministic; every existing test of the old function is moved to the new one.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement**, keeping the old walker's rules (`SKIPPED_DIRS`, no links); update the callers (`builder/task_checks.py`) in Task 8.
- [ ] **Step 4: Run** `tests/test_check_copy.py -q`. Expected: pass.
- [ ] **Step 5: Commit** `feat(check): offer tests per folder`.

---

### Task 8: The service, the routes and the consent

**Files:**
- Modify: `backend/skillforge/builder/task_checks.py`, `backend/skillforge/api/task_runs.py`, `backend/skillforge/builder/service.py`
- Test: `backend/tests/test_task_checks.py`, `backend/tests/test_task_checks_api.py` (extend)

**Interfaces:**
- Consumes: Tasks 5 to 7
- Produces:
  - `TaskChecks.__init__(..., installer: PackageInstaller)`; `TaskChecks.preview` returns `tests` as a list of `{"id", "folder", "label", "install"}` where `install` is `{"kind", "files", "packages", "install_scripts", "floating", "refused": [..], "cached": {"installed_at", "floating"} | None, "needs_network": bool}` (or `None` for a command with no install), plus `"sends_packages"` (the sentence of the design) and `limits.install_timeout_s`; `NOT_RUN` no longer lists installing or pytest
  - `TaskChecks.start(self, rid, tests, user=LOCAL_USER_ID, *, folder: str = "", install: bool = False, confirm_packages_sent: bool = False)`
  - `StartCheckBody`: `tests: Literal["none", "python-unittest", "python-pytest", "node-test"]`, `folder: str = Field(default="", max_length=200)`, `install: bool = False`, `confirm_packages_sent: bool = False`
  - `Builder` builds `PackageInstaller(InstallCache(self.builds_root.parent / "installs"), self.check_runner)` and calls `cache.sweep()` at start beside `task_checks.sweep()`
  - A working row's `result` holds `{"request": {"folder": str, "install": bool}}` (no migration); `check_view` adds `"request"` (`folder`, `install`) and still shows `result` only when done

- [ ] **Step 1: Write the failing tests:**
  - Preview lists offers with folders; `python-pytest` is offered only where `read_python(...).has_pytest`; refusals appear as plain strings; the cached entry's date is shown; no network or container is used (scripted runner records zero calls); the answer holds no host path.
  - `start` refuses, making no row: a folder not offered for that command; `install` with `tests == "none"`; an install that needs the network without `confirm_packages_sent`; any refusal of the readers (reasons in the message). A cache hit starts without confirmation. The consent field is ignored when `install` is false.
  - A started check runs `run_checks` with the folder and the installer (scripted), and the done row's result holds the `packages` check; the working row shows `request`.
  - The API body rejects an unknown `tests`, a `folder` with `..`, an extra field (`extra="forbid"`); a test pins `StartCheckBody.tests` to `TEST_CHOICES` as before; the routes are 403 in the hosted version and another person's run is a 404 as before.
  - A damaged working row (`result` without `request`) is run as `folder=""`, `install=False`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Update the `SENDS` text so it still says nothing leaves **unless** the person ticks install.
- [ ] **Step 4: Run** `tests/test_task_checks.py tests/test_task_checks_api.py tests/test_checks.py -q`, then the whole suite in the background (`--junitxml`) with a Monitor.
- [ ] **Step 5: Commit** `feat(check): ask for packages, in the page's own routes`.

---

### Task 9: The real container, offline and online

**Files:**
- Create: `backend/tests/test_install_live.py`

**Interfaces:** Consumes everything above through `SandboxCheckRunner`, `PackageInstaller`, `InstallCache`, `run_checks`.

- [ ] **Step 1: Write the tests** (skip without a Linux sandbox; the network ones also skip unless `SKILLFORGE_LIVE_NETWORK=1`; each builds its inputs in a temp folder, no internet needed for the first group):
  - **No network needed:** (a) a hand-built wheel (a zip of `pkg/__init__.py`, `METADATA`, `WHEEL`, `RECORD`) installed by the exact `PY_INSTALL_SCRIPT` plus `--no-index --find-links /in/wheels` into a writable `/out` as user 65534, then imported in the test box through `/deps` with no network; (b) a source-only archive whose `setup.py` writes a marker file: pip refuses it and **the marker does not exist**; (c) `npm install --ignore-scripts <local tarball>` with the same flags: a `postinstall` that writes a marker did not run; (d) the test box with `/deps` mounted cannot write to it and cannot open a socket; (e) a bound is passed (a build that writes past the `Watch` bound): the container is killed and the entry removed.
  - **With the network:** (f) a pinned `requirements.txt` (`six==1.17.0`) through `PackageInstaller` then `run_checks` with `python-unittest` on a test that imports `six`; the second call is `from_cache`; (g) a pinned `pytest` project with one passing and one regressing change gives `tests_regressed` by names; (h) a tiny real lockfile through `npm ci` and `node --test`.
- [ ] **Step 2: Run** `python -m pytest tests/test_install_live.py -q -rs`. Expected: (a) to (e) pass here; (f) to (h) skip without the variable and pass with `SKILLFORGE_LIVE_NETWORK=1`. A failing live test is a bug in an earlier task: fix it there, test-first.
- [ ] **Step 3: Commit** `test(check): the install proven in a real container`.

---

### Task 10: The page

**Files:**
- Modify: `frontend/src/components/plan/PlanCheck.tsx`, `frontend/src/lib/taskCheck.ts`, `frontend/src/lib/useTaskCheck.ts`
- Test: `frontend/src/lib/taskCheck.test.ts` (extend), a component test beside the existing ones

**Interfaces:**
- Produces in `taskCheck.ts`: `offerKey(o: {id: string; folder: string}): string`, `offerLabel(o): string` (`"backend: Python pytest"`, `"(project root): Python unittest"`), `canStart(preview, choice, install: boolean, confirmed: boolean): {ok: boolean; why: string}`, `installSentence(install): string`; types for the new preview and `request` fields.

- [ ] **Step 1: Write the failing tests:** the choice is an offer (folder and command) and sends `folder`; an offer with an install shows its files, package count, the number of install scripts that will **not** run, every refusal as plain text, and the cached date; the box is **cleared by default**, the sentence (names and versions go to the registry, no file contents, no setup code, tests then have no network) is shown beside it, and Start is disabled while `needs_network` and the box is cleared; a refused install disables the box and says why; a cache hit needs no tick; while a check with `request.install` works the page says "Installing packages first (this can take a few minutes)"; the `packages` check is listed with its status in the same words as the other four, "could not run" is grey, a project's text is shown as characters (no markup).
- [ ] **Step 2: Run** `npm test -- taskCheck` from `frontend/`. Expected: FAIL.
- [ ] **Step 3: Implement.** Give siblings distinct React keys (slice AU's lesson).
- [ ] **Step 4: Run** `npm test` and `npm run typecheck`. Expected: all pass, clean typecheck.
- [ ] **Step 5: Commit** `feat(ui): choose the folder, tick the packages, see the install`.

---

### Task 11: The browser suite

**Files:**
- Modify: the e2e launcher and the Task Plan page's check steps under `frontend/e2e/` (find them with `Grep "Check the change"`), including the scripted sandbox so it also answers `install`

- [ ] **Step 1: Add steps:** two offers appear (root and `backend`); Start waits for the tick; the install sentence is on the page; a scripted install passes and the `packages` check is listed; a requirement with `--index-url` shows its refusal as text and the box is disabled; a project's output containing `<img src=x onerror=...>` is characters; exactly one run and one check are on the page (assert "exactly one").
- [ ] **Step 2: Run** after `npm run build` (never both at once; ports 3000, 8000 and 8100 free; `SKILLFORGE_PYTHON=C:/dev/venvs/aiskills/Scripts/python.exe`), then `npm run e2e`. Expected: all previous 158 steps plus the new ones pass.
- [ ] **Step 3: Commit** `test(ui): the browser suite drives the install`.

---

### Task 12: Deliberate breaks

**Files:**
- Create (scratch, not committed): a harness in the scratchpad that applies one exact text substitution, runs the matching tests with `-k`, and restores the file

- [ ] **Step 1: Break every rule once.** At least: each flag of `docker_install_args` (network, writable mount, a loosened flag); `--only-binary`; `--ignore-scripts`; each refused pattern of the requirements reader and of the lockfile reader; the host compare (`startswith` instead of a parsed host); `-r` path checks; the cache key's parts; `ready.json` written first; the lock; each expiry and prune rule; the 15-minute rule; the watcher's bound and the kill; every `could_not_run` mapping; the dependency-file rule; the consent rule; the cache-hit-needs-no-consent rule; `workdir` validation; the pytest reader's header rule and count rule; the page's tick rules.
- [ ] **Step 2: A break no test notices is a weak test, dead code or an equivalent change.** Strengthen the test (it must fail on the break) or delete the dead line. Record the counts: breaks, caught first time, strengthened, equivalent.
- [ ] **Step 3: Commit** the strengthened tests: `test(check): strengthen tests after the deliberate breaks`.

---

### Task 13: A real check, through the page's own routes

- [ ] **Step 1:** With the configured model, the real sandbox and the network, make a throwaway project (`requirements.txt` with `pytest==9.2.0` pinned, `calc.py`, `tests/test_calc.py` with three tests) in a temp folder; start a server on a temp data folder; plan, answer, approve and run a rename task through `/api/plans` and `/api/task-runs`; then `POST /api/task-runs/{id}/checks` with `{"tests": "python-pytest", "folder": "", "install": true, "confirm_packages_sent": true}` and poll.
- [ ] **Step 2: Record:** the verdict, the time of the first check (install included) and of a second check (cache hit), the entry's size, that the `installs` folder holds one ready entry and no `tmp-*`, that the `checks` folder is empty, that the project's folder is unchanged and that the server's log holds no key. Also time `PackageInstaller.install` for this repository's `backend/requirements-dev.txt` (install only, no tests) and note whether it passed.
- [ ] **Step 3:** Anything a real run exposes is a bug: fix it test-first in the task that owns it, and say so in the doc.

---

### Task 14: Documents

**Files:**
- Create: `docs/install-packages.md`
- Modify: `docs/check-the-change.md` (the limits that say installing is a later slice), `docs/roadmap.md` (row AV, the "Next" row), `README.md`, `CLAUDE.md` (the Slice AV sentence and the Next line), `docs/sandbox-wsl.md` (one paragraph: the install container has network), the design (a final "What was built" section)

- [ ] **Step 1:** Write `docs/install-packages.md` in the style of `check-the-change.md`: In plain words (what, why, how, where, an example, an ERP comparison), what leaves the computer, what runs where, the cache, the readers' rules, what the page says, what was measured (**numbers only from the last full run**), the breaks, the review, the limits said out loud.
- [ ] **Step 2:** Update the other files. Keep the roadmap row and the CLAUDE.md sentence in the style of the slices before them.
- [ ] **Step 3: Commit** `docs: slice AV`.

---

### Task 15: The last run, the independent review, the push

- [ ] **Step 1: Full runs, each in the background with a Monitor** that watches for an explicit exit marker: backend (`--junitxml`, about 10 minutes), `npm test`, `npm run typecheck`, `npm run build` then `npm run e2e` (not at the same time). All green, with the real counts.
- [ ] **Step 2: One independent review** by a fresh agent on the most capable model (say the cost first: about 160k tokens). Give it the diff, the design, the rules and the claims, not my conclusions. Tell it to look at the **host side** as hard as at the container: the readers, the staging folder, the cache paths, the environment given to `pip` and `npm`, anything read from the project.
- [ ] **Step 3: Fix** every Critical and Important finding test-first (the test must fail on the old code); list the Minor ones in the doc; break each fix once.
- [ ] **Step 4:** Put the final numbers in the docs, commit, then `git push` to `jeswin4693/AISkills` (timeout 75; on exit 124, fetch and compare before saying it did not arrive).
- [ ] **Step 5:** Update the memory: a `slice-av-install-packages.md` note, the index line and the project-state note.

---

## Self-review

- **Spec coverage:** goals 1 and 2 (Tasks 3, 5), 3 (Tasks 1, 5), 4 (Tasks 5, 8, 10), 5 (Tasks 5, 6, 8), 6 (Tasks 6, 7, 8, 10), 7 (Task 2). The decisions table: readers (3), key and cache (4), bounds and watcher (4, 5), second mount (1, 5), folders (7), pytest (2, 6), `packages` step (6), time (5, 6), the page (10), storage without a migration (8). Non-goals are tested as refusals (3, 8) or are absent. The testing section's live group is Task 9, breaks Task 12, browser Task 11, the real check Task 13, the review Task 15.
- **Types:** `Mount`, `Watch`, `InstallRun`, `InstallPlan`, `InstallResult`, `Entry`, `TestOffer` are defined once and used with the same names; `run_checks` gains `folder` and `installer` in Task 6 and is called with them in Task 8; `CheckRunner.install` is added in Task 5 and the scripted runners of earlier tests do not need it (it is only called when an installer is given).
- **Open until Task 0:** the exact numbers of `INSTALL_LIMITS`, the pip and npm argv, the pytest argv, whether the install box can write a Windows-drive bind mount. Task 0 settles them before any other task builds on them.
