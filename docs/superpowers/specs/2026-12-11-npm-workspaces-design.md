# Design: npm workspaces in "Check the change" (slice BQ)

Date: 2026-12-11. Status: approved by the owner's instruction ("push slice BP and start workspaces"); the owner chose not to be asked design questions for this line of work (see slice BP), so the calls below are mine and are listed as such.

## Intent

"Check the change" installs a Node project's packages so its tests can run ([install-packages.md](../../install-packages.md), [yarn-pnpm.md](../../yarn-pnpm.md)). A project that uses **workspaces** (one repository, many packages: `"workspaces": ["packages/*"]` in the root `package.json`) is refused today: the lockfile check says "describes a project with workspaces ... not supported". Monorepos are common, so the check cannot be used on many real projects.

**Why now / what success looks like:** a person picks `packages/a` as the place the tests start, ticks Install, and the tests of that package run in the no-network box with (1) every third-party package the whole workspace needs, as npm resolved them, and (2) the *other workspace packages* the tests import (`import "b"`), taken from the **copy that holds the proposed change**, so a change to `b` is seen by `a`'s tests.

**Anti-goals:** never run a package's code while installing (still `npm ci --ignore-scripts`); never loosen the box's flags; never say "installed" means "safe"; never guess which package manager a project uses.

## Scope of this slice (my call)

**npm workspaces only** (`package-lock.json` with a root `workspaces` list). Yarn 1 and pnpm workspaces need a second step (the converters of slice BP would have to place workspace packages and their links) and reuse everything built here; they follow as slice BR. A project with workspaces and only a `yarn.lock` or `pnpm-lock.yaml` is refused in words that say so ("workspaces with this lockfile are not read yet; npm workspaces are").

## What npm does (measured with real npm 10.9 in a container, 2026-12-11)

A root `package.json` with `"workspaces": ["packages/*"]` and packages `@demo/a` (needs `b` and `ms@2.0.0`), `b` (needs `ms@2.1.3`), `c`. The real lockfile holds, besides ordinary packages:

- `""`: the root entry, with `"workspaces": ["packages/*"]`;
- `packages/a`, `packages/b`, `packages/c`: one entry per workspace package, **no `resolved` and no `integrity`**, with its own request lists (`name` only when it differs from the folder's name);
- `node_modules/@demo/a`, `node_modules/b`, `node_modules/c`: `{"resolved": "packages/a", "link": true}`, named by the package's NAME;
- a version conflict is nested under the workspace: `packages/b/node_modules/ms`.

`npm ci --ignore-scripts` on a staging folder that holds only the rebuilt manifests (root, each workspace's) and the lockfile installed 7 packages: the hoisted `node_modules`, `packages/b/node_modules/ms`, and three **symbolic links** at `node_modules/{@demo/a,b,c}`.

## The problem, and what was measured

The cache copier writes plain files only and **skips every symbolic link** (the entry lives on the Windows drive, where nothing may change permissions or times, and a link is the one thing a copy must never follow). The test box sees the packages through ONE read-only mount at `/node_modules`. So both the workspace links and the workspaces' own nested `node_modules` are lost.

**Measured in a box built with the real flags** (read-only root, no network, user 65534, the project at `/skill`, the cache at `/node_modules`): a read-only **bind mount of the copy's `packages/b` at `/node_modules/b`** makes `require('b')` from `packages/a` work; it needs an (empty) mount point folder `b` in the cache entry. Node then runs `b` from `/node_modules/b/...`, so `b`'s own nested packages must be found at `/node_modules/b/node_modules`: mounting the cached `packages/b/node_modules` at **both** `/skill/packages/b/node_modules` and `/node_modules/b/node_modules` made `b` use its own `ms 2.1.3` while `a` used the hoisted `ms 2.0.0`, which is exactly what npm's links give. Nested mounts inside read-only mounts work when the mount-point folders already exist.

## Approaches considered

1. **Install every workspace package as its own project** (a lockfile per folder). Rejected: workspaces have ONE lockfile at the root; per-package installs would resolve differently from what the project locked, and sibling packages still would not be found.
2. **A launcher in the box that makes the links in `/tmp` and sets `NODE_PATH`.** Rejected: it puts code of ours between the sandbox and the project's tests, and `NODE_PATH` is ignored by ESM `import` and by Vite's resolver, so the common test runners would not see the links.
3. **One hoisted install, workspace links as bind mounts from the copy (chosen).** Nothing new runs in the box; the box's flags are unchanged; `b` is read from the copy being checked, so a proposed change to `b` is what `a`'s tests import; one install (one cache entry) serves every workspace folder of the project.

## Design

### Reading (`conductor/workspaces.py`, called from `deps.read_node`)

- **Which project a folder belongs to.** A folder with a lockfile of its own is read as before. A folder with none is looked up in its ancestors (nearest first, up to the chosen project root): the first ancestor whose `package.json` has `workspaces` that **match the folder** is the workspace root, and the whole workspace project is read from there. Choosing the root itself ("") reads the same project. So **one cache entry serves every folder**.
- **`workspaces` is read strictly.** A list of at most 50 strings; each a relative path of plain names (the sandbox's folder-name rule), at most 4 levels, optionally ending in `/*`. Refused in words: `**`, a `*` anywhere else, a leading `!`, `..`, absolute paths, `{a,b}`, the object form (`{"packages": ...}` is Yarn's), duplicates after expansion.
- **Expansion** lists a folder with `os.scandir` (links never followed), keeping directories that hold a `package.json`; `node_modules` and hidden folders are never matched. A literal path must hold a `package.json`. At most **20** workspace packages (a test box command line has a size limit on Windows, and every package is a mount; the number is measured, see Limits).
- **Each workspace's `package.json`** is read like the root's (size limit, strict JSON, no link, no hard link), must have a plain **name** that the sandbox can use as a mount target (a single rule, tested both ways), may not have `workspaces` or `overrides`, goes through `_check_requests`, and is **written again** with `_minimal`, so what npm is given is what was checked. Two packages with one name are refused.

### The lockfile (`deps._check_lock`)

With workspaces the lockfile must say exactly what the folders say: the root entry's `workspaces` equals the `package.json`'s, there is a `packages/<path>` entry for every workspace and nothing else outside `node_modules`, and each workspace's `node_modules/<name>` is `{"resolved": "<path>", "link": true}`. Those entries have no address or hash and are not counted as packages. Every other `link`, every other key outside `node_modules`, every non-registry package is refused as before; a key under a workspace (`packages/b/node_modules/ms`) is checked like any other (registry only, integrity hash).

### Installing

A fixed script (a third constant beside the two; no text of the project is part of it): copy the staged skeleton (`/in/`, holding only rebuilt manifests and the lockfile) to the scratch disk, `npm ci --ignore-scripts ...` as before, then **our copier in a mode that copies every top-level `node_modules` it finds**: the root's to `/out/node_modules` (exactly where it goes today) and each workspace's to `/out/ws/<path>/node_modules`. Links are still skipped and counted. After the install the host (Python, plain `mkdir`) adds an empty mount-point folder `node_modules/<name>` for every workspace link. The cache key adds each workspace's path and rebuilt manifest, length-prefixed; **a project without workspaces keeps byte-for-byte the key, script and entry it had**.

### The test box (`conductor/checks.py`, `sandbox/docker.py`)

`InstallResult` carries the workspace plan (names, paths, whether each has cached nested packages). `run_checks` makes empty `node_modules` folders in the copy where a workspace has nested packages (they are mount points; the copy never holds a `node_modules`), then adds read-only mounts: the copy's `<path>` at `/node_modules/<name>`, and for nested packages the cached folder at `/skill/<path>/node_modules` and `/node_modules/<name>/node_modules`. The sandbox's `_clean_target` gains **two narrow, validated shapes** (a package-named folder under `/node_modules`, and `node_modules` under a plain path in `/skill`); everything else is refused as now, and a test generates names to prove a name the reader accepts is a name the sandbox accepts.

### Runners and the page

`jest`/`vitest` are looked for in the root's AND the chosen workspace's lists, and must be the hoisted `node_modules/<name>` (as today: that is where the box starts them from). `InstallPlan` and the install result say how many workspace packages there are; the page says that sibling packages are taken from the copy.

## Limits, said out loud (written in the doc)

- **npm workspaces only.** Yarn and pnpm workspaces: slice BR.
- A sibling package is reached at `/node_modules/<name>`, not at its real folder, so a runner that skips files under `node_modules` (jest's default `transformIgnorePatterns`) will not transform a sibling's TypeScript source; and a sibling loaded both by name and by a relative path is two module instances. Failures of this kind appear in both the before and the after run and the before run decides.
- A workspace package that needs a sibling's **built output** (`dist/`) fails in both runs, because nothing is built.
- At most 20 workspace packages, no nested workspaces, no `**`, no negation. (Slice BS later added `**` and `!`: see [workspace-globs.md](../../workspace-globs.md).)
- Root scripts (`npm test --workspaces`) are never used: the test commands are the fixed ones.

## Verification plan

Reader and validator tables (every refused shape); lockfile checks against real lockfiles written by npm; the copier's new mode run with real `node`; the install staging with a recording runner; the mount list and its command-line length for the largest allowed project (measured); sandbox target rules incl. a generated-name agreement test; a **live** run in the real container with the real registry (a three-package workspace, `node --test`, a sibling import, a nested conflict); deliberate breaks of every new rule; one independent review; full backend, Linux sweep, web and browser suites.
