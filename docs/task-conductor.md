# Task Conductor: any task in, a planned, rule-checked, human-guided SDLC flow out

**Status: step C1 (the read-only Task Plan) is built, see "Step C1: what is built" at the end, and it has a web page since slice AM
([task-plan-page.md](task-plan-page.md)), with answers and an approval since slice AN ([plan-approval.md](plan-approval.md)). **Step C2 (the suite of skills made from an approved plan) is built too** (slice AP, [suite.md](suite.md)). Steps C3 (in part), C4 and C5 (the runner, in seven parts) are built too, in slices AQ to AZ: see "Build order" and the paragraph "Not built yet" near the end. Still design: the rest of C3 and the last part of C5 (pushing a branch, opening a pull request).** Written 2026-11-19 from your request:

1. Read the prompt and plan what it **contains and what it does not**.
2. Plan the **token use**: which existing files to read, which new files to create.
3. Run the **whole SDLC flow, scaled from a simple task to a complex one**, then build and answer.
4. **Stop anywhere and ask the human** when in doubt.
5. **Never violate the rules.**

## The decision that shapes everything: where does it run?

| | A. Generated skills and hooks, run by Claude Code | B. A native conductor inside SkillForge |
|---|---|---|
| What we ship | A suite of skills, small scripts, and optional hooks | Our own agent loop, with our own tools |
| Who does the work | Claude Code | SkillForge, using a model through our provider layer |
| Can we **enforce** a rule? | Only through what Claude Code enforces itself: **hooks** and permissions. A skill's text is guidance | Yes: every action passes our code first |
| Effort | Medium | Large (it is the planned "Agent Builder") |

**Recommendation: build one shared planning core, ship it as A first, and grow it into B later.** The planning core
is read-only and safe, which makes it the right first thing to build.

## Rules that do not change

From [CLAUDE.md](../CLAUDE.md): models see only facts that code computed, completeness is a checklist in code, a requirement
counts only with a quote verified in the person's own words, generated code runs only in the sandbox, and a check is
"passed" only if it ran. The conductor follows them: **models propose, code decides.** That means no step may depend on a
model's opinion about its own certainty.

## Your five points, and how each is met

| You asked | Mechanism | Enforced by | What exists today | New |
|---|---|---|---|---|
| 1. What the prompt contains and what it does not | A **scope ledger**: *stated* (with the person's quote), *not stated* (becomes a question), *assumed* (needs approval, never treated as fact), *out of scope* (explicit) | Code verifies every quote | The six-item checklist and quote verification, for skills | The same idea for any task type (feature, bug, refactor, migration, docs) |
| 2. Token plan | A **context plan**: files to read in the cheapest-first order, **function-level slices** from the graph, files to create with an expected size, a budget per phase | Code computes it. In a native run, code also stops at the budget | The graph knows each function's `line` and `end_line`, so it can cut out one function instead of a whole file | Token estimates (about 4 characters a token, labelled as estimates); **recording real usage** from provider answers, which we do not do today (we only count model calls) |
| 3. Full SDLC, simple to complex | **Process tiers** (below), chosen from measured facts | Code picks the tier | The graph's impact analysis (how many files a change reaches), hotspots and test ties | Tier rules, phase templates, artifact contracts |
| 4. Stop and ask | **Structural stop triggers** (below), plus doubts the model raises with cited evidence | Code | The Builder's states `awaiting_answers` and `awaiting_approval`, stored in the database | A general "checkpoint" record: doubt, approval, rule hit, budget |
| 5. Never violate rules | A **rule ledger**: each rule is *mechanical* (code can check it) or *judgment* (a person must review). Mechanical rules block; judgment rules are listed as "not enforced, review me" | Code for mechanical rules. In A, hooks. In B, the tool layer | The static validators and the sandbox | Rule sources (CLAUDE.md, the prompt's own limits, a pluggable rules server), a rule compiler, hooks |

## Process tiers: the flow scales with the task

The tier is the **highest** of these signals: the graph's blast radius (files reached), touched paths on a "sensitive" list
(auth, money, migrations, public interfaces), a risk the person declares, and unanswered blocking gaps. A person can raise
a tier; lowering one needs an explicit confirmation.

| Tier | Example | Phases |
|---|---|---|
| **0 Trivial** | Fix a typo, change one config value | Intake, Change, Verify, Report |
| **1 Small fix** | One function misbehaves | Intake, Reproduce (a failing test first), Fix, Test, Quick review, Report |
| **2 Feature or refactor** | Several files, one area | Requirements, Design (short), Task list, Implement (tests first), Test, Review, Docs and report |
| **3 Complex or risky** | Many modules, data, security, public interface | Tier 2 plus risk assessment, a decision record, rollback plan, security review, and a human approval at **every** gate |

Each phase is a skill the existing Builder can generate, with a file it reads and a file it writes, so a phase starts
from the previous phase's **file**, not from the whole conversation (this is also the biggest token saving).

## When it stops and asks

The plan lists **stop triggers**: fixed conditions in `conductor/process.py` (a tier gets the ones that apply to it: nine at tier 3). **A trigger is a promise the plan makes, not a guard.** Code acts on some of them, and
only in some of the two places a plan is carried out: the **in-app run** ([runner.md](runner.md)) and a **Claude Code suite** ([suite.md](suite.md), [enforcement.md](enforcement.md)). Before slice BZ the plan listed them with
no word about which, and the audit of limits (item 5) found that it promised more than the run does. **Now the plan says, next to each trigger, in four words:** **stops** (code refuses the step, or ends or pauses the run),
**partly** (only in some cases, and the sentence says which), **not checked** (no code looks at it) and **cannot happen** (the run has no way to do it).

| # | It stops and asks when | In the in-app run | In a Claude Code suite |
|---|---|---|---|
| 1 | A question marked blocking is still unanswered. | **stops**: The plan cannot be approved while one has no answer, and a run starts only from an approved plan. | **stops**: The same: a suite is made only from an approved plan. |
| 2 | An action would touch a file the plan does not allow. | **stops**: The edit is refused and the model is told why. Three refusals end the run. | **partly**: Only with the hook turned on, once the agent has made the task folder (its first step), and only for Write, Edit and NotebookEdit. A shell command is not seen. |
| 3 | A rule from the plan would be broken. This is a hard stop, not a question. | **not checked**: No rule is checked by code. Only the list of allowed files is. | **not checked**: No rule is checked by code. The skill asks the agent to follow them, and a person reviews each one. |
| 4 | A destructive action is about to happen (delete, overwrite, force). | **cannot happen**: The run applies nothing and has no action that deletes a file. It can propose a new text for a file it may change; nothing happens until a person applies the diff. | **not checked**: The hook does not see shell commands such as rm or git. |
| 5 | A new dependency, a secret, or network access appears. | **partly**: File names that look like a key or a secret are refused. An edit to a dependency list is not stopped; with checks on, a check says it could not test it. | **not checked**: Nothing looks for a new dependency, a secret or network use. |
| 6 | The change grows much larger than the plan said. | **stops**: The plan names no size, so a limit on changed lines by tier stands in. A bigger proposal is refused, and the run pauses at 80%. | **not checked**: Nothing measures how much the change grows. |
| 7 | The same test fails twice. | **partly**: Only when checks are on and a test command is chosen: then two checks that newly fail the same test end the run. Otherwise no test is run. | **not checked**: Nothing counts test failures. |
| 8 | The reading budget is 80% used or exceeded. | **stops**: The run pauses at 80% and asks you to continue or stop. A read that would pass 100% is refused. | **not checked**: A script exits 2 at 80% of the budget if the agent runs it and tells it what it used. Nothing runs it for you and nothing stops the agent. |
| 9 | Any phase of a tier 3 task ends. | **not checked**: The run has no phases. It asks for one approval, the plan's, before it starts. | **partly**: Only with the hook turned on and the task folder made: the next phase's file is refused until you have typed your approval. The last phase has no next file, and a shell command can still write the marker. |

- **Where it is written:** `process.COVER`, looked up by the trigger's own text when a plan is **read** (the Markdown, the web page, what the runner shows the model). It is never stored, so a plan saved earlier shows it too and no
  approval's fingerprint (which covers the stored plan) changes. A text the table does not know reads "not checked".
- **Why it cannot go stale quietly:** every "stops" and "partly" names the test that shows it, and `tests/test_stop_cover.py` fails when that test is renamed or deleted. It also fails when the in-app run starts to read the phases
  or the triggers, or gets a new kind of action (a delete would make "cannot happen" untrue): then the table is changed on purpose.
- **The phases:** the plan's phases table (with "A person approves") is walked by the Claude Code suite, and only there. The in-app run does not walk the phases and asks one approval, the plan's, before it starts. The plan says so
  under the table. The approvals of the phases are enforced only by the optional approval hook ([approval-marker.md](approval-marker.md)), and a shell command can still write the marker.
- **Not built, and said so:** the in-app run walking the phases and asking their approvals; any check of a rule; a stop for a destructive action or a new dependency in a Claude Code suite. These are the large part of the audit's
  item 5 and a decision for the owner ([the audit](superpowers/plans/2026-12-14-limits-audit.md)).
- **Doubts the model raises:** the in-app run has an `ask` action, so the model can pause the run with a question. Nothing checks that the question cites evidence and nothing batches questions at the start of a phase: that part of the design is not built.

## Rules: honest about what can be guaranteed

Sources: the repository's `CLAUDE.md` / `AGENTS.md`, the limits in the prompt itself, safety rules of the tool, and
pluggable providers (your environment already has a rules server that returns cited rules for a task).

- **Mechanical rules** (a path allow-list, forbidden commands, "no new dependency without approval", "every requirement
  has a test", a naming pattern) are checked by code before and after every action and on every diff.
- **Judgment rules** ("keep functions small", "follow the existing style") cannot be checked by code. The plan lists them
  as **advisory** and a person reviews them at the gate.
- The plan says, up front: "7 rules apply: 4 enforced by code, 3 need your review."

**Two limits on reading the rule files, both said in the plan's notes (slice BX).** A rule's text is cut at 500 characters, and at most 200 rules are read.
Before this a longer rule was cut with no sign, so a person (and the model that picks rules by id) saw half a rule as if it were the whole one. Now the stored text of a
cut rule ends with ` [cut here: the rule is longer in its file]`: the model that picks rules sees it, and so do the web table and the suite's rules file. The plan's own markdown
table (`skillforge plan`, the saved `plan.md`) shortens every rule to 220 characters with "…" anyway, so there the mark is not visible, and the note is what tells you. The note
names the rules that were cut (up to six, then a count) with their file and line, so the full text can be read there. Rules beyond the 200th are counted in a note too ("only
the first 200 were read, so N were left out"). Which rules were cut is recorded while the file is read, so a short rule that merely ends with the mark's words is not reported as cut.
Lines are counted the way an editor counts them (`\n`, `\r\n` and `\r`), so the line in a note is the line you will find. Measured on this repository's own `CLAUDE.md`: 28 rules,
4 of them longer than 500 characters.

**What is built of this (slice BZ, said plainly):** no rule from a rule file is checked by code. The plan lists each as "a person must review it" and says so ("No rule is checked by code"); the sentence it used to carry, "Enforcement comes with the hooks step", is gone, because the hooks step is built and enforces no rule. What code does hold to is the table above (the in-app run's limits, and in a Claude Code suite the optional hook's list of files and phase approvals). The suite's `rules.md` no longer says hooks that enforce the rules "come in a later step" either: that promise was found by the independent review of this slice. A linter after each edit and a refusal to finish while an artifact is missing are design only.

**What "never violate" can honestly mean:** a guarantee for mechanical rules, inside the tools we control. Not for
judgment rules, and not for anything a model does outside those tools.

In mode A, the program-run locks are **hooks**: for example, refuse any file edit unless an approved plan exists and
the path is in its allowed list; run a linter after each edit; refuse to finish while a required artifact is missing.
Hooks can intercept tool calls, but the exact blocking behaviour must be checked against the Claude Code documentation
before anything is built on it.

## Pieces to build

A new `skillforge/conductor/` package, shaped like the existing Builder:

- `models`: the task plan, scope ledger, token plan, tier, phase, gate, checkpoint, rule ledger.
- `intake`: the checklist per task type, with verified quotes.
- `sizing`: tier from graph facts.
- `tokens`: estimates, graph slices, budget; later, real usage.
- `rules`: rule sources, the mechanical/judgment split, checks.
- `gates`: artifact checks (also as scripts that run in the sandbox).
- `session`: the state machine (working, awaiting answers, awaiting approval, blocked, over budget, done), stored in the database.
- `export`: the skill suite, scripts and hooks for Claude Code.

For a native run (B) the model layer needs one new thing. Rather than free tool-calling, use **structured actions**: the
model returns one validated action ("read this slice", "propose this patch"), code checks it against the rules and the
budget, then runs it. That fits our rule, works with every provider we support, and keeps all control in code.

## Build order

| Step | What | Check |
|---|---|---|
| **C1 Task Plan (read-only)** | Prompt (and optionally a repo) in; scope ledger, tier, rule ledger and token plan out; the UI shows it for approval. Writes nothing to the repository | Offline with a mock model; once live with a real model |
| C2 The suite | Phase skills, artifact contracts, the token-plan script and the rule ledger file, built by the existing Builder, saved as one suite | The existing checks; each phase tried alone |
| C3 Enforcement export | **Built in part (slice AQ, [enforcement.md](enforcement.md)):** one hook in the suite plugin that keeps Claude's file tools to the plan's allowed files and writes the phase files in order, only when the person ticks it (the hook runs on their machine: it is inside the plugin, so no setting is written). **Built in part too (slice BM, [permission-suggestions.md](permission-suggestions.md)):** every suite holds a data file of Claude Code `permissions` made from the plan (the allowed files in `allow`, the sensitive ones in `ask`, a fixed net of secret-file names in `deny`) that the person can copy into their own settings; nothing applies it. **The approval marker is built** (slice BN, [approval-marker.md](approval-marker.md): a second hook records the approval the person types, `approve <task> <phase>`, as a marker tied to the file's SHA-256, and the guard waits for it; a record, not a signature, and a shell command can still write one). **Three stops are built as the runner's own, not as hooks:** the **budget stop** (slice AS, [runner.md](runner.md)), the **diff-size stop**, the size of the change as a third budget (slice AT, [runner.md](runner.md)), and the **test-failure stop**, the same test newly failing in two of a run's checks (slice AW, [check-loop.md](check-loop.md)) | Hook behaviour checked against the docs and **real Claude Code runs** (blocked, allowed, order, no Python, path tricks, and a shell write that is NOT seen) |
| C4 Cross-phase traceability | **Built (slice AR, [traceability.md](traceability.md); since slice BK a small fix also has its own results check, `--results`, [trace-results.md](trace-results.md)):** a fixed script, shipped in suites with a requirements phase (and, for the results check, in a tier 1 suite) and run by `skillforge trace`, reads the four files an agent writes (requirements, design, tasks, test results) and says whether the **references line up**: criterion, design section naming allowed files, task, a named test that exists, a reported result. It never says the work is right | Offline, plus a real Claude Code agent that wrote the four files from the guides alone |
| C5 Native runner | **Built in part (slice AS, [runner.md](runner.md)): the read-only runner.** The structured-action loop (read, list, propose an edit, ask, finish; one action at a time, each judged by code first), checkpoints in the page (a question, a budget at 80%; a run is a saved row that waits as long as a person takes and resumes after a restart), a budget from real usage counts (what the provider reports, or an estimate that says so) beside the plan's own reading budget, and every edit kept as a diff and never applied. **Slice AT adds** ([runner.md](runner.md)): edits as small changes (`replace_text`, any file up to 400,000 characters), stopping a run that is working, and "the change grows much larger than planned" as a third budget (lines changed, by the plan's tier). **Slice AU adds** ([check-the-change.md](check-the-change.md)): a person can **check a run's proposed change** on a throwaway copy of the project, with no model: the files are still as the run read them, the patch applies (`git apply --check`), the changed Python and JavaScript files compile, and the project's own `unittest` or Node tests, before and after, in the sandbox (a test that failed before is not blamed on the change; a project whose packages are missing is "could not run", never a failure). **Slice AV adds** ([install-packages.md](install-packages.md)): an optional tick that **installs the project's listed packages** (strict readers; prebuilt wheels only or `npm ci --ignore-scripts`, so nothing from a package runs; public registries only; one confirmation before the names leave the computer) once into a cache that the no-network test box mounts read-only, a `pytest` test command with a strict reader of its output, and tests in a sub-folder. **Built in part, fifth part (slice AW, [check-loop.md](check-loop.md)): a run's model can ask for a check of its own change and read the result.** One new action, `check_change`, allowed only when the person ticked it (and a second confirmation that the end of the test output goes to the model and that its code runs in the sandbox before anyone reads it); code gates it (nothing proposed, nothing changed since the last check, at most 3 checks, enough reading budget), runs slice AU's check unchanged, writes what the model is shown, and **stops the run when the same test newly fails in two of its checks** (the third stop rule; decided by code from test names, never by the model). **Built in part, sixth part (slice AX, [apply-change.md](apply-change.md)): the finished run's change can be applied to the person's folder with an exact Undo. Seventh part (slice AZ, [branch-commit.md](branch-commit.md)): the applied change can be put on a new branch as one commit**, made with git's low-level commands in a scratch index, only through an isolated, allow-listed `git` (nothing pushed, signed or run through hooks; the person's branch, index and files stay as they were). **Not built:** pushing the branch or opening a pull request; a real model has not yet been seen to trigger the same-test stop | Offline plus live (one real run, [runner.md](runner.md#what-was-measured)) |

## Limits to say out loud

- **A skill is guidance.** In Claude Code only hooks and permissions are enforced.
- **Token numbers are estimates** until real usage is recorded, and each provider counts differently.
- **Running a project's tests in our sandbox is limited**: no network, so no installing dependencies, and compiled languages
  are not runnable. Real "implement and test" needs a project-specific build area, which is on the backlog.
- **Natural-language rules are hard to turn into checks.** Expect many to stay advisory.
- **Too many questions is a failure too.** The stop triggers need tuning on real tasks.
- **A big surface.** Start read-only (C1) and measure before adding anything that changes files.
- Do not test on confidential repositories with a hosted model.

## Step C1: what is built (read-only Task Plan)

```powershell
cd backend
python -m skillforge plan "Add a --json option to the 'library list' command in cli.py. Do not change any other command." --repo C:\path\to\repo
python -m skillforge plan "..." --repo C:\path\to\repo --no-ai --type bugfix   # sends nothing anywhere
```

It reads and changes **nothing** in the repository and runs nothing. It prints a plan with: what the request contains
(each item with the person's own quote, verified), what it does **not** say (questions, blocking ones first, and
assumptions that are never used until approved), the tier and **why**, the phases and when each is done, the rules that
apply (with file and line, all marked "not enforced yet"), the token plan, and a list of what was **not** checked.
Options: `--tier N` (can only raise; lowering needs `--allow-lower` and is recorded), `--budget`, `--sensitive GLOB`,
`--json`, `--save FILE`, `--file FILE`.

| Part | Decided by | Notes |
|---|---|---|
| What the request contains, gaps, assumptions, files to create | The model reads; **code verifies** every quote, every named target and every new path | A claim without a quote in the person's words is dropped, and the plan says so |
| Which files and functions the request names | **Code**, from the graph | A plain word such as `build` is never taken for code; a name matching several places (a function, or a file name such as `pipeline.py` that two folders have) is ambiguous: not measured, and asked about, with the matching places listed (up to five). A file name that matches one source file and a test file means the source file |
| Questions the graph can answer (where a named thing is, which file a new test goes in) | The model **labels** each question; **code judges** the label against the graph, and a settled question is shown with its fact, not asked | Only with exactly one candidate, and only when the question itself asks where; a wrong label can still settle a question it does not fit, so the page shows the whole question and "(was a blocking question)". [settled-questions.md](settled-questions.md) |
| The tier | **Code**, from the highest of: kind of task, files reached by proven links, a **high** risk rating, sensitive paths, risks the person named | Every signal is shown with its evidence. The tier reflects only the code the request names |
| The phases and stop triggers | Fixed tables | `skillforge/conductor/process.py` |
| Which rules apply | The model **chooses by id** among the rules parsed from `CLAUDE.md` / `AGENTS.md`; an id that does not exist is dropped | Rules in the prompt itself are added with the person's quote |
| The token plan | **Code** | Rule files, then exactly the named functions (graph line ranges), then proven neighbours, then at most 3 of the most relevant tied tests; a budget by tier; a hint when naming a function would be cheaper |

**What the model sees** (and the command says so before it sends anything): the task text, the names and places (not the
contents) of the files and functions it mentions, file and language counts, the names of up to 10 files that hold tests (slice CE), and the lines of the rule files. A test
checks that a distinctive string inside a function body never reaches the model.

**Checked:** 79 offline tests, including that a plan changes nothing in the repository and that no file content is sent.
Run live on this repository with Gemini (a feature request with a limit): it split the request into separate items, each
with the person's own quote; raised the one real gap (what JSON structure?) as blocking; and chose the one rule that
applies. It also exposed two weaknesses, now fixed and covered by tests: a path at the end of a sentence did not match, and
the first token plan was far too big.

**A worked example of the token plan** (the same task, "add a `--json` option to `library list` in `cli.py`", planned
reading in estimated tokens; this repository, one run each):

| Plan | Tokens to read |
|---|---|
| First version: the whole `cli.py` and all 11 test files tied to it | 53,260 |
| Only the 3 most relevant tied tests, with a hint that `_run_library` (890 tokens) matches the words | 24,511 |
| The function named in backticks instead of the file: its exact lines, its proven neighbours, 3 tests | 14,037 |

(The same files read whole would cost about 25,300 in the last row.) These are estimates at about 4 characters a token.
The hint is a guess from names, and the savings come from reading less, not from the plan itself costing nothing.

**The web page** is built (slice AM, [task-plan-page.md](task-plan-page.md)), and so is **answering the questions and approving the plan** (slice AN, [plan-approval.md](plan-approval.md)): the page keeps each plan, takes the answers and
the decisions, and records an approval of exactly what was shown (an answer is recorded, not checked), and **making the plan again from the answers** (slice AO, [plan-approval.md](plan-approval.md)): a new plan from the request plus the answers, measured again (also on the command line since slice BJ: `plan --again`, [plan-again-cli.md](plan-again-cli.md)), and **turning the approved plan into skills** (C2, slice AP, [suite.md](suite.md)): one skill per phase as a plugin Claude Code loads, with the plan, the rules and the token plan as data. **enforcement of the allowed files and of the order of the phase files by one hook** (C3 in part, slice AQ, [enforcement.md](enforcement.md); only for Claude's file tools, and it does not see shell commands). **Not built yet:**
the rest of C3 (writing hooks into the person's settings; the approval marker is built, slice BN, [approval-marker.md](approval-marker.md); permission suggestions are built, slice BM, [permission-suggestions.md](permission-suggestions.md); the test-failure stop is built, see slice AW below) and the last part of the runner (C5): pushing the branch or opening a pull request, which needs the owner's decision. **Slice AX is built** ([apply-change.md](apply-change.md)): a person can have a finished run's change written into their own folder, all or none, with every original kept aside and an exact Undo; nothing is committed and no git, process, model or network is used. **Slice AZ is built** ([branch-commit.md](branch-commit.md)): after an apply, one confirmed step puts exactly the applied files on a new branch as one commit, using only an isolated, allow-listed `git` (no push, no hooks, no signing), and leaves the person's branch, index and working files as they were. Installing a project's packages (slice AV) and a model that reads test results (slice AW) are built too. **Slice AU is built** ([check-the-change.md](check-the-change.md)): the proposed change is tried on a throwaway copy, in the sandbox, by code, and one verdict says what was found and what did not run (never that the change works). **Slice AT is built** ([runner.md](runner.md)): the runner edits PART of a file, a run that is working can be stopped, and the diff-size stop is the third budget (lines changed, by tier). **The requirement-to-test chain (C4) is built** (slice AR, [traceability.md](traceability.md)): it checks that the references line up, not that anything is right. **The read-only runner (C5, first part) is built** (slice AS, [runner.md](runner.md)): an approved plan is run by a model one action at a time, code judges each action, every edit is kept as a diff and never applied, and the **budget stop** (the reading budget and a cap on the tokens the provider reports, each pausing at 80% and stopping at 100%) is real. Token numbers in a *plan* are still estimates; a *run* records what the provider reported, or an estimate that says so. **Slice AW is built** ([check-loop.md](check-loop.md)): a run started with checks on may ask for a check of its own proposed change on a throwaway copy, read the result and try again, and the run stops when the same test is newly failing in two of its checks (code decides, from test names). It applies nothing.

## Reference: Polaris, compared and not adopted (2026-11-25)

Polaris (v2026.2.9, a spec-driven development toolkit based on GitHub Spec Kit) was compared with how this project already
works. **Decision: it is not installed in this repository.** It is the prompt-only "option A" from the top of this page: its
steps are instructions to a model, and no code checks the result. Its ideas are still worth reading before C2 to C5.

**Why not installed** (each point was checked on the author's machine, not assumed):

| Polaris step | Already covered here by |
|---|---|
| `constitution` (the project's permanent rules) | `CLAUDE.md`, "Rules for working here" |
| `specify` (interview, then a feature spec) | `docs/superpowers/specs/` |
| `tasks` (work packages) | `docs/superpowers/plans/` |
| `review`, `accept`, `merge` | one final independent review, then the "After each slice" checklist |
| `assess`, `standards` | the product itself: `graph`, `suggest`, `guide` |

- `polaris analyze .` reported this project as type "unknown" with no test framework: it looks at the repository root, and the
  code is in `backend/` and `frontend/`. It wrote nothing.
- `tasks` tells the person to run `/polaris.plan` first, but that command does not exist in the install. A flow that names a
  step that is missing is the kind of fault C4 (traceability) should catch **by code**.
- Each of the `specify` and `tasks` prompts is about 22 KB (roughly 5 to 6 thousand tokens, an estimate at 4 characters a
  token). Token cost is a stated concern here.

**What is worth borrowing, and how this design differs**

| Polaris idea | Could inform | How the Conductor differs |
|---|---|---|
| Two "missions" with their own phases. `software-dev`: research, design, implement, test, review. `research`: question, methodology, gather, analyze, synthesize, publish. (A third, `documentation`, exists; its phases were not read.) | C2 phase skills, and a "research" task type next to feature, bug, refactor, migration, docs | The tier comes from graph facts (blast radius, sensitive paths), not from a model's guess at which mission fits |
| An interview scaled to the size of the request: 1 to 2 questions for a trivial feature, 5 or more for a critical one | The stop triggers in "When it stops and asks"; it supports the limit "too many questions is a failure too" | The number of questions follows the tier and the scope ledger, and a slot counts as answered only with a verified quote |
| One isolated **worktree** (a second folder of the same git repository, on its own branch) per work package | Tier 3 tasks (C3 and C5): try each task-list item apart from the main branch | A change reaches the main branch only after the code-run gates pass |
| A written rules file that every step must follow | The rule ledger's sources (`CLAUDE.md` already counts) | Each rule is marked mechanical (code blocks it) or judgment (a person reviews it) |

## Decisions for the person who owns the project

1. Start with C1, the read-only plan? (recommended)
2. First runtime: export to Claude Code (A), or native (B)? (recommended: A first)
3. Which rule sources count: the repo's `CLAUDE.md`, and any rules server?
4. Which stack to tune the phase templates for first?
5. Batch the questions at the start of a phase, or interrupt as they come?
