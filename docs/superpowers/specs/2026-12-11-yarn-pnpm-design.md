# Design: Yarn 1 and pnpm 9/10 projects in "Check the change" (slice BP)

Date: 2026-12-11. Owner's words: "just dive in with yarn and pnpm first" (workspaces are the next slice).

## Intent and why

"Check the change" installs a project's packages so its tests can run ([install-packages.md](../../install-packages.md)). Until now a Node project needed a `package-lock.json`. Many real
projects are locked by Yarn 1 (`yarn.lock`) or pnpm 9/10 (`pnpm-lock.yaml`) and were refused with "no lockfile". The goal: those projects install and their tests run, **with exactly the
safety the npm path already has**.

## Goals, non-goals, anti-goals

- Goal: Yarn 1 and pnpm lockfile version 9.0 installed through the same container, flags and command as npm (`npm ci --ignore-scripts`).
- Goal: every rule of the npm path (registry only, integrity hash on every package, plain names, no setup code, no `.yarnrc`/`.npmrc` read) holds for the new files, and is checked by the SAME code.
- Non-goal: workspaces (next slice), Yarn 2+ (Berry), pnpm before 9, Bun, git/file/link/URL packages, patched dependencies.
- Anti-goal: a second or third package manager in the install container, or any new way for a project's text to reach a program or a page.

## Constraints

- The lockfile is the project's, so it is hostile: exact shapes only, bounded sizes, refusals that never repeat a line of it.
- No new library (PyYAML is not used: it lets a duplicate key win silently and expands aliases without limit).
- `package-lock.json` always wins, so a project that installed yesterday installs the same today.
- A check is "passed" only if it ran; the page and the result say that the lockfile was converted.

## Approaches

1. **Put Yarn and pnpm into the container.** Rejected: three package managers to keep up to date and to lock down (each reads its own config files, runs its own lifecycle, has its own flags for
   "no scripts, no network config"); every flag would need a live proof, and the cache key and limits would change for npm projects too.
2. **Read the lockfile only for the list of packages and run `npm install name@version` for each.** Rejected: no integrity hash is checked, no tree is pinned, and the result differs run to run.
3. **Read the other lockfile with a strict reader of ours, write the `package-lock.json` npm would have written, and run the existing, unchanged `npm ci --ignore-scripts`.** Chosen: the container and
   its command do not change; the written file goes through `deps._check_lock`, the very checks an npm lockfile gets (defense in depth: a reader that was fooled still cannot reach the install).

## The parts of the how that were decided

- `lock_convert.py`: the model (`Pkg`, `Edge`, `Graph`) and `layout`, which turns a flat list into npm's tree. `npm ci` rebuilds a tree and compares it with the file, so the tree must be one npm finds
  consistent; the proof is a test that walks every written entry up its folders the way Node does.
- `lock_yarn.py`, `lock_pnpm.py`: the strict readers. pnpm's is a small YAML-subset parser of our own.
- `deps.py`: `_choose_lock` (npm's first; yarn and pnpm together with no npm one is refused as unclear), `_converted`, `NodeDeps.manager`.
- `install_assets/copy_tree.js`: Yarn's file does not say which system a package is for, so `npm ci` installs every system's native binaries (389 MB for a small project). The copier, which runs once after
  the install, now leaves out a package whose own `package.json` says it is for another system (`os`, `cpu`, `libc`, npm's meaning of the lists).
- The result and the page say the lockfile was turned into an npm one.

## What is left to the builder

Which sentences to say (they are fixed words), the exact bounds, and the layout's tie-breaking (any consistent tree is correct; the choice is breadth first, the project's own requests first).

## Done when

Real files written by yarn 1.22 and pnpm 9.15 convert and `npm ci` accepts them; the written bytes are the same every time; a real container run installs both and the tests run in the no-network box;
every rule above has a test that fails when the rule is broken on purpose.
