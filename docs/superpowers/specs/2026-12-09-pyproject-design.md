# Design: read `pyproject.toml` for a check's install (slice BC)

**Status: design, 2026-12-09.** Written for the owner. The choices marked **(my call)** were made by me, because the owner asked me to go on with the pending items with my recommendation ("Work with recommended by you"); each can be changed before the code is final.

## Why

"Check the change" can install a project's packages so its tests can run (slice AV, [install-packages.md](../../install-packages.md)). For Python it reads only `requirements*.txt`. A modern Python project often has **no** `requirements*.txt` and lists everything in `pyproject.toml`. For such a project the page today says "There is no requirements*.txt file in the chosen folder", so a check cannot install anything and a test that imports a package says "could not run". That is the single biggest reason a check on a real Python project says "could not run".

## Goals

- A project that lists its packages in the standard `[project]` table of `pyproject.toml` can have them installed for a check, **with exactly the same safety as `requirements.txt`**.
- Say what was read, and what was **not** read (honest reporting is a project rule).

## Non-goals (said out loud)

- **Not installing the project itself.** Only the packages it asks for. (Installing it would run its build code, which is the thing slice AV refuses to do.)
- Not reading tool-specific tables: `[tool.poetry]`, PDM, Hatch, Flit, `setup.py`, `setup.cfg`, `Pipfile`. Each is a different format; a project that uses only those still says "cannot be read", in words.
- Not choosing the Python version: `requires-python` is not read. The install uses Python 3.13 (as today), so a project that needs another version can fail to install, which is shown as "could not run" and never as a failed test.

## Anti-goals (would make this a failure even if it works)

- **Anything from the project running at install time.** No build backend, no `pip install .`, no `-e`, no setup code.
- Any byte of the project's `pyproject.toml` reaching the install container. Like `requirements.txt`, the list is **written again** from the parts that were understood.
- A dependency from an address, a path or a repository (public registry only, as today).

## Constraints that already exist (and stay)

- Everything the readers accept is sent to a public registry by a container with a network; so they accept very little ([deps.py](../../../backend/skillforge/conductor/deps.py) header).
- A refusal names a file and a place and uses fixed words; the only project text it may show is a token that already matched a strict pattern.
- The install container, its flags, its cache and its key are **not changed**: they receive `/in/requirements.txt`, which `read_python` already produces.

## Approaches

| | What it does | Trade-off |
|---|---|---|
| **A. Read `[project]` with the standard `tomllib`, send each string through the existing strict requirement parser (chosen)** | `[project].dependencies` plus a fixed list of test-like groups; output is the same canonical text | Smallest change; the strict parser is reused, so nothing new can be accepted that `requirements.txt` would refuse; no new library (`tomllib` is in Python 3.11+, the backend runs 3.13). Group names are a judgement |
| B. Let the person pick the groups on the page | The preview lists every group; the install request names the ones ticked | Most flexible, but adds a request field, a validation, UI and tests for a choice most people do not want to make |
| C. Run `pip install .[test]` (or `uv`) and let pip read the file | pip works out everything | **Rejected.** It would run the project's build backend: the project's own code would run with a network. This is exactly what slice AV forbids |

## What was decided

1. **Where it plugs in.** Inside `read_python`: it reads `requirements*.txt` **and** `pyproject.toml` of the chosen folder and merges them into one canonical text. A project with only a `pyproject.toml` now works; one with both is merged, and the existing check that refuses two different pinned versions of one package applies across both. **(my call: merge, because projects often keep runtime packages in `pyproject.toml` and test packages in `requirements-dev.txt`.)**
2. **What is read.** `[project].dependencies`, and the groups named `test`, `tests`, `testing` or `dev` in **both** `[project.optional-dependencies]` and `[dependency-groups]` (PEP 735); names compared after the standard normalisation (case, `-`, `_`, `.`). **(my call: a fixed list, because tests need their packages and nothing else does; approach B is the way out if this proves too narrow.)**
3. **What is said about the rest.** Other group names that look like plain names are **listed as not read** ("docs, lint") in the install preview, at most ten; a name that does not match the strict pattern is only counted. The page cannot then claim more than it did.
4. **Refused, in fixed words, naming `pyproject.toml`:**
   - not UTF-8, longer than the existing file limit (200,000 bytes), not valid TOML (at most its line number is shown), nested so deep that the parser gives up;
   - `dynamic` lists `dependencies` (or a group that is wanted): the list is produced by build code that is never run here;
   - no `[project]` table: if `[tool.poetry]` exists the words say Poetry's own tables are not read, otherwise that there is no `[project]` table;
   - a dependency entry that is not a string, a group that is not a list, a `{include-group = ...}` entry (PEP 735 includes are not followed);
   - any string the existing parser refuses (an address, a path, a bad marker, a limit form it does not know) and any string that carries a `--` option (a PEP 508 string has none).
5. **Same limits as `requirements.txt`**: one string at most 1,000 characters, 2,000 requirements in all, the same control and invisible character rule, and a newline inside a string is refused (so one TOML string can never become two requirement lines).
6. **What the person sees.** The preview's file list says `pyproject.toml`; the sentence about the install says which groups were read and which were not; the "no requirements file" refusal now says "no requirements*.txt file or pyproject.toml". The check's own tests, the cache key, the sandbox flags and every other sentence are unchanged.
7. **Edits.** A proposed change that edits `pyproject.toml` is already treated as changing what is installed (`edits_dependencies`), so its "after" tests say "could not run" as for any other package list. Unchanged.

## What is left to the builder

The exact words of the new refusals and sentences, the test list, and where in `read_python` the two sources are merged. A real install (opt-in live test, network) of a project that has only a `pyproject.toml`.

## How it will be shown to be right

- Tests first, each watched failing: accepted shapes, every refusal above, the limits, the merge with `requirements.txt`, the conflict across sources, `has_pytest` from a group, a hostile file (deep nesting, huge, newline in a string, a lookalike key).
- **Deliberate breaks** of the new rules, as in every slice (a rule hidden behind another that refuses the same input is the usual reason a first try is not caught).
- One **real install** through the page's own routes of a project with only a `pyproject.toml`, in the real sandbox with the real network (opt-in, as the other live tests).
- An **independent review** (this is a trust boundary: text from a project becomes a request to a registry).

## What changed from this design (written after the build and its independent review)

The design above is kept as it was agreed. Building it and having it reviewed changed these things, and the reasons:

1. **Merge became "requirements decide" (decision 1).** The review showed that merging was wrong when a readable `requirements*.txt` is already there: before this slice a `pyproject.toml` beside it was ignored, so an install that worked must keep working. Beside requirements files a pyproject is now **left out, with a fixed label** (`pyproject.toml (could not be read)` or `pyproject.toml (not merged with the requirements files)`) when it cannot be understood or would make the list worse: a pin that disagrees, more than 2,000 requirements, or a hash-pinned requirements file (pip checks every line for a hash as soon as one line has one). It is a refusal only when it is the **only** package file. This is the invariant: *a readable requirements install never gets worse because a pyproject sits beside it.*
2. **"No `[project]` table" (decision 4) is not always a refusal.** A pyproject with only tool settings beside a requirements file adds nothing, as before. `[dependency-groups]` is read even with no `[project]` table. Poetry's own tables are said (`[tool.poetry]`), and so are Hatch, PDM and uv.
3. **The project's own name** in a group (`my-pkg[test]`) is dropped and said (*the project itself (listed by its own name)*): the registry would answer with a published package of that name instead of the code in the folder.
4. **A number too large to read** (Python's 4,300-digit limit on converting an integer) is a plain `ValueError`, not a TOML error; it is caught last and refused in words.
5. **Groups that build code makes** are said as *optional-dependencies (made by build code)* instead of being refused.
6. **Two different pins inside the pyproject itself** are a refusal when it is the only file (and "could not be read" beside requirements).
7. **The page also says that the project itself is not installed**, only the packages it lists, whenever the packages came from a pyproject.

Numbers and the review are in [install-packages.md](../../install-packages.md) ("Slice BC: how reading `pyproject.toml` was checked") and the slice record ([plan](../plans/2026-12-09-pyproject-slice-bc.md)).
