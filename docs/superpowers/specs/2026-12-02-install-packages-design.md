# Install a project's packages (slice AV, Task Conductor step C5, fourth part): design

Date: 2026-12-02. Status: **approved by the owner ("Yes", 2026-12-02).** The owner agreed the slice ("Yes, start to work") and chose option A below ("A"): **nothing from the project or from a package runs while installing.** Everything else here is my call, with the reason, and was shown to the owner as a list before approval.

## Why

Slice AU's check runs a project's tests in a box with **no network and no packages**. Only tests that need nothing installed can run, and most real projects' tests say "could not run". This repository's own backend is an example: `backend/requirements.txt` lists 12 packages and `requirements-dev.txt` adds `pytest`. Slice AW (a model that reads a failed test and tries again) is only useful on real projects, so the check has to run their tests first.

## Goals

1. A person can tick **Install the project's packages** before a check. Code reads the project's dependency files, installs them once into a **cache folder**, and the tests run with that folder mounted **read-only**.
2. **No package's and no project's code runs during install.** Only `pip` and `npm` run. Python gets prebuilt wheels only; npm gets `--ignore-scripts`.
3. **The tests still run with no network**, in the same locked box (read-only disk, no capabilities, non-root). Nothing about that box is loosened.
4. **Before anything is sent, the page says what leaves the computer** (the names and versions of the packages the project lists, to the public registry; no file contents) and a cleared tick box is needed.
5. **Every way it cannot work is said in words and is "could not run", never green** (no network, a private package, a package that needs compiling, a registry that is down, a bound passed).
6. A project whose tests live in a **sub-folder** (this repository: `backend/`) can be checked: code offers (folder, test command) pairs and the tests run from that folder.
7. `pytest` output is read as strictly as `unittest` and TAP output already are.

## Non-goals and anti-goals

- **No setup code at install** (option B was rejected). A package that must be compiled or that downloads something in an install script says "could not install" and the tests are "could not run". Making more projects work by running install scripts is a different, later decision and would need its own design.
- **No private registry, URL, git, path or editable dependency, and none of a project's own pip or npm settings** (`--index-url`, `.npmrc`, `pip.conf`). A name that exists only on a private index would otherwise resolve to a public package of the same name (dependency confusion). Such a project says why it cannot be installed.
- **"Installed" never means "safe".** A registry package is third-party code. It runs only in the no-network box, but it can read the copy's files while the tests run (the copy holds no file with a secret-looking name, and nothing can leave). The page and the doc say so.
- **The dependency list is the project's own, at the time of the run.** A change that **edits a dependency file** (`requirements*.txt`, `package.json`, a lockfile, `pyproject.toml`, `setup.py`, `setup.cfg`) is not installed: tests after the change are "could not run: the change edits the list of packages, look at it yourself". A model adding a package is exactly what a person should read.
- Not built: `pyproject.toml` `[project] dependencies` (requirements files first; it is the next small step), yarn or pnpm lockfiles, npm workspaces, poetry/uv/pipenv, `jest` and `vitest` readers, choosing a single test file, stopping an install, a longer test time limit.
- No installing into the person's folder, ever. No model is asked. Off in the hosted version (like every check).

## Approaches

| # | Approach | What it trades | Picked? |
|---|---|---|---|
| 1 | **A cache folder** under the data folder, one per dependency-list hash, made by a throwaway networked container and mounted read-only into the no-network test box | Reuses the box AU built; a cache is files, so size-limiting, expiring and deleting are plain code; nothing to keep in Docker | **Yes (my call; the owner heard it and agreed to go on)** |
| 2 | **A Docker image per project** (`docker build` with `RUN pip install`) | The roadmap's wording; Docker caches layers. But images pile up, removing one needs `docker rmi` inside WSL, a size limit is hard, and the project's files would be in the build context | No |
| 3 | **Install inside the test run** with the network on | Simplest. But it breaks the one lock every earlier slice kept ("tests have no network") | No, rejected |

The owner chose between **A (prebuilt packages only, no install scripts)** and **B (setup code allowed in a networked container)**: A.

## What runs where

| Step | Runs on | Network | Whose code runs |
|---|---|---|---|
| Read the dependency files | the host, our code | no | none: text is parsed by strict patterns |
| Install Python packages | a container | **yes** | `pip` only. `--only-binary=:all:` means no `setup.py` and no build backend ever runs; a wheel is unpacked, never imported |
| Install Node packages | a container | **yes** | `npm ci --ignore-scripts` only; every tarball's `integrity` hash is checked by npm |
| The tests, before and after | the test box (as in AU) | **no** | the project's and its packages' code |

**The install container** has every flag of the test box (read-only root, `--cap-drop ALL`, `no-new-privileges`, non-root, a process limit, `--ipc none`, no files of the person's other than the dependency files) with exactly three differences: the network is on, one folder is writable (the cache entry being made), and the numbers are larger (memory 1 GB, 300 s, a bigger scratch disk). A test asserts that these are the **only** differences from `docker_run_args`.

**The install tool gets none of the project's configuration** (the lesson of slice AU's Critical finding, where the host's `git` read a project's `config`): `pip` runs with `PIP_CONFIG_FILE=/dev/null`, the default index only and `HOME` on an empty scratch disk; `npm` runs with `--userconfig /dev/null --globalconfig /dev/null --registry https://registry.npmjs.org/`, and the project's `.npmrc` is **never copied** (the staging folder holds only `package.json` and `package-lock.json`).

## The decisions (mine, with reasons)

| Question | Call | Why |
|---|---|---|
| What is read for Python? | `requirements*.txt` in the chosen folder, read by a **strict reader** into normalised lines. Allowed: blank lines, comments, `name[extras] <specifier> ; <marker>`, `-r <file>` (a file inside the folder, no link, at most 3 levels), and an optional `--hash=sha256:<64 hex>` ending a requirement line (pip then enforces hashes for all). **Everything else is refused with its line number and the reason**: any other option starting with `-` (`--index-url`, `--extra-index-url`, `-f`, `-e`, `--trusted-host`, `--pre`), a URL, `@ url`, a path, `git+`. The normalised text, not the file, is what pip gets | A requirements file can carry pip options that change where packages come from; the reader is the one place that decides what is allowed, as the secret-name net and the patch checks are elsewhere. This repository's own files pass (`-r requirements.txt` and pinned `==` lines) |
| What is read for Node? | `package.json` and `package-lock.json` (lockfile version 2 or 3). Refused with the reason: no lockfile, a `workspaces` field, any package whose `resolved` is not `https://registry.npmjs.org/…`, one with no `integrity`, `link: true`, a `file:`, `git`, or `http:` source. The count of packages that **have install scripts** is shown ("12 packages have install scripts that were not run") | A lockfile fixes every version and hash; without one npm would pick the newest today. Saying which scripts were skipped is the honest side of option A |
| Where do packages go? | `<data>/installs/<key>/` with `ready.json` written **last**, atomically. Made in `installs/tmp-<random>/` and renamed; a folder without `ready.json` is an unfinished install and is removed at the next start. Two checks needing the same key wait on one lock (the second finds it ready) | A half-written cache must never be used |
| What is the key? | The first 32 hex characters of SHA-256 over: the kind, the image reference, the install flags (a version number of ours) and the **normalised dependency text** (Python) or the **exact bytes of both files** (Node) | A different list, tool image or flag set is a different folder. Not a hash of file names or dates |
| When is a cache entry old? | `ready.json` holds `installed_at`. A Python list with **any line not pinned by `==`** (or with no hashes) is **floating**: reinstalled after **7 days**, and the page says "installed on <date>, versions were not all pinned". A fully pinned list or a lockfile never expires | A cache must not quietly serve last month's "newest" |
| How big may a cache be? | One entry: **600 MB and 60,000 files**, watched **while it is made** by a thread that measures the folder every 2 seconds and kills the container and removes the entry when a bound is passed (a bind mount has no quota of its own). All entries together: **2 GB**, least recently used removed first, never one used in the last 15 minutes or one an install holds (the GitHub snapshots' rule) | A hostile or huge package must not fill the disk; the same bound-first habit as AU's 50 MB copy |
| How do the tests see the packages? | A **second read-only mount**: Python at `/deps` with `PYTHONPATH=/deps`; Node at `/node_modules` (Node looks in every parent folder, and the MCP image already uses `/node_modules`). `docker_run_args` gets two optional parameters, `extra_mounts` and `env`, and a working folder; with none, its output is exactly what it is today (a test pins this) | The smallest change to the one function that builds the locked command |
| Where do the tests run? | The offer becomes a list of **(folder, command)** pairs: the copy's root and every sub-folder (up to 3 levels) that has its own `requirements*.txt` or `package.json` **and** test files. The person picks one; the tests run with that folder as the working directory (`-w /skill/<folder>`). The API keeps `tests` and adds `folder` and `install` | This repository's tests are in `backend/` with `pythonpath = ["."]`; run from the root they would not even import |
| pytest? | A new test command `python-pytest`: `python -m pytest -p no:cacheprovider --color=no -rfE -o addopts=` (the copy is read-only, so no cache; **the project's own `addopts` are not used** because a flag such as `-n auto` or `--cov` needs a plugin the box may not have, and the output format must be the one the reader knows). **It is offered only if `pytest` is among the installed packages**, else the reason is "pytest is not among the project's packages" (the check does not add packages the project never listed). `check_parse.parse_pytest` reads the short summary (`FAILED path::name - …`, `ERROR path - …`) and the closing line (`2 failed, 5 passed in 0.3s`) with strict patterns, **counted**, names trusted only when they are the whole list, exactly the rules of `parse_unittest` | Python projects mostly use pytest, so without it the slice does not reach "more real projects" |
| How does install fit the check? | It is a new first step, **`packages`**, in the same polled job; the page shows "Installing packages…" while it works. Result: `passed` (installed or taken from the cache, with the date and the package count), or `could not run` with the reason. It is **not** in `FINDING_CHECKS` (an install proves nothing about the change) and it never changes the verdict by itself; when it could not run, the tests are "could not run: the packages could not be installed (reason)" | Verdict codes stay as AU made them |
| Time | The install has its own **300 s** limit and counts toward the **480 s** deadline (no sandbox call starts after it); a check still ends in **about ten minutes at most** (480 + a 120 s test run) | One deadline for the whole check |
| What does the page say before starting? | In the preview (**no network is used to make it**): the folder and the files that would be read, the number of packages, every refusal with its reason, whether a cache entry exists (and its date), and the sentence "Install sends the names and versions of the N packages the project lists to pypi.org (or registry.npmjs.org). No file contents leave. No package's setup code is run. The tests then run with no network." The **tick box is cleared by default** and Start is disabled without it when an install would happen. A cache hit needs no tick: nothing leaves | The runner's "file contents leave the computer" box was the first of its kind; this is the second and says the same way what moves |
| What if the "before" run still cannot import something? | The AU rule stays: the "before" run decides. With install on, the sentence names the likely reasons (a package only on a private index, one that needs compiling, a package the project forgot to list) | Honest, not a guess presented as fact |
| Storage | **No migration.** The install result is part of the check's `result` JSON. The cache is files | The row already holds a JSON result |
| Who is told | Hosted: off. Another person's run: 404 (unchanged) | The check's routes stay as AU made them |

## What I do not know yet and will find by running it for real (the plan's first task)

Run, in the real container (Docker in WSL, network on for the install step): this repository's `backend/requirements-dev.txt` with `pip install --target`, then `python -m pytest` on a small real test folder with the mount at `/deps`, and `npm ci --ignore-scripts` on a small real lockfile. The things only a real run settles: whether `--target` plus `PYTHONPATH` finds packages with native parts (`tree-sitter`), the scratch size `pip` and `npm` need, whether `pip` leaves console-script files that matter, the exact pytest summary lines with the options above, how long an install takes, and whether the WSL path of a second mount behaves like the first. Anything this changes goes into this design before the plan is built on it.

## How it will be tested

- Offline, with a scripted runner (no Docker, no network): the strict readers (hundreds of refused lines), the key and the cache rules (ready last, wait, expiry, prune, a half-written entry), the bounds (a watcher with a fake clock), the command builders (the **only differences** from the test box are the three named above), the pytest reader, the verdict wiring, the folder offer, the preview's sentences, the page's rules and the tick box.
- Live, **skipped without a Linux Docker or without a network** (the project rule is that tests are offline; these are marked and run on purpose): a real `pip` install of a tiny pinned wheel into a cache and a real pytest run on it; a real `npm ci` of a tiny lockfile; a **forged** one: a requirement whose only distribution is a source package (it must fail with no code run, a marker file proves it) and an npm package whose `postinstall` writes a marker file (the marker must not exist).
- Deliberate breaks of every rule above, in the harness of earlier slices; a break no test notices is a weak test or dead code.
- The browser suite drives the preview, the tick box and the install step (with the install scripted).
- A **real check** through the page's own routes on a small real project with pinned requirements and `pytest` tests.
- **One independent review** at the end, to which I give the code, the rules and the claims, not my conclusions. The review of AU found its Critical in a host-side helper, so this one is told to look at the **host** side of the install (the readers, the staging folder, the cache paths) as hard as at the container.

## Limits I already know (to be said out loud in the doc)

- **Tests over about 120 s say "could not run"** (the test limit is unchanged). This repository's own full backend suite takes about 10 minutes, so it cannot be checked whole; a smaller real project is used for the real run.
- **Packages that need compiling or an install script fail.** That is option A.
- **Python 3.13 and Node 22 only**, whatever the project targets (as in AU).
- **The registry is trusted to serve what its name says.** A hash-pinned list or a lockfile protects against a changed file, not against a bad package.
- **Floating versions** are "as of the install date".
- **A private package** is refused (it has no public index) or, if its name also exists publicly, would be the public one; the page lists every name before the person ticks the box.
