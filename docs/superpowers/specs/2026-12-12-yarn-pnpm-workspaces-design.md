# Design: Yarn 1 and pnpm workspaces in "Check the change" (slice BR)

Date: 2026-12-12. Status: approved by the owner's standing instruction ("Start that which is pending", after slice BQ listed it as the next item); the owner chose not to be asked design questions for this line of work, so the calls below are mine and are listed as such.

## Intent

Slice BP installs a Yarn 1 or pnpm project by turning its lockfile into the `package-lock.json` npm would have written. Slice BQ installs an npm **workspaces** project (one repository, many packages) and gives the test box the sibling packages from the copy that holds the proposed change. A project that uses **Yarn 1 or pnpm workspaces** is refused today in words ("workspaces are read only with a package-lock.json", "describes a workspace ... not supported"). A large share of real monorepos use one of the two, so the check cannot be used on them.

**Success:** a person picks `packages/a` of a Yarn or pnpm workspaces project, ticks Install, and the tests of that package run in the no-network box with every third-party package the whole workspace locked, and the other workspace packages taken from the copy being checked: the same result as for an npm workspaces project.

**Anti-goals:** no second package manager in the container (the one fixed command stays `npm ci --ignore-scripts`); no package's code runs while installing; the box's flags are not loosened; nothing is guessed (an ambiguous project is refused, in words); a refusal never repeats a line of a project's file.

## What the real tools write (measured 2026-12-12: Yarn 1.22.22, pnpm 9.15.9 and 10.12.1, in `node:22-slim`)

A root and three packages, the same as slice BQ's fixture (`@demo/a` needs the sibling `b` and `ms@2.0.0`, `b` needs `ms@2.1.3`, `c` needs `@demo/a` and `is-odd`):

- **Yarn 1** (`"workspaces": ["packages/*"]` in the root `package.json`): `yarn.lock` holds **only registry packages**. The workspace packages themselves and the requests that a sibling satisfied (`b@1.0.0`, `@demo/a@^1.0.0`) are **not in the file at all**. A request for a package that has the name of a workspace is a link when the workspace's version satisfies the range, and a registry request (so, in the file) when it does not.
- **pnpm 9 and 10** (`pnpm-workspace.yaml`: `packages: ["packages/*"]`; the root `package.json` has no `workspaces`): `pnpm-lock.yaml` has one entry under `importers:` per folder (`.`, `packages/a`, ...), each with its own `dependencies`/`devDependencies`/`optionalDependencies` as `{specifier, version}`. A sibling is `specifier: workspace:*` (or `workspace:^`) with `version: link:../b`. The two versions of pnpm wrote **byte-identical** files for this project.
- The npm lockfile that has to come out of both is the one measured in slice BQ: the root entry with `workspaces`, one entry per workspace folder (no address, no hash), one `{"resolved": "<folder>", "link": true}` per workspace name, and a version conflict nested at `packages/b/node_modules/ms`.

## Approaches considered

1. **Put Yarn and pnpm into the container** and let them install workspaces. Rejected for the reason slice BP gave: a second package manager means a second install story, and their install steps are not `--ignore-scripts` by one flag on one fixed command.
2. **Convert each package on its own** (one npm lockfile per workspace folder). Rejected for the reason slice BQ gave: a workspaces project has ONE lock; per-package installs would resolve differently from what the project locked and a sibling would not be found.
3. **Convert the one lockfile into the one npm lockfile with workspaces, then reuse everything slice BQ built (chosen).** Only the readers and the layout change; the install container, its command, the copier, the cache, the mounts and the sandbox are untouched, so everything slice BQ proved about them still holds, and the written file goes through the SAME `_check_lock` an npm workspaces lockfile gets.

## Design (my calls, marked as such where the choice was open)

### Reading the list of workspaces (`deps.read_node`, `workspaces.py`, `lock_pnpm.py`)

- **Where the list is:** with `package-lock.json` or `yarn.lock` it is `workspaces` in the root `package.json` (what npm and Yarn read); with `pnpm-lock.yaml` it is `packages:` in `pnpm-workspace.yaml` (pnpm ignores `workspaces` in `package.json`, so this reader does too). The file is read with its own strict reader (below), the list goes through the **same** `read_patterns` and `expand` as npm's, so every limit of slice BQ applies unchanged (plain names, one trailing `*`, at most 50 entries, 20 packages, links never followed).
- **Yarn's object form** `{"packages": [...]}` is read (it is the form Yarn's own documentation shows); **`nohoist`** is refused in words, because it changes where Yarn puts packages and this reader cannot reproduce it. npm's object form stays refused (my call: slice BQ's wording and tests keep holding for npm; the object form is Yarn's).
- **`pnpm-workspace.yaml`** is hand-written, so its reader is tolerant of what people write and strict about everything it acts on: only the `packages` key is interpreted (a block list, indented or not, quoted or not, a trailing `# comment`, or a one-line `[...]`); the other keys (`catalog`, `overrides`, `onlyBuiltDependencies`, ...) are skipped and never evaluated (what they decide is already in the lockfile, and a `catalog:` specifier is refused by the plain-range rule). Anything it does not understand, a duplicate `packages` key, a missing one (pnpm's default of "every folder" is not guessed) is refused by line number, never by repeating the line.
- **Which project a folder belongs to** (`_owner`) now also looks for `pnpm-workspace.yaml` and for Yarn's object form in an ancestor. The file read is added to `NodeDeps.files`, so a change to it is a change to what is installed (`edits_dependencies` also knows its name).

### A sibling is a link, never a package (`lock_convert`, `lock_yarn`, `lock_pnpm`)

- `Graph` gains `importers`: the workspace packages, each with its folder, its name, its **entry** (its manifest as rebuilt, with every spec plain) and its two lists of requests. A request that is answered by a workspace has an `Edge` whose key is `ws:<folder>`: it is not a registry package and is never written as one.
- **Yarn:** a request `name@range` of any package of the project (root or workspace) is a link when the project has a workspace of that name whose **exact version satisfies the range**, the workspace first, as Yarn 1 does (my call, from the measured behaviour above); otherwise it must be in `yarn.lock`, as before. Whether a version satisfies a range is `conductor/semver.py`, a small reader of node-semver's range grammar that **returns "no" for anything it does not understand** (a tag, a URL, a typo) and is **checked against the real `semver` package of npm on tens of thousands of random pairs**.
- **pnpm:** a request whose locked version is `link:<folder>` is a link to the workspace at that folder (it must be one of the project's workspaces, and its name must be the name asked for). Its specifier in the file must equal the one in `package.json`, as for every other entry. `workspace:*`, `workspace:^`, `workspace:~` and `workspace:<range>` are written for npm as the published forms (`1.0.0`, `^1.0.0`, `~1.0.0`, the range); the alias form (`workspace:other@*`) and the path form (`workspace:../b`) are refused in words. A plain range that pnpm linked anyway (`link-workspace-packages`) must still be satisfied by the workspace's version, or npm would go to the registry for it.
- **The importers must be the workspaces:** the folders under `importers:` are exactly `.` plus the folders the list names; any difference is "out of step", in words that repeat no folder. `dependenciesMeta` (injected packages) in **any** importer is refused as before.

### The layout (`lock_convert.layout`)

Every workspace gets its link at `node_modules/<name>` first (npm links every workspace whether or not anything asks for it) and its own place, a folder of the project, below the top. The queue is the top, then the workspaces in the order of their folders, then everything they pull in: the versions the **project** asked for hold the top, then the versions the workspaces asked for, and a different version a workspace needs is nested **under that workspace** (`packages/b/node_modules/ms`), which is exactly what npm wrote. Walking up from a package under a workspace meets the workspace's own `node_modules`, then the project's, as Node does. A package of the same name as a workspace that something asks for **at another version** is nested under its asker (the link keeps the top); a request that would have to be a link but meets a different package first is refused in words. A package needed for sure by any importer is not marked optional; one reached only through optional dependencies is, as before.

### What is unchanged

The installer, its one fixed script, the cache key and the copier (`--workspaces`), the mounts, the sandbox's two mount-target shapes, the page's sentences (they already say how many workspace packages there are and that the sibling packages come from the copy), and every check of `_check_lock`. A project without workspaces keeps its files, key and entry byte for byte (a test compares them).

## Limits, said out loud (written in the doc)

- `**` and `!` in the list are still refused (npm's and Yarn's globs are measured only for the plain forms; pnpm's `packages` very often use `!`, and that is the commonest reason a pnpm project would still be refused). (Slice BS later added them: see [workspace-globs.md](../../workspace-globs.md).)
- Yarn `nohoist`, pnpm `workspace:` aliases and paths, `catalog:` specifiers, injected workspace packages and a `.npmrc`/`.yarnrc` per package are refused in words, never guessed.
- Everything slice BQ lists: a sibling is reached at `/node_modules/<name>`, a sibling's built `dist/` is absent, at most 20 packages, no nested workspaces.
- A Yarn file cannot say which packages have an install script (nothing runs one anyway) or which are for another system.

## Verification plan

Reader tables for every shape (the real Yarn file, the real pnpm file, hostile versions of each); the semver reader against the real `semver` library; the layout against a Node-style walk on random workspace graphs, and the real npm library's `validateLockfile` on the same graphs; `read_node` on the two real projects (every folder gets the same install; the files list; the written manifests); the end-to-end check through `PackageInstaller` and `run_checks` with a recording runner; a **live** run with the real registry in the real container for each manager (a sibling's change failed before and passed after, the second look from the saved copy); deliberate breaks of every new rule; one independent review; full backend, Linux sweep, web and browser suites.
