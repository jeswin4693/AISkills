# Enforcement hooks for an approved plan (slice AQ, Task Conductor step C3): design

Date: 2026-12-01. Status: approved by the owner's standing instruction ("start the next phase; if a question comes up, proceed"), so every call below is mine and is recorded as such.

## Why

C2 (slice AP) turned an approved plan into a suite of skills, and every skill says "this is guidance: nothing stops you from ignoring it". The plan's own stop triggers include two that are **mechanical**: "an action would touch a file outside the plan's allowed paths" (trigger 2) and, in the design table, "refuse to finish while a required artifact is missing". Code can check those two. C3 makes a **small, honest part** of the plan enforced by the one thing Claude Code really enforces: **hooks**.

## Goals

1. A suite can carry **one hook** that, while a task is active in a project, **blocks Claude's file tools (Write, Edit, NotebookEdit) from changing a file that is not on the plan's allowed list**, and **blocks a phase's file from being written before the files of the earlier phases exist**.
2. Nothing about the person's settings changes. The hook is inside the plugin: it runs only if the person loads or enables the plugin, and the page says what it does **before** anything is downloaded (this is how step C3's "it asks first" is met).
3. The hook is **fixed text pinned by a hash** (the catalogue's rule), judges only **data** (a policy file made from the plan), fails **closed**, and is proven by tests that run it, by deliberate breaks, by an independent review, and by **real Claude Code**.
4. Every claim is bounded: the page, the README, the skills and the docs say what is enforced (file tools, one list, one order), and what is not.

## Non-goals and anti-goals

- **Not a security boundary.** Bash (`sed -i`, `echo > f`, `rm`), `git`, a different editor tool and an MCP file tool are **not seen**. A person or an agent that wants to bypass it can. Saying "enforced" about anything beyond the file tools would be the failure.
- No rule of the repository's `CLAUDE.md` becomes "enforced" by this slice (a free-text rule cannot be checked by code). The ledger keeps "a person must review it" for each.
- Not the budget stop (real token use is not recorded yet), not "tests fail twice", not "the change is much larger than planned" (they need run results or a diff measure): C5.
- Not a permission file, not `.claude/settings.json`: we never write the person's settings.
- No approval marker for "the person approved this phase" (the person's chat reply cannot be read by a hook; a marker file the person must create by hand is friction without proof). The phase skills still say "stop and wait".
- No new library.

## The decisions (mine, with reasons)

| Question | Call | Why |
|---|---|---|
| How is it shipped? | Inside the suite plugin: `hooks/hooks.json` + `hooks/enforce-task-files.py`, only when the person ticks **Include the enforcement hook** (off by default) | Nothing changes unless asked; a plugin's hooks start only when the person loads it. Writing into settings would be an edit to the person's machine |
| Which list? | The suite's own allowed list (`allowed_files`), the **same list** `rules.md` shows, written to `skills/<name>/files/task-policy.json` | One source: the list the page shows (`rules.md`) is the list enforced, and the build checks they match. (Correction after the independent review: it is longer than the approved plan's own text, which does not list the files reached by a proven link, so the page and the README say to read it before loading the suite.) |
| Why a data file, not arguments? | The list can be hundreds of names; arguments are for typed options. A JSON file is parsed, never evaluated | Same rule as the skills: plan text is data |
| When is it on? | Only when `<project>/.skillforge/tasks/<task>/` exists (the entry skill's step 1 makes it). Otherwise it exits 0 and says nothing | A plugin's hooks run in **every** project while it is enabled; a guard that blocked writes everywhere would be a trap |
| How are paths judged? | Resolve the path (`..`, links, junctions) and the project folder, take the path relative to the project, and compare it with the list **exactly, with no case folding** (the first version folded ASCII case on Windows; the review showed a case-sensitive NTFS folder makes that wrong, and the real path already carries the on-disk name for a file that exists). Anything that does not match is blocked | An allow-list is safe against aliases: a spelling that is not on the list does not match |
| The task folder | Only the three set-up files and the phase files of the suite may be written there, and a phase file only after the files of the earlier phases exist | The order gate; the setup files are copied by the entry skill's step 2 |
| Fail closed | A policy that is missing, damaged, for another task, or a project folder it cannot work out blocks, with the reason. Not being able to start blocks (`onFailure: block`, as the catalogue's guards) | A guard that cannot see what it guards must not wave it through |
| Where does the script live? | A **catalogue entry** `enforce-task-files` with a pinned SHA-256, flagged `task_only` so the plugin composer **does not offer it** (it needs a policy) | Reuses the pin, the validator's "runs only catalogue hooks, unchanged" row and the risk diff |
| Proof at build time | The suite builder **runs the guard's own judging function on the policy it just made** (every allowed file is accepted, a file outside is refused, the phase files in order are accepted and out of order refused) and shows it as a check. Passed only if it ran | A bug in the path rules would otherwise show up as "every write is blocked" on someone's machine |

## Approaches considered

- **A. A hook in the suite plugin, a policy data file, switched on by the task folder (chosen).** Smallest surface, no settings edited, reuses the catalogue.
- **B. Write the hooks into the project's `.claude/settings.json`.** Enforcement would hold without loading a plugin, but it edits the person's settings (asks first, harder to remove, outlives the task). Rejected for this slice.
- **C. A native runner that applies every action through code (C5).** Strongest, and the right home for the budget and "tests fail twice", but it is a different, larger system. Later.

## What is built

- `hookcatalog/scripts/enforce_task_files.py`: the guard (standard library, ASCII only, run as `python -I`).
- `hookcatalog/catalogue.py`: the entry (event PreToolUse, matcher `Write|Edit|NotebookEdit`, effect blocks, one option `task`, `task_only`).
- `conductor/enforce.py`: the policy and the `hooks.json`, and the proof (a self-test of the policy with the guard's own function).
- `conductor/suite.py`: `build_suite(..., hooks=False)`, the skills' and README's wording for both cases, the checks.
- `GET /api/plans/{id}/suite?hooks=1` and `suite.zip?hooks=1`; the page's checkbox.

## What is left to the builder

Wording, the exact messages, the shape of the self-test, and which edge cases get a test, provided the limits above stay in every place the suite speaks about enforcement.

## How it is checked

Offline tests that run the real script; tests that the builder's output for hooks-off is the same as before except `suite.json`'s `format` (2) and its new `enforcement` key (the independent review rebuilt all four tiers with the old code and compared); a plant-a-marker test that no plan text reaches a script, hook or skill; deliberate breaks of the guard and of the builder; **real Claude Code** runs (`claude -p --plugin-dir`, a scratch folder, isolated config) for: a write outside the list is blocked, an allowed write goes through, no task folder means no guard, no Python on the PATH blocks, and the order gate; then one independent review.
