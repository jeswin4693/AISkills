# Install a project's packages (slice AV, Task Conductor step C5, fourth part)

"Check the change" ([check-the-change.md](check-the-change.md)) runs a project's tests in a box with **no network and no packages**, so only tests that need nothing installed could run, and most real projects said "could not run". Now a person can tick **Install the project's packages first** before a check. Code reads the project's package lists, installs them **once** into a cache folder, and the tests then run with that folder mounted **read-only**, still with **no network**.

**Nothing from the project and nothing from a package runs while installing.** Only `pip` (prebuilt wheels only) or `npm ci --ignore-scripts`, and one small fixed copy program of ours, run. **No model is asked.**

Design: [the design](superpowers/specs/2026-12-02-install-packages-design.md). Plan: [the plan](superpowers/plans/2026-12-02-install-packages-slice-av.md). Where it fits: [check-the-change.md](check-the-change.md) (the check it is a step of), [runner.md](runner.md) (the run that proposed the edits) and [task-conductor.md](task-conductor.md) (step C5).

## In plain words

| Question | Answer |
|---|---|
| What is it? | A tick box on **9. Check the change**: *Install the project's packages first*. With it, the project's tests can use the packages the project lists (`pytest`, `flask`, `left-pad`, …), because they were installed before the tests ran. |
| Why is it needed? | A project's tests almost always `import` something that is not in the standard library. Without the packages the "before" run says `ModuleNotFoundError` and the honest answer is "could not run". The slice after this one (AW, a model that reads a failed test and tries again, [check-loop.md](check-loop.md)) is only useful on real projects, so the check has to run their tests first. |
| How does it work inside? | `conductor/deps.py` reads the project's package lists with **strict patterns** and writes them again in one plain form. `conductor/install.py` runs `pip` or `npm` in a **throwaway container** that has the network, then copies the result into a **cache folder** (`conductor/install_cache.py`). The tests run in the same locked no-network box as before, with the cache folder added **read-only**. |
| Where is it used? | The Task Plan page, section **9. Check the change**, a tick box under the test choice. The same routes are used from a program: `install` and `confirm_packages_sent` are two new fields of `POST /api/task-runs/{id}/checks`. |
| A simple example | This repository's own tests live in `backend/` and need 18 listed packages (`fastapi`, `pydantic`, `pytest`, …). You choose *Python pytest in backend*, tick *Install the project's packages first* and the confirmation. The first check takes about a minute and a quarter longer (the install); the second check, minutes later, takes **no install and sends nothing**, because the saved copy is used. |
| An ERP comparison | Think of a **sandbox company** in an ERP. Before you test a change in it, someone has to load the same chart of accounts, the same item master and the same price lists, once, from a trusted source. After that, every test run reuses that loaded copy and nobody has to load it again. The cache is the loaded copy; it is made once, from a list, and **never trusts anything the test company itself says about what to load**. |

## Words you may not know

- **Package / registry:** a package is code somebody else published (`requests`, `left-pad`). A registry is the public shop that serves it: **pypi.org** for Python, **registry.npmjs.org** for Node.
- **Wheel:** a Python package already built and ready to unpack. `--only-binary=:all:` means *only wheels*: pip may not build anything from source, so no `setup.py` and no build tool ever runs. A package that exists only as source code **cannot be installed here**, and says so.
- **Lockfile (`package-lock.json`):** the exact version and a hash of every Node package, written by `npm install`. Without one, npm would pick *today's newest*, so a project with no lockfile is refused.
- **Install script:** code a Node package asks npm to run when it is installed. `--ignore-scripts` means **none of them run**. The page says how many packages have one that was skipped.
- **Cache key:** a fingerprint (SHA-256) of exactly what was installed, so a different list is a different folder and the same list is found again.
- **Read-only mount:** a folder shown inside a container that the container can look at but not change.

## What leaves your computer

**Only when an install would use the network**, and only after a tick:

- **The names and versions of the packages the project lists**, to the public registry (pypi.org, or registry.npmjs.org). The registry also sees what any `pip` or `npm` shows it: this computer's network address and the tool's own version.
- **No file contents leave.** No source code, no tests, no secrets. No model is asked.
- **The page says so before anything is sent**: the preview (which uses **no network**) shows the files that would be read, the number of packages, every refusal with its reason, whether a saved copy exists and its date, and the sentence about what the install sends. **The confirmation box is cleared by default and Start stays disabled without it.**
- **A saved copy needs no tick**: nothing leaves, so nothing is asked. The tick travels with the request only when an install would use the network (`confirm_packages_sent`); a tick left behind from another choice is never consent, and the server asks again for itself.

## What runs where

| Step | Runs on | Network | Whose code runs |
|---|---|---|---|
| Read the package lists | the host, our code | no | none: text is parsed by strict patterns |
| Install Python packages | a container | **yes** | `pip` only, wheels only; then our fixed copier |
| Install Node packages | a container | **yes** | `npm ci --ignore-scripts` only; npm checks every package's integrity hash; then our fixed copier |
| The tests, before and after | the test box (as in AU) | **no** | the project's and its packages' code |

**The install container** has every lock of the test box (read-only root disk, no capabilities, `no-new-privileges`, non-root, a process limit, no IPC) with exactly three differences: the **network is on**, **one folder is writable** (the cache entry being made), and the **numbers are larger** (memory 2 GB, 300 seconds, a 1 GB scratch disk). A test asserts that these are the **only** differences from the test box's flags.

**The install tool gets none of the project's settings** (the lesson of slice AU's Critical finding, where the host's `git` read a project's `config`): `pip` runs with `PIP_CONFIG_FILE=/dev/null`, the public index only and `HOME` on an empty scratch disk; `npm` runs with two nonexistent config files and `--registry https://registry.npmjs.org/`; a project's `.npmrc` or `pip.conf` is **never copied** (the staging folder holds only the one plain list, or `package.json` and `package-lock.json` written again from what was understood).

**The container is told what to install only through files** in a read-only folder. The command it runs is one of two **fixed texts**; no package name, folder name or file content is ever part of it (a test pins this).

**Why a copier?** Found by running it for real: a folder on the Windows drive can be written by the container's non-root user, but **nothing may change its permissions, owner or times**, and `pip --target`, `cp -r`, `tar` and Node's `copyFileSync` all do. So `pip` and `npm` install into the container's own scratch disk, and then **one fixed program of ours** (`copy_tree.py` or `copy_tree.js`: only `open`, `write` and `mkdir`, links and other non-regular files skipped and counted) copies the tree into the cache folder. So the container runs `pip` or `npm`, **then our copier**: no project code, but not *only* `pip` and `npm`.

## What the readers accept and refuse

Everything the readers accept is sent to a public registry, so **they are the one place that decides**. Everything else is refused **with the file, the line and the reason**, and the tests are "could not run".

**Python: `requirements*.txt`** of the chosen folder (every file of that name in it, and what they include):

- **Accepted:** blank lines, comments, `name[extras] <limits> ; <marker>`, `-r <file>` (a **`.txt` file inside** the folder, no link, no more than 3 levels deep), and an optional `--hash=sha256:<64 hex digits>`. Names are written in one form, so the cache key does not depend on spelling.
- **Refused:** any other option (`--index-url`, `--extra-index-url`, `-f`, `-e`, `--trusted-host`, `--pre`, `-c`, …), a URL, `name @ url`, a path, `git+`, `===`, a marker with characters it has no use for or **a word that starts with `-`** (pip's own parser reads `pkg ; a -e .` as an option; a hyphen *inside* a word such as `"5.4.0-1-amd64"` is fine), an include that is not a `.txt` file (any other file could be notes with a token in it, whose lines would be sent to the registry as package names), a line over 1,000 characters, a **control or invisible character** (Python's `split()` and pip's own `splitlines()` treat several of them as line ends or spaces, so a line could look different to us than to pip), a file that is not UTF-8, a file over 200,000 bytes, more than 2,000 requirements or 20 files, an include that leaves the folder, loops, or goes through a link or a hard link.
- **A name that exists only on a private index** would otherwise be answered by a public package of the same name (dependency confusion), which is why `--index-url` and its relatives are refused, not honoured.

**Python: `pyproject.toml`** of the chosen folder (slice BC; read in the same call as `requirements*.txt`). **The two are not equal: the requirements files decide, as they always did, and a `pyproject.toml` is added to the list only when it is clean and cannot make the list worse.** (Where it is the only package file it decides alone.)

- **Read:** the standard `[project]` table: `dependencies`, and the groups named `test`, `tests`, `testing` or `dev` (names compared after the standard normalisation, so `Tests` and `TEST` count) in **both** `[project.optional-dependencies]` and `[dependency-groups]`. `[dependency-groups]` is read even when there is no `[project]` table (a project that only uses dependency groups is a real layout). **Every string goes through the same parser as a line of a requirements file**, so nothing a requirements file would refuse is accepted here, and the list is **written again** from what was understood: not one byte of `pyproject.toml` reaches the container (a test pins this with a build backend that does not exist).
- **Said, never installed:** every other group (not looked at, so nothing in it can reach the container); `[tool.hatch]`, `[tool.pdm]` and `[tool.uv]` tables (said by their table name; **since slice BV the dependency lists of PDM, uv and Poetry are read, and `[tool.poetry]` is no longer said**: see "Slice BV" below); groups that build code makes (`dynamic = ["optional-dependencies"]`, said as *optional-dependencies (made by build code)*); and **the project listing itself by its own name** (`my-pkg[test]` in a group: the registry would answer with a *published* package of that name, and the tests could import that instead of the code in the folder). They appear as *"Left out of the install: docs, lint."* (at most ten names, then "and N more"; a group whose name is not a plain name is only counted, never shown).
- **Refused when it is the only package file, naming `pyproject.toml`:** a file that is not UTF-8 (a byte-order mark too: pip's own reader does not skip one), over 200,000 bytes, not valid TOML (**only the line number is shown**: the parser's own sentence can hold a key from the file), nested so deep that the parser gives up, or holding a number too large to read (Python's own limit on converting a huge integer is a plain `ValueError`, caught after the TOML error it is a cousin of); `dynamic` naming `dependencies` (build code that is never run here would make the list); a dependency entry that is not a string, a list that is not a list, a `{include-group = ...}` entry (not followed: list the packages in the group); any string the requirements parser refuses (an address, a path, a bad marker or limit); **any option** (`-e .`, `--index-url`, `--hash`: a requirement string has none, and a tab counts as the space it is); **a line break or any control or invisible character inside a string** (a TOML `"""` string could otherwise become two requirement lines); a string over 1,000 characters; two different pins of one package; more than 2,000 requirements in all.
- **Beside requirements files it is left out, not refused** (the independent review's Important findings). Before this slice a `pyproject.toml` next to a `requirements.txt` was simply ignored, so a project that installed then must still install now. It is **left out, with a fixed label and nothing else shown**, when it cannot be understood (*"pyproject.toml (could not be read)"*: any refusal above, or two different pins inside it) or when adding it would make the list worse (*"pyproject.toml (not merged with the requirements files)"*): a pin that disagrees with a requirements file, more than 2,000 requirements in all, or a **hash-pinned requirements file**, because pip checks *every* line of a file for a hash as soon as one line has one, so a single unhashed package from a pyproject would make the whole install fail. The reasons are not shown (only the label): open the file. The requirements files' own problems are still refusals. A pyproject that is used is listed among the files read only if it added something.
- **A `pyproject.toml` with no `[project]` and no `[dependency-groups]` table** (only tool settings such as `[tool.black]`) is an error only when it is **all** there is, and then it says so (a Poetry, PDM or uv dependency table counts as a list since slice BV). Beside a `requirements.txt` it adds nothing, as before this slice. (The design said "refused"; that would have broken a common layout that worked.)
- **The project itself is not installed**, only the packages it lists: installing it would run its build code, which is exactly what is refused. A project with a `src/` layout whose tests import its own code can therefore fail, and the page says so before anything is sent.
- **Which groups are read is fixed**, not chosen on the page: a choice would need a request field, a check and a control for something most people do not want to decide. "Left out of the install" is how a person sees what was not read.
- **The saved copy follows the packages, not the file.** The cache key is made from the written-again list only, so a `pyproject.toml` and a `requirements.txt` that give the same packages share one saved copy.

**Node: `package.json` and `package-lock.json`** (lockfile version 2 or 3):

- **Accepted:** a lockfile in which **every package** comes from `https://registry.npmjs.org/...` (the host is matched as a whole: no port, no user, no `//`, no `%2e%2e`) and has an `integrity` hash. A package **bundled inside another's tarball** needs neither.
- **Refused:** no lockfile, lockfile version 1, `workspaces` whose folders and lockfile do not agree (a valid npm workspaces project is read since slice BQ, [npm-workspaces.md](npm-workspaces.md), and a Yarn 1 or pnpm one since slice BR, [yarn-pnpm-workspaces.md](yarn-pnpm-workspaces.md)), `link: true` outside a workspace's own link entry, `file:`, `git` or `http:` sources, a host that only *starts* like the registry, a missing address or hash, a key that is not a plain `node_modules/...` path, **a dependency whose version is an address** (see below), `overrides`, `NaN`, `Infinity` or a number too large for a float (`1e999`), JSON nested deeper than 64 levels, a package file over 1,000,000 bytes and a lockfile over 12,000,000 bytes, more than 20,000 packages.
- **A version that is asked for must be a plain range, a tag or a registry alias** (`^1.2.3`, `>=1 <2`, `latest`, `npm:name@^1`): in `package.json`, in the lockfile's own entry **and in every package's entry**, in all four lists (`dependencies`, `devDependencies`, `optionalDependencies`, `peerDependencies`). The reason is in how npm works: **`npm ci` builds its tree from `package.json` before it compares it with the lockfile**, so `"dependencies": {"x": "http://host/x.tgz"}` is fetched from that address whatever `resolved` and `integrity` the lockfile says for `x`. This was the independent review's one Critical finding; the registry-only rule had been checked on the wrong file. A version with a `:`, a `/`, a `#`, a `%`, an `@` or a leading `.` is refused (a URL, `git+…`, `user/repo`, `file:`, `link:`, `workspace:`, a folder), and so is a version over 100 characters. A refusal names the package and the list but never shows the version.
- **Both files are written again from what was checked.** `package.json` is rebuilt to hold only a plain name and version, the four lists and `peerDependenciesMeta` (not `scripts`, `bin`, `config`, `overrides` or anything else that nothing here looked at), and so are the lockfile's top and its own entry; a package's entry is kept as it is after the checks. So what npm reads is what was checked, and the cache key follows what npm is *given*: a change to a part that is not shipped (a `description`) reuses the saved copy.
- **The count of packages that have install scripts** is shown ("N packages have an install script that will not be run"): the honest side of not running them.

## The cache

- **One folder per dependency list**, `<data>/installs/<key>/`. The key is the first 32 hex digits of SHA-256 over the kind, the image, the install flags (a version number of ours) and the **normalised list** (Python) or the **bytes of both rebuilt files** (Node). Each part is length-prefixed, so two parts that run together alike never give one key.
- **Made in a private `tmp-<random>/` folder and renamed into place; `ready.json` is written last.** A folder without a valid `ready.json` is an unfinished install and is **never used**; it is removed at the next start (`sweep`). `ready.json` is read only if it is a plain file of at most 4,096 bytes with exactly the expected keys and types. **A refused rename is tried again**: the cache tries 8 times, waiting a little longer each time (about 14 seconds in all, and only if the folder is never let go), because Windows refuses to rename a folder while a virus scanner or the search indexer has one of its files open, which is likeliest for a folder of thousands of files that were just written. Every refusal is written to the server's log with its kind; only after the last try does the check say "The installed packages could not be saved in the cache folder." (Found when the one full run of slice CQ failed once there: the same two live tests then passed 22 times in a row on the same code.)
- **One lock per key.** Two checks that need the same list wait on one install, and the second finds it ready. A folder being built right now is never swept and never pruned.
- **Bounds, while it is made:** one entry may not pass **600 MB or 60,000 files** (in whole 4 KB disk blocks). A bind mount has no quota of its own, so a thread measures the folder every 2 seconds and **kills the container and removes the entry** when a bound is passed. All entries together: **2 GB**; the least recently used go first, **never one used in the last 15 minutes** or one an install holds.
- **Expiry:** a Python list with any line not pinned by `==` (and without hashes) is **floating**: its saved copy is replaced after **7 days**, and the page says "versions were not all pinned". A fully pinned list or a lockfile never expires by age.
- **A saved copy is touched when it is used**, which is what "least recently used" means.

## How the tests see the packages

- **A second read-only mount**: Python at `/deps` with `PYTHONPATH=/deps`; Node at `/node_modules` (Node looks in every parent folder; a project with workspaces (npm, Yarn or pnpm) adds one read-only mount for each workspace package, [npm-workspaces.md](npm-workspaces.md)). With no install ticked, the test box is **exactly** what it was before (a test pins this).
- **Native packages import from the mount.** `pydantic_core`, `cryptography`, `tree_sitter` and the rest of this repository's requirements imported in the no-network box from `/deps`.
- **Where the tests run.** The offer is a list of **(folder, command)** pairs: the project's root and every sub-folder up to three levels down that has its own package list **and** test files. The person picks one. This repository's tests are in `backend/` (with `pythonpath = ["."]`), so run from the root they would not even import.
- **pytest.** New command *Python pytest*: `python -m pytest -p no:cacheprovider --color=no -rfE -o addopts=` (the copy is read-only, so no cache; **the project's own `addopts` are not used**, because a flag such as `-n auto` or `--cov` needs a plugin the box may not have, and the output must be the format the reader knows). **It is offered only if `pytest` is among the project's installed packages**: the check never adds a package the project did not list.
- **pytest's output is read as strictly as unittest's and TAP.** Failing tests are named only from the lines under the **last** `short test summary info` header (a test can print a line that looks like a failure; it appears above the header), only when the **closing line's count agrees**, and a name that is too long or not plain text makes the list *incomplete*, so it is never trusted as the whole. **A name is read whole**: a parameter's own text may hold ` - ` (`test_p[a - b]`), so the name ends at the first ` - ` that is **outside** its brackets; cut at the first one, `test_p[a - b]` and `test_p[a - c]` would both be `test_p[a`, and a failure that was already there would hide a new one (the review's I1). A name whose brackets do not balance, or that does not end at its closing bracket, is left out and the list is *incomplete*; it is never cut short and guessed.
- **A change that edits a package list is not installed.** If a proposed change touches `requirements*.txt`, `package.json`, a lockfile, `pyproject.toml`, `setup.py`, `setup.cfg`, `.npmrc` or `pip.conf`, **or any file the install itself read** (`-r base.txt` may include a file of any name; the install's own list of files is compared with the change's paths as whole paths, in any letter case, with trailing dots and spaces ignored as Windows ignores them: the review's I2), the tests **after** the change are not run, and the check says: *"This change edits <the files>, which decide what gets installed. The packages were installed from those files as they are now, so the tests were not run after the change: they would only show how the old packages behave. The run before the change is shown."* A model adding a package is exactly what a person should read.

## What the page says

- **Before anything:** the folder and the files that would be read, the number of packages, **every refusal with its reason (as plain text)**, whether a saved copy exists and its date, and: *"…installed as prebuilt wheels only, so no package's setup code runs. Nothing is saved yet, so installing takes a few minutes and uses the network."* or *"A saved copy from <date> is used, so nothing is sent."* When the packages come from a `pyproject.toml` it also says *"The project itself is not installed, only the packages it lists."* and, when groups were left out, *"Left out of the install: docs, lint."*
- **While it works:** *"Installing packages first (this can take a few minutes), then the checks run in the sandbox."*
- **After:** a fifth check, **packages**, in the list ("The five checks"): *Installed N packages from requirements.txt, wheels only, so no setup code ran.* (from `pyproject.toml` it adds *"Left out of the install: docs."* when a group was not installed, also for a saved copy) or *Used the saved install of these N packages (made <date>)* or the reason it **could not run**. It is **not** one of the checks that can find a problem with the change (an install proves nothing about it), and it never changes the verdict by itself; when it could not run, the tests are "could not run: the packages could not be installed (reason)".
- **Nothing here calls an installed package safe.** A registry package is third-party code. It runs only in the no-network box, but it can read the copy's files while the tests run (the copy holds no file with a secret-looking name, and nothing can leave).

## Every way it cannot work is words, never green

`could not run`, with the reason: the lists were refused (the lines); no container engine, or the image is not pulled (the pull command is in the words); **no network** (recognised from a fixed list of the messages pip and npm give: *"The install container could not reach the package registry (is this computer online?)"*, then the end of what the tool printed); a package that only exists as source or needs an install script; the registry is down; the install took longer than 300 seconds; the entry grew past 600 MB or 60,000 files; the disk is full; or a saved copy is gone and the confirmation was not given ("ask for the check again and confirm"). A project whose own tests then fail for a missing module still gets AU's rule: the "before" run decides.

## What is stored

**Nothing new in the database.** The request (`folder`, `install`, `confirmed`) is part of the check's `result` JSON; a damaged record is read as the plain check with no install, **never as a check with consent nobody gave** (a stored confirmation never outlives its install). The cache is files under the data folder; it is **off in the hosted version** like every check.

## What was measured

All of it on 2026-12-02 and 2026-12-03, on the author's machine.

### A real check, through the page's own routes

A throwaway project (`requirements.txt` with `pytest==9.2.0` pinned, `calc.py` with `add` and `multiply`, `tests/test_calc.py` with three tests), the configured model, **the real Docker sandbox (Docker inside WSL) and the real network**, the same HTTP routes the page uses, a temporary data folder:

| Step | What happened |
|---|---|
| Plan, answers, approval | Task "In calc.py, rename the function add to total. Change nothing else." Planned in 2 seconds, one question and one assumption answered, approved. |
| Run | 5 steps, 6 seconds, two proposals (`calc.py`, `tests/test_calc.py`). |
| Preview | Two test commands offered for the project root (*Python pytest*, *Python unittest*), **1 package, nothing refused, no saved copy yet, "needs network"**. |
| **Check 1** (installs, confirmed) | **18.1 seconds, install included.** Verdict `nothing_found`. packages: *Installed 1 packages from requirements.txt, wheels only, so no setup code ran.* Same files, the patch applies, 2 changed files compile: passed. Tests: **3 ran before (0 failed), 3 ran after (0 failed)**, read from pytest's own output. |
| **Check 2** (no confirmation sent) | **10.1 seconds, no install.** *Used the saved install of these 1 packages (made 2026-12-03).* Same verdict and the same 3 + 3 tests. It could run without a tick, because nothing left the computer. |
| Afterwards | The `installs` folder held **one ready entry (7.9 MB, 507 files) and no `tmp-*` folder**; the `checks` folder and the staging folder were **empty**; the project's folder was **byte for byte unchanged**; **no key appeared** in the server's log or the data folder. |

This time the model changed the call sites too, so the verdict was `nothing_found` and **this run shows no regression**; slice AU's did. What this run shows is the install, the saved copy, the consent rule and the clean-up, together, for real.

### This repository's own requirements

`PackageInstaller.install` on `backend/requirements-dev.txt` (which includes `requirements.txt`), install only: **73.2 seconds, passed, 18 listed packages** (the wheels pip needs for them included, native ones among them). The entry: **113.7 MB in whole disk blocks, 7,056 files**, far under the bounds (600 MB, 60,000 files). Tests of this repository itself are not run in the check: the whole backend suite takes about ten minutes and the test limit is 120 seconds.

### Tests

The last full runs, **after** the independent review's fixes:

| Suite | Result |
|---|---|
| Backend (`python -m pytest -q`, counts read from the junit file) | **5,926 tests: 5,915 passed, 11 skipped, 0 failed**, about 11 minutes. Before the review's fixes it was 5,642 tests, so the fixes added **284**. |
| Why 11 skipped | 3 are this slice's live tests that need the internet (run on their own, next row); 7 need file symbolic links, which this account cannot create (one of them is the case-sensitive file system test, which only applies elsewhere). None was skipped for a failure. |
| Live tests (`SKILLFORGE_LIVE_NETWORK=1`: the real Docker sandbox in WSL and the real network) | **28 of 28 passed** (9 of this slice, 19 of the sandbox's own), in 74 seconds. The slice's own tests include a real `pip install` from PyPI used from the saved copy, a pinned pytest project whose change breaks one test reported as `tests_regressed` by name, and **a real lockfile through `npm ci`**, which after the review's fix means real npm accepted the rebuilt, minimal `package.json` and lockfile. |
| Web (`npm test`, `npm run typecheck`) | **650 tests in 27 files, all passed; typecheck clean.** The page was not changed by the review's fixes. |
| Browser (`npm run build`, then `npm run e2e`: a real Edge against the real API) | **164 of 164**, none failed. |

A note on what the browser suite does and does not show for this slice: the container is **scripted** there (`mock_server.py` fakes it), while the readers, the cache, the consent rules, the mounts and the verdict are the real ones; the real container is what the live tests above are for.

### Deliberate breaks

A harness substitutes one exact text in the source on a **scratch copy** of the code, runs the matching tests, and discards the copy; a break that no test notices is a weak test, dead code or an equivalent change.

| Where | Breaks | Caught first time | Weak tests strengthened (each new test fails on its break) | Equivalent |
|---|---|---|---|---|
| `sandbox/docker.py` (the install box's flags, mounts, env, kill) | 40 | 33 | 7 | 0 |
| `conductor/install.py` (the install, its commands and results) | 40 | 38 | 2 | 0 |
| `conductor/install_cache.py` (key, ready, lock, expiry, prune, measure) | 44 | 37 | 6 | 1 (`is_dir(follow_symlinks=False)` after the link checks above it) |
| `conductor/deps.py` (the readers) | 63 | 33 | 29 | 1 (a second `check_inside` on the path `_folder` just checked) |
| `conductor/checks.py`, `builder/task_checks.py`, `check_parse.py`, `check_copy.py` (the wiring, pytest, the offers) | 49 | 45 | 4 | 0 |
| **After the independent review:** the fixes (`deps.py`, `install.py`, `checks.py`, `check_parse.py`) | 74 | 72 | 2 | 0 |
| **Backend, all** | **310** | **258** | **50** | **2** |
| The page's rules (`lib/taskCheck.ts`) | 24 | 24 | 0 | 0 |
| **Both** | **334** | **282** | **50** | **2** |

**Two breaks in a real browser** (not in the table: they run the whole browser suite against a page built from the broken source, and the file is put back byte for byte afterwards). The rule that matters most for what leaves the computer is that the install tick **starts cleared**.

- *Only the initial state made `true`* (`useState(true)`): **164 of 164 still passed.** This is an **equivalent change**, not a weak test: a page effect sets the tick to `false` when it loads, and the tick is not drawn until the preview has loaded, so the initial value is never seen. The initial `false` is redundant with that effect and is left as written.
- *The initial state and the effect that resets it on load both made `true`* (a page that really starts checked): the browser suite **failed**, at the step *"a finished run with a proposed edit offers section 9…"*, on the assertion **"and the box is cleared"**, which looks at the tick the first time it is drawn, before anybody chooses anything. (The later assertion *"the Install box is cleared by default"* looks at the tick only after its step has chosen a test command, and the page's `choose()` clears the tick when one is chosen; I read that in the code and did not watch that assertion fail.)

**What the survivors were.** None was wrong code; all were weak tests. A limit tested only with a patched constant (so a larger real constant went unnoticed); **a rule hidden behind another rule that refuses the same input** (an entry with no address also had no hash in my test data; an include path was refused by the file reader before the path rule ever ran); a near miss no list held (`sha1`, a 40-digit `sha256`, a no-break space); a lock or a kill that only a held lock or an interrupted wait can show. Each got a test **that fails on its break**: 48 re-runs, all 48 caught (and, after the review, 2 more, both caught). The two equivalents are kept as written (a repeated check of the same path is defence in depth).

### The independent review

One fresh reviewer, with no memory of the build, read the whole slice and was told to look at the **host** side (what is read, what is trusted, what could run) as hard as at the container. Result: **1 Critical, 4 Important, 8 Minor**. The Critical, the four Important and two of the Minor were fixed **test-first** (each new test was run on the old code and failed); the other six Minor are left open and written under *Limits*.

| # | What was wrong | What changed |
|---|---|---|
| **C1 Critical** | **A dependency whose version is an address was fetched from that address.** The registry-only rule was checked on the lockfile's `resolved` and `integrity`, but `npm ci` builds its tree from `package.json` *before* it compares it with the lockfile, so `"x": "http://host/x.tgz"` was fetched from `host` whatever the lockfile said. The reviewer proved it with a real `npm ci` (host npm 11.18.0) and a listener on a local port. | Every version that is asked for, in `package.json`, in the lockfile's own entry and in every package's entry, in all four lists, must be a plain range, a tag or an `npm:` alias; `overrides` is refused; npm is given a **rebuilt, minimal** `package.json` and lockfile top, so a part nothing looked at never reaches it. The first 129 of its new tests failed on the old code before the fix; 45 of the 74 breaks below are about this one finding. The container's npm (`node:22-slim`) was not driven by me with a listener: the fix does not depend on it, because the address is refused on the host before anything is sent to a container. |
| **I1 Important** | A pytest name with ` - ` inside its brackets was cut at the first one: `test_p[a - b]` and `test_p[a - c]` were both `test_p[a`, so a regression could hide behind a failure that was already there. | The name ends at the first ` - ` **outside** its brackets; a name whose brackets do not make sense is left out and the list is *incomplete*. The old test, which called the cut "the same before and after", was replaced. |
| **I2 Important** | A change that edited a file the install read (`-r base.txt` may include a file of any name) was not seen as a dependency edit, so the "after" tests ran against the old packages and could report a regression that was only that. | The check compares the change's paths with the install's own list of files read, as whole paths, in any letter case, with trailing dots and spaces ignored. |
| **I3 Important** | `1e999` in `package.json` or the lockfile crashed the check's preview with a server error (Python reads it as infinity without asking the hook for `NaN`, and writing infinity back is an error); an unexpected reader error was never caught. | A non-finite number is refused in words; `plan` and `install` turn any unexpected reader error into a plain refusal (the log has the details, the page does not). |
| **I4 Important** | A long Python install always ended "did not finish copying": pip's progress lines pushed the final `COPIED` line past the 200,000 bytes the sandbox keeps. It failed closed, but a list of a few hundred packages could never be installed, and the reason shown was wrong. | pip runs with `--quiet` and npm with `--loglevel=error` (errors and warnings still print); a cut-off output is **said** to be cut off; `INSTALL_FLAGS_VERSION` is now 2, so an entry made with the old flags is never reused. |
| Minor 1 | pip's parser reads `pkg ; a -e .` as an option, though the page said `-e` is refused. | A marker with a word that starts with `-` is refused (a hyphen inside a word is fine). |
| Minor 2 | `-r notes/deploy` could read an ordinary file and send each of its lines to the registry as a package name. | An include must be a `.txt` file. |

**The break lists after the review** (see the table above): 74 breaks of exactly these fixes, **72 caught first time and 2 weak tests strengthened** (a `%` was only ever tested at the start of a version, where another rule already refused it; an extra key in a peer-dependency note was only tested with a value that was not true or false). Both new tests fail on their break; re-run: 2 of 2 caught.

**What I saw myself and what I took from the report.** For I1 and I2 I wrote the tests first and watched them fail on the old code as described (a name cut at `test_p[a`; "after" tests that ran against the old packages and reported `failed`). For I3 and I4 my tests failed on the old code too (the number was not refused; the cut-off message and the quiet flags were missing), but the crash of the preview and the 335,020 bytes of pip output are the reviewer's own reproductions, which I did not repeat end to end. For Minor 4 (the install skips the check's overall deadline) I read `checks.py`: `_Deadline.install` is indeed unused in production, but the install has its own 300-second limit and no sandbox call starts after the 480-second deadline, so the worst case is the two added together, which is a delay and not a hole. C1 was proven by the reviewer with a real `npm ci`, not by me.

### Defects found by running it for real

Two, both in the design and corrected in the **plan's Task 0** before the code was built on them: a folder on the Windows drive cannot have its permissions or times changed (so the install goes to the container's scratch disk and our fixed copier writes the entry), and a scratch disk counts against the container's memory (so the install box has 2 GB of memory and a 1 GB scratch disk). The real check above found **none**.

## Limits, said out loud

- **Tests over about 120 seconds say "could not run".** This repository's own whole backend suite takes about ten minutes, so it cannot be checked whole.
- **A package that needs compiling, or an install script, fails.** That is the choice made: nothing from a package runs while installing. A project that cannot work without them says "could not install" and the tests are "could not run".
- **Python 3.13 and Node 22 only**, whatever the project targets.
- **The registry is trusted to serve what its name says.** A hash-pinned list or a lockfile protects against a changed file, not against a bad package. "Installed" never means "safe".
- **Floating versions are "as of the install date"**: a list that does not pin every version is installed as it stands today, and a saved copy is replaced after 7 days.
- **A private package** is refused (it has no public index) or, if its name also exists publicly, would be the public one. The page lists the packages before the person ticks the box.
- **Not read:** Hatch's environments (`[tool.hatch]`: said as left out when present), Flit's own table, `setup.py`, `setup.cfg`, the lockfiles of Poetry, uv, PDM and Pipenv, uv's `override-dependencies` and `constraint-dependencies`, and a private package index (said, never used). A project that uses only those says so. (The Poetry, PDM and uv dependency lists and the `Pipfile` have been read since slice BV, npm workspaces since slice BQ ([npm-workspaces.md](npm-workspaces.md)) and Yarn and pnpm workspaces since slice BR ([yarn-pnpm-workspaces.md](yarn-pnpm-workspaces.md)).) (The standard `[project]` table of `pyproject.toml` has been read since slice BC. A **Yarn 1** `yarn.lock` and a **pnpm 9/10** `pnpm-lock.yaml` have been read since slice BP: our own strict readers write the npm lockfile and the unchanged `npm ci --ignore-scripts` installs it, [yarn-pnpm.md](yarn-pnpm.md).) `requires-python` is not read either: the install uses Python 3.13.
- **jest and vitest are offered since slice BO** ([js-test-runners.md](js-test-runners.md)), only where the project lists the runner among its own packages and Install is ticked; vitest only from 3.1 up to 5.x (slice CB). mocha, ava, tap and jasmine are not read: Node's own test runner is the one offered for those projects.
- **An install can be stopped only through the check that started it** (slice BT, [stop-a-check.md](stop-a-check.md): the install container is killed within the 2-second poll and nothing is kept); an install started for the model's own check, or one that is waiting for another check's install of the same packages to end, ends within its 300 seconds (and the check within about ten minutes: no sandbox call starts after 480 seconds).
- **The cache lives on this computer.** It is not shared, and not in the hosted version.
- **Pinned does not mean fixed.** A list whose top-level packages are pinned with `==` never expires by age, but the packages *those* pull in may float, and a pin without hashes does not protect against a changed file. Only a lockfile (Node) or `--hash` lines make an install repeatable; the page says "versions were not all pinned" only for a list with an unpinned top-level line (the review's Minor 6).
- **Found by the independent review and left as they are** (Minors 3, 5, 7 and 8; 4 is explained above and 6 is the line before):
  - **Consent is not tied to the exact list** (Minor 3). The folder is read again when the check runs, so a file changed in the few seconds after **Start** is installed under the old tick. What the tick says (package names and versions go to the public registry) still holds for the list read; the person saw the list that was read at preview time, not necessarily at run time.
  - **A prune can race an entry that was just used** (Minor 5, the reviewer's "plausible"; I did not reproduce it). The time an entry was last used is read before all entries are measured, so an entry touched during that time could be removed while a check starts using it. What such a check would then show was not driven.
  - **No lock between two server processes** (Minor 7). The per-key lock lives inside one server process. Per the reviewer, when two servers share a data folder and install the same list, the second to finish fails its final rename and says "could not be saved". I did not reproduce it.
  - **A mount source is checked with `is_dir()` only when the command is built** (Minor 8, the reviewer's finding; not reproduced). If the folder is removed in the instant between, Docker creates an empty one, so the tests would see no packages. A missing module before the change is already worded by the check as a likely missing or unlisted package.

## Slice BC: how reading `pyproject.toml` was checked

- **Tests first.** `tests/test_deps_pyproject.py` (about 130 tests: every refusal with its exact words, every accepted shape, the "left out" labels, beside-requirements cases, a hash-pinned requirements file, pins that disagree, the count limit, the project listing itself, `[dependency-groups]` alone, a huge number, a nested value, a byte-order mark) plus new cases in `test_install.py` (the plan says what was read and what was not; only the written-again list is staged, never a byte of the file; a pyproject and a requirements file share one saved copy; a refused pyproject is "could not run" and no container is asked), `test_check_request.py` and `test_task_checks.py` (the preview's view carries `not_read`).
- **71 deliberate breaks, all caught in the end:** 61 in the reader (each one wrong edit to `deps.py`: file name case, byte-order mark, the three decoding errors, the size limit, the parser's own message shown, every group rule, every string rule, and the beside-requirements rules), 4 in the installer, 1 in the preview and 5 in the page's sentence. One break first did not run at all (its anchor text occurred twice); it was re-anchored and caught.
- **A real install.** `tests/test_install_live.py` makes a project whose `pyproject.toml` names a build backend that does not exist and installs it in the real sandbox over the real network: it passes (19.9 s), which shows that nothing in the file is built or run.
- **Suites:** backend **6,358 passed / 24 skipped / 0 failed** (6 workers), web **791** and a clean typecheck, browser **193 of 193**, and on Linux git 2.47.3 **6,331 passed / 50 skipped / 1 failed**: the one failure, `test_github_link.py::test_a_second_click_on_a_link_while_it_is_still_asked_gets_the_same_run`, is a timing test (it expects the first run to still be running when the second click arrives) that failed once on a busy worker and passed alone (its file 193 of 193 on Linux, the test itself 5 of 5 on Windows). This slice did not touch it and it was not fixed here (**fixed later, in slice BE**: the test now holds the model until both clicks are made, see [the record](superpowers/plans/2026-12-09-flaky-tests-slice-be.md)).
- **One independent review** by a fresh reviewer who ran their own attacks (a fuzz of the string parser against `packaging`, hostile files, every code point through the entry check, files at the size limit, mutations of the new tests). **No injection, crash, hang or page-text problem was found in the reader itself, and the fuzz found no string that this parser accepts and `packaging` refuses.** It found that a `pyproject.toml` beside a working `requirements.txt` could make an install that used to work worse (a file that could not be read was a refusal; a pin that disagreed, a count over the limit and a hash-pinned requirements file merged with an unhashed pyproject entry all broke the install). All of that is fixed test-first (the beside-requirements rule above), together with four smaller things: the project listing itself, `[dependency-groups]` without a `[project]` table, the names of other tools' tables, and a huge number that raised a plain `ValueError`.
- **Left as limits:** the reason a pyproject beside requirements was left out is not shown (only the fixed label: showing it would mean showing text from the file); which groups are read is fixed; `requires-python` is not read (the install uses Python 3.13); a Poetry project is told its own tables are not read and nothing more (**slice BV reads them**: see the next section).

## Slice BV: the package lists of Poetry, uv, PDM and Pipenv (audit item A5)

### In plain words

- **Before:** a project that kept its packages in Poetry's, uv's, PDM's or Pipenv's own tables had "nothing to install": the page said so and stopped.
- **Now:** those lists are read, with the same care as every other list. Every string goes through the **one** requirement parser, and the list is **written again**, so no byte of any project file reaches the container.
- **The part that mattered more was found by measuring.** A tool can send one package to a folder, a git address or another index (`[tool.uv.sources]`). The old reader asked the **public registry** for that name anyway, and the registry could answer with a *published* package of the same name. The tests would then run against the wrong code. That hole is closed.
- **Be honest about the size of the gain:** it is small. Poetry is used by 6 of 208 popular projects, and none of the four tools exists in the owner's own folders. No real project has been seen failing. The hole (13 of 208) is the stronger reason for this slice.

### What was measured first

208 of the most-starred public Python repositories (their files were fetched and parsed, never run):

| Family | Repositories |
|---|---|
| Something already readable before this slice (requirements files, `[project]` lists, a wanted group) | 131 |
| Poetry tables | 6 (5 of them had nothing else readable) |
| `Pipfile` | 1 |
| `[tool.uv] dev-dependencies` | 1 |
| `[tool.pdm.dev-dependencies]` | 0 |
| `[tool.uv.sources]` present | 20 |
| `[tool.uv.sources]` sending a package the old reader asked the registry for | **13** |
| A `[tool.uv]` extra index | 13 (11 of them `explicit`) |

### What is read

- **uv:** `[tool.uv] dev-dependencies`. **PDM:** the groups of `[tool.pdm.dev-dependencies]` (the same wanted groups as everywhere: `test`, `tests`, `testing`, `dev`).
- **Poetry:** `[tool.poetry.dependencies]`, `[tool.poetry.dev-dependencies]` and the wanted `[tool.poetry.group.<name>.dependencies]`. The main table is the list only when `[project]` lists **no** packages (Poetry 2 keeps its packages in `[project]` and uses this table for extra details, which are not read: only its redirects count). `python` is the interpreter's own limit, never a package.
- **Poetry version limits** are turned into PEP 440 limits in the meaning Poetry gives them: `^1.2.3` is `>=1.2.3,<2.0.0`, `^0.2.3` is `>=0.2.3,<0.3.0`, `^0.0.3` is `>=0.0.3,<0.0.4`, `~1.2` is `>=1.2.0,<1.3.0`, `~1` is `>=1.0.0,<2.0.0`, `*` is no limit, `1.2.3` is `==1.2.3`, `1.2.*` is `==1.2.*`, and limits such as `>=1,<2` pass through. **Refused in fixed words, never guessed:** `||`, `===`, a list separated by spaces, an empty value, a pre-release part under `^` or `~`, `latest`.
- **A Poetry package table** reads `version`, `extras` and `markers`. `optional = true` is left out (Poetry does not install it by default either, and an `optional` group is left out the same way). A key we do not read (a `python` or platform limit, a pre-release switch) leaves that package out as *"packages whose table has settings that are not read"*.
- **Pipfile:** `[packages]` and `[dev-packages]` (a TOML file, the exact name `Pipfile`). A version is `*` or limits such as `==1.2` or `>=1,<2`; a bare `1.2` is refused. `[requires]`, `[pipenv]` and `Pipfile.lock` are not read.

### What is left out and said (fixed words, in "Left out of the install")

- *"packages their own tool sends to another place (git, path, workspace or index)"*: in **any** of the files or tables (see below).
- *"optional packages"*, *"packages whose table has settings that are not read"*.
- *"an extra package index (not used)"*: a uv, PDM, Poetry or Pipfile index **besides** pypi.org. The install only ever asks the public registry. (`explicit` uv or Poetry indexes answer only for packages that point at them, and those are left out, so they are not said.)
- *"packages from a tool whose only package index is not pypi.org"*: see "An index that replaces pypi.org".
- *"entries of a tool's own package table that could not be read"*: see "Who decides".
- *"limits for a package that is already listed (the first list decides)"*.
- *"Pipfile (could not be read)"* and *"Pipfile (not merged with the requirements files)"*, the same two labels a `pyproject.toml` has.
- `[tool.hatch]`, `[tool.pdm]` and `[tool.uv]` are still said by their table name (their other settings are not read). `[tool.poetry]` is no longer said: its tables are read.

### Who decides when there are several files

1. **The requirements files decide**, as they always did. A `pyproject.toml` or a `Pipfile` beside them is added only when it can be understood and cannot make the list worse (a pin that disagrees, more than 2,000 requirements, a hash-pinned requirements file).
2. With **no requirements file**, the **first** of `pyproject.toml` and `Pipfile` that lists anything decides, and its problems are the install's problems. The other one lies beside it and is judged the same way. (*The review found this: a Pipfile beside a clean `pyproject.toml` used to make a project that installed before a refusal.*)
3. A **bad entry in a tool's own table** (a git address in a uv list, an editable PDM path, a Poetry `||` limit) was never read before this slice, so it must not turn a project that installed into a refusal. When a standard list (`[project]` or `[dependency-groups]`) installs without it, that entry is **left out and said**. When the tool's table is all there is, it is a refusal in words, as before.
4. For a package that is **already listed** by the first list, the limits of a **Pipfile or a tool's own table** give way, because two limits for one package can make pip fail (`requests==2.25.0` and `requests>=2.31`). A `pyproject.toml`'s **standard lists keep adding their limits** as they have since slice BC (a `flask` in a requirements file and `flask<3` in `[project]` still give both lines): the slice must never make an install that worked before worse.

### Packages sent elsewhere

- One set of names for **all** files and tables: what a file or table sends elsewhere is left out in every one of them. Names are compared after the standard normalisation (`My_Lib` and `my-lib` are one package).
- Counted: uv `[tool.uv.sources]`; a Poetry table with `git`, `path`, `url`, `source` or `file`, as a table **or in a list of constraints**, in **any** group, read or not, optional or not; a Pipfile table with `index`, `git`, `path`, `file`, `editable`, `ref`, `subdirectory`, `hg`, `svn` or `bzr`, in either table.
- **The requirements files still decide a name.** `mylib==1.0` in a requirements file is installed from the registry as before; only the `pyproject.toml` or `Pipfile` copy is left out, and the label is shown for that copy. A requirements file has no way to say where a name lives, so its lines are installed from the registry, as pip would do with the same file.

### An index that replaces pypi.org

- A **Pipfile** whose `[[source]]` entries are **all** other than pypi.org, or a **Poetry** whose sources answering for every package (`priority = "primary"`, none given, or the old `default`) are **none** of them pypi.org, means the tool would take **every** package from there. They are left out and said; when nothing else is left the refusal says: *"The package files list no packages that can be installed: every package they list is optional, is sent to another place by its own tool (git, path, workspace or index) or has settings that are not read."* (The old code refused both layouts, so nothing that worked is lost.)
- `supplemental`, `explicit` and the old `secondary` indexes only **add** to pypi.org: said, and the packages are read. This follows Poetry's documented priorities; it was **not run against a real Poetry**.
- uv `index-url` and `[tool.uv.pip]`, PDM `[[tool.pdm.source]]` are **said, not refused**: the project's `[project]` list installed before this slice, and refusing it would break that. The old documented limit stays: a name that exists only on a private index is answered by a public package of the same name.

### How it was checked

- **Tests first.** `test_deps_tools.py` (92), `test_deps_pipfile.py` (52) and `test_deps_review.py` (69, written for the review's findings): 213 test cases, plus rewrites in `test_deps_pyproject.py`. Eleven older tests were rewritten **on purpose** because they pinned behaviour the review showed was wrong: a lone private index used to be "said and installed", and a Pipfile pin that disagrees with a clean `pyproject.toml` used to be a refusal.
- **Poetry's limits against poetry-core 2.5.0** (installed in a scratch folder, never a dependency of the product): 3 seeds x 4,000 constraints x 150 versions, **0 disagreements**; with a deliberately wrong conversion the same run found 277, so the oracle can see an error. The independent reviewer repeated it with shapes of their own, **28,800 constraints x 2,290 versions** (pre-releases, post-releases, dev, local, epoch): 0 disagreements, except one class. Poetry excludes `1.0.post1` for `!=1.0` when it is joined with another limit; PEP 440 does not. Pip is what installs, so **PEP 440 decides** (a ruling; a rare post-release is installed where Poetry would skip it).
- **Deliberate breaks:** 54 on the first build (52 caught at once, 2 survivors closed with tests) and 42 on the fix after the review (41 caught at once, 1 survivor closed with a test). Not one was equivalent.
- **Crash fuzz:** 120,000 reader runs over random TOML shapes (wrong types everywhere): no exception other than the refusal, no output line with a line break, ` --` or a leading `-`; 190 KB values, 45,000 extras, 7,000 groups and nesting 30,000 deep all end in under 0.2 s.
- **Old reader against new reader:** 3 seeds x 3,000 random folders (requirements files, `pyproject.toml` with tool tables of every kind, a Pipfile). Of the **6,369** folders the old reader installed, the new one installed **all**, every old line kept: 0 violations. (This run found nothing, but the rule it checks is the one the review broke, so it stays in the record.)
- **One independent review** (a fresh model, read-only, with its own attacks). It found no injection, no crash and no wrong Poetry range. It found five **Important** problems, all fixed test-first: (1) a bad entry in a new tool table could refuse a project that installed before; (2) a Pipfile beside a clean `pyproject.toml` could refuse it; (3) a second limit for an already listed package could make pip fail; (4) the redirect rule did not cross files, list-form values, unread groups or spellings; (5) a Pipfile or Poetry whose only index is not pypi.org was installed from pypi.org. My first fix of (3) was too broad (it would have dropped `flask<3` beside a `flask` line); a re-read and a pinning test caught it before the commit.
- **The whole backend suite, 6 workers:** **9,021 passed, 42 skipped, 2 failed** (the skips were read: 9 need the internet, the others are symbolic links and Windows file names, as usual). The 2 failures are `test_commit_look.py` timing tests ("git did not answer in time", at lines 622 and 709): the run took **80 minutes** on a very slow machine instead of about 10, and the whole file passes alone (75 of 75, 88 seconds). Neither touches the package reader, and I did not change them.
- **Not run:** the web tests and the browser suite (no web change), the Linux-git sweep, a real install of a real Poetry, uv, PDM or Pipenv project (none is on this machine; the tools themselves are never run, by design), and a real sandbox install of the packages such a list names.

### Limits that stay

- **Lockfiles are not read** (`poetry.lock`, `uv.lock`, `pdm.lock`, `Pipfile.lock`): a list that does not pin every version is installed as it stands today.
- **Not read:** Hatch environments, `setup.py`, `setup.cfg`, `requires-python` (the install uses Python 3.13), a private package index (said, never used), uv `override-dependencies` and `constraint-dependencies`.
- **Poetry 2's `dynamic = ["dependencies"]` with `[tool.poetry.dependencies]`** is still refused as build code (the plan said so; it is the main Poetry 2 layout, so this one is a real gap).
- `[project] dependencies = []` with `[tool.poetry.dependencies]`: Poetry's table is used (a ruling: only a list that holds packages makes it extra detail). Poetry 2 may treat it differently.
- A bare version such as `1.x`, `1e3` or `1.0-` passes the shape check and then fails inside pip, in the container, instead of a refusal in words (Poetry itself rejects the same strings).
- A folder holding a lower-case `pipfile` is offered as a project and then the reader says there is no `Pipfile` (the same pattern as `pyproject.toml`).
- The Poetry source rule is read from its documented priorities, not tested against a real Poetry.
- **Real frequency is unknown**, and no real project has been seen failing.

[Design](superpowers/specs/2026-12-14-python-tools-design.md), [plan](superpowers/plans/2026-12-14-python-tools-slice-bv.md).

## How to try it

1. Run a plan on a folder with a `requirements.txt` that pins its packages and some `pytest` or `unittest` tests; let it propose an edit ([runner.md](runner.md)).
2. Open **9. Check the change**. Read the preview: the files that would be read, the packages, any refusal, and what installing sends.
3. Pick the test command and folder, tick *Install the project's packages first* and the confirmation, and press **Check the change**. It is polled.
4. Run it again: the second check says *Used the saved install* and sends nothing.

From a program: `GET /api/task-runs/{id}/checks/preview`, then `POST /api/task-runs/{id}/checks` with `{"tests": "python-pytest", "folder": "", "install": true, "confirm_packages_sent": true}`, then poll `GET /api/task-runs/{id}/checks/{cid}`; see `api/task_runs.py`.

## Files

- `backend/skillforge/conductor/deps.py`: the strict readers of `requirements*.txt` and the `[project]` table of `pyproject.toml` (one merged list) and of `package.json` + `package-lock.json`, and `edits_dependencies`.
- `backend/skillforge/conductor/install_cache.py`: the cache (key, ready last, lock, bounds, expiry, prune, sweep, `measure`).
- `backend/skillforge/conductor/install.py`: `PackageInstaller` (read, find or make, the install container, the result in words) and `conductor/install_assets/copy_tree.py`, `copy_tree.js` (the fixed copiers).
- `backend/skillforge/sandbox/docker.py`: `docker_install_args`, `run_install` (the install box, the watcher), `INSTALL_LIMITS`, and `docker_run_args` with its two optional parameters (extra mounts, env, a working folder).
- `backend/skillforge/conductor/checks.py`, `check_parse.py` (`parse_pytest`), `check_copy.py` (the offered (folder, command) pairs), `builder/task_checks.py` (the request, the preview's install view, the consent rule), `api/task_runs.py` (`install`, `confirm_packages_sent`).
- `frontend/src/components/plan/PlanCheck.tsx`, `lib/taskCheck.ts` (the page's rules and sentences).
- Tests: `tests/test_deps.py`, `test_deps_pyproject.py`, `test_install_cache.py`, `test_install.py`, `test_install_sandbox_args.py`, `test_install_live.py` (a real container and the network; skipped without them), `test_checks.py`, `test_check_parse.py` (with real pytest output saved in `tests/fixtures/pytest/`), `test_task_checks.py`, `test_task_checks_api.py`.
