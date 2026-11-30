# The suite for an approved plan (slice AP, Task Conductor step C2): design

Status: written 2026-11-30 for the owner, who said "Continue to the next phase which you prefer to work". I chose C2 ([task-conductor.md](../../task-conductor.md): "Phase skills, artifact contracts, the token-plan script and the rule ledger file ... saved as one suite") because it is the first step that makes an approved plan **produce** something, and it feeds the part of the product the owner cares most about: skills that work well and cost little. The questions are opted out, as for slices AL to AO. Everything here that is not a rule of the project is **my call**, said as such. No separate builder check was run.

## Intent (my reading)

A person has a Task Plan that they answered and **approved** (slices AM to AO). The plan says which tier the task is, which phases it needs, what each phase reads and writes, when it is done, when to stop and ask, which rules apply, which files may change and what reading costs. Nothing yet turns that into something an agent can follow. This slice turns an approved plan into a **suite**: a folder an agent (Claude Code) can load, with **one skill per phase**, each starting from the previous phase's **file** and not from the whole conversation (the biggest token saving), plus the plan, the rule ledger and a token-plan script.

## Goals

- From an **approved** kept plan whose record is still intact, produce a suite in the **plugin layout** Claude Code loads (`claude --plugin-dir`): an entry skill, one skill per phase after the plan, the approved plan as a file, the rule ledger as a file, the token plan as data with a script that reads it, and a manifest that ties the suite to the approval's fingerprint.
- **Deterministic and offline.** The same approved plan makes the same bytes. No model is asked anything.
- **Cheap to use.** Each phase skill is short (a few hundred tokens), says what to read, what to write, when it is done and when to stop, and nothing else. The suite reports its own cost per skill.
- **Checked by code before it is shown:** every skill passes the library's static checks (the ones any imported skill passes); the plugin passes the plugin checks; the **artifact chain** holds (every file a phase reads is written by an earlier phase); nothing machine-specific (a drive letter, a home folder) is in any file.
- A page and an API to **preview** the suite (files, sizes, token costs, the checks) and **download it as a zip**.

## Non-goals

- No hooks, permission settings or gate scripts that **enforce** anything: that is C3 (and installing them changes the person's settings, so it asks first). The suite says plainly that **nothing in it is enforced**: a skill is guidance.
- No running of the phases (C5), no requirement-to-test chain beyond the file chain (C4).
- No import into the library, no composing with other plugins (a later step; the layout is made so it can be).
- No change to how a plan is made, answered or approved.
- No new library.

## Anti-goals (a failure even if it "works")

- **Plan text becoming instructions.** A request, a model's question, an assumption or a rule from `CLAUDE.md` is text a person or a model wrote. If it were written into a `SKILL.md`, it would become an instruction to the agent that loads it. **Phase skills contain fixed text and checked values only** (phase titles, file names and stop triggers from fixed tables, the tier's name, counts, the approval's fingerprint): not one word of the request, the answers, the questions, the assumptions, the rules or the repository's file names is in a `SKILL.md`, the README, the manifest or `suite.json`, and a test plants a marker in each and finds it only in the data files. Everything a person or a model wrote stays in **data files** (`00-plan.md`, `rules.md`), which a skill tells the agent to read as data. A file name from the repository is listed only if it is made of plain characters.
- A suite from a plan that is **not approved**, or whose record changed after the approval (the fingerprint no longer matches).
- Saying the suite **enforces** anything. A rule is "not enforced yet" in the ledger, and every skill says it is guidance.
- A suite that costs more to load than the work it saves (long skills, repeated rules, the whole request in every phase).
- The person's folder path in any file.

## Constraints (project rules)

- Models propose, code decides: no model is involved. A check is "passed" only if it ran: the suite's report lists what did not run.
- A person's data is reached only through the person the request names: the plan is read through the same `_row(s, pid, user)` as every other plan route; another person's plan is a 404.
- Generated code runs only in the sandbox: the one script in the suite is a **fixed file in this repository** (never filled in from the plan: the plan's numbers are in a JSON file it reads), checked statically like any script, and **not run** by this slice.
- Tests are offline. The CORS policy allows GET, POST and DELETE only: both routes are GET. Off in the hosted version, like every plan route.

## Approaches considered

| | What | Trade-off |
|---|---|---|
| **A. A deterministic renderer in the same skill format, checked by the library's own checks (chosen)** | Phase skills are rendered from the approved plan and fixed per-phase guidance by a small renderer; the existing static validators and the plugin validator judge the result. | Repeatable, free, offline, and a contract is not re-worded by a model. The guidance per phase is written once by us, so its quality is ours to keep good. |
| B. The Builder's model-driven path | One build per phase from a requirement, with its test cases, spec and provenance. | The design's sentence "built by the existing Builder". But a phase's content is fully decided by the plan, so a model would only add variance to a contract, N model calls, and the Builder's own quality checks ("the approved requirement reached SKILL.md word for word") do not mean anything for a phase. Rejected. |
| C. Fill the Builder's `SkillDefinition` by code and render it with the Builder's templates | Reuses the renderer. | The definition requires model-style test cases, schemas, a spec and a provenance (`provider`, `model`) that would all have to be invented. Rejected: invented provenance is a false claim. |
| D. Import every phase into the library, then compose a plugin | Uses `compose_plugin`. | N library entries per plan (clutter, versions, risk diffs for files that are generated and thrown away), and it makes the library the place plans live. A good later step (the layout allows it). Not now. |

## Decisions (my calls)

- **The name is `task-` and the first 8 hex characters of the approval's fingerprint**, nothing from the request: so that no word a person or a model wrote can reach a skill through its name either. The page shows the request next to it for a human; the zip is `task-<8 hex>.zip`. (A friendlier name from the request's first words was considered and rejected: a request pasted from an untrusted ticket would put its words into a skill's name.)
- **Layout** (a Claude Code plugin named `task-<8 hex>`):
  ```
  <name>/.claude-plugin/plugin.json      marketplace.json  README.md
  <name>/skills/<name>/SKILL.md          the entry skill: start here, the order, the rules of the road
  <name>/skills/<name>/files/            00-plan.md  rules.md  token-plan.json  suite.json
  <name>/skills/<name>/scripts/token_plan.py
  <name>/skills/<name>-<phase>/SKILL.md  one per phase after the plan itself
  ```
  The **Plan** phase has no skill: its file, `00-plan.md`, is the approved plan itself.
- **Where the work happens:** the entry skill tells the agent to create `.skillforge/tasks/<name>/` in the repository (the fixed artifact directory the process table already names) and copy the files there; every phase reads from and writes to that folder. A phase's `reads` and `writes` are the table's own.
- **The artifact chain** is checked by code: every `.md` file a phase reads must be written by an earlier phase (or be `00-plan.md`). Phases that read things that are not files ("the code", "the diff", "test results") are not part of the chain, and the check says so.
- **Per-phase guidance** (what to do, the headings the written file must have) is a fixed table, written to be short. A phase whose approval flag is set says the agent **stops and waits for the person's approval of the file it wrote** before the next phase.
- **`rules.md`, the rule ledger:** every rule of the plan with its source and line, its text (as data), why it applies and its status. Every status is **"not enforced yet: a person must review it"** (hooks are C3). It starts with the **allowed files**: the files the request names, the files the graph says it reaches, the files the token plan reads or creates, **only if their names are plain characters** (others are counted and said, never listed).
- **`token-plan.json`** is the plan's token plan as data. **`token_plan.py`** (stdlib only, no network, no files written) prints the reading order with a running total and the budget left; `--used N` says what share of the budget N tokens is and **exits 2 at 80% or more**, the plan's own stop trigger. It is a fixed file; the numbers are in the JSON.
- **`suite.json`** holds the format, the approval (time, tier, fingerprint), the phases (id, skill, reads, writes, gate, approval) and the SHA-256 of every other file, so a later step (C3, C4) can tell a suite from the one it was made from. It is **not** a signature.
- **Routes:** `GET /api/plans/{id}/suite` (the files with sizes and token estimates, the text of each, the checks) and `GET /api/plans/{id}/suite.zip`. **409** while the plan is not approved ("Approve the plan first"), **400** when the approval's record is not intact. The suite is **not stored**: it is made again, with the same bytes, each time.
- **Page:** under an approved plan, a section **The suite**: a button that builds the preview, the file list with token costs, the checks, a viewer for one file, and **Download zip**. It says before anything: nothing is installed or changed, and the zip is made on this computer.
- **Token costs** are estimates at about 4 characters a token, as everywhere in the plan, and said so.

## Left to the builder

The exact words of each phase's guidance, the layout of the page's section, the unit-test list, and how the file list is grouped.
