# The Runner on real code (slice AT, Task Conductor step C5, second part): design

Date: 2026-12-01. Status: approved by the owner's standing instructions ("Go with your recommendation", "after it completed, start to build on next phase"). The scope (three items) was the owner's choice; **every call below about how it is built is mine**, and says why.

## Why

Slice AS built a read-only runner and measured it. It left three limits, all found by use or by the independent review:

1. **A whole file is proposed at a time**, so a file over 60,000 characters (the command line's `cli.py` is 77,000) can be read but not edited.
2. **A run that is working cannot be stopped**: up to 30 model calls cannot be interrupted except by restarting the server (the review's one deferred finding).
3. **The Conductor's stop "the change grows much larger than the plan said" is not built.** Code can now measure it, because proposed diffs exist.

## Goals

1. The model can change **part of a file** (replace one piece of text with another), so any file the plan allows can be edited whatever its size. The edit is still only a diff and never applied.
2. A person can **stop a run that is working**. It ends at the next step boundary (at most one model call later), keeps what it proposed, and says "you stopped the run".
3. A **third meter, the size of the change** (lines added plus removed across all proposals), against a default by tier. It pauses the run at 80% for the person, and a proposal that would pass the limit is refused in words.

## Non-goals and anti-goals

- **Still nothing is applied and no test is run.** That is slice AU. Saying "applied" or "tested" about anything here would be the failure.
- Not several replacements in one action; not a regular-expression or fuzzy match (the match is exact text, once); not line-number edits.
- Not a way to change the size limit from the page (the tier decides; a person who wants more raises the plan's tier, as for the reading budget).
- Not a kill of a call that is already waiting for the model: a stop takes effect when that call returns.

## The decisions (mine, with reasons)

| Question | Call | Why |
|---|---|---|
| How is a small change written? | A new action `replace_text` with a new field `old_text`: path, `old_text` (the exact text to replace) and `text` (what to put there, may be empty to delete). `old_text` must occur **exactly once** in the file **as it stands now, including this run's earlier proposals to it**; none or many is refused in words (with how many), never guessed | Exact text, once, is the robust form: no line numbers to drift after an earlier edit, no fuzzy matching a model could exploit. The same rule other coding tools use |
| Is the schema still strict? | Yes: `old_text` is a **required** field (an empty string when unused), like the others | The providers use strict schemas. Every helper that builds an action in the tests and in the browser suite's fake model gets the field |
| How are several replacements on one file chained? | The proposal keeps the **full proposed text** (`text`), so the next replacement works on it; the page's view never returns it. At most **400,000 characters** for one file and **1,500,000** across a run's proposals; beyond that a proposal is refused in words | Re-deriving the text from stored diffs would be fragile. The row grows, so it is bounded |
| Line endings, byte-order mark | `old_text` and `text` are matched and written in line feeds, as the model sees a file; the file's own CRLF and BOM are put back by the same code that makes a whole-file diff | One place decides how a file's endings are kept |
| What does `propose_edit` (whole text) do now? | Unchanged, still capped at 60,000 characters; its refusal says to use `replace_text` for a larger file | Smaller blast radius for this slice; a model that rewrites a small file whole still can |
| Who may be edited? | The same rule as every edit: the plan's allowed list, exactly (`check_edit`), at most 20 files | One list for the page, the hook and the runner |
| How does a stop reach a working run? | A **flag on the run's row** (`stop_requested`, migration 0014). The loop asks `should_stop()` at the top of each step and **again after the model answers, before acting on it**, and ends `stopped_by_person`. A stop that arrives while the run pauses (a question, a budget) **wins** over the pause | Cooperative: nothing kills a thread, and a run is always left in a state a person can read. Checking after the call too means a stop never lets one more action happen |
| Restart | A restart fails a working run as before and **clears the flag**; a retry clears it too | A stop asked before a restart must not silently cancel the retry |
| Delete a working run | Still refused, now saying "stop it first" | Deleting a row a job is writing would lose the result |
| What is "planned" for the size stop? | The plan says no size, so the tier stands in for it: **40 / 150 / 600 / 1,500 changed lines for tiers 0 / 1 / 2 / 3**, defaults and not rules, shown in the preview and kept in the row (`max_changed_lines`; 0 in an older row means the tier's default) | The tier is code's measure of how much the task can reach (slice AM), and the reading budget is already by tier. One number a person can read before starting |
| How does the size meter behave? | Like the other meters: at **80%** the run pauses and asks (**Continue** once per meter); a proposal that would make the total pass the limit is **refused in words** (a plain failure, not a refusal of the rules) with the numbers; reaching the limit **does not end the run** (see "Changed after the independent review") | Same pattern, so one rule on the page. A refusal instead of a stop because nothing is applied, so a smaller proposal can still be made |
| Replacing an earlier proposal | The total counts the file's **current** proposal only | A later proposal for a file replaces the earlier one |

## Changed after the first real run of this slice

- **The default model-token floor is 120,000, not 40,000** (slice AS's design said "at least 40,000"). A real run on a plan that listed 73 files cost about 8,000 tokens a call whatever little it read, so the old floor allowed about five calls and a tier 0 run was at 78% after four. The factor (3 times the reading budget) is unchanged: it is loose for tiers 2 and 3, where the 30-step limit ends a run first.

## Changed after the independent review of this slice

The review found no Critical problem, 2 Important and 9 Minor. These calls of the design changed (each fixed test-first; the full account is in `docs/runner.md`, "What was checked"):

- **"Exactly once" now counts overlapping matches.** `str.count` does not, so `aa` in `aaa` was "once" and the first was replaced without a word.
- **A change is spliced into the file's own text at the matched place** and takes the line ending of the line it replaces; the design said the file's endings are "put back", and for a file with mixed endings that rewrote every line.
- **"A file of any size" was wrong: the limit is 400,000 characters** (a file over 1,000,000 bytes cannot be read at all). The wording to the model and the person says so, and a file already over it is refused with its own message.
- **Reaching the size limit does not end the run**: it pauses once at 80%, every further proposal is refused in words, and the model can finish and say what it did. The table above said it stopped.
- **The model is shown the size meter** in every prompt.
- **A change that puts the file back withdraws the proposal; a proposal is dropped when the file changed on disk after it was made** (a fingerprint of the file is kept with each proposal).
- **The stop has no lost window**: a stop that finds the run already paused stops it; pausing is one conditional statement, so a stop that lands first wins. A failing stop check does not end the run. `RunSetup.max_changed_lines` is required, so a caller that forgets the limit fails loudly.
- **Written down, not changed:** a run saved before this slice gets its tier's default limit when it goes on (one that had already changed more lines ends at once); the size meter counts lines, so one very long line counts as one; the proposed text kept in the row (up to 1.5 million characters) is rewritten at every step.

## Approaches considered

- **A. Exact-text replace, once (chosen).** Described above.
- **B. Edits by line range** (replace lines 40 to 52 with this). Simple to say, but numbers drift after the first edit to a file and a model counts lines badly. Rejected.
- **C. Let the model write a unified diff.** A hand-written diff that does not apply is the commonest failure of this approach, and checking it is more code than applying exact text. Rejected.

## What is built

- `conductor/actions.py`: `Action.old_text` and the `replace_text` kind, `replace_in(...)`, `Proposal.text`, the size caps, a shared builder for the diff.
- `conductor/runner.py`: the action, the prompt, `should_stop`, the third meter (`max_changed_lines`, `acked` may now hold `"change"`), `meters()`.
- `builder/task_runs.py`, `db/models.py`, migration `0014_task_run_stop_and_size`: the two columns, `stop` for a working run, the size cap by tier, the preview and the view.
- Page: a **Stop** button while working, the third bar, wording. Docs: `docs/runner.md`, the Conductor and roadmap rows.

## Checks

Offline tests (scripted model), deliberate breaks of each new guard, the browser suite extended (a stop while working; an edit of a large file by replacement), the full backend and web suites, **one real run on a file over 60,000 characters** (the command line's `cli.py`, which AS could only read), and one independent review at the end (about 170,000 tokens, said before it starts).
