# Apply the change to your folder (slice AX, Task Conductor step C5, sixth part)

A finished Task Run keeps every edit it proposed. Until now the last step was yours: download a `.patch` and run `git apply` by hand. Now the Task Plan page has **section 10, Apply the change to your folder**. After you have read the change and ticked a box, **code writes exactly the proposed files into your own folder**, keeps a copy of every original, and gives you an exact **Undo**. It is the first step of a run that writes to your folder.

Design: [the design](superpowers/specs/2026-12-03-apply-design.md). Plan: [the plan](superpowers/plans/2026-12-03-apply-slice-ax.md). Where it fits: [runner.md](runner.md) (the run that proposes), [check-the-change.md](check-the-change.md) and [check-loop.md](check-loop.md) (the checks it reads), [task-conductor.md](task-conductor.md) (the whole plan).

## In plain words

| Question | Answer |
|---|---|
| What is it? | A button, **Apply the change**, under a finished run's checks. It writes the files the run proposed into your folder, all of them or none. Two more buttons undo it (**Undo**) or let go of the way back (**Keep this change**). |
| Why is it needed? | A change that exists only as a download is not on disk, so the next task of the same plan reads the old file. And copying a patch by hand is where a wrong folder, a stale patch or a forgotten file creeps in. |
| How does it work inside? | Code reads your folder **now**, checks every rule again, copies each original aside, writes each file through a temporary file in the same folder, reads every file back, and records what it did. No model, no git, no network, no program of any kind is started, and nothing from the project or the model runs. |
| Where is it used? | The Task Plan page, section **10**, under section 9 (Check the change). The routes are `GET/POST /api/task-runs/{id}/apply` and `POST .../apply/undo` and `.../apply/keep`. Off in the hosted version, like every task-run route. |
| A simple example | A run proposes a one-line docstring in `calc.py`. You read the diff, tick "write this change", press Apply. `calc.py` on disk now has the line, `git status` shows only that file as modified, nothing is committed. You press Undo and `calc.py` is byte for byte what it was. |
| An ERP comparison | A clerk prepares a journal and a supervisor reads it. **Apply** is posting it. The system posts exactly the journal the supervisor read (not an edited one), refuses if the ledger moved in between, and keeps the pre-posting state so a **reversal** is exact. **Keep** is closing the period: the reversal is no longer offered. |

## What leaves the computer, and what runs

- **Nothing leaves the computer.** No network, no model, no git.
- **No program is started.** Neither module (`conductor/apply.py`, `builder/task_applies.py`) imports `subprocess` or calls anything that starts a program, and two tests make `subprocess.Popen` and `os.system` fail while a real apply and a real undo run (they patch those two names only; the code has no other way to start one, which is why the reading, not the test, is the proof). A project's hooks, filters and settings are never asked anything, so **nothing the model wrote can run** during Apply.
- **Nothing is committed and no branch is made.** The files change on whatever branch your folder is on; `git diff` shows them. (Putting the applied change on a new branch is a separate step with its own confirmation, [branch-commit.md](branch-commit.md). **Apply itself still starts no program**: only that later step starts one, `git`, and Undo and Keep never do.)
- Apply writes in two places only: your folder (the proposed files) and this server's data folder (`applies/<apply id>/`, a copy of each original, named by a counter, never by a file's name).

## The guards (all checked before anything is written; any failure writes nothing)

1. **The run is finished enough to read.** Its status is `done` or `stopped` by you, not working, paused or failed, and it proposed at least one edit. It is a **folder** run: a run that read a copy of a public GitHub repository has no folder of yours to write to, and the page says so in the server's words (and points at the patch).
2. **The plan is still approved under the same approval** the run began under, and the folder is still the plan's repository.
3. **No check of this run is working, and no apply is going.**
4. **Every proposed path passes the proposing rules again, against the plan as it is now:** on the allowed list exactly, not a secret-looking name, inside the folder with no link or junction in the way.
5. **Every file is exactly as the run read it.** An existing file has the fingerprint the proposal was built on, a new file does not exist yet, and the file rules still hold (UTF-8 text, at most 1,000,000 bytes, not hard-linked), at most 20 files. A file you edited since is **never merged over**: it is a reason, in words.
6. **The request carries `confirm_apply: true` and the fingerprint of the change you read.** If the run's proposals are not that change any more, the answer is 409 ("the change you saw is not the change this run holds") and nothing is written. A word or a number where a tick belongs (`"yes"`, `1`) is a 422.
7. **The run has no live apply** (a record that is `applying`, `applied`, `interrupted` or `restore_failed`). The database enforces it too: at most one live apply per run, by a unique rule, not only a check in code.
8. **A bad check needs a stronger confirmation. It does not block.** If the worst check of **these exact proposals** found `patch_fails`, `syntax_errors` or `tests_regressed`, the request must also carry `acknowledge` equal to that code, which the page sends only after a second tick that names the problem. No check, a check of a different change, a `stale` one and a check that could not be made are **not** counted: the page says "Not checked". A changed test file is shown, not blocked (a model can weaken a test, so the page lists them again here).

Every reason is listed in words, not only the first (up to 10 are shown and the rest are counted). While an apply is live, the reasons also include file-level "changed since the run read it" problems, because the files on disk are the applied ones.

## Writing, all or nothing

1. A record with status `applying` is written first (the claim).
2. Each existing original is copied to `applies/<id>/<n>`.
3. Missing folders are made and remembered.
4. For each file, in path order: its fingerprint is looked at **again** right before it is replaced, a link that appeared in its path is refused, the new text is written to a hidden temporary file **in the same folder**, given the original's permission bits (an executable script stays executable; Windows has none to copy), and moved onto the target. If the system answers "permission denied" (an editor or a virus scanner holds the file for an instant), it is tried **3 times** with a short pause; a lock that stays is reported, never forced.
5. Every file is **read back** and its SHA-256 compared with the expected one.
6. The record becomes `applied`.

If anything fails, the files already written are put back **only if they still hold what Apply wrote** (a file you saved in your editor in that instant is never overwritten or deleted), made folders are removed if empty, and the record becomes `failed` with "nothing in your folder was changed". If putting back also fails, the record becomes `restore_failed`, says **exactly which files are in which state**, and **keeps the backup**. It never claims clean when it is not. An unexpected error becomes `interrupted` with the same way back.

**This holds for the last look too.** After the last file is written, every file is read back. A file whose bytes are not what Apply wrote is **left as it is and named**, whatever the reason: code cannot tell "the disk did not keep it" from "your editor saved over it", and the second is far more likely. (The first version put such a file back from the backup, which overwrote a save, and then said nothing had been changed; an independent review proved it and it is fixed.) A file that is simply **not there** any more after being written has nothing to put back and is not a failed restore.

## Statuses

| Status | Meaning | Live? | Offered |
|---|---|---|---|
| `applying` | writing right now | yes | nothing (wait) |
| `applied` | written and read back | yes | Undo, Keep |
| `interrupted` | the server stopped or an unexpected error happened mid-write | yes | **Restore the originals**, Keep |
| `restore_failed` | a write failed and some files could not be put back | yes | **Restore the originals**, Keep |
| `undone` | put back exactly | no | Apply again (every guard runs again) |
| `failed` | a write failed and everything was put back | no | Apply again |
| `kept` | you chose to keep it; the backup is deleted | no | nothing: there is no Undo |

A server that stops while an apply is `applying` marks it `interrupted` at the next start (its files may be partly written) and keeps its backup; a backup folder that no live apply owns is removed at start.

## Undo, Keep, and what cannot be deleted

- **Undo** classifies every file first: **as Apply wrote it** (put the original back, or delete the file if it was new, and remove folders Apply made if empty), **already as it was** (leave it: this is how an interrupted apply is recovered), or **anything else**, which means you edited it. If any file is "anything else", **the whole undo is refused, nothing changes, and the files are named**. A later edit is never overwritten. A file reached through a link made after the apply counts as "anything else" too (writing the original back would write through the link). Undo still works after you committed the change, because its test is "is the file as Apply left it".
- A backup is trusted only if its fingerprint matches the one recorded: a damaged backup is reported, never used.
- Undo finds the folder again from what the run was given and refuses if its **name** is no longer the repository's name. That check is only a name: a different project at the same path is **not** detected by it. What really protects you is the per-file test above: a file that is not what Apply wrote is never touched, whichever project it belongs to.
- **Keep this change** says "this is mine now": the record becomes `kept` and the backup is **deleted**. The page says the Undo is gone. It is the only way to let go of a live apply without undoing it.
- **A run that holds a way back cannot be deleted** ("Undo it, or choose Keep this change, first, then delete the run"), so deleting a run can never silently remove the way back. Erasing a person (the owner's tool) removes their records at once; their backup folders are removed by the sweep at the **next server start** (the code's own comment says so too).
- Undo, Keep, Apply's claim, a check's start and **Delete of a run** all wait for the same lock, so two clicks, or two windows, cannot interleave. (The first version did not take it in Delete: an Apply that landed between Delete's looks and its delete wrote the folder and then lost its record. An independent review proved it with a test; Delete now holds the lock, and the Apply that waits behind it finds the run gone.)

## The page: section 10

Only for a finished folder run with proposals. It shows: the files (path, a "new file" badge, lines added and removed), what the last check found about **this exact change** (or "Not checked"), a warning that this writes into your folder, the test files the change touches, the server's reasons when it cannot be applied now, **the first tick** (cleared by default), **a second tick naming the problem** when guard 8 applies, and the button. After an apply it shows when it was written, how many files, and the **Undo** and **Keep** boxes, each with its own tick. A tick belongs to what you saw: if the change, the last check or the apply moved, every tick is cleared. The page re-reads when section 9's checks change. The run's own sentence ("Nothing was applied") was true when the run ended, so section 10 says that it describes the run, and what your folder holds now. Everything the server or the project says (a file name, a reason, a check's words, an error) is shown as plain characters, never as markup.

No label says the change works, is safe, is correct or was tested: a test (`applyChange.test.ts`) bans those words in every label. **Applied means files were written. Nothing was run or tested.**

## What was checked

**A real apply** (the configured model, the product's own routes, scratch data folders and throwaway projects; no key in any log or data folder):

| Scenario | What was measured |
|---|---|
| **A. a git repository** (two files, one commit) | plan 4.2 s, run 8.1 s (4 steps, one proposal: `calc.py`, 1 line added); preview 0.01 s. Apply **without** the tick: 400, folder unchanged. Apply: 0.019 s; the file's bytes equal the proposal's text; only that file differs; 0 temporary files left; a backup of 1 file while applied; `git status --porcelain` shows only ` M calc.py`; the changed lines of `git diff` equal the downloaded patch's. **Undo** 0.018 s: the file is byte-identical to the commit, `git status` is clean, the backup folder is gone, and Apply is offered again with the same fingerprint. |
| **B. a folder with no git** | run 12.1 s, Apply 0.018 s, Undo 0.016 s, the same results. |
| **C. a hand edit after Apply** | Undo answered 409 "These files were changed after the apply, so nothing was undone and your edits are untouched: calc.py"; the edit was still there and the record still `applied`. **Keep**: `kept`, backup gone. Undo after Keep: 409 "nothing to undo". Deleting the run after Keep: 200. |
| **D. CRLF and a byte-order mark** | run 8.1 s, Apply 0.02 s, the mark kept, every line ending still CRLF, only the number changed; Undo 0.022 s, byte-identical. |

In all four, **the programs started during Apply, Undo and Keep were counted by a wrapper around `subprocess.Popen`: none.** (The plan said "a fake `git` first on `PATH`"; on Windows a stub that is not an `.exe` is not found by the process starter, and the wrapper sees every program, not only git, so it is the stronger check.) No product defect was found by the real run; three errors in the test script were (git rewrote a copy to CRLF; git's hunk header names the enclosing function and ours does not; a byte-order mark crashed a Windows console print).

**Deliberate breaks:** **117** exact one-place breaks of the rules (the base comparison removed; the allowed list not re-checked; the link rule skipped; the re-hash before each replace removed; the backup not made; the read-back skipped; the restore not run; a temporary file left; undo without its conflict check; the unique rule removed; `confirm_apply` read as truthy; the digest not compared; the acknowledgement not required; a check of another change counted; the page's ticks inverted; a word that claims "works" in a label ...): **105 caught first time, 12 survived, 11 of those got a test that fails on its break, and 1 is equivalent on Windows** (file permission bits are not copied there; the existing POSIX test catches it, and it was run in a real `python:3.13` Linux container: passes on the real code, fails with the break). One more break **in a real browser** (the page drawing a file name as markup) was caught by exactly the one step that guards it.

**One independent review** (a fresh reviewer on the most capable model, read-only, who ran its own attacks against the real code with a real read-only file, a real open handle and a real junction): **no Critical, 3 Important in the code, 1 Important in this document, 11 Minor.** The 3 Important are fixed test-first (the read-back's forced restore; Delete racing Apply; the refusal of a proposal that empties a file), with 2 Minor (a lone surrogate crashed the preview; a crashed write's temporary file), this document's wrong claims are corrected, and the other 9 Minor are listed below. Each fix has a test that failed on the old code first (nine failed; one more test, that an old run that kept no text is still refused, passed on both the old and the new code, and guards the fix from going too far). A first test I wrote for "a new empty file" was wrong, not the product: the runner never proposes an empty new file, so it was removed.

**Full suites on the final tree:** backend **6,253 passed, 12 skipped, 0 failed** (the 12 skipped need a Linux Docker, the internet or file symbolic links), web **702** with a clean typecheck, browser **182 of 182** (172 before the slice, 10 new steps; run on a freshly rebuilt UI, on side ports, against the real API with the scripted model). Before the review the same backend suite had 6,244 passed and 1 failed: a test that lists every table did not list `task_applies`, which was the snapshot's gap, not the product's, and is fixed.

## Limits

- **Not a security boundary and not version control.** Undo restores this apply's files, once, if they are still as Apply left them. If you edited one, you resolve it yourself (the refusal names it).
- **The window between the last look and each replace is short but not zero.** A file edited in that instant could be replaced; the read-back at the end and Undo's own test are what make that visible, not impossible.
- **Windows:** a file open in an editor can refuse a replace. That is a refusal with a restore, not a crash. No ACLs, owner or extended attributes are kept beyond the permission bits; a hard-linked file is refused earlier.
- **The backup is a copy of your project files in this server's data folder** (only files the plan allowed and whose names are not secret-looking), kept until Undo, Keep or a clean failure.
- **A file the read-back found different from what was written** counts as "changed" for Undo, so Undo refuses it and names it: it is for you to look at. Nothing forces it back.
- **A crash in the middle of a write can leave a hidden `.skillforge-apply-<id>-<n>.tmp` file in your folder** (it holds the proposed text). **Restore the originals** (Undo) removes the ones of its own apply and never one with another name; **Keep this change** does not, so delete one by hand if you chose Keep after a crash.
- No `fsync` is made: after a power cut a backup could be empty while the target was replaced. The slice promises nothing across a power loss.
- Folder runs only; a run on a GitHub link, and the hosted version, have no Apply.
- Apply **runs no test and makes no commit**. A passing check before Apply is evidence about a copy, not proof about your folder. A commit on a new branch is made only by the step in [branch-commit.md](branch-commit.md), after a second confirmation.
- Slice AW's model never applies anything: there is no action for it. Only a confirmed request from you does.

## Left open on purpose (Minor findings of the one independent review)

None of these loses a file or claims something untrue about your folder; each is listed so it is not forgotten. **Four were fixed in slice BB task 3** (3, 5, 7 and 9) **a fifth (4) in slice BB task 6 and a sixth (6) in slice BB task 5**, each test-first, with deliberate breaks of the fix, all caught in the end, and are struck through below; the other four are still open (1, 2, 8 and 10 are accepted limits, with reasons in [the task 6 record](superpowers/plans/2026-12-09-minor-issues-slice-bb-task-6.md)).

1. **Windows case:** if the plan lists `App.py` and the disk has `app.py`, Apply renames the file to `App.py` and Undo does not put the old spelling back. Reachable only when the plan's list differs in case from the disk.
2. **Folders are made before each is judged for a link** (`write_all`): a link swapped into a parent folder in the milliseconds between the plan and the write would get a folder made through it. The files are judged one by one afterwards.
3. ~~**The page's "latest apply" is the newest by time, not "the live one if any"**: if the computer's clock stepped back, a history row could sort above the live one and the page would offer no Undo until it is read again.~~ **Fixed:** the preview looks for the live apply first and only then for the newest history row.
4. ~~**Two refusal sentences do not name their file** ("That path could not be checked...", "That path is outside the project folder"), and one uses a word of the model's prompt ("<allowed_files>").~~ **Fixed in slice BB task 6** (test-first, 5 deliberate breaks, all caught): both sentences name the file (a plain, cleaned path), and the unlisted-file sentence uses plain words instead of the tag.
5. ~~**A comment in `frontend/src/lib/types.ts`** says `error` is never a path; it can hold a project's relative paths (the page draws it as plain text, so only the comment is wrong).~~ **Fixed:** the comments now say what is true.
6. ~~**A failed re-read of the preview is silent on the page** when an older preview is already shown.~~ **Fixed in slice BB task 5** (test-first, 2 deliberate breaks, both caught): the page shows "The change could not be read again", the server's words and "What is shown here may be out of date", keeps the last reading, and takes the notice away when a later read works.
7. ~~**After Keep of an interrupted apply whose files were all original,** the server would allow a new Apply but the page hides the form for good.~~ **Fixed:** the page draws the Apply form whenever the server says another apply is possible (`applyFormShown` in `lib/applyChange.ts`).
8. **`POST .../apply` answers 201** even when the result is `failed` with nothing written; the page reads `status`, another client may not.
9. ~~**The preview API still returns the run's own verdict sentence** ("nothing was applied") while an apply is live; the page does not draw it, and another reader could.~~ **Fixed:** once the folder holds the change (live or kept) the sentence is qualified, so another reader of the API is not told "nothing was applied" about a folder that was written.
10. **A later `replace_text` on a file a proposal emptied** is refused as "did not keep the text" by the runner (`runner.py`), the same empty-text ambiguity the plan check had; it concerns the run, not Apply.
