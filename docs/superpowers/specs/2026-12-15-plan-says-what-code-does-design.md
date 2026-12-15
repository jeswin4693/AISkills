# Slice BZ: a plan that says more than the runner does (design)

**Size: a small change, written short.** Item **5** of the limits audit ([record](../plans/2026-12-14-limits-audit.md); items 1, 3 and 4 were slices BW, BX and BY). The owner said "Start to work on next"
on 2026-12-15; after the findings and a design were shown (and one question: relabel only, or also build the missing stops?) the owner said "Work as per the best approach". The choices marked **my call**
were made by me and not agreed line by line.

## Why

A Task Plan is a promise a person reads before they approve it. Three sentences in it promise more than code does (all three checked by hand against the code on 2026-12-15):

1. **"It stops and asks when:" lists nine conditions** (`conductor/process.py::STOP_TRIGGERS`) as if all nine were guarded. Code acts on some of them, in one of the two places a plan is carried out:

   | # | Stop trigger | In-app run (`runner.py`, `actions.py`) | Claude Code suite (`suite.py`, `enforce.py`) |
   |---|---|---|---|
   | 1 | a blocking question is unanswered | **stops** (the plan cannot be approved, a run starts only from an approved plan) | **stops** (same: a suite is made only from an approved plan) |
   | 2 | a file the plan does not allow | **stops**: the edit is refused, three refusals end the run | **partly**: only with the hook, only for Write, Edit and NotebookEdit |
   | 3 | a rule would be broken | **not checked** | **not checked** |
   | 4 | a destructive action | **cannot happen**: the run applies nothing and has no action that deletes a file | **not checked**: the hook does not see shell commands |
   | 5 | a new dependency, a secret or network | **partly**: key and secret file names are refused; a dependency edit is not stopped (a check only says it could not test it) | **not checked** |
   | 6 | the change grows much larger | **stops**: a line limit by tier stands in for a size the plan never names | **not checked** |
   | 7 | the same test fails twice | **partly**: only when checks are on for the run | **not checked** |
   | 8 | the reading budget is 80% used | **stops**: the run pauses at 80% and asks | **partly**: a script exits 2 at 80%, but the agent has to run it |
   | 9 | any phase of a tier 3 task ends | **not checked**: the run has no phases | **partly**: only with the approval hook |

2. **The phases table says "A person approves: yes"** for phases the in-app run never walks. Only `plan.py` and `suite.py` read the phases: `runner.py`, `task_runs.py` and `actions.py` never mention one.
3. **"No rule is enforced yet … Enforcement comes with the hooks step."** The hooks step is built (slices AQ, BM, BN) and enforces no rule: it keeps the list of files and the order of the phase files. The sentence is stale
   and, worse, promises something no step plans (a free-text rule cannot be checked by code, [task-conductor.md](../../task-conductor.md)).

The audit sized this "S to relabel, L to build". The L part (the runner walking the phases and asking their approvals, checking rules, stopping a destructive action) is a bigger bet for the owner, not a fix.

## Goals

- **One table in code** (`process.py`) says, for each of the nine triggers, what code does in the in-app run and in a Claude Code suite, in four plain words: **stops**, **partly**, **not checked**, **cannot happen**,
  each with one sentence of how. A trigger the table does not know reads "not checked" (no claim without evidence).
- **Every place a person or the model reads the triggers shows it**: the plan's Markdown (`skillforge plan`, the saved `plan.md`, and so what the runner shows the model), the web plan page. The trigger texts do not change.
- **A phases note** under the phases table: the phases belong to the Claude Code suite; the in-app run does not walk them and asks one approval, the plan's, before it starts.
- **The stale sentence is replaced** in a new plan's "What was NOT checked", and the rules paragraph says "No rule is checked by code" in the Markdown and on the page.
- **A claim cannot rot again**: every "stops" and "partly" names the test that shows it, and a guard test fails when a named test is gone. The two "ignored" claims are pinned from the other side: a test fails when the runner starts to read
  phases or stop triggers (then the table and the note must be changed on purpose).

## Non-goals and anti-goals

- **No new stop is built.** The runner does not learn phases, approvals or rules; the hook does not learn shell commands. The audit's "L to build" stays open and is said so in the roadmap.
- No model writes or judges any of this text. No new library, route, migration or page.
- A plan already saved keeps its stored data: the fingerprint of an approval covers the stored plan, never the Markdown, and a stored plan is not rewritten (**my call**). The table is looked up by trigger text when a plan is
  read, so a saved plan shows it too. Its stored "not checked" sentence is the one thing a saved plan keeps as it was.
- The suite's entry skill text is **not changed** (**my call**): it already says "guidance for you, with one guard" and what the guard covers, and its stop triggers are an instruction to the agent, not a claim about code.
- No sentence may say a plan is safe, enforced or guaranteed.

## Approaches (what I weighed)

| Part | Options | Chosen |
|---|---|---|
| Where the truth lives | (a) write each status into the trigger's stored text; (b) a table in code keyed by the trigger text, added when the plan is read; (c) a new stored field on the plan | **(b)**: (a) changes the stored plan and so every future fingerprint, and one text must say two things (two places); (c) needs a migration of stored plans |
| Scope | (a) relabel only; (b) relabel and make the runner walk phases and approvals; (c) relabel and build the cheap missing stops | **(a)**, the best approach by the owner's word: (b) is days of work and a design question (who approves, in what page), (c) would be a half-built set of stops the plan still could not describe in one sentence |
| Keeping it true | (a) docs only; (b) a guard test that every claim names a test that exists | **(b)**: item 10 of the audit shows what docs alone become |

## What is left to the builder

Exact wording of each "how" sentence (plain, one line, no claim of safety), the column names, and how the page shows a status (a word, never colour alone).
