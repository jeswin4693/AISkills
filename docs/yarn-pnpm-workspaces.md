# Yarn 1 and pnpm workspaces in "Check the change" (slice BR)

A **workspaces** project keeps many packages in one repository. Slice BQ made npm's version of that installable; this slice does the same for **Yarn 1** (`yarn.lock`) and **pnpm 9 and 10**
(`pnpm-lock.yaml`). Before it, such a project was refused in words ("workspaces are read only with a package-lock.json"). Now **Check the change** installs it, and the tests of a workspace package
run in the sandbox with:

1. every third-party package the whole workspace locked, exactly as the project's own lockfile says, and
2. the **other workspace packages**, taken from the **copy that holds the proposed change**, so a change proposed to package `b` is what the tests of package `a` import.

Nothing about the install changed: the container, its flags and its one command (`npm ci --ignore-scripts`) are the ones slices BP and BQ built. This slice only teaches the **readers** and the **layout** to
understand a workspaces project, and then the file they write goes through the **same** `_check_lock` that an npm workspaces lockfile gets.

Design and the measurements behind it: [design](superpowers/specs/2026-12-12-yarn-pnpm-workspaces-design.md). Related: [npm-workspaces.md](npm-workspaces.md) (the install, the cache and the mounts this slice reuses),
[yarn-pnpm.md](yarn-pnpm.md) (the lockfile conversion), [install-packages.md](install-packages.md), [check-the-change.md](check-the-change.md).

## What a person sees

- The same as for npm workspaces: the test list offers the project root and each workspace package folder that has tests; one install serves every folder; one saved copy serves the whole project.
- The page names the package manager: *"The project uses **Yarn** workspaces (3 workspace packages): ..."* (or **pnpm**, or **npm**), chosen from the name of the lockfile.
- A refusal names the file, the folder or the rule, in fixed words. Of what the project wrote, only a folder name or a package name that already passed the strict reader is ever repeated; a line of a file never is.

## Where the list of workspaces is kept

It depends on the package manager, which is chosen by the lockfile (and never guessed: two lockfiles in one folder is refused, as before):

| Lockfile | Where the folders are listed | Notes |
|---|---|---|
| `package-lock.json` | `workspaces` in `package.json`, a list | unchanged (slice BQ) |
| `yarn.lock` | `workspaces` in `package.json`, a list **or** `{"packages": [...]}` | `nohoist` is refused unless it is empty: it changes where Yarn puts packages and that cannot be reproduced |
| `pnpm-lock.yaml` | `packages:` in **`pnpm-workspace.yaml`** | pnpm **ignores** `workspaces` in `package.json`, so this reader does too; with no such file the project has no workspaces |

The list always goes through the same `read_patterns` and `expand` as npm's, so every limit of slice BQ holds: plain folder names, one trailing `*`, at most 50 entries and 20 packages, links never followed.

**A folder picked below a list that cannot be read** (a pnpm `!packages/c`, a Yarn `nohoist`) and that has no lockfile of its own is refused with the list's own reason, after one sentence of context. (The first version read
such a folder as a project of its own and answered "package-lock.json does not exist", which is not what is wrong with the project: the independent review found it.) A folder that has a lockfile of its own is still read on its own.

### `pnpm-workspace.yaml` (`conductor/pnpm_workspace.py`)

The file is written **by hand**, so its reader is tolerant of what people write and strict about what it acts on:

- Only `packages` is interpreted: a block list (indented or not, entries quoted or not, a trailing `# comment`), or a one-line `[...]`.
- Every other key (`catalog`, `overrides`, `onlyBuiltDependencies`, ...) is **skipped, never evaluated**: what it decides is already in the lockfile.
- Refused by **line number** (never by repeating the line): a tab, a control or invisible character, an anchor, an alias, a tag, a block scalar, an escape in a quoted entry, a nested structure, a second `packages`, none at all, an empty list, more than 200 entries, a file over 200,000 bytes.
- No YAML library is used: its loader would read things nothing here wants.

## How a lockfile becomes the npm one

The readers (`lock_yarn.py`, `lock_pnpm.py`) get the project's `package.json` **and** each workspace package's manifest (`Member`: folder, name, exact version, manifest), and return a `Graph` that now
also holds `importers`, the workspace packages with what each asks for. A request that a workspace package answers is an `Edge` whose key is `ws:<folder>`: it is **never** a registry package.

### Yarn 1

`yarn.lock` holds only registry packages. A workspace package, and a request that a sibling satisfied, are **not in the file at all**. So the reader decides what Yarn decided: a request `name@range` is a link when the project has a
workspace of that name whose **exact version satisfies the range** (the workspace first), otherwise it must be in `yarn.lock`. "Satisfies" is `conductor/semver.py`, a small reader of node-semver's range grammar that
**answers "no" to anything it does not understand** (a tag, an address, a typo): a wrong "no" costs a refusal in words, a wrong "yes" would write a lockfile npm does not agree with.

**`resolutions` that name a workspace package are refused.** Real Yarn 1.22.22 applies a resolution BEFORE it links a workspace: with `resolutions: {"is-number": "7.0.0"}`, a workspace called `is-number` at 6.0.0 and a
sibling asking `^6.0.0`, Yarn installed the registry's 7.0.0 and wrote `is-number@7.0.0` in the file (kept as the fixture `yarn1-resolutions-sibling`), where this reader would have linked the workspace. Keys are read by their shape
(`name`, `**/name`, `parent/name`, `@scope/name`, `name@range`) and names are compared whole, so `b` is not found in `is-number`. A resolution for any other package is unchanged: the lockfile already holds its outcome.

### pnpm

`pnpm-lock.yaml` has one entry under `importers:` per folder. A sibling is `specifier: workspace:*` with `version: link:../b`.

- The folders under `importers:` must be **exactly** `.` plus the folders the list names. A link must be the **shortest** relative path pnpm writes, to a workspace of that name.
- The lock's specifier is compared with the manifest the project wrote, as for any entry.
- npm cannot read `workspace:`, so it is **told the plain range** instead: `workspace:*` → the sibling's version, `workspace:^` → `^version`, `workspace:~` → `~version`, `workspace:<range>` → the range (only if the sibling is in it).
  A plain range that pnpm linked anyway must still be satisfied by the sibling, or npm would go to the registry for it.
- Refused in words: an alias (`workspace:other@*`), a path (`workspace:../b`), a range the sibling is not in, `dependenciesMeta` (injected packages), a `workspace:` request that the lock resolved from the registry.

A workspace package **inside the folder of another** (`packages/a` and `packages/a/sub`) is refused for a Yarn or pnpm project: Node finds the outer package's own `node_modules` first from there, the layout puts every workspace
below the top, and real npm refuses the file it would write (found by the review; an npm project's own lockfile is npm's and is not touched by this rule).

### The layout (`lock_convert.layout`)

Every workspace gets its link at `node_modules/<name>` first (npm links every workspace whether or not anything asks for it) and its own place below the top. The versions the **project** asked for hold the top, then the
versions the workspaces asked for, and a different version a workspace needs is nested **under that workspace** (`packages/b/node_modules/ms`), exactly what real npm wrote. A request that must be a link but meets a
different package first is refused in words. What any importer needs for certain is not marked optional.

## What was proven, in what

- Real tools' files, real npm's answer: the fixtures `backend/tests/fixtures/lockfiles/yarn1-workspaces` and `pnpm9-workspaces` were written by **real Yarn 1.22.22 and real pnpm 9.15.9**. The tree this reader makes from each
  equals the tree it makes from the real npm fixture of the same project (after the one difference real npm makes in a folder entry's `name`).
- **The semver reader against npm's own `semver` package (7.x, the host npm's copy):** well-formed pairs, 0 differences; random junk, 0 unsafe "yes"; and, after the review (below), **ranges that are well-formed with one or two mistakes put in**
  (a doubled operator, an `=` beside a hyphen, a stray space): 300,000 pairs in 12 seeds, 0 unsafe "yes". Random junk alone had not been able to find the five shapes the review found, because it almost never makes a valid version follow a doubled operator.
- **400 random workspace projects** (200 Yarn, 200 pnpm: random graphs with aliases, optional and dev edges, version conflicts and sibling requests) were read and the converted project validated by the **real npm
  library's `validateLockfile`**: 400 good, 0 bad; 30 of them also ran a real `npm ci --dry-run --offline`: 0 failed. No project was refused and none crashed.
- **Live** (`SKILLFORGE_LIVE_NETWORK=1`, the real registry, the real Docker sandbox): a real Yarn and a real pnpm workspaces project were installed by the real `npm ci --ignore-scripts`, copied by our copier, and their tests
  run in the box through the page's own `run_checks`: a sibling's change failed before and passed after, and the second look used the saved copy. 5 of 5 live tests passed.

## Checks, in numbers

- **Backend: 8,569 passed / 42 skipped / 0 failed** on Windows in 8 min 18 s on 5 workers (slice BQ ended at 8,023 / 40: about 540 new tests, in 7 new test files and edits to 4 others). **Linux git: 8,492 passed / 119 skipped / 0 failed in 3 min 28 s (the skips are mostly tests that need `node`, which that container lacks)**.
- **Web: 1,009 passed** (47 files) and a clean typecheck. **Browser: 214 of 214** in real Edge (no step was added: no page behaviour changed beyond the sentence that names the package manager).
- **122 deliberate breaks** of the new code and its fixes (a break is a small change that makes the code wrong on purpose; a good test then fails):
  - 95 backend breaks: **81 caught first time**, 14 survived. Of those, 1 was a dead check (deleted: the stricter "shortest link" check made it unreachable) and 13 were weak tests of mine (strengthened, then all caught).
  - 6 page breaks: all caught.
  - 21 breaks of the review's fixes: 14 caught first time, 5 strengthened then caught, **2 equivalent** (explained in code comments).
  - Total: 101 caught first time, 18 after a stronger test, 1 dead check deleted, 2 equivalent changes.

## The independent review

One fresh reviewer (a separate agent that had not seen the work, told to attack it with its own scripts; it changed nothing in the repository) read the whole slice. **No Critical issue, and no way found to make anything run,
read or write outside what is intended.** Seven findings (2 Important, 4 Minor, 1 suspected); I reproduced each before fixing it, and each fix was written test-first (the new test fails on the old code).

| # | Found | Rating | What was wrong | Fixed by |
|---|---|---|---|---|
| 1 | The reasons a list above could not be read | Important | A folder picked below a pnpm `!packages/c` or a Yarn `nohoist` with no lockfile of its own was read as a project of its own, and answered "no lockfile" and "not a plain version range": untrue. | `_owner` now returns the reasons of the **nearest** unreadable list when no readable one names the folder; `read_node` refuses with one sentence of context and those reasons. |
| 2 | `semver.satisfies` said "yes" where npm says "no" | Important | `==1.0.0`, `>==1.0.0`, `<= =1.0.0`, `=1.0.0 - 2.0.0`, `1.0.0 - =2.0.0` (and `> = 0`, found by me while fixing it). The reviewer found no harm (the host npm accepted the converted lockfiles it built from them, and Yarn's own loose parser probably reads them too), so this was hostile input only, but the claim "0 unsafe yes" was untrue. | `_PARTIAL` takes only a `v` before the numbers; the space after an operator is dropped once and not before `= `; a **near-miss fuzz** (a well-formed range with one or two mistakes put in) added to the tests. |
| 3 | A workspace folder inside another's folder | Minor | `packages/a` and `packages/a/sub` were accepted for Yarn and pnpm; the host's real `npm ci --dry-run --offline` refused the lockfile this program wrote for it (the container was not run: fail-safe, nothing wrong is installed). | `_nested` looks at every pair (sorting is not enough: `a-b` sorts between `a` and `a/x`); a fixed-words refusal, for Yarn and pnpm only. |
| 4 | A hostile manifest filled the list of problems | Minor | 20 manifests of 950 KB took 8 s and 278 MB, because every bad request added a problem though a refusal shows ten (npm's own path did the same before this slice: 12.5 s, 260 MB). | `MAX_PROBLEMS = 200`; the scan of a manifest stops when the list is full. |
| 5 | The junk fuzz could not form a doubled operator | Minor | A weak test, which is why #2 was not found earlier. | The near-miss fuzz of #2. |
| 6 | Two comments that were not exact | Minor | A docstring in `lock_yarn.py` and a displaced JSDoc in `taskCheck.ts`. | Reworded and moved back. |
| 7 | Yarn `resolutions` (suspected by the reviewer) | **Important** once shown | I tried it with **real Yarn 1.22.22**: a resolution is applied before a workspace is linked, so a request a sibling satisfies can still get the registry's package. | The project is refused when a resolution names a workspace package (names compared whole, scope-aware); the real files are the fixture `yarn1-resolutions-sibling`. |

What the reviewer checked and found to hold:

- **Hostile input cannot reach the container.** Only `package_json`, the lock and the rewritten workspace manifests are staged; every string goes through the strict name, range or folder readers first. 8,000 mutated Yarn and pnpm
  projects gave no crash that was not a refusal, and 200,000 random inputs to the `pnpm-workspace.yaml` reader gave none.
- **A refusal does not repeat project text.** 323 cases replaced each key and value of every file of both fixtures with `ZZ HOSTILE!`; one answer printed `ZZ`, which is a name that had passed the strict name check.
- **The `pnpm-workspace.yaml` reader is sound:** flow lists, a second `packages`, anchors, tabs and indented documents are refused and not misread; it is stricter than a YAML library, which is the safe direction, and its regular expressions are linear.
- **The layout:** circular workspaces, a package that depends on itself, a workspace named like a registry package, conflicting versions, prerelease siblings and a project of only siblings all gave lockfiles that the host's real
  `npm ci --dry-run --offline` accepted.
- **pnpm:** `workspace_range` for 124 version and spec combinations is always satisfied under npm's semver; only the shortest link path is accepted; the importers must be exactly `.` plus the workspace folders; a `workspace:`
  request the lock resolved from the registry is refused.
- **A project without workspaces is unchanged:** old and new `read_node` on the npm, Yarn 1 and pnpm fixtures gave byte-identical results (the two new fixtures went from refused to read). The cache key code is untouched.
- **Nothing was changed** under `sandbox/`, `install_assets/` or `checks.py`; `install.py` changed only in comments and a docstring. The page names Yarn, pnpm and npm correctly and makes the same claims as for npm.
- **Cost:** `satisfies` took 0.4 ms or less on 200-character hostile ranges and is called only for names that equal a sibling's.

**The fixes were broken on purpose, too** (21 breaks): 14 were caught the first time; 5 survived because my tests were weak (the space before an `=`; which of two unreadable lists wins; a folder name that only *starts* like
another; an npm project's nesting; the size of the bound), and each was caught after a test was added; **2 are equivalent changes** that no test can tell from the original (a list that names a folder never has reasons to give;
`siblings and` only skips work when there are no workspace packages), and both now say so in a comment.


## Limits, plainly

- **`**` and `!` in a list are read since slice BS** ([workspace-globs.md](workspace-globs.md)): each list is read the way the tool that wrote the lockfile read it. Still refused there: `!` in a Yarn 1 project (real Yarn ignores it),
  `**` alone in an npm or Yarn project, and a list whose `!` entry matches the text of an inclusion (npm then drops that inclusion and pnpm does not). The sentence this bullet used to hold, that `**` and `!` are refused, is out of date.
- Refused in words, never guessed: Yarn `nohoist`, pnpm `workspace:` aliases and paths, `catalog:` requests (they are not plain ranges), injected packages (`dependenciesMeta`), and a `.npmrc` or `.yarnrc` per package
  (those files are never read).
- Everything slice BQ lists still holds: a sibling is reached at `/node_modules/<name>` and not at its real folder, a sibling's built `dist/` is absent, at most 20 workspace packages, no nested workspaces.
- A Yarn file cannot say which packages have an install script or are for another system, so the install-script count is not shown and the copier leaves out a package whose own `os`, `cpu` or `libc` cannot be this system.
- The layout is valid, not identical to what npm would write; a circular multi-version graph can be refused as "nested too deeply".
- Yarn 2+, a pnpm lockfile version other than 9.0, patched dependencies and every non-registry source are refused, as in slice BP.
- A change that edits `pnpm-workspace.yaml`, a manifest or a lockfile is not tested after the change: the packages were installed from the old files. (`pnpm-workspace.yaml` is now one of the files that counts.)
- "Installed" never means "safe": the registry is trusted to serve what a name says, as before.
- The semver reader is compared with the `semver` package of the HOST's npm (7.x). The install container's npm and Yarn 1's own bundled semver (5.x, which reads ranges loosely) were not compared; where they differ a "no" costs a refusal in words
  and a "yes" would be a wrong link, so the reader answers "no" to anything it is not sure of, and `^=1.2.3` and `~=1.2.3` (which npm reads) are among the things it does not read.
- A hostile manifest cannot fill the list of problems any more (200 at most, ten shown), but a manifest of 950 KB is still read in full before anything is said about it.
