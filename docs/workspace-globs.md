# `**` and `!` in workspace lists (slice BS)

"Check the change" can now read a project whose list of workspace folders uses `**` (any depth) or `!` (leave a folder out), and it reads each list **the way the tool that wrote the lockfile read it**. Before this slice
those two were refused, and they are what most pnpm projects write.

Design: [2026-12-12-workspace-globs-design.md](superpowers/specs/2026-12-12-workspace-globs-design.md). Evidence scripts: [scripts/workspace-globs/](../scripts/workspace-globs/README.md).

## What it is, in plain words

| Question | Answer |
|---|---|
| **What is it?** | A stricter, smarter reader for the `workspaces` list (`conductor/workspaces.py`: `read_patterns`, `matches`, `expand`). A *workspace list* names the folders of one repository that each hold a package, such as `packages/*`. |
| **Why is it needed?** | Slices BQ and BR read only plain names and one `*`. A real pnpm project often writes `packages/**` ("every package at any depth") and `!**/test/**` ("but not the ones inside test folders"). Such a project was refused, so its tests could not be checked. |
| **How does it work inside?** | Code (no model, nothing from the project runs) turns each entry into names and wildcards. `*` is exactly one folder, `**` is zero or more folders, `!` in front takes folders out. It decides by a small table over the folder names (no recursion), then looks on disk for folders that hold a `package.json`, with every bound counted. The part that matters most: **what each shape means was asked of the real tools first.** |
| **Where is it used?** | `deps.read_node` calls it for every project that has workspaces (npm, Yarn 1 and pnpm), so the Task Plan page's **Check the change** and the model's own `check_change` both get it. No page, route or setting changed. |
| **A simple example** | An ERP monorepo has `apps/web`, `packages/ledger`, `packages/ledger/fixtures` and `packages/tax/rules`, each with a `package.json`. Its `pnpm-workspace.yaml` says `apps/*`, `packages/**` and `!**/fixtures`. The reader picks `apps/web`, `packages/ledger` and `packages/tax/rules` (the second `**` reaches `rules`, two levels down) and leaves the fixtures package out; the lockfile pnpm wrote has no project for it either, so the two agree. If the list said something npm and pnpm read differently, the project is refused in words instead. |

## What a person sees

Nothing new on the page. A project that used to say "an entry is not a plain folder" for `**` or `!` is now installed and checked. A list that the tools disagree about is refused with a sentence that says what to write instead.

## What the real tools said

The first step was an experiment, not code: the same tree and the same lists were given to **npm 10.9.9** (`@npmcli/map-workspaces`, the library `npm` itself calls), **Yarn 1.22.22** (`yarn workspaces info`) and
**pnpm 9.15.9** (`pnpm ls -r`) in `node:22-slim`. First a small set of lists made by hand and read by eye; then 819 lists, saved as data.

They **agree** on `*`, `**` (zero or more, so `a/**` includes `a` itself), `!` (takes out the folders it matches), hidden folders and `node_modules` (never matched), and trailing slashes and `./` (no effect). Of the **563 lists
with no `**` alone, npm and pnpm gave the same folders for all but 2** (the fourth row below), and **Yarn, asked about every list with no `!`, never differed from npm**.

They **disagree** in five places. Each is a refusal or a rewrite, with a test:

| What the tools do | npm | Yarn 1 | pnpm | This program |
|---|---|---|---|---|
| A positive entry **after** a `!` entry | puts the folder back | | does not | refused: every `!` entry last |
| A `!` entry at all | applies it | **ignores it** | applies it | refused for Yarn |
| `**` **alone** | lists the project's own folder for *some* lists (6 of 57 in the data) and not for others | always | never | refused for npm and Yarn; for pnpm read as `*/**` (every folder below the project's own), and that is the list npm is given |
| A `!` entry whose pattern, read as a glob, **matches the text** of an inclusion | **deletes that inclusion altogether** (found by reading npm's source: `minimatch.match(patterns, negated)`) | | only takes the folders out | refused |
| `bower_components` | matched | matched | never | never matched, refused as a literal name |

The fourth row is the surprise: `["packages/**", "!packages/*"]` is **no entry at all** for npm (it picks nothing) and "every folder below the first level" for pnpm. It was found by the replay test failing on five
lists, not by thinking about it.

## What is read (the grammar)

An entry is names (letters, digits, `_`, `.`, `-`, not starting with a dot), `*` or `**` as a whole name (never two `**` side by side), at most four names, with an optional `!` in front; a leading `./` and a trailing `/`
are dropped. Refused as before: `{a,b}`, `?`, `[ab]`, a star inside a name (`pack*`), `..`, absolute paths. A `!` entry may name `node_modules` or `bower_components` (a star never brings them in, so it takes out
nothing). A list of only `!` entries is refused (nothing is included).

## How it looks on disk

- `**` is tried with no folder and then with each sub-folder; what was tried for a folder and a place in the entry is **remembered**, so many `**` do not multiply the work (a test counts the calls on a 15-deep chain).
- Each folder is listed **once** and counted toward a bound: 5,000 entries for a list, **20,000 when an inclusion has a `**`**; one folder may hold 2,000. Depth at most 20 levels. All refused in words, never cut short.
- Links and junctions are never followed, a hidden folder, `node_modules` and `bower_components` are never entered, a name after a star is checked against the real spelling on disk (Windows finds `Packages/a` for `packages/a`).
- The exclusions are applied **before** the cap of 20 packages, so a list that reaches 25 folders and leaves 6 out is fine.
- A name with no star that is not a real folder with a `package.json` is still refused (a typo is likelier than a wish to name nothing), unless an exclusion names it.

## What the container is given

Unchanged: the container, its flags and its one command (`npm ci --ignore-scripts`). The list npm is given is the list **as read** (`["*/**", "!packages/skip"]` for a pnpm project that wrote `**`), written the same way
into the container's `package.json` and the lockfile's root entry, which npm compares. The converted lockfile goes through the same checks an npm lockfile gets.

## What was proven, in what

| Proof | What it shows |
|---|---|
| **Three real lockfile projects** (`backend/tests/fixtures/lockfiles/{npm,yarn1,pnpm9}-workspaces-globs`): npm 10.9.9, Yarn 1.22.22 and pnpm 9.15.9 each wrote a lockfile for a project with `packages/**` (and `!packages/skip` where the tool can say so) | `read_node` reads all three to the same three folders, including the one **below** the reach of a `*` (`packages/nested/c`); real npm and real pnpm both left `packages/skip` out of their lockfiles, so leaving it out is what they did; the tree made from the Yarn and pnpm files equals the one npm wrote |
| **The golden replay** (`tests/test_workspace_golden.py`, `fixtures/workspace_globs/golden.json`): **819 lists** (693 + 126, 432 with a `!`, 130 with a `**` alone) asked of all three tools | For the **595 lists read for npm, 708 for pnpm and 330 for Yarn**, this program picks the folders the tool picked; every list on which npm and pnpm differ is refused or rewritten; for a pnpm `**` the real npm's answer for the rewritten `*/**` is pnpm's answer for the original |
| **The pair rule against npm's own `minimatch`** (3,566 pairs sampled from 14,400, 1,066 of them "matches") | The rule that decides whether an exclusion deletes an inclusion answers as npm's library does. It first did not: a trailing `**` has to match **at least one** name in minimatch (`a/Foo/**` does not match the text `a/Foo`), 9 pairs showed it |
| **Real npm on what is handed to it** (`validateLockfile` and `npm ci --dry-run --offline` on the seven converted projects: the three real ones, a pnpm `**`, a pnpm `packages/**/*`, a pnpm list with `!**/node_modules/**`, a Yarn object list) | 7 good, 0 bad; a lockfile that wrongly held `packages/skip` would have failed |
| **Reproducibility** | `scripts/workspace-globs/` makes the same 693 and 126 lists and the same 14,400 pairs every time (checked), so a new tool version can be asked again |

## Checks, in numbers

- **Backend: 8,762 passed / 42 skipped / 0 failed** on Windows (9 min 45 s, 5 workers); 8,569 before, so **193 more than before**. The three new files hold 197 (`test_workspace_globs.py`: 155, `test_deps_workspace_globs.py`: 34,
  `test_workspace_golden.py`: 8); the old tests that used `**` and `!` as "an unreadable list" now use a brace set, and a few old cases were dropped or merged. 75 of the first 133 grammar tests failed on the old code; 24 of the 28 project-level tests did.
- **Deliberate breaks: 37**: 34 caught the first time, 2 survivors strengthened and then caught (the text rule looking only at the first inclusion; the walk's memory, which only the number of calls can show), and **1 harmless
  equivalent** (the listing's `is_dir(follow_symlinks=False)` against `is_dir()`: the check right after it, `_real_dir`, refuses links, so no test can tell them apart).
- **Linux git** (a throwaway container, run on the last code-and-test commit): **8,685 passed / 119 skipped / 0 failed** in 3 min 55 s. The skip count is the same 119 as slice BR's Linux run; the reasons were not listed again here.
- **Web and browser suites were not run**: no page, route or setting changed, and a search showed the frontend does not depend on the refusal wording.

## Limits, plainly

- **Only what was measured:** npm 10.9.9, Yarn 1.22.22 and pnpm 9.15.9, on one tree of 23 package folders. A tool that changes its answer later is noticed only when the data is made again (the scripts exist for it).
- **The text rule is cautious.** It refuses every list in which an exclusion matches an inclusion's text. Of the 111 such lists in the data the tools gave different folders for only 2; for the other 109 they agreed. A finer rule
  (refuse only when the exclusion does not cover the whole entry) is possible and **not built**.
- **`!` is refused for Yarn 1**, because real Yarn ignores it: a Yarn project that uses one is not installed.
- **`**` alone is refused for npm and Yarn projects** (write `*/**`, the same folders without the project's own).
- **Links are never followed**, so a list that reaches a package through a link picks fewer folders than the tool did; the lockfile checks then refuse the project, which is safe but gives a less exact reason.
- Still refused: braces, `?`, `[]`, a star inside a name, more than four names in an entry, more than 50 entries, more than 20 packages, a list in a file other than `package.json` and `pnpm-workspace.yaml`, Yarn `nohoist`,
  Yarn 2+, other pnpm lockfile versions, and everything slice BQ and BR list.
- No independent review of this slice: it adds a reader and a proof against the real tools, no new surface, and the one thing a reviewer could add (a fresh look at the table of disagreements) is what the replay already does.
