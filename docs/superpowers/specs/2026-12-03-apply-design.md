# Slice AX: apply a run's change to the person's folder (Task Conductor step C5, sixth part)

Status: **draft for the owner's approval** (2026-12-03). Nothing is built. The owner chose the direction ("everything on one main branch", then "proceed with the best approach, useful for upcoming tasks"); every other decision below is **my call** and is marked so a reader can change it. A fresh reader (the "builder check") found three gaps in the first draft; they are settled in **Calls after the builder check** at the end and already folded into the text above it.

## Intent and why

A run reads a project, proposes edits as diffs, and (since slice AW) can check them on a throwaway copy. Today the last step is the person's: download a `.patch`, then `git apply` by hand. That step is the one place a careful, checked result can still go wrong (a wrong folder, a stale patch, a forgotten file), and it is a barrier to the next task, because the next run of the same plan reads the folder as it is on disk and does not see a change that was only downloaded.

Slice AX adds **Apply**: after the person has read the change and confirmed, code writes exactly the proposed files into the person's local folder, keeps a backup of every original, and offers an exact **Undo**.

Real-world example (ERP): a plan "add a stop trigger to `process.py`" is approved, run, checked and read. The person presses **Apply**; `process.py` on disk now has the change, nothing is committed, `git diff` shows it, and the next task of the plan ("update its test") starts from the changed file.

## Goals

1. **Apply writes exactly what the person read.** The proposed text of each file, byte for byte (the file's own line endings and byte-order mark are already inside it), and nothing else.
2. **All or nothing.** If any guard fails, or any write fails, no file of the folder is left changed, or the person is told exactly which files are in which state.
3. **Nothing is lost.** Every original is copied aside before the first write; **Undo** puts it back, and **refuses to overwrite a file the person has edited since** (it never destroys later work).
4. **No git, no code of the project, no code of the model, no network, no model call.** Apply only reads and writes files. A project's hooks, filters and settings never run (the owner's folder may be a repository; we do not ask it anything).
5. **Explicit confirmation of exactly this change.** The request names the fingerprint of the proposals the person saw.
6. **Honest words.** "Applied" means files were written. No sentence says the change works, is safe or was tested.
7. **A record a later slice can build on** (what was applied, when, the hashes before and after, whether it can be undone), so the next tasks of a plan, or a later "commit this" step, do not need to guess what changed.

## Non-goals and anti-goals

- **No branch, no commit, no `git` of any kind.** (The owner works on one branch and commits by hand; a commit would run the project's hooks, and hooks can run the model's unread code on the host, which slice AW promised never happens outside the sandbox.) A later, separate slice may add an optional "make a branch from this record" using git's storage commands.
- **Nothing is applied by a model or by a run.** There is no action for it; only a person's confirmed request does it.
- **Local folders only.** A GitHub-link run read a downloaded snapshot, not the person's folder: Apply is not offered for it, and the page says why. Off in the hosted version (the routes are already off there).
- **No merging.** A file that differs from what the run read is refused, not merged or patched with fuzz.
- **No editing outside the plan.** Only files on the approved plan's allowed list, as when they were proposed.
- **Undo is not a general version control.** It restores this apply's files, once, if they are still as Apply left them.
- **Anti-goal: a write that can silently destroy the person's uncommitted work.** That is why every file must match what the run read, and why Undo refuses on a changed file.

## Constraints

- The runner's rules stay: paths inside the folder, a link or junction is never followed, the real name of a path is judged, secret-looking names and `.git` are refused (`check_edit`, `check_inside`, `check_name`).
- Files are strict UTF-8 text up to 1,000,000 bytes, not hard-linked (`_file_text`), at most 20 files (`MAX_PROPOSALS`), so a backup is at most about 20 MB.
- No new library. Windows (an OneDrive folder, files open in an editor) must work: a file that cannot be replaced is a refusal in words, never a crash.

## Approaches

| # | Approach | What it trades | Picked? |
|---|---|---|---|
| A | **A new branch made with git's storage commands**, so working files are never touched | Safest for uncommitted work and fires no hooks, but the files do not change on disk, so the next task cannot build on them without a manual checkout; needs a repository with a commit; runs `git` on the person's repository | No |
| B | **A new branch checked out in a separate folder (git worktree)** | Real files, but writes metadata into the `.git`, leaves a folder to clean up, and a checkout can fire hooks and filters | No |
| C | **Write the files into the person's folder, guarded, no git, with a backup and an exact Undo** | Simple; matches how the owner works (one branch, commits by hand); works for any folder (a repository or not); the next task finds the files changed; never runs git. Cost: the files change on the working branch, so safety rests on the guards and the Undo | **Yes** |
| D | **Run `git apply` on the real folder** | The familiar tool, but it runs the host's git on the person's repository (its config and attributes can name commands: the Critical of slice AU) | No |

**Why C for "upcoming tasks".** A plan is a sequence of tasks. The next one must start from the result of the last, and a file on disk is the simplest place for that. C also keeps everything about the change in one record (below) that later slices can use: show "applied" in the list of plans, start the next phase on the changed folder, or add the optional branch/commit step of A on top, without redoing this.

## How it works

1. **Preview** (`GET /api/task-runs/{id}/apply`, asks no model, changes nothing). The server evaluates every guard against the disk **now** and answers: whether Apply is allowed and, if not, **every** reason in words (not only the first); the files (path, new or changed, lines added and removed); the run's outcome in words; what the checks say about **these exact proposals** (the outcome code and its words, or "not checked"); and the **fingerprint** of the proposals (`digest_of`, from slice AW). The **latest** apply record of the run, if there is one, and whether it is live.
2. **The guards** (all checked before anything is written; any failure writes nothing):
   1. the run has **ended well enough to read**: its status is finished or stopped by the person, **not** working, paused or **failed** (a failed run is not applied, and `retry` only works on a failed run, so a retry can never build on files an apply changed); it has at least one proposal; and it is a **local folder** run;
   2. its plan is still approved under the **same approval** the run began under, and the folder is still the plan's repository (the runner's own `_ready` rule);
   3. no check of this run is working, and no apply or undo of it is going (one at a time per run, by a conditional update);
   4. every proposed path passes the proposing rules **again, against the current plan record**: on the allowed list exactly, not a secret name, inside the folder with no link in it;
   5. every file is **exactly as the run read it**: an existing file's content has the fingerprint the proposal was built on (the same comparison slice AU's `same_files` makes), a new file does not exist yet, and the file rules still hold (UTF-8, size, not hard-linked, not binary);
   6. the request says `confirm_apply: true` and carries the proposals' fingerprint, and it equals the run's now (otherwise 409: "the change you saw is not the change the run holds");
   7. the run has **no live apply** (a record that is `applying`, `applied`, `interrupted` or `restore_failed`; see the statuses in step 8 below);
   8. **a bad check result needs a stronger confirmation, it does not block.** If the run's latest check **of these exact proposals** (see "left to the builder") says `syntax_errors`, `tests_regressed` or `patch_fails`, the request must also carry `acknowledge` equal to that outcome code, which the page sends only after a second tick that names the problem in words. No check, or a check of a different change, is shown as "not checked", and is not a block. A changed test file is shown, not a block (as in slice AW).
3. **Write** (`POST /api/task-runs/{id}/apply`). Inside one lock for the run: (a) write the record with status `applying` and the plan of what will be written; (b) copy each existing original aside into the data folder, under names made of a counter, never of the path; (c) for each file, in path order, write a hidden temporary file **in the same folder**, set it to the same permission bits as the original (an executable script stays executable), and `os.replace` it onto the target; a new file's missing parent folders are created and remembered; (d) read every file back and compare its SHA-256 with the expected one; (e) set the record `applied`.
   If any step fails, **restore** the files already written from the backup, remove what was created, set the record `failed` with the reason, and say "nothing in your folder was changed". If restoring itself fails, say **exactly which files are in which state** and keep the backup. Never claim clean when it is not.
4. **Undo** (`POST /api/task-runs/{id}/apply/undo`, `confirm_undo: true`). For each file: if the disk equals the **after** hash, put the original back (or delete the file if it was new, and remove folders Apply created if they are empty); if it equals the **before** hash, there is nothing to do (this is how an interrupted apply is recovered); if it is **anything else**, the person edited it: **refuse the whole undo, change nothing**, and list those files. After a clean undo the record is `undone`, the backup is deleted, and the run may be applied again (every guard runs again). Undo is offered on a record that is `applied`, `interrupted` or `restore_failed`.
5. **A restart in the middle.** A record found `applying` when the server starts becomes `interrupted` (its files may be partly written). The page offers **Restore the originals**, which is the Undo above (it accepts a file in either state and refuses only a file in a third).
6. **Keep this change** (`POST /api/task-runs/{id}/apply/keep`, `confirm_keep: true`). The person says "this is mine now": the record becomes `kept` and its backup is **deleted**, and the page says the Undo is gone. It is the only way to let go of an apply that is live without undoing it, and it is what lets a run be deleted (below).
7. **The page**, section **10. Apply the change to your folder**, under the checks section: only for a finished local run with proposals. It shows the preview, a plain warning ("this writes into your folder; nothing is committed and nothing is run; `git diff` or your editor will show it; Undo is offered while the files are still as Apply left them"), the files, the run outcome and the checks' words, the changed files that look like tests (a model can weaken a test; the page lists them again here), the confirmation tick (cleared by default), **a second tick naming the problem when guard 8 applies**, and the button, disabled with every reason in words. After: "Applied at …, N files", **Undo** and **Keep this change**.
8. **What is kept, and for how long.** One row **per attempt** (migration 0017, table `task_applies`: id, run id, person, status, times, the files with their full SHA-256 before and after and their line counts, the proposals' fingerprint, the backup folder's name, the error in words). Statuses: `applying`, `applied`, `interrupted`, `restore_failed` (these four are **live**), and `undone`, `failed` (restored cleanly), `kept` (these three are history). **At most one live row per run** (a unique rule in the database, not only a check in code). The preview returns the latest row and whether it is live.
   - **The backup folder** exists only while its row is live. It is deleted when the row becomes `undone`, `failed` (after a clean restore) or `kept`. A `failed` apply whose restore also failed is `restore_failed`: live, backup kept, Undo ("Restore the originals") offered, a new Apply refused.
   - **Deleting a run** is **refused while it has a live apply** ("Undo it or choose Keep this change first"), as it is refused while a check works. A run with only history rows is deleted with them. So deleting a run can never silently remove the way back. Erasing a person (the owner's tool) removes their rows and backups with them.
   - Undo works after the person has committed: its guard is "the file is as Apply left it", which stays true for committed files.
   - **A manual check (slice AU) records which proposals it was made for.** New rows of `task_checks` get a `proposals_digest` column (same migration); older rows are shown as "made before checks recorded what they were for" and never as this change's verdict. Guard 8 depends on it, so it is a safety input, not display.

## Honest wording and limits

- "Applied" never says the change is right. After an apply the page says what was written and that **nothing was committed, run or tested**.
- A person who edits a file after Apply, then undoes, is refused for that file: by design, never overwritten.
- The guard compares content by fingerprint: a change that is made and reverted between the preview and the write is not a change. The window between the last guard and each replace is short but not zero (a file edited in that instant is lost only if the editor wrote between the check and the replace); the read-back at the end and the Undo's own guard are what make that visible, not impossible.
- The backup is a copy of project files in the data folder on this computer, like the check copies; only files the plan allowed and whose names are not secret-looking are ever copied.
- A file open in an editor on Windows can refuse a replace: that is a failure with a restore, not a crash.
- No ACLs, owner or extended attributes are preserved beyond the permission bits; a hard-linked file is refused earlier.

## Left to the builder

- The exact module, class and file names (suggested: `conductor/apply.py` for the pure rules and the writer, `builder/task_applies.py` for the service and row, the routes in `api/task_runs.py`, `components/plan/PlanApply.tsx` and `lib/applyChange.ts`).
- **The latest check of "these exact proposals".** The model's own checks (slice AW) already record the fingerprint of the proposals they were made for; a manual check gets the new column above. The builder decides which of the two is "latest" (by time) and what the page says when the two disagree (my preference: show both, and let guard 8 use whichever is worse).
- The exact status names that mean "finished or stopped by the person" (read them from `builder/task_runs.py`).
- How a start claims the run: one conditional update that also checks the run's status and revision are unchanged (the pattern the file already uses for stop and resume), so no retry, stop or second apply can interleave.
- Whether Apply is done inside the request or as a polled job. My preference: **inside the request** (at most 20 files of at most 1,000,000 bytes), because a half-polled write is a harder thing to reason about.
- The wording of every refusal, as long as each says what to do.
- Whether the preview caches nothing (my preference: it reads the disk each time).

## Calls after the builder check

The fresh reader asked four questions. Three were real gaps and are settled above, as **my calls** (the owner can change any of them):

1. **A bad check blocks nothing, but needs a stronger confirmation** (guard 8). Reason: the person has read the diff and is the one who decides; the project's rule is "code judges, a person decides", and a hard block would remove a real choice (someone may apply a change that fails one test to finish it by hand). The cost if wrong: one extra tick for a person who wanted a block, or a block they did not want.
2. **Delete is refused while an apply is live; "Keep this change" is the explicit way out; a failed run is never applied.** Reason: the first draft let a delete silently remove the Undo, against Goal 3; and a retry of a failed run must not build on files an apply changed. Cost if wrong: one more click before deleting a run that was applied.
3. **One record per attempt, at most one live, backups only while live.** Reason: a run can be applied again after an Undo, so the history is real, and every state needs a defined next step (including a failed restore and an interrupted write). Cost if wrong: a slightly larger table than "one row per run".
4. **The fourth question (is approach C approved?)** was answered by the owner in this conversation ("proceed with the best approach", after C was offered as the recommendation). The document itself is what still waits for approval.
