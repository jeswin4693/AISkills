# Slice BV: read the package lists of Poetry, uv, PDM and Pipenv (design)

**Size: a small change, written short.** Audit item **A5**, the next of the audit-driven gaps ([roadmap](../../roadmap.md); A6 was BT, A12 was BU). The owner said on 2026-12-14 "start A5 with a short
design and start to build it": the choices below are **my call**, made from measurements, not agreed line by line.

## Why

"Check the change" installs a Python project's packages from `requirements*.txt` and from the standard tables of `pyproject.toml` ([install-packages.md](../../install-packages.md)). A project that keeps
its list in Poetry's, PDM's or uv's own tables, or in a `Pipfile`, gets nothing installed and its tests fail only because packages are missing ("could not run"). That is the audit's A5.

## What was found (measured, not guessed; throwaway scripts in the scratchpad, nothing in the repo)

I fetched the package files of the **208 most-starred public Python repositories** (GitHub search, `raw.githubusercontent.com`; the files were only parsed, never run):

| Family | Repos | What it means |
|---|---|---|
| something is read today (a requirements file, or `[project]` dependencies, or a wanted group) | 131 | already works |
| **Poetry** tables (`[tool.poetry.dependencies]`, `group`, `dev-dependencies`) | 6 | 5 of them have nothing else readable: these are the ones A5 helps |
| **Pipfile** | 1 | |
| `[tool.pdm.dev-dependencies]` / `[tool.uv] dev-dependencies` (the old forms) | 0 / 1 | uv and PDM mostly use the standard tables, which are read already |
| `[tool.uv]` present | 43 | |
| **`[tool.uv.sources]` redirects a package that today's reader asks the public registry for** | **13** | a hole that exists now (below) |
| `[tool.uv]` extra package index | 13 (11 `explicit`) | |

- **Poetry values** (the shapes the converter must read): `^1.2` caret 62, PEP 440 limits 54, a bare version 8, `*` 1, tables with `version` 7, `optional` 6, `extras` 2. No table in the sample used
  `python`, `markers`, `git`, `path` or `source`, so those are rare here, not absent in general.
- **The hole.** `[tool.uv.sources]` says "this name is a workspace folder / a path / that index". The reader ignores it and asks the **public** registry for the name: a *published* package of
  the same name (`apache-airflow`, `streamlit`, `crawl4ai` all exist) is installed instead of the project's own code, or the install fails as "not found". It is the same class of risk the reader
  already closes for "the project listing itself by name". It is real for **6 %** of this sample, so it goes in this slice.
- **Not found on this machine:** your own Documents folder holds no Poetry, uv, PDM or Pipenv project (only this repo's `pyproject.toml`). The real frequency for you is unknown, probably small.
- **Not worth it now:** lockfiles (`uv.lock` 47, `poetry.lock` 5). A lockfile of these tools covers every system and needs a marker solver to turn into a flat pip list; that is a slice of its own.

## Goals / non-goals / anti-goals

- **Goal:** read, through the **same requirement parser** and written again (no byte of any file reaches the container), the dependency lists of: Poetry (`[tool.poetry.dependencies]` when `[project]`
  lists none, `[tool.poetry.group.<wanted>.dependencies]`, `[tool.poetry.dev-dependencies]`), PDM (`[tool.pdm.dev-dependencies]` wanted groups), uv (`[tool.uv] dev-dependencies`) and a `Pipfile`
  (`[packages]`, `[dev-packages]`). "Wanted" groups are the same fixed ones as before (`test`, `tests`, `testing`, `dev`).
- **Goal:** a package that the project's own tool points **somewhere else** is never fetched by name from the public registry: it is **left out and said** (uv `sources`, a Poetry or Pipfile entry
  with `git`, `path`, `url`, `file`, `source`, `index`, `editable`). This applies to the standard `[project]` lists too (the hole above).
- **Goal:** what is not read is said, in fixed words (the page already shows "Left out of the install: ..."): optional packages, redirected packages, packages whose table has settings that are
  not read, and an extra package index (declared and not used).
- **Goal:** nothing that works today gets worse: the requirements files still decide; a new source beside them is added only when it is clean and fits (the BC rule, now for the `Pipfile` too).
- **Non-goal:** lockfiles, Hatch environments, `setup.py` / `setup.cfg`, `requires-python`, Poetry plugins, a private index (it stays unsupported: said, never used), `||` and pre-release forms in
  Poetry constraints (refused, not guessed).
- **Anti-goal:** a Poetry constraint translated to something **different** from what Poetry means (`^0.2.3` is `>=0.2.3,<0.3.0`, not `<1.0.0`). It is checked against Poetry's own parser (below).
- **Anti-goal:** a refusal that shows text from the file. Names pass the name pattern first; everything else is a fixed sentence and an entry number.

## Approaches

1. **One reader, more tables (picked).** The `pyproject.toml` reader learns the four tool tables and a second small reader handles the `Pipfile`; both produce requirement strings that go through
   `_parse_requirement`, so every refusal the standard lists have applies. Smallest, safe, and the redirect rule lands in one place.
2. **Run the tools** (`poetry export`, `pipenv requirements`, `uv export`). Exact answers, lockfile-grade. Rejected: it runs project build code and the tool itself on the host or needs the tool in the
   sandbox image; the whole design of this reader is that nothing of the project runs.
3. **Read the lockfiles.** Repeatable installs, but a marker solver and a format parser per tool for 3 % of projects. Rejected for now (see Non-goal).

## The design

- `_PyprojectReader._document` gains `_poetry`, `_tool_groups` (PDM, uv) and the redirect rule; a new `_PipfileReader` shares the entry plumbing. Both report like the pyproject reader: `entries`, `problems`,
  `not_read`, `no_list`. `read_python` treats the `Pipfile` as a second secondary source: beside requirements it is **left out** (fixed label) when it cannot be read or would make the list worse.
- **Poetry constraints** become requirement strings by a small pure function: `^` and `~` on 1 to 3 plain numbers, `*`, `1.2.*`, a bare version (`==`), PEP 440 limits as written; anything else
  (`||`, a pre-release or local part under `^`/`~`, an unknown shape) is a refusal in fixed words. Tables read `version`, `extras`, `markers`; `optional = true` is left out and said (Poetry
  does not install it by default either); redirect keys leave the package out and say so; any other key leaves the package out as "settings that are not read".
- **Redirect rule, for every list that is read:** the set of redirected names (uv `sources` keys, in canonical form) is removed from the entries and the label is added. A uv index
  without `explicit = true`, an `index-url`/`extra-index-url`, `[[tool.poetry.source]]` and a Pipfile `[[source]]` that is not pypi.org add the label *an extra package index (not used)*.
- `Pipfile` joins the files that say "a project starts here" (`check_copy._PROJECT_FILES`) and the "no package file" refusal names it.

## Tests and checks

- Every shape of the table above, with the exact words of every refusal and label; every converter case; the redirect rule on a standard list; the beside-requirements rule for the Pipfile; the
  "nothing of the file reaches the container" pin extended to the new readers; real-looking fixtures from the measured shapes (written by hand, not copied).
- **A differential fuzz against Poetry's own parser** (`poetry-core` in a throwaway folder, never a dependency of the product): random constraints, the converted limits and Poetry's constraint must
  agree on a large set of versions. The result and any disagreement go in the slice's doc.
- Deliberate breaks as every slice does; one independent review of the whole slice; the full backend run with `-rs` (skips read by reason).

## Limits that stay (to be written in the docs)

- Lockfiles of the four tools are not read; installs are as floating as before. A private index is not supported. uv's `override-dependencies` and `constraint-dependencies` are not applied.
- Frequency: measured on popular public repositories (3 % Poetry, under 1 % each for the others), none seen on this machine.

## After the review (2026-12-14)

A fresh model reviewed the first build, read-only, with attacks of its own. It found **no crash, no injection and no wrong Poetry range**, but five ways the slice broke its own rule that **a project that installed before must install the same way**. Where this section and the text above disagree, this section is what was built.

- **Tool-table entries.** A bad entry in a tool's own table (a git address in a uv list, an editable PDM path, a Poetry `||` limit) is no longer a problem for the whole file when a standard list (`[project]` or `[dependency-groups]`) installs without it: it is left out and said (*"entries of a tool's own package table that could not be read"*). When the tool's table is all there is, it is still a refusal in words.
- **Who decides.** With no requirements file, the first of `pyproject.toml` and `Pipfile` that lists anything decides; the other lies beside it and is judged like a file beside requirements files (left out when unreadable or worse), so a Pipfile can no longer refuse a clean `pyproject.toml`.
- **A package already listed.** A Pipfile or a tool's own table never adds a second set of limits for a package the first list names (pip could fail on `requests==2.25.0` plus `requests>=2.31`). **Only these new sources give way**: a `pyproject.toml`'s standard lists keep adding their limits as since slice BC. My first fix gave way for every source and would have dropped `flask<3` beside a `flask` line; a re-read found it and a test now pins it.
- **Redirects.** One set of names for every file and table, spelled by the standard normalisation, and counted in list-form Poetry values and in groups that are not read.
- **An index that replaces pypi.org.** A Pipfile whose only sources, or a Poetry whose primary sources, are none of them pypi.org takes **every** package from there: its packages are left out and said (*"packages from a tool whose only package index is not pypi.org"*), and when nothing else is left the refusal says so in words. An index that only adds to pypi.org, a uv `index-url` or `[tool.uv.pip]` setting and a PDM `[[tool.pdm.source]]` are said, never refused (the project's own `[project]` list installed before).

**Rulings** (recorded in the slice's ledger): PEP 440 decides where Poetry and pip differ on `!=` with a post-release (the one class of disagreement in 28,800 constraints); a requirements file still decides a name that a tool sends elsewhere; `[project] dependencies = []` with `[tool.poetry.dependencies]` uses Poetry's table.

**Left as minor:** a bare version such as `1.x` reaches pip instead of a refusal in words; Poetry 2's `dynamic = ["dependencies"]` with Poetry's table is still refused as build code; a folder with a lower-case `pipfile` is offered and then not read.
