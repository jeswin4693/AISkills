# Design: `**` and `!` in workspace lists (slice BS)

Date: 2026-12-12. Status: approved by the owner's standing instruction ("Fill the gaps that need in development phase and work on those"); the owner chose not to be asked design questions for this line of
work, so the calls below are mine, each with its reason.

## Intent

A **workspace list** tells npm, Yarn 1 and pnpm which folders of one repository hold packages (`packages/*`). Slice BQ (npm) and BR (Yarn, pnpm) read only plain names and a single `*`, and refused
everything else. The audit that followed them (the list of gaps in every slice's Limits) put the commonest reason a pnpm project is still refused at the top: **`**` (any depth) and `!` (leave a folder out)**, which
the pnpm documentation itself uses (`packages/**`, `!**/test/**`).

Goal: "Check the change" reads a project whose list uses them, **and reads each list the way the tool that wrote the lockfile read it**. Non-goals: braces, `?`, `[a-z]`, a star inside a name, a list in a file
other than `package.json` / `pnpm-workspace.yaml`, Yarn 2+. Anti-goal: **a list read differently from the way its tool read it**: the lockfile would then be checked against the wrong folders and a package could
be installed or left out silently.

## What was asked of the real tools first (measured, not assumed)

The meaning of `**` and `!` is not written down in one place and the three tools do not share a library, so the first step was an experiment: the same tree of folders and the same lists given to npm 10.9.9
(`@npmcli/map-workspaces`, the library `npm` itself calls), Yarn 1.22.22 (`yarn workspaces info`) and pnpm 9.15.9 (`pnpm ls -r`), in `node:22-slim`. The evidence is kept as data
(`backend/tests/fixtures/workspace_globs/golden.json`, 819 lists) with the scripts that made it (`scripts/workspace-globs/`).

Where the three agree: `*` is exactly one folder, `**` is zero or more folders (so `a/**` is `a` and everything below it), `!` takes out the folders it matches (not the folders below them unless it says so),
a hidden folder and `node_modules` are never matched, a trailing slash and a leading `./` change nothing.

Where they do not (each one found by the experiment, and each one is now a refusal or a rewrite with a test):

| Found | npm | Yarn 1 | pnpm | What this program does |
|---|---|---|---|---|
| a positive entry AFTER a `!` entry | puts the folder back | | does not | refused: every `!` entry must come last |
| a `!` entry | applies it | **ignores it** | applies it | refused for Yarn, in words |
| `**` alone | lists the project's own folder for some lists | always | never (the project is always a project of its own) | refused for npm and Yarn; read as `*/**` for pnpm (the same folders without the project's own), and that is the list npm is given |
| a `!` entry whose pattern, read as a glob, matches the TEXT of an inclusion | deletes that inclusion altogether (`minimatch.match(patterns, negated)`) | | only takes the folders out | refused for everybody |
| `bower_components` | matched | matched | never matched | never matched (like `node_modules`), and refused as a literal name |
| a symbolic link | followed | followed | followed | never followed: this program may pick fewer folders, which the lockfile checks catch |

## Approaches considered

1. **Hand every list to the real tool in the sandbox and read its answer.** Exact by construction, but it would run the project's tool before the project has been read, which breaks the rule that nothing
   from the project runs before its files are validated, and it needs the network.
2. **Translate `**`/`!` into a regular expression and trust it.** Cheap, but the three tools differ (the table above), so one translation is wrong for at least one of them. Rejected.
3. **A small reader of our own with the grammar the tools agree on, refusing in words what they disagree on, proved against the tools' own answers.** Chosen: no new library, nothing from the project runs, and
   the evidence is data a test replays offline.

## Design (my calls)

* **Grammar** (`workspaces._plain`): names, `*`, `**` (never two side by side), at most four names, an optional `!` in front; `./` and a trailing `/` are dropped; braces, `?`, `[]`, a star inside a name, `..` and
  absolute paths stay refused. An exclusion may name `node_modules` or `bower_components` (a star never brings them in, so it takes out nothing); an inclusion may not.
* **Matching without the disk** (`_glob`): a table over the names, no recursion, so a hostile path costs only its length. `matches` = some inclusion and no exclusion.
* **Looking on disk** (`expand`): one walk per inclusion, `**` tried with no folder and then with each sub-folder, what was tried for a folder and a place in the entry is remembered, each folder listed once and
  counted toward a bound (5,000 entries; 20,000 when an inclusion has a `**`, which looks through every folder below), depth at most 20, links never followed. A name with no star that is not a real folder is
  still refused (a typo is likelier than a wish to name nothing); a folder an exclusion names may be missing. At most 20 packages are left **after** the exclusions.
* **Per manager** (`read_patterns(yarn=, pnpm=)`): the three rules in the table, with fixed words that say what to write instead.
* **Nothing else changes**: the container, its flags and its one command (`npm ci --ignore-scripts`), the lockfile conversion and its checks. The list npm is given is the list as read (so for pnpm's `**` it is
  `*/**`), written into both the container's `package.json` and the lockfile's root entry, which npm compares.

## Limits, said out loud (written in the doc)

* Only what was measured: npm 10.9.9, Yarn 1.22.22, pnpm 9.15.9, in the tree the golden file holds. A tool that changes its answer later is caught only if the data is made again.
* A link is never followed, so a list that reaches a package through a link picks fewer folders than the tool did (the lockfile checks then refuse the project, which is safe, not silent).
* The rule about an exclusion that matches an inclusion's text is cautious: it refuses every such list, and for 109 of the 111 random ones in the data the tools gave the same folders anyway. A finer rule (refuse
  only when the exclusion does not cover the entry) is possible and not built.
* `!` entries are refused for Yarn 1, so a Yarn project that uses one is not installed.
* A `**` alone is refused for npm and Yarn projects (write `*/**`, the same folders without the project's own).

## Verification plan

Tests written first and shown failing on the old code; the golden replay (819 lists, three tools) and a differential of the text rule against npm's own `minimatch` (3,566 pairs); real lockfiles written by
the three tools for a project with `**` and `!` and read back; the converted projects checked by the real npm (`validateLockfile` and `npm ci --dry-run --offline`); deliberate breaks of every rule; the full
backend suite and the Linux-git run; an independent review is not planned (a reader and a proof against real tools, no new surface), and the doc says so.
