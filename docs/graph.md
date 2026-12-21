# Understand: the repository graph

`skillforge graph ...` reads a repository and remembers its functions, classes, imports and calls as a graph.
**No AI is involved in building it.** Parsers and git do the work, so every answer can be checked, and
building costs nothing and needs no key. The design follows the author's own Repository Intelligence
Assistant (RIA): evidence only, honest confidence labels, an incremental cache. This version adds what RIA
does not have: function-level call edges from real parsers.

## What goes into the graph

| Thing | Source |
|---|---|
| Files, functions, methods, classes | Python: the standard `ast` module. Everything else: tree-sitter, in 45 languages at three honest levels (full, standard, basic). See [languages.md](languages.md). |
| Imports, resolved to repository files | per-language rules (Python relative and absolute, TS relative, `index`, `.js` to `.ts`, path aliases such as `@/` read from the nearest `tsconfig.json` or `jsconfig.json` (see "TypeScript path aliases" below), re-exports, `export *`) |
| Calls, resolved to the function they reach | scope, imports, `self` / `this`, `super`, inheritance, namespaces |
| Git history | churn per file, files that change together (co-change) |
| Body structure hash per function | used to find duplicates (names and literal values are ignored) |

## How sure is each link

- **resolved**: proven by scope or imports.
- **guess**: only a unique *class method* name matched. Always shown as `[guess]` and never counted toward
  the risk score or test coverage.
- **ambiguous / external / unresolved**: counted but never turned into an edge. Calls on unknown receivers
  with built-in names (`get`, `push`, `join`, ...) are never matched by name.

## Memory

Parsed files are cached by size and modification time under the per-user data folder
(`%LOCALAPPDATA%\skillforge`, `~/Library/Application Support/skillforge`, or `$XDG_DATA_HOME/skillforge`;
override with `SKILLFORGE_DATA_DIR`). Nothing is ever written into the repository being analysed. A repeat
run re-parses only changed files (2,077 files / 250k lines: 2.6 s from scratch, 0.8 s cached).

## Commands

Run from `backend/`. Add `--json` for machine-readable output, `--no-cache`, `--no-history`, `--focus <dir>`.

```powershell
python -m skillforge graph stats      <repo>
python -m skillforge graph symbols    <repo> <text>
python -m skillforge graph callers    <repo> <function> [--depth 2]
python -m skillforge graph callees    <repo> <function> [--depth 2]
python -m skillforge graph impact     <repo> <file-or-function> [--depth 3]
python -m skillforge graph path       <repo> <from> <to>
python -m skillforge graph hotspots   <repo>
python -m skillforge graph duplicates <repo> [--min-size 30] [--min-lines 3]
python -m skillforge graph dead       <repo>
```

A function can be named `name`, `Class.method` or `file::name`. An ambiguous name lists the candidates.

### "Unresolved relative imports" in `graph stats`

An import that starts with `./` or `../` and matches no file in the repository counts as unresolved. A stylesheet, a JSON file or an image
counts too, because the graph only knows code files: `import "./globals.css"` is unresolved even though the file exists.
In Python a relative import is written with dots and no slash, so the example reads `pkg/a.py: .missing` (from `from .missing import y`), `pkg/b.py: ..pkg` or, for
a `from . import x` where nothing named `x` was found, just `pkg/c.py: .`.
`graph stats` names the first three (slice CJ), sorted by file and then by import, and says how many more there are:

```
Unresolved relative imports: 4 (a.ts: ./nope-a; b.ts: ./nope-b; c.ts: ./nope-c; and 1 more).
```

With none it says `Unresolved relative imports: 0.`, with no brackets. `--json` has the same three in `unresolved_examples`
(`"<file>: <import>"`); `unresolved_imports` is still the full total. The graph's rule for "unresolved" did not change: a whole-repository run on
2026-12-17 had exactly one, `frontend/src/app/layout.tsx` importing `./globals.css`, which is a stylesheet and not a gap in the code.

**With `--focus` (slice CO, found by the fifth end-to-end walk).** A focused read parses only the files inside the folder, so a relative import that leaves the folder
(`from ..results import x` inside `validate/`) matches no file only because that file was never read. Before slice CO such an import was counted as unresolved: the focused
run on `backend/skillforge/validate` said 7 while the whole repository has 1, and `suggest --focus` then offered a "fix broken relative imports" idea that was false. Now the
code places each gap by its text alone (no disk read: the dots of a Python import count the folders up, a `./` or `../` path is joined to the importing file's folder). A gap
that lies, or may lie, outside the focus folder is not counted, and the graph's notes say how many were left out:
`N relative import(s) point outside the focus folder and were not checked (read the whole repository to know whether they match a file).` A gap that is certainly inside the
folder still counts. A target equal to the focus folder itself is left out too, because a file such as `folder.py` outside it could be the one meant. Without `--focus` nothing changes.

## TypeScript path aliases

`import { x } from "@/lib/api"` is neither a package nor a relative path. The project's own `tsconfig.json` (or `jsconfig.json`) says where
`@/` points, for example `"paths": {"@/*": ["./src/*"]}`. The graph reads it, so these imports become real edges (slice BW, `graph/tsconfig.py`).

- Every `tsconfig.json` and `jsconfig.json` of the repository is found in the same pass that finds the source files. They are **not** narrowed by
  `--focus`: the config that says how `@/` is spelled sits above the folder you focus on. A config inside a skipped folder (`node_modules`, `.next`, `dist`) is not used.
- A file uses the config nearest to it, looking from its own folder up to the repository root. In one folder, `tsconfig.json` wins over `jsconfig.json`.
- Only `compilerOptions.paths` and `compilerOptions.baseUrl` are read. Targets are written against `baseUrl` when there is one, otherwise against the folder of the config.
- The compiler's own rule is followed: an entry without a star that is the spelling itself wins. Otherwise the matching entry with the longest start before the star is
  the only one used, and its targets are tried in order.
- Comments and trailing commas are accepted (a tsconfig may hold them), a byte order mark is skipped, and a target written with backslashes (a file made on Windows) is
  read like one with slashes. A config is only read as data: nothing in it is run.
- A link is `resolved` only when the target is a file the graph holds. When **no entry** of the config matches the spelling, the old guess is still tried: `src/` or the top of the
  folder that was read. A project with no config gets only that guess, as before (`~/` too). When an entry **does** match and no file is there, nothing is linked: the config
  said where it points, so a guess by name would link it to some other project's file.
- Configs are read again on every build. Only parsed files are cached, so a changed config is never stale. The function explorer keeps its graphs in memory
  (`builder/graphcache.py`); there too the config files' names, sizes and times are part of what a kept graph is checked against, so an added or edited config makes it read afresh.
- A config that cannot be used (over 1 MB, not JSON, not an object, never closes a string or a comment, nested thousands deep) adds no aliases, and a line in the graph's notes names it.
  Such a file cannot hang or stop the run: a string or comment that is never closed is read to the end of the text once (the review of slice BW measured 33 s for 40 KB before this).

**Not read:**

- `extends` is not followed. A config without `paths` uses the nearest config above it that sets `paths` (the usual case, a nested config that extends its parent);
  a nested config that deliberately sets none would be read wrongly.
- Only files named exactly `tsconfig.json` and `jsconfig.json`. `tsconfig.app.json`, and a root config that only lists `references` (the Vite layout), are not read, so
  such a project keeps the old guess.
- Aliases written only for a bundler (`vite.config`, webpack, Babel) are not read. `rootDirs`, `moduleSuffixes` and package `exports` are not read either.
- A config with only `baseUrl` (no `paths`, the old create-react-app layout) sets no alias, so `import "lib/api"` written against it is not linked.
- **A repository given by a link** (the GitHub download in the web UI): the unpacker keeps source files and documents only, so `tsconfig.json` is left out and no alias is applied.
  Clone it and give the folder instead. (Found by the review of slice BW; keeping the config files in the unpacker is a change to a strict, counted list and is not done yet.)
- If `tsconfig.json` is broken or sets no `paths` and a `jsconfig.json` beside it does, the jsconfig is used; the compiler would not. The note names the broken file.
- Small differences from the compiler, found by comparing on about 13,000 random configs (1,900 resolvable; the main rules agreed in all of them): a target that ends `.ts` is
  not matched to a file that is `.tsx`; an entry without a star whose target holds a star has it filled in with nothing, where the compiler keeps the star as it is; `@/` alone
  matches `@/*` with an empty star.
- A config with thousands of entries makes every import slower (30,000 entries cost about 3 ms per import). Real configs have a few dozen.

**Measured (2026-12-14, on this repository's own web app):** read from the repository root with `--focus frontend/src`, the import edges went from 237 to 575, the same as
reading `frontend/` directly, and the resolved call edges made by the files under `src/` from 1,095 to 1,774, also the same as reading `frontend/` directly (the other 220 in
that read come from the e2e scripts outside `src/`, which a focus leaves out).

## Known limits (stated, not hidden)

- Static analysis cannot see dynamic calls, reflection, or code generated at run time.
- A method call on a variable whose type is unknown (`thing.run()`) is only a guess, and is dropped when
  several classes share the method name. Using type annotations to resolve these is planned.
- Duplicate detection finds structural clones (same structure, different names or values). Near-duplicates
  with a few changed lines are not found yet.
- "Dead code" results are candidates: public APIs, framework entry points and dynamic use are invisible.
- How deeply a language is understood depends on its level (full, standard, basic; see
  [languages.md](languages.md)). File types that are not programming languages are skipped, not guessed.
- Some folders are never read: dependencies, caches and build output (`node_modules`, `.venv`, `dist`, `build`, `out`,
  `target`, `vendor`, ...). A folder named `build`, `dist` or `out` **is** read when it is a Python package (it has an
  `__init__.py` directly inside): this project's own `skillforge/build/` is one, and it was invisible until this was
  found by trying the plan on this repository. Build output in any other layout that happens to look like source is still
  skipped, and a project that keeps real source in a folder with another name on the list (say a Go package called
  `vendor`) is not read there.
- Monorepo workspace packages are not resolved. What is left of the TypeScript path aliases is listed under "TypeScript path aliases" above.
- A source file over 1,000,000 bytes is not read (generated bundles and data dumps are usually this big), so its functions and imports are not in the graph. Since slice BX the
  graph's notes say so: they name up to five such files and count the rest. A big file outside the `--focus` folder, inside a skipped folder, or in no language we know is not named.
- Co-change needs git, and ignores commits that touch more than 40 files.
- Git history is limited twice, and each limit says so in the graph's notes **only when it really cut something** (slice BX): only the newest 1,500 commits are read (the reader asks git
  for one more, and seeing it is the proof that older history exists; that extra commit is not counted), and only the strongest 4,000 pairs of files that changed together are kept. A
  repository with exactly 1,500 commits, or exactly 4,000 such pairs, is whole and gets no note. Before this, "no hidden coupling" could mean "none in the newest 1,500 commits".
- A **shallow clone** (`git clone --depth N`) holds only the newest commits, and the graph says so in its notes (found by the review of slice BX: a clone of 4 commits taken at depth 2 gave
  2 commits and no note). It is recognised by git's own `shallow` file, so it is noticed only when the folder you read is the top of the repository (a subfolder, or a worktree whose
  `.git` is a file, gets no note), and the graph never looks above the folder it was given. Commits that touch more than 40 files are left out of co-change with no note (a deliberate
  rule, as said above); a git call that takes over 120 s is reported as "No git history".
- **A repository cannot start a program through the graph's git reads** (slice CD). A repository's own files can name a program that git starts when asked a plain question (a file-system monitor, a clean filter, a hook, a signature program, the same inside a submodule, a lazy fetch from a partial clone's remote, a Git LFS extension command). The two git reads in the graph (the file list, the history) and the two in the evidence (the short commit, "has uncommitted changes") now go through one guarded launcher, `graph/gitenv.py::run_git`, and never write the repository's index. One consequence you can see: a repository that defines a filter (or a Git LFS extension) in its **own** settings always reads as "has uncommitted changes" (the filter cannot be switched off, so the check is not run). The history is read with `--no-renames`, so a renamed file shows as the old name gone and the new name added (the graph only counts files that exist now). The measured routes, what closes each, and the limits: [guarded-git-reads](guarded-git-reads.md).
