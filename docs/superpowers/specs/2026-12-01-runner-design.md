# The read-only Runner (slice AS, Task Conductor step C5, first part): design

Date: 2026-12-01. Status: approved by the owner ("Go with what the best approach", after the short design with approaches A, B, C). Every call below that the owner did not make is mine and marked as such.

## Why

C1 plans a task, C2 turns the approved plan into skills, C3 (in part) guards the file tools, C4 checks that the written artifacts line up. All of that **guides a model that somebody else runs**. Nothing in SkillForge ever runs the work itself, so three stop triggers of the Conductor design cannot exist yet: the reading budget ("80% used or exceeded"), "the change grows much larger than planned" and "the same test fails twice". They need **run results**, and only a runner produces those. The engine already records real input and output tokens for every model call, but the Conductor does not read them.

This slice builds the runner's loop, its judging code, its budget stop and its checkpoints, **without changing a single file of the person's**. It is the same step the canary scan took (a simulated loop with fake tools) with real read tools and one new kind of output: proposed edits kept as diffs.

## Goals

1. From an **approved, unchanged** plan, run a loop in which a model answers **one structured action at a time**, and **code judges every action before anything happens**.
2. Actions are a closed list: read a file (or lines of it), list a folder, propose an edit (kept as a diff, never applied), ask the person, finish.
3. **A budget stop from real counts**: the plan's reading budget and a cap on the tokens the model's provider reports, each pausing at 80% for the person and stopping at 100%.
4. **Checkpoints that survive a reload**: a run is a saved row; a question or an 80% pause waits for the person for as long as it takes, and a run the server lost can be resumed from its saved steps.
5. A page section (on the Task Plan page) that says **before anything is sent** that file contents will leave, shows the run as it goes, and hands over the diffs as a `.patch` file.
6. Every claim bounded: it never says a proposal is right, it applies nothing, it runs no test, and its report lists what did not run.

## Non-goals and anti-goals

- **Nothing is applied.** No write, no delete, no command, no network, no test run. A tool that "only reads" but could be talked into writing would be the failure. (Applying edits in a worktree and running tests in the sandbox is approach B: a later slice, after this one has been measured.)
- **Not "the work is done".** `finished` means the model said it was finished. A diff that applies cleanly is not a diff that is right.
- Not a security boundary for secrets: a secret in a file with an ordinary name can still be read and sent to the model. The page says so and asks first.
- Not hosted. The runner reads a folder on the server and spends the server's model, so it is off in the hosted version like every route that reads a folder.
- Not several actions per step, not parallel runs of one plan, not a second model checking the first, not a new library.

## The decisions (mine unless marked, with reasons)

| Question | Call | Why |
|---|---|---|
| Where does the loop live? | `conductor/runner.py` (the loop, the prompts, the meters: no database), `conductor/actions.py` (the action schema, the path rules, the diff), `builder/task_runs.py` (rows, locks, background job), `api/task_runs.py` | The same split as the canary (`canary/runner.py`) and the scans (`builder/scans.py`): pure logic that tests can drive with a scripted model, then bookkeeping |
| What does the model see? | The approved plan's Markdown (the request, the answers, the rules, the allowed files) as **data inside a tag it cannot close**, the action menu, and the history of this run. File text comes back inside a tag too | Plan text and file text are written by people: none of it is an instruction. The tag-closing clean-up is the canary's (`_clean`) |
| One action per step? | Yes: `action` plus the fields it needs; a field not needed is an empty string or 0 (the providers use strict schemas, as the canary's `ToolCall`) | Each action is judged alone; the budget is checked between every two |
| How is a **read** judged? | The real path must stay inside the folder; every part that exists must not be a link or a junction; a name that looks like a secret (`.env*` except `*.example`, `*.pem`, `*.key`, `id_rsa*`, `.npmrc`, ...) is refused; `.git` and the dependency folders are refused; a binary or non-UTF-8 file is refused; at most N lines or characters of one read (the rest says how to ask for more) | The two Critical findings of the C3 and C4 reviews were exactly these: a path that escapes through a junction, and a Windows path the check could not see. The rules are a safety net, and the page says what they do not catch |
| How is an **edit** judged? | The path must be in `allowed_files(plan)`, **the list the hook enforces and `rules.md` shows**, compared **exactly with no case folding**; plain name only; the same link and secret rules; at most N proposals of at most M characters | One list for the page, the hook and the runner. An empty list means no edit is allowed, as `rules.md` says |
| A refused action? | Not run. The model is told why, in words, as that step's result; the refusal is recorded and shown. **Three refusals stop the run** | The doc's trigger 2 says "stop and ask". Here nothing is applied, so a refusal is enough, and the person sees every attempt on a file the plan does not allow (and can reopen the plan and add it). Letting the person allow one more file would change an approved plan under its fingerprint |
| What is an edit? | The **whole new text** of one file; code makes the diff with `difflib`, in the file's own line endings. One proposal per path: a later one replaces the earlier (the steps keep both) | Whole text works with every provider and cannot be malformed like a hand-written diff. The patch is checked by `git apply --check` in a test |
| The budget? | **Two meters.** *Reading*: the estimated tokens of file text shown to the model, against the plan's own `token_plan.budget` (same unit, same estimator, so it compares like with like). *Model*: the tokens the provider **reported** for this run's calls (input plus output, `AIService.usage`), against `max_model_tokens`. When a provider reports none for a run, the estimate from the text lengths is used and the run says "estimated" | The plan's budget is about what is read, but each step re-sends the history, so the real cost is a different number. The default cap is **my guess**: 3 times the reading budget, at least 40,000, at most 2,000,000, set on the start form and shown in the preview. The real run measures the ratio and the doc records it |
| At 80%? | The run **pauses** (`paused`, a checkpoint "budget"): the person presses Continue or Stop. After Continue that meter does not pause again; at 100% the run **stops**. Proposals made so far are kept | The Conductor design: "the reading budget is 80% used or exceeded" is a stop that asks. A run never goes past 100% |
| Other limits | At most 30 steps; three refusals; the same action twice in a row ends the run. Out of steps is `stopped`, never `finished` | A loop with no end is a cost bug |
| A question? | `ask` pauses the run with the model's question. The person's answer is **stored as theirs, word for word**, and the model gets it inside a tag. It is recorded, not checked | Like the plan's answers (slice AN): the person's words are theirs, the model's are data |
| Checkpoints and resume | The row holds the steps, the proposals, the meters, the pause and the person's answers. Each background job runs from the saved state until the next pause or end. A server restart fails a working run **retryably**, and a retry continues from the saved steps | A pause that depends on a thread staying alive would be lost on every restart |
| Starting | Only from a plan that is **approved and intact** (the fingerprint still made by the kept record: the check the suite uses), **and again at every resume**: reopen the plan while a run is paused and the resume is refused | An approval is what makes a run allowed; withdrawing it must stop one |
| The folder | Given again at the start (a plan never keeps one), must be the repository the plan was made for (the same name check as "Plan again"), and **kept in the run's row** so a paused run can resume. It is **never in any answer**: a run is shown by the repository's name | A resume needs the folder. The database is the owner's, on their own machine; the owner's path is already known to the server. Said in the doc |
| What is stored? | Steps (action, what was shown as a summary with sizes, the result's first characters), the diffs (they include 3 lines of context from the file: file text), the person's answers, the meters. **Not** the full text of a file that was read | Enough to see and resume a run; no more of a file than the diffs need |
| Consent | `POST` needs `confirm_contents_sent: true`; the page sends it only after a ticked box that says file contents are sent to the model and that a secret in an ordinarily named file would be too | The plan page's promise is "names and places, never contents". This is the first thing that breaks it, so it asks |
| New model task | `Task.CONDUCT` (tier `code`) | The usage rows, the model choice and the retries apply to it like every other call |
| The outcome | A code from the run, as the scans do: `finished`, `stopped_budget`, `stopped_steps`, `stopped_refusals`, `stopped_repeat`, `stopped_by_person`, `failed`. The sentence is written from the code. The page's last lines say what did not run | The canary's rule: the sentence is made from the code, never the other way round, and "safe" or "right" is never said |

## Approaches considered

- **A. Read-only runner: reads run, edits are only kept as diffs (chosen).** Small and safe; delivers the budget stop and the checkpoints that C3 was missing; measures what a run costs before anything is allowed to change a file.
- **B. Full runner: apply edits in a git worktree and run tests in the sandbox.** The real thing, but much larger. The sandbox has no network and cannot run compiled languages, so tests would often not run at all. It should be built on what A measures.
- **C. A budget meter only, no loop.** Nothing to stop.

## What is built

- `conductor/actions.py`: `Action` (strict schema), the path and secret rules, the edit rule, the diff and the patch text.
- `conductor/runner.py`: the system and user prompts, the history, the two meters, `run_until_pause`, the outcome codes and the verdict sentences.
- `builder/task_runs.py`, `db/models.py::TaskRun`, migration `0013_task_runs`: the row, `start / get / list / answer / continue / stop / retry / delete / patch`, the restart recovery, `working_for`, the erase.
- `api/task_runs.py`: `GET /api/task-runs/preview?plan=`, `POST /api/task-runs`, `GET /api/task-runs`, `GET /api/task-runs/{id}`, `POST .../answer|continue|stop|retry`, `GET .../patch`, `DELETE`. Off in the hosted version.
- `ai/tasks.py`: `Task.CONDUCT`.
- Web: `lib/taskRun.ts` (the rules the page needs: which button is allowed, the meters), `components/plan/PlanRun.tsx` (section 8 of the Task Plan page).
- Docs: `docs/runner.md`, the Conductor and roadmap rows, the README, this file's plan under `docs/superpowers/plans/`.

## Checks

Offline tests driven by a **scripted model** (a provider that returns the next action from a list); deliberate breaks (each rule above removed once: the allowed-file rule, the link rule, the secret rule, the 80% pause, the 100% stop, the intact check, the consent, the tag clean-up, the exact-case rule, the refusal count); `git apply --check` of the patch against a real temporary repository; the web unit tests and a clean typecheck; the browser suite extended with the section; **one real run with the configured model** on this repository (read-only, so it is safe) to measure the two meters and find what no mock shows; one independent review at the end, inline until then (the review is the only costly step: about 150 to 230 thousand tokens, said before it starts).

## Left to the builder

The exact secret-name list, the size caps (a read, a proposal, the history, the number of proposals), the prompt wording, and the page's layout. They are written down in the plan and in `docs/runner.md`, each with its reason.

## Changed after the independent review (2026-12-01)

The decisions table above is the design as approved. The review found that four of its calls were wrong or incomplete, so the code now differs from the table in these places (each fixed test-first; the reasons are in `docs/runner.md`, "What was checked"):

- **A read that would pass the reading budget is refused in words; it does not end the run.** The table said it "is not shown" and the run stops at 100%. From 52% used, a read worth 48% more ended the whole run with no pause at 80%. Now the model is told how much is left and can ask for less. A run stops when the budget is used up exactly or the model meter reaches 100%.
- **The reading meter counts folder listings too**, not only files: a listing is project text in the prompt.
- **A resume checks the approval's fingerprint**, not only that the plan is approved now. The table said "approved and intact, and again at every resume"; reopening, changing an answer and approving again let a waiting run go on with the new text. `plan_fingerprint` is now read.
- **The rules judge a path's real name**, and refuse a file with more than one name on disk (a hard link). The table's path rules judged only the spelling typed, which Windows short names (`ENV~1`) get around.
- Also: tag-shaped text is removed until nothing is left; a failed call's tokens are counted; a damaged record is refused and not read as an empty run; a Retry may not bring a second live run of one plan.
