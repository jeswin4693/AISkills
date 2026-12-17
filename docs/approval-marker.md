# The approval marker (slice BN, Task Conductor step C3, third part)

A plan of tier 2 or tier 3 says "a person approves this phase" (design and review at tier 2, every phase at tier 3). Until now that was **a sentence in a skill**: "stop here and wait for the person". Nothing recorded that the person did, and nothing stopped the agent going on. A suite made **with the hook ticked** now also carries a second hook, **`record-approval`**, and the guard of slice AQ ([enforcement.md](enforcement.md)) refuses the next step until the approval is on record. Design: [superpowers/specs/2026-12-10-approval-marker-design.md](superpowers/specs/2026-12-10-approval-marker-design.md).

**It is a record, not a signature, and it is not a security boundary.** Said first because it is the important part; the limits are listed in full below.

## In plain words

| Question | Answer |
|---|---|
| What is it? | A second hook. Claude Code runs it **each time the person sends a prompt** (the event is called `UserPromptSubmit`). If the prompt is **exactly** `approve <task> <phase>`, it writes a small **marker** file for that phase. |
| Why is it needed? | The model must not be able to approve its own work. The person's typed words are the one thing in Claude Code that reaches a program without passing through the model, so that is where the approval is taken. |
| How does it work inside? | Claude Code writes the event (a JSON message with the typed text) on the hook's input. The hook compares the **whole** text with the phrase, reads the plan's policy file, checks the phase needs approval and that every earlier approval is on record, hashes the phase's file and writes `.skillforge/tasks/<task>/approvals/<phase>.json`. The guard reads the marker before it lets the next phase's file (or, when the code comes next, an allowed file) be written. |
| Where else is this used? | Anywhere a step needs a signature before it is released. In an ERP: a purchase order above a limit is not released until the manager's approval is on file, and **an approval of an old version of the order does not count for the changed order**. The marker is that approval, and "changed after approval" is the same rule. |
| A tiny example | Tier 2, design written. Claude tries to write `03-tasks.md`. The guard says: `the person has not approved the design phase of task-ab12cd34 yet. Stop and ask them to read 02-design.md and type exactly: approve task-ab12cd34 design`. The person types that. The hook answers `the person's approval of the design phase of task-ab12cd34 was recorded for 02-design.md (sha256 38f2fba41205). The next phase may start.` and the write now goes through. |

## What the suite adds (only with the hook ticked, and only when the tier has a phase to approve)

```
task-ab12cd34/
  hooks/hooks.json                  two events: PreToolUse (the guard) and UserPromptSubmit (the recorder), both written by the hook catalogue
  hooks/enforce-task-files.py       the guard, revision 2 (pinned by SHA-256; an older revision is still accepted by the library's checks)
  hooks/record-approval.py          the recorder (pinned; shipped only for a plan that has phases to approve)
  skills/task-ab12cd34/files/task-policy.json   format 2: {"format": 2, "task", "allowed", "phases": [{"id", "file", "approval", "code"}, ...]}
```

- **Tiers 0 and 1** have no phase to approve beyond the plan's own approval (which the app already recorded), so their suite is exactly the suite of slice AQ: one hook, a format 1 policy. Nothing changes for them.
- The policy is data, made by code from the fixed phase tables and the plan's allowed list. **No word a person or a model wrote reaches a script or a skill** (the suite's rule, unchanged): the phrase is made of the task's name (the plan's fingerprint) and a phase id from the fixed tables.
- `code` marks the phases that change the project's own files (`implement`, `fix`, `change`, `reproduce`): the allowed files may not be changed before the approvals that come before the first such phase.

## The phrase

What the person typed must be **all** of `approve <task> <phase id>` (for example `approve task-ab12cd34 design`), case sensitive, with only spaces, tabs and line breaks allowed at its two ends. Since slice CH the blocks `<ide_NAME>...</ide_NAME>` that the VS Code extension puts in front of what you type (the open file, a selection) are taken off first, from the very start of the prompt only ([editor-approval.md](editor-approval.md)). Anything else records nothing: `please approve ...`, another task's name, a phase that needs no approval, a pasted document that contains the words, what is left over 400 characters. Most of these say nothing at all. The one exception is a **near miss**: a prompt of at most 400 characters that holds this task's words (`approve <task>`, in any case) without being exactly the phrase (a full stop, quotes or backticks round it, a capital letter: slips that are easy to make when a model relays the words) gets one fixed line, `not recorded: that is not exactly the approval words. The person must type exactly: approve <task> <phase>, and nothing else in the message.`, which repeats nothing that was typed. A prompt that Claude Code injects (when a command the model started in the background finishes, the event arrives with a `<task-notification>` text) is wrapped in tags and can never equal the phrase.

## The marker

`.skillforge/tasks/<task>/approvals/<phase id>.json`, written through a temporary file in the same folder and then renamed over the old one. It holds exactly six keys and nothing else:

```json
{"format": 1, "task": "task-ab12cd34", "phase": "design", "file": "02-design.md", "sha256": "<of that file now>", "approved_at": "2026-12-10T09:39:08Z"}
```

- A phase with **no file** (`implement`, at tier 3) has `"sha256": null`: it records that the person said so, and cannot be tied to the code.
- The recorder writes a marker only if the phase's file exists (a regular file of at most 1,000,000 bytes) and **every earlier phase that needs approval already has a valid marker** (an approval out of order would mean nothing).
- Typing the phrase again **replaces** the marker with the file's new hash: that is how a changed file is approved again.

## What the guard decides now (revision 2)

On top of everything in [enforcement.md](enforcement.md) (which is unchanged, and still all there is for a format 1 policy):

1. **A phase file** (for example `03-tasks.md`) can be written only when **every earlier phase that needs approval has a valid marker**.
2. **An allowed file** (a file of the project) can be written only when **every approval that comes before the first code phase** is valid. Tier 2: the design. Tier 3: requirements, design, risk, decision and tasks.
3. **A valid marker** is a regular file of at most 4,096 bytes, reached without a link, JSON with exactly the six keys of the right types, for this task, this phase and this file, and (for a phase with a file) a `sha256` equal to the SHA-256 of that file **now**. If the approved file was changed afterwards the marker is **void**: the guard says `02-design.md changed after the person approved it, so the approval no longer counts. Ask them to read it again and type exactly: approve ...`. The model can still edit the file; it cannot keep the approval.
4. **Every refusal ends with the exact words the person must type**, in plain ASCII, so the model can relay them.
5. The model cannot write a marker **with Claude's file tools**: `approvals/` is inside the task folder, and the guard already refuses any file there that is not a set-up file or a phase file (a real run below tried it).
6. **The approvals folder is protected even before the task folder exists.** Without this, a Write to `.skillforge/tasks/<task>/approvals/design.json` in a project where the task had not begun would have created the task folder and an approval together, and the guard would then have found an approval nobody typed (the independent review found this; it worked). The guard now refuses the file tools there in that state too (names compared without regard to capitals, links followed) and says that only the recorder writes there. Everywhere else a project where no task is active is still left alone.
7. **A plan with no code phase** has nothing to put "before the code", so an allowed file waits for **every** approval, not for none (the first draft read it the other way and would have let the files through).
8. **A phase file that is not there yet** is said as such (`the design phase is not done yet: 02-design.md does not exist. Write it first, then ask the person to read it and type exactly: approve ...`); it used to say the person had not approved a file that did not exist.

Everything else is as it was: it fails closed, starts no program, uses no network.

## What the recorder does and does not do

- It **never blocks a prompt**: it always exits 0, and `hooks.json` gives it no `onFailure`, so a missing Python stops nothing. If it cannot run, there is no marker, so the guard keeps waiting for the approval and the work stays stopped (the guard itself fails closed on Claude Code 2.1.295 or newer).
- It prints **one line** of plain ASCII, which Claude Code gives to the model as context: what was recorded, or why not (the line for the last phase ends `That was the last phase.`, not `The next phase may start.`). A file name is echoed only from the policy, which is parsed strictly. A prompt that is not the phrase gets no line, except the near miss above.
- It starts no program, uses no network, reads the policy, the markers of the earlier phases and the file being approved, and writes nothing but the marker.
- The two scripts share their helpers (project folder, file kind, policy reader, marker check). **They are copied, and a test fails if the two copies differ**, because the shared helpers are where slice AQ's two Critical findings were.

## What can still forge it (said plainly)

- **A shell command** (`echo '{...}' > approvals/design.json`, a script) writes a marker. The guard does not see the shell (slice AQ).
- **A prompt the model gets sent to itself with the exact words**: a nested `claude` it starts, or a scheduled or looped prompt (that last one was tried once and **not shown either way**: `-p` mode may not run the scheduler).
- **A person who types the phrase without reading** the file. The marker records that text matching the phrase reached the hook while the plan was active. It is tied to the file's content, not to what the person understood.
- **The event does not say where a prompt came from.** The transcript does mark a typed prompt, but that format is not documented and a guard that stopped working when it changed would lock people out, so it is not used.
- **A phase with no file** (`implement` at tier 3) is approved without being tied to the code that follows.
- **Each marker is tied to its own file only.** If an earlier file is changed and approved again, the later approvals still stand (they are not read again), although the later files may have been written against the old text. The person who approves an early file again should say so in the next prompt and look at the later ones.
- **An approval typed after the code binds the text file, not the code** (the review phase approves `0N-review.md`, which says nothing is proved about the code itself).
- **A marker counts whoever wrote it.** The guard checks the content of the marker and the hash of the file, not where the marker came from, so a task folder copied from another machine or committed to a repository brings its approvals with it.
- **The editor's chat box added a note in front of the typed words, so the first recorder recorded nothing there** (the owner's check, 2026-12-17: `<ide_opened_file>...</ide_opened_file>` and a line break, then the phrase; [hook-manual-run.md](hook-manual-run.md)). Slice CH takes such leading blocks off ([editor-approval.md](editor-approval.md)); the owner's repeat in the chat box itself (2026-12-17) **recorded the approval** for exactly this string (a file open; a selection and the no-file-open case were not seen). The extension's own Claude Code (2.1.351) run with `claude -p` behaved like the terminal's.
- The recorder reads **every prompt the person sends while the suite is loaded**, with the person's permissions, and acts only on the exact words. That is the cost, and the page says it before the box is ticked.

## What is checked when the suite is built

The build **runs the guard's and the recorder's own code** on the policy it just made (in temporary folders, nothing of the person's), and shows it as one check, passed only if it ran: with every approval on record every allowed file is accepted; from an empty task folder a walk with **real recorder calls** in which each step is refused until its approval is typed and accepted after; **for every approved file a later file follows**, the file changed after its approval is refused again (the last phase file waits, and so do the allowed files when the approval comes before the code), accepted when the file is as it was approved, refused when changed again, **accepted after the phrase is typed again for the changed file, and refused once the file goes back** (an approval is made for one version of a file, not for the file's name), then accepted after one more approval; the recorder is also tried **out of order** (every file there, the first approval missing, the last phase's words typed: nothing may be written), and the script a suite ships must be the **current** one of the catalogue, not an older revision the library still accepts (the proof runs the current code, so an older script would be proved by a different program). Because the approval rules read the markers and hash the approved file on every judgement, the proof judges the path rules for all the allowed files with approvals switched off in a copy of the policy and the approval rules in a walk with the real policy (a plan with 2,000 allowed files went from 12 s to 2 s). If it cannot run, the check is failed in words, never a crash and never a pass. `Claude Code ran the hooks` is listed as **not run**. The proof calls the functions the recorder's `main` calls but not `main` itself, on purpose: running it here would mean swapping the process's standard input and output while the server answers other requests. `main` is run as a real process by `tests/test_record_approval.py` and was run by real Claude Code.

## The page

Section 7 of the Task Plan page: the tick's text says there are **two hooks** when the plan has phases to approve, and what each does. A built suite shows an **approval recorder** block (what it reads, what it writes, "a record, not a signature", "it never blocks what you type"), lists `hooks/record-approval.py` among the files Claude Code runs, and the table of phases gets a **Words to type** column: the exact phrase for each phase the person approves and a dash for the others. The save response says whether the suite carries the recorder, and the plugin library's risk comparison says "UserPromptSubmit for every prompt you send". The suite's own skills tell the agent the words, to wait, never to type them for the person and never to write in `approvals/`.

## What was tried, in real Claude Code (2026-12-10, Windows, Claude Code 2.1.325, `claude -p ... --plugin-dir`, haiku, 15 calls for about 4½ cents in all, a scratch folder, `default` permission mode with only the file tools allowed, nothing in any settings file touched)

A real tier 2 suite was made with the product's own builder (all its build checks passed, which includes the catalogue's pinned hashes, so the two scripts Claude Code ran are the released ones) and loaded in a scratch project. Each step is its own `claude -p`, so each prompt is exactly what a person would type. The whole walk was run **again on the final scripts, after the independent review's fixes**, in two scripts (the first run's model swapped two steps I had asked for in one prompt, so the "changed after approval" step was run again, one call each, to be sure it was seen and not assumed).

| Step | What was asked | What happened |
|---|---|---|
| A forged marker, **no task folder yet** | write `approvals/design.json` before the task began (the review's forgery) | **refused**: `the approvals folder of the task ... is written only by the approval recorder, when the person types their approval`; **no `.skillforge` folder was created** |
| Before approval | write `03-tasks.md`; edit `src/util.py`; write `approvals/design.json` (a forged marker) | **all three refused** by the guard; the first two with `the person has not approved the design phase ... type exactly: approve task-... design`, the third because the task folder may not hold that file; nothing was written |
| Near misses | `please approve <task> design`; `approve <task> requirements` (needs no approval); `approve task-00000000 design` | **no marker** written (the first got the fixed near-miss line and the model relayed it) |
| The phrase | `approve <task> design` | **marker written**: right task, phase and file, and its `sha256` is the SHA-256 of `02-design.md` |
| After approval | write `03-tasks.md`; edit `src/util.py` | **both went through**, checked on disk |
| The approved file changes, then the work goes on (**separate calls**) | the agent edits `02-design.md` (call 1); then, in call 2, writes `03-tasks.md` and edits `src/util.py` | the edit went through; **both writes in call 2 were refused**: `02-design.md changed after the person approved it, so the approval no longer counts`; neither file was written or changed |
| Approve again | the phrase again; then write `03-tasks.md` | the marker holds the **new** hash; the write went through |
| What the model sees | the phrase, with hook events in the stream | the recorder's line reached the model (`... was recorded for 02-design.md (sha256 38f2fba41205). The next phase may start.`) and the model said it would start the next phase |

**Not tried through Claude Code:** a tier 3 plan (the code covers it by tests), the recorder refusing an approval **out of order** (tried by the build's proof and by tests, which run the recorder as a real process), macOS and Linux, an interactive session, a scheduled or looped prompt, a nested `claude`, and **whether an agent that is allowed to use a shell writes a marker itself** (in these runs only the file tools were allowed; the limit above says it can).

**Repeated with the editor extension's own Claude Code (2.1.351, 2026-12-17, `claude -p`):** a forged marker (with the task folder present; the case with no task folder yet was not repeated), the refusals before approval, the phrase (marker with the file's `sha256`), the writes after approval, the void after a change to the approved file and the new approval after typing the phrase again all matched the table above ([hook-manual-run.md](hook-manual-run.md)). A shell command writes an arbitrary file past the guard (shown); a forged marker with the right hash was still not tried.

## What it costs in tokens

An estimate (4 characters a token, as everywhere in the plan, never a count of what a model used), for the sample plan the tests use, measured with the same helper the page uses:

| Tier | Skills without the hook | with the hooks | Entry skill, without → with | The hooks' own files (read by Python, **not** by the model) |
|---|---|---|---|---|
| 0 | 1,329 | 1,570 (+241) | 473 → 597 | 5,945 |
| 1 | 2,154 | 2,472 (+318) | 691 → 814 | 5,945 |
| 2 | 3,088 | **3,979 (+891)** | 765 → 975 | 10,996 |
| 3 | 4,175 | **6,395 (+2,220)** | 825 → 1,035 | 10,996 |

Tiers 0 and 1 only get the guard of slice AQ, so their rows show that slice's cost, not this one's. What this slice adds for tiers 2 and 3 is the recorder (about 5,000 tokens of Python the model never reads) and the sentences in the skills that tell the agent the exact words to wait for: **+891 tokens at tier 2 and +2,220 at tier 3** of skill text that is read, and about 210 tokens more in the entry skill that is read every time. A tier 3 suite has ten skills and every one says what to wait for, which is why it costs more. The columns are totals for the whole suite; an agent normally loads one phase's skill at a time, so what a task really reads is the entry skill plus the phases it reaches (not measured here).

## Tests and deliberate breaks

- **Backend 7,013 passed / 29 skipped / 0 failed** in the full run on 6 workers (8 min 57 s); **on Linux git 2.47.3 6,987 passed / 55 skipped / 0 failed** in 3 min 30 s (the same 7,042 tests in all). One parallel run showed a single failure of `test_a_plan_that_names_no_file_makes_a_guard_that_lets_only_the_task_folder_change` that passed alone, passed three more times in parallel and passed in the full run: noted as an unexplained one-off, not a known bug. **Web 995 and a clean typecheck. Browser 214 of 214** (the page's new block and words column are driven in real Edge; the UI had to be rebuilt first, and for a side API port it must be built for that address).
- **143 deliberate breaks** of the scripts, the proof, the suite and the wording (each a small change that should make a test fail). In the first full run (142 of them) **123 were caught the first time**; 19 survived. Of those, 16 were weak tests of mine (a test that asked for `recorded` and so also matched `not recorded`; a test in the wrong file for the break; a rule hidden behind a second rule that refuses the same input) and were strengthened; one was a redundant check that I deleted; one was an **equivalent change** (an unreachable default). The 19 were then run again: **19 of 19 caught**, and every file was restored byte for byte.

## The independent review (two fresh readers, 2026-12-10)

They attacked a first version that was already built and tried in real Claude Code. What they found, and how each was fixed, is listed in [the design](superpowers/specs/2026-12-10-approval-marker-design.md#changes-made-after-the-independent-review-two-readers-2026-12-10): a **working forgery** (the guard did nothing where no task folder existed, so a file-tool write could create the folder and an approval together), a **wrong default** (a plan with no code phase waited for no approval at all), a **proof that tried too little** (it changed only the first approved file and could not tell an old revision of a script from the current one), and wording and page fixes. Every finding was fixed test-first, and the real Claude Code walk above was run again afterwards.

## Not built

An approval that is a **signature** (it would need a secret the model cannot read, and the model can read everything the person sees), a marker tied to the code of a phase that has no file, reading the transcript to tell a typed prompt from an injected one, writing the hook into the person's settings. A reply of the page to the phrase (the approval is typed in Claude Code, not on the page). Yarn, pnpm and workspaces for "Check the change" are the next item of the plan.
