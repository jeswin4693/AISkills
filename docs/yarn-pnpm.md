# Yarn and pnpm projects in "Check the change" (slice BP)

"Check the change" can install a project's packages so its tests can run ([install-packages.md](install-packages.md)). Until this slice that worked for npm only: a Node project needed a
`package.json` **and a `package-lock.json`**. A project locked by **Yarn 1** (`yarn.lock`) or **pnpm 9 or 10** (`pnpm-lock.yaml`) was refused. Now it is installed too.

**The one idea:** the install container, its flags and the single command it runs (`npm ci --ignore-scripts`) did **not change**. Our own code reads the other lockfile and writes the
`package-lock.json` npm would have written, and that file then goes through the **same checks as an npm lockfile**. No second package manager is put in the container.

## What a lockfile is, and why this is not a copy job

A **lockfile** records the exact version of every package a project uses, with a hash of each, so an install gives the same result every time. Think of the ERP parallel: a lockfile is the
bill of materials of a release. Three tools write three different ones:

| Tool | File | Says which version | Says where it sits on disk | Says which system a package is for |
|---|---|---|---|---|
| npm | `package-lock.json` | yes | **yes** (a tree of `node_modules` folders) | yes (`os`, `cpu`) |
| Yarn 1 | `yarn.lock` | yes | no (a flat list) | **no** |
| pnpm 9/10 | `pnpm-lock.yaml` | yes | no (a flat list; pnpm uses links) | yes |

`npm ci` rebuilds a tree from its lockfile and compares it with the file; if they disagree it stops. So the converter has to **lay the flat list out as a tree that npm finds consistent**:
every package, walking up the folders the way Node does, finds each package it asked for at the version it was given. That is `lock_convert.layout`.

## How it works

```
package.json + yarn.lock / pnpm-lock.yaml
        │  deps.read_node chooses the lockfile (npm's first, so no project that worked before changes)
        ▼
lock_yarn.read_yarn / lock_pnpm.read_pnpm     strict readers: hostile input, exact shapes only
        ▼  Graph: which package, version, address, hash; what each one asks for
lock_convert.layout                            places every package in a node_modules tree
        ▼  the "packages" object of an npm lockfile
deps._check_lock                               THE SAME checks an npm lockfile gets (registry only, integrity hash, plain names...)
        ▼
npm ci --ignore-scripts   (unchanged)          then the copier writes the tree into the read-only cache
```

### The strict readers

The file is the project's, so nothing in it is trusted ([lock_yarn.py](../backend/skillforge/conductor/lock_yarn.py), [lock_pnpm.py](../backend/skillforge/conductor/lock_pnpm.py)):

- Only the exact line shapes the tool writes are accepted; any other line is refused **by its number**. A refusal is made of our own fixed words, numbers, and at most a package name that
  already passed the strict name pattern; it never repeats a line, a range or any free text of the file, so a hostile file cannot put escape codes or a lookalike sentence on the page.
  (The review found one that did, the "listed twice" sentence repeated the range; it is fixed and a test pins it.)
- A leading byte-order mark (some editors on Windows add one) is read as npm reads it; one anywhere else is a bad line.
- Every token goes through the same strict patterns an npm lockfile's go through (`lock_convert.PACKAGE_NAME`, `PLAIN_RANGE`, `INTEGRITY`, `EXACT_VERSION`).
- A package must be a plain **registry package with an integrity hash**. Git, file, link, URL and workspace packages are refused, and so is any host but npm's (Yarn's old mirror
  `registry.yarnpkg.com` is accepted and written as `registry.npmjs.org`: the address is made from the name and version, the integrity pins the bytes).
- The address must be the registry's **standard one for that name and version** (`name/-/name-version.tgz`).
- pnpm's file is read by a small YAML-subset parser of our own, not by PyYAML: PyYAML silently lets a duplicate key win and expands anchors and aliases without limit. Ours refuses
  anchors, aliases, tags, block scalars, tabs, odd indentation and duplicate keys, and never decodes a quoted string.
- Digits are ASCII only (`[0-9]`, not Python's `\d`, which also matches Arabic-Indic or full-width digits that npm would not read as a version), and a range that names a tarball
  (`.tgz`, `.tar`, `.tar.gz`, in any case) is not a plain range, because npm reads such a name as a local file.
- pnpm's snapshot keys carry the peers pnpm resolved in brackets, `name@1.0.0(react@18.2.0)(react-dom@18.2.0)`. The brackets are matched in one pass that counts depth, never by a
  regular expression that repeats a group (the review found that form took 7 seconds for 26 groups and never finished for 60: a hostile key could have frozen the preview).
- Bounds: 12,000,000 bytes (the lockfile limit), 1,000,000 lines, 2,000 characters per Yarn line (4,000 for pnpm), 20,000 packages, 12 levels of nesting.
- An **empty** `yarn.lock` or `pnpm-lock.yaml` is refused in words like any other file that holds no packages (the review found it ended in an unexpected error instead).

### The layout

Packages are placed breadth first, the project's own first, so the versions the project asked for hold the top of the tree. A package goes to the top unless a **different** package of the same
name is already on the way up from the one that asks for it; then it gets a folder of its own beside the asker. This is the simple form of what npm does, and it is **proved** the way that matters:
a test walks every written entry up its folders the way Node does and checks it finds what it asked for (on a random graph with 98 places, 84 of them nested, and on the real files).
`layout` stops at 20,000 places and at a path longer than 300 characters (the lockfile checks refuse a longer one) and says so in its own words.

**The size of what is written is bounded too.** The number of places does not bound the file: a package that clashes with the top is copied under every package that asks for it, and each copy
lists everything the package needs. The review built a 1.9 MB `yarn.lock` that would have written a 104 MB lockfile. So the size is **estimated from the lists before any entry is written**
(each place: its lists, its path and about 300 bytes for the version, address, hash and keys) and refused above 12,000,000 bytes, which is the size of the largest npm lockfile the later checks
accept (`deps.LOCK_MAX`; a test pins that the two are one number). Each package's two sorted lists are made once and copied, so the work is bounded as well.

A package reached **only through optional dependencies** is marked `optional: true`, so a native binary that cannot be installed on this machine does not end the install.

### Packages for another system

Yarn's file does not say which system a package is for, so a lockfile made from it cannot either, and `npm ci` installed the native binaries of **every** system: for a small project with jest
and vitest that was **26 copies of esbuild and the rollup binaries, 389 MB**, against a cache limit of 600 MB. pnpm's file does carry `os`, `cpu` and `libc`, and those are kept (the same project
from pnpm: 64 MB).

So the **copier** (`install_assets/copy_tree.js`, which runs once after the install and decides what the tests are given) reads each package's own `package.json` and leaves out a package whose
`os`, `cpu` or `libc` (npm's own meaning of the lists: a name matches, `!name` blocks, `any` allows) cannot be this system. Only the root of a package is judged, never a folder inside it, and a
`package.json` that cannot be read or is large never leaves a package out. When something was left out a line says how many (`NOT FOR THIS SYSTEM n`). This also applies to npm projects, where it
changes nothing (npm had already skipped those).

### Circles with several versions (slice BU)

**What was refused.** When packages need each other in a circle and several versions of one package exist, the layout could end with "nested too deeply" although a valid tree of folders
exists. The cause is a **sibling shadow**: packages in one `node_modules` folder see each other, and the first rule always puts a clashing copy directly under the package that asks for it.
In a circle that puts the copy beside a *different* version of something it needs, which hides it, so the copy needs a nested copy of its own, and every trip round the circle is one more
folder level, until the path passes 300 characters. The smallest case has six packages (`a`, `b` and `d`, two versions each); it lays out in 7 places.

**What is done now.** `layout` runs the first rule first and unchanged, so a project that lays out today gets **the same lockfile, byte for byte** (a seeded sweep compares both ways). Only
when the first rule ends with the path-length refusal, `layout` tries once more with a second rule (`shadow_aware`): a clashing copy goes in the **lowest folder on the asker's way up** where
(1) nothing already placed at or below that folder asked for a *different* version of that name, and (2) nothing between that folder and the top hides a package the copy itself asks for. If no
folder is safe, the asker's own folder is used, as before.

- **The second try is bounded.** It has a step budget of 1,000,000 (every kind of step is counted, and a test pins the exact count). The review found that without a budget a hostile
  lockfile made it use 143 MB and 3 seconds at 1,000 packages. Now the same graph takes about 0.3 seconds and 3 MB.
- **If the second try fails for any reason, the person is told the first refusal**, in its own words, never a sentence of the second try (the review found it could answer with an untrue
  "asks for the workspace package, but a package of that name from the registry is in the way").
- The other refusals (more than 20,000 places, more than 12,000,000 bytes, a workspace in the way) never start a second try.

**Measured** on seeded random circular graphs (every tree written was walked by an independent checker the way Node walks it: **0 invalid trees**):

| Graphs | Refused by the first rule | Refused now |
|---|---|---|
| 5 names x 2 versions, 400 graphs | 9 | 4 |
| 6 x 3, 300 graphs | 72 | 55 |
| 5 x 3, 400 graphs | 31 | 22 |
| 8 x 3 (4 roots), 300 graphs | 30 | 14 |

**What is still refused.** A package that asks for another version of **its own name** (`b@1` needs `b@2` and `b@2` needs `b@1`) cannot be laid out by any tree of folders; it was 55 of the
59 refusals in the first random run. The rest are graphs the one second rule does not reach (nobody checked which of them have a tree). Random graphs are not real lockfiles, and **no real
lockfile has been seen failing**, so the real frequency is not known. [Design](superpowers/specs/2026-12-14-circular-layout-design.md).

## What is checked, and what is not said

- Yarn **2 and later** (Berry) is refused in words: its checksum is of Yarn's own archive, not an npm integrity hash, so no npm lockfile can be made from it.
- pnpm lockfile versions other than **9.0** are refused in words.
- Both `yarn.lock` and `pnpm-lock.yaml` with no `package-lock.json` is refused as unclear which one the project uses. **`package-lock.json` always wins**, so a project that installed before this slice installs exactly the same.
- A lockfile out of step with `package.json` is refused and says to run the package manager's install again.
- The result and the page say the lockfile was **turned into an npm one**, and, for Yarn, that its file cannot say which packages have an install script or which systems a package is for.
- A pass is still evidence, not proof, and "installed" never means "safe": the registry is trusted, and nothing of any package runs (`--ignore-scripts`).

## Limits, said out loud

- **Yarn 1 and pnpm 9/10 only.** Yarn 2+, pnpm 5-8 and Bun are not read.
- **Workspaces** (`workspaces` in `package.json`, more than one importer in `pnpm-lock.yaml`) are read since slice BR, [yarn-pnpm-workspaces.md](yarn-pnpm-workspaces.md) (npm's own since slice BQ, [npm-workspaces.md](npm-workspaces.md)); without that, a `workspaces` list beside a `yarn.lock` or `pnpm-lock.yaml` was refused.
- **Patched dependencies** (pnpm), **`dependenciesMeta`/injected packages**, packages with a non-registry `resolution`, and git/file/link/URL dependencies are refused.
- **`resolutions` (Yarn) and `overrides` (pnpm)**: the lockfile already holds their outcome and is used as it is. But Yarn can rewrite a request so a key is not found; then the project is refused with a
  hint about `resolutions`.
- A pnpm project whose own `package.json` has `peerDependencies` that pnpm added to the importer's list is refused as out of step (rare, and not a library of this kind).
- **Yarn: install scripts are not counted** (the file does not say), and every system's native packages are downloaded and then left out of the saved copy, so the first install is larger and slower than npm's.
- The layout is **valid, not identical to npm's**: where two versions clash, npm may hoist a different one to the top. Every package still finds the right version (that is the tested property).
- `peerDependencies` are not written into the entries (Yarn's file has none; pnpm's snapshots already list the peers it resolved as ordinary dependencies).
- **Some graphs where packages need each other in a circle AND several versions of the same package exist are still refused as "nested too deeply"** (slice BU lays out many of them, see
  "Circles with several versions" above). What stays refused: packages that ask for another version of their own name (no folder tree can hold them) and graphs the second rule does not
  reach (4 of 400 small and 55 of 300 dense random graphs). The refusal is safe: the project is told in words that the packages are nested too deeply, and nothing is installed. No real
  lockfile has been seen failing; the real frequency is not known.
- **A pnpm `deprecated:` message that pnpm writes over several lines (a `|-` block) is refused by its line number**, because the block scalar is one of the things the strict parser does not accept.
  This is believed but was not seen in a real file; the real pnpm 9.15.9 file in the fixtures writes `deprecated` on one line.
- **Two proofs about the copier need a real Linux**: that a package for the other `libc` is left out (the unit test skips on Windows, as npm judges `libc` only on Linux) and that a
  `package.json` that is a link is never followed (the Windows account here cannot create file symlinks). Both are proved **only** by the live test
  `test_the_real_copier_in_the_real_node_box_...` in `test_install_live.py`, which runs the real copier in the real Docker node box (it needs Docker and `SKILLFORGE_LIVE_NETWORK=1`).
  **The Linux sweep does not prove them**: its container has no node, so every copier test skips there (the sweep found that the copier test file used to crash instead of skip; fixed).

## Tests and real runs

Files: `test_lock_convert.py` (the layout), `test_lock_yarn.py`, `test_lock_pnpm.py` (readers; real fixtures in `tests/fixtures/lockfiles/`, written by
real yarn 1.22.22 and pnpm 9.15.9 in a container), `test_deps_lockfiles.py` (`read_node`), `test_install_platform.py` (the copier, run with the real `node`), more in `test_install.py`,
and live tests in `test_install_live.py` (real container, real registry, real no-network test box; `SKILLFORGE_LIVE_NETWORK=1`).

## Numbers

- **Real files and the real npm.** The fixtures are lockfiles written by real yarn 1.22.22 and real pnpm 9.15.9 in a container. A real, rich `yarn.lock` was turned into a 374-place npm lockfile and
  the real `npm ci --ignore-scripts` exited 0 on it, with and without the copier's platform filter. The live tests (real Docker, real registry, real no-network test box) for a Yarn and a pnpm
  project passed.
- **Tests:** backend **7,721 passed / 38 skipped / 0 failed** on Windows in 7 min 50 s on 6 workers (the run before this slice was 7,336 passed / 35 skipped: about 385 new tests); web **1,007** and a
  clean typecheck; **Linux git 2.47.3: 7,661 passed / 98 skipped / 0 failed in 3 min 28 s**. The first Linux run showed 6 collection errors, which were a defect in my own test file
  (it asked `node` which system this is while being imported, before its skip marker could apply, so a machine without node crashed instead of skipping); shown first with node off the PATH, fixed, run again. The browser suite was **not re-run**: no route, migration or page behaviour changed, the one page change is a sentence about a converted lockfile that no browser step touches.
- **Deliberate breaks, 222 in three rounds.** Round one, 193 breaks of the readers, the layout, the lockfile choice, the installer and the copier: 141 caught the first time, **52 survived**; 48 of
  those were closed with new tests (tables of every refused YAML shape, field and name limits, an ordering test, a real-container copier test) and 4 were checks that another rule already made
  dead (the same input refused with the same words first), which were **deleted**. Round two ran the 189 that remain: **189 of 189 caught**. Eight breaks of the page's sentence: 8 of 8 caught (two
  only after assertions were added). Round three, 21 breaks of the review's fixes: 19 caught first time, 1 survived (the size estimate ignored optional dependencies: closed with a test, then caught)
  and 1 is an equivalent change (whitespace inside a regular expression).
- **One independent review** by a fresh reviewer, who edited nothing: **0 Critical, 3 Important, 6 Minor**. Important: a regular expression backtracked exponentially on a hostile pnpm key (I1, reachable
  from the preview, so it could have frozen the API), the layout's output size was not bounded (I2), an empty lockfile ended in an unexpected error (I3). Minor: the "listed twice" sentence repeated file text
  (M1), `\d` matched non-ASCII digits (M2), a `.tgz` range was accepted as a plain range (M3), cyclic multi-version graphs are falsely refused (M4), a leading byte-order mark was refused (M5), and the
  docs overstated (M6). All were fixed test-first except **M4, which is written above as a limit**. The reviewer's attacks that **failed** are worth saying too: 255 random Yarn graphs and 600 random pnpm
  graphs were laid out and **validated by the real npm library** (`validateLockfile`) with no disagreement, about 9,000 mutated inputs produced no crash except I3, every non-registry source was
  refused, and the copier was right on 6 hand-made directories.
