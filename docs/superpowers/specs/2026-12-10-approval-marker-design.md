# Design: the approval marker (slice BN, Task Conductor step C3, third part)

Date: 2026-12-10. Written by me (the owner handed the next step to me). Builds on [enforcement.md](../../enforcement.md) (slice AQ) and [permission-suggestions.md](../../permission-suggestions.md) (slice BM, whose probe found that a prompt hook can read what the person typed).

## Intent, in plain words

A tier 2 or tier 3 plan says "a person approves this phase" (design, review, and at tier 3 every phase). Today that is **a sentence in a skill**: "Stop here and wait for the person to approve". Nothing records that the person did, and nothing stops the agent from going on. This slice adds a **record** of the approval, made only when the person types an exact phrase, and makes the guard of slice AQ **refuse the next step until the record exists**.

Real-world picture (ERP): a purchase order above a limit needs a manager's signature before it is released. The system does not just show "waiting for approval": it **refuses to release** the order until the signature is on file, and a signature on an old version of the order does not count for the changed order. The marker is that signature, and "changed after approval" is the same rule.

## What was tried first, in real Claude Code 2.1.325 on Windows (haiku, a few cents)

1. A plugin `UserPromptSubmit` hook receives `prompt` (the text typed, word for word), `cwd`, `session_id`, `transcript_path`, `prompt_id`, `permission_mode`; `CLAUDE_PROJECT_DIR` is set. (Slice BM's probe, repeated here.)
2. **The hook also fires for prompts the system injects**: when a command the model started in the background finished, the hook ran again with a `<task-notification>...</task-notification>` text as its `prompt`. That text holds the command's id, its output file's path and a summary made from the **description the model gave the command**. It does **not** hold the command's output.
3. **The event does not say where a prompt came from.** Its keys are `cwd, hook_event_name, permission_mode, prompt, prompt_id, scratchpad_dir, session_id, transcript_path`. The session transcript does mark a typed prompt (`promptSource`, `turnOrigin`), but that is an undocumented format, and a guard that stopped working when it changed would lock people out. **This design does not use it.**
4. A prompt the model **schedules for itself** (a cron or wake-up tool) would arrive as a bare user turn. One probe asked for it in `-p` mode: the model answered "done", no bare prompt reached the hook in 80 seconds, and `-p` mode may not run the scheduler at all. **Not shown either way. Said as a limit.**

## Goals

1. When the person types **exactly** `approve <task> <phase>` (for example `approve task-ab12cd34 design`) and that phase needs approval, a hook (**`record-approval`**, event `UserPromptSubmit`) writes a **marker** for that phase: the task, the phase, the file it approves, the **SHA-256 of that file's content at that moment** and the time.
2. The guard (**`enforce-task-files`**, revision 2) then, while a task is active:
   - refuses to write a phase's file until **every earlier phase that needs approval has a valid marker**;
   - refuses to change an allowed (code) file until **every approval that comes before the first code phase** (`implement`, `fix`, `change`, `reproduce`) is valid. Tier 2: the design. Tier 3: requirements, design, risk, decision, tasks. Tiers 0 and 1: nothing (their only approval is the plan's own, which the app recorded);
   - says in its refusal **the exact phrase the person must type**.
3. **A marker is valid only for the content it was given for.** If the approved file is changed afterwards, the marker no longer matches and the guard asks again. The model can still edit the file; it cannot keep the approval.
4. The model cannot create or change a marker **with Claude's file tools**: a marker sits in `approvals/` inside the task folder, and the guard already refuses any file there that is not a set-up or phase file.
5. Built by **code**, nothing a person or a model wrote reaches a script or a skill (the suite's rule). The phrase is made of the task's name (the plan's fingerprint) and a phase id from the fixed tables.
6. Only for suites made **with the hook ticked**, and the recorder is shipped **only when the tier has a phase to approve** (tiers 2 and 3). A tier 0 or 1 suite is the suite of slice AQ, with the new guard script and a format 1 policy.

## Non-goals and anti-goals

- **Not a signature and not proof the person read it.** It records that **text matching the phrase reached the hook** while the person's plan was active. It binds to the file's content, not to what the person understood.
- **Not a security boundary.** Anything that can run a program (a shell command, a script, a nested Claude session) can write a marker file or send the phrase. The guard does not see shell commands (slice AQ). Said on the page and in the docs, in these words.
- **No change to the plan's own approval** (slice AN) and none to the app's database.
- **No use of the transcript, no reading of anything the person did not type**, no network, no model, no new library, no migration, no new route.
- **Does not block a prompt, ever.** The recorder only records and reports. If it cannot run, there is no marker, and the guard (which fails closed) is what stops the next step.
- **Does not approve code after the fact.** A marker for a phase with no file (`implement`) records that the person said so; it cannot be tied to the code.

## Approaches considered

| | What | Why not / why |
|---|---|---|
| A | **A recorder hook on the person's prompt + the guard reads markers** (chosen) | The only place in Claude Code where the person's own typed words reach code; the guard already exists and already stops the file tools; a marker bound to a hash is checkable by code |
| B | The model writes "approved" in a file after the person says yes | That is the failure this slice removes: the model would approve itself |
| C | The app's page records the approval (like the plan's) | The page is not in the loop while Claude works in a project; a second place to look, and no way to stop a file tool |
| D | A challenge code only the person sees | The model reads everything the person sees; no secret exists to hold back |

## Decisions (mine, with reasons)

| Question | Call | Why |
|---|---|---|
| The phrase | Exactly `approve <task> <phase id>`, case sensitive, the **whole** prompt after removing spaces and line breaks at both ends | A notification's text is wrapped in tags and can never equal it (fact 2); a pasted text that merely contains it does not count; the person is told the exact words by the guard and the skill |
| Where the marker lives | `.skillforge/tasks/<task>/approvals/<phase id>.json` in the project | Next to the files it approves; the guard already refuses a Write/Edit there; visible to the person; deleting it withdraws the approval |
| What the marker holds | `format`, `task`, `phase`, `file`, `sha256` (or `null` for a phase with no file), `approved_at` (UTC, seconds); nothing else | The guard parses it strictly: any other key, type or length makes it invalid, never "probably fine" |
| Policy | **Format 2**: an ordered `phases` list of `{id, file, approval, code}` in place of `phase_files`; the guard still reads format 1 exactly as before | The 620 tests of slice AQ stay as they are and keep protecting the old behaviour; a suite with nothing to approve changes nothing |
| One script or two | Two pinned scripts, `enforce_task_files.py` (revision 2) and `record_approval.py`; the helpers they share (project folder, file kind, policy, marker check) are **copied, and a test fails if the copies differ** | Each file stays one short, readable thing; the shared helpers are where slice AQ's two Critical bugs lived, so a drift must fail loudly |
| Order of approvals | The recorder records a phase only if its file exists and **every earlier approval is valid** | A record out of order would be meaningless |
| Recording again | The same phrase again replaces the marker with the file's new hash | The way to approve a changed file |
| What the model is told | The recorder prints one fixed line (it becomes context): what was recorded, or why not. Plain ASCII; a name only if plain | The model then knows it may go on; the person sees it in the transcript |
| `onFailure` | None for the recorder (it "observes") | If it cannot start, no prompt is blocked; the missing marker is what stops the work |
| Refused write of a code file before approval | A refusal in plain words with the exact phrase | The model can relay it to the person |
| Page | The tick's text says there are now **two hooks** when the plan has phases to approve, what each does, and the limits; section 7 lists the phrases per phase | The person decides with the cost in front of them |

## The guard's new rules (revision 2)

For a file the tool call names, after the existing judging (real path inside the project, relative, exact):
1. A **phase file** at position *p*: the existing rule (earlier files exist), then **each approval phase before *p* must have a valid marker**.
2. A file on the **allowed list**: each approval phase before the **first code phase** must have a valid marker.
3. A valid marker = a regular file of at most 4,096 bytes, JSON with exactly the six keys, `task` and `phase` and `file` equal to the policy's, `approved_at` in the one shape, and, for a phase with a file, `sha256` equal to the SHA-256 of that file **now** (the file must exist and be a regular file of at most 1,000,000 bytes); for a phase with no file `sha256` is `null`.
4. Everything else stays as it was: fails closed, no program, no network, one line of ASCII.

## What can still forge it (said plainly)

- A **shell command** (`echo '{...}' > approvals/design.json`, `python -c ...`) writes a marker. The guard does not see the shell (slice AQ).
- A **prompt the model gets sent to itself with the exact phrase**: a scheduled or looped prompt (fact 4: not shown either way) or a nested `claude` it starts.
- A person who types the phrase **without reading** the file.

What it does stop: the agent going on **by itself**, an "approval" in the agent's own words, an approval of a **file that was changed afterwards**, and an **out-of-order** approval, all with a message that names the one thing to do.

## Tests (planned, written first)

- The guard with format 2: every phase file and code file with no marker, a valid marker, a marker for a changed file, a damaged marker (every key, type and length), a marker for another task or phase, a link; earlier approvals missing; the refusal's words; tier 3's `implement` approval without a file; format 1 unchanged (the old test file still passes).
- The recorder: the phrase exactly, near misses (case, extra words, other task, other phase, a notification, a multi-line paste, a very long prompt), ordering, a missing file, a file changed and approved again, a link at `approvals/`, no task folder, a bad policy, the output (ASCII, fixed).
- The two copies of the shared helpers are the same text.
- The suite: the policy (format 2 for tiers 2 and 3, format 1 for 0 and 1), two events in `hooks.json` only when there is something to approve, the recorder shipped byte for byte, the proof (it runs the guard's and the recorder's own code: a marker is written and the guard accepts the next step; a changed file and a missing marker are refused), the skill texts, the README, `describe`.
- The page and the browser suite for the tick's text and the phrases.
- **Real Claude Code**, before and after: the phrase records and the model is told; a Write before approval is refused with the phrase; after the phrase the write goes through; a change to the approved file voids it.
- Deliberate breaks; one independent review (the guard is where slice AQ's two Critical findings were).

## Changes made after the independent review (two readers, 2026-12-10)

The design above was built and tried in real Claude Code first; two fresh readers then attacked it. What changed, and why:

- **The approvals folder is protected when no task is active (Important, a working forgery).** The guard did nothing at all in a project without the task folder. A Write to `.skillforge/tasks/<task>/approvals/<phase>.json` there created the task folder and an approval together, and the guard then found an approval nobody typed. Now the one exception to "inactive means nothing to guard" is a file-tool write under that task's `approvals/` folder (names compared without regard to capitals, links followed). Both scripts changed, so the catalogue pins their new hashes. The guard stays revision 2 (slice AQ's revision 1 is still accepted as an earlier one, so a suite made before this slice is still described); the draft of revision 2 that the reviewers attacked was never released and is not accepted.
- **A plan with no code phase waits for every approval.** The guard read "no code phase" as "the first code phase is phase 0", so nothing was waited for. The default is now the number of phases, and the proof uses the same reading.
- **The proof is stronger.** It used to change only the first approved file. It now goes through every approved file a later file follows (change, restore, change again, new approval, go back, approval again), tries the allowed files after a change, types a later phase's words while an earlier approval is missing, and refuses a script that is an older revision (the proof runs the current code). It does **not** run the recorder's `main` (that swaps standard input and output for the whole process; a real process runs it in the recorder's own tests).
- **Wording.** A recorder that cannot run leaves the guard waiting, which is not the guard failing closed (said that way now); a missing phase file is "not done yet", not "not approved"; the last phase's line says it was the last; a near miss gets one fixed line instead of silence; the rules file says "the person's recorded approval" (an agent reads it) and the tier 0 and 1 sentence is word for word the one of slice AQ.
- **The page.** The two hook blocks are groups a screen reader announces, the dash in the words column is read as "no words to type", the note points at the table below it, and the tick's text says the first hook also holds back the later phase files and the allowed files.
- **Limits written down, not fixed:** a marker binds only its own file; an approval after the code binds the text file; a marker counts whoever wrote it; the editor extension was not tried.

## Left to the builder

The exact words of the messages (kept short and ASCII); the layout of the page's block; the proof's samples.
