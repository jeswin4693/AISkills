# Put the change on a new branch (slice AZ, Task Conductor step C5, seventh part)

After a run's change has been **applied** to your folder (slice AX), the Task Plan page now has **section 11, Put it on a new branch**. After you have read what it will hold and ticked a box, **code builds one git commit that holds exactly the applied files, on a new branch**, and nothing else. It is the first step of a run that starts a program (`git`) on your own repository, so it is built to touch as little as possible.

Design: [the design](superpowers/specs/2026-12-07-branch-commit-design.md). Plan: [the plan](superpowers/plans/2026-12-07-branch-commit-slice-az.md). Where it fits: [apply-change.md](apply-change.md) (the step before it), [check-the-change.md](check-the-change.md) and [check-loop.md](check-loop.md) (the checks it reads), [task-conductor.md](task-conductor.md) (the whole plan).

## In plain words

| Question | Answer |
|---|---|
| What is it? | A button, **Put it on a new branch**, under section 10. It makes **one commit** (a saved snapshot in git's history) on a **new branch** (a named line of history) called `skillforge/<run>-<apply>`. The commit holds the files Apply wrote and no others. Nothing is sent anywhere. |
| Why is it needed? | After Apply the change sits in your folder as loose edits. To review it, share it or keep it apart from your own work, you want it as a commit on its own branch. Doing that by hand means `git switch -c`, `git add`, `git commit`, and each of those can sweep in a file you had already staged, or start a hook your project has. |
| How does it work inside? | Code reads your repository first and lists what makes it impossible (every file with a problem, and the problems with the repository itself). If there is none, it builds the commit with git's low-level ("plumbing") commands in a **scratch copy of the index** (the index is git's list of what the next commit will hold), writes the commit on top of your current `HEAD` (the commit you are on now), and then creates the branch **only if no branch of that name exists**. Your own branch, your index and your files are not touched. |
| Where is it used? | The Task Plan page, section **11**, under section 10 (Apply). The routes are `GET` and `POST /api/task-runs/{id}/apply/commit`. Off in the hosted version, like every task-run route. |
| A simple example | A run changed `calc.py` and added `TRIPLE.md`, and you applied it. You read the file list, tick "make this commit", press the button. You now have the branch `skillforge/933d7aec-a054d267` with one commit holding exactly those two files. Your own branch still shows the change as uncommitted, as before. |
| An ERP comparison | Apply is posting a journal to the ledger. Section 11 is **printing a signed-off copy of exactly that journal into a separate audit binder**: the ledger you work in is not changed, the binder holds only what was posted, and if a binder with that number already exists the clerk refuses instead of replacing it. |

## What leaves the computer, and what runs

- **Nothing is sent anywhere by this step.** No model, no push, and git is told never to fetch: every call carries `GIT_NO_LAZY_FETCH=1`. That matters in a **partial clone** (a repository that left some files' contents on the other side, as `git clone --filter=blob:none` does): there, git would otherwise fetch a missing file by itself, using the address or the program the repository's own settings name. The independent review found exactly that (a fetch program of the repository started while the commit was being built); it is fixed, with `write-tree --missing-ok` so the commit can still be made, and a real partial clone with a marker program pins it. `GIT_NO_LAZY_FETCH` needs **git 2.45 or newer**; on an older git the fetch switch does nothing, and what an older git does in a partial clone was not tried (see Limits).
- **The only program started is `git`, and only through one module: `conductor/gitrun.py`.** It can ask for a short fixed list of sub-commands: `rev-parse`, `check-attr`, `check-ignore`, `ls-tree`, `read-tree`, `hash-object`, `update-index`, `write-tree`, `commit-tree`, `update-ref` and `check-ref-format`, plus **reading** a setting (`config`, reachable only through one function that reads). Anything else (`commit`, `push`, `add`, `status`, `config` as a write) is refused before a process exists.
- **Every call is isolated.** Each carries five settings on its command line that your repository cannot undo: `core.hooksPath` pointing at an empty folder (so **no hook runs**), `core.fsmonitor=false`, `commit.gpgsign=false` (**nothing is signed**), `safe.bareRepository=explicit` and `core.splitIndex=false` (git leaves **no shared index file** in your `.git`; the fifth was added in slice BA, task 3). The environment is cleaned: this process's own `GIT_*` variables are removed, git is told never to ask a person anything, never to fetch a missing object, to take no optional locks and to speak English, and the system and global settings files are not read. A call has a 30-second limit and a 1,000,000-byte output limit.
- **Only five of your settings are passed on**, because they decide how text is *stored* and without them the commit would store a Windows file differently from `git add`: `core.autocrlf`, `core.eol`, `core.safecrlf`, `core.excludesFile`, `core.longpaths`. They start nothing. (`core.excludesFile` is passed as the FULL path git itself expands it to, so a `~` works, and with no setting git's default ignore file is found: see Limits.) `safe.directory` is **never** passed on: that would switch off git's own protection against a folder somebody else owns, so such a repository is refused in words.
- **Apply, Undo and Keep still start no program.** Only this step does.
- **What git printed is never shown to you**: it can hold a path. Every refusal is a sentence made here.
- The step writes in these places only: git's object store in your repository (the new objects), the **new branch's name** and **its own log file** (`.git/logs/refs/heads/skillforge/...`, which git keeps for every branch and which records where this one came from), and a scratch folder in this server's data folder, which is removed afterwards even if something fails. In a repository whose own settings turn on `core.splitIndex` git also wrote a `.git/sharedindex.<id>` file inside your repository (seen by the independent review; not fixed, listed under the known smaller issues below). Your `HEAD`, index, working files, stash and settings are not changed.

## What this step never does

- It does not **push**, fetch or talk to a remote.
- It does not **change your branch, your `HEAD`, your index (staging area), your working files, your stash, your settings or any other branch.**
- It does not **run a hook**, a filter, an editor or a signing program. A file with any `filter` setting in the repository's attributes is refused **before anything is hashed**, and git's answer about the attributes is read by position and must match the question exactly (an empty value such as `filter=` once shifted that answer so that a following file's filter program was started by the preview; fixed, pinned by a real clean-filter marker).
- It does not **sign** the commit. The commit says so.
- It does not **move or delete** a branch. The branch is created only if it does not exist, and nothing in SkillForge ever deletes it.
- It does not **run or test** anything. The commit message says: "Made without the project's hooks and not signed. Nothing was run or tested."

## What the page shows (section 11)

- What the last check of **these exact proposals** found, or "Not checked" (the same words and the same rule as section 10).
- The **branch name**, made by code and not editable: `skillforge/<first 8 characters of the run id>-<first 8 of the apply id>`.
- The **subject line** of the commit: yours to edit, one line, at most 100 characters, no control or invisible characters, not empty. A default is offered (`SkillForge: apply task run <run8>`).
- The **author** git will record: your own git name and email, as plain text.
- The **files** the commit holds, and the list of what the step does not do.
- A **tick, cleared by default**, and cleared again whenever anything on the page moves. If the last check found `patch_fails`, `syntax_errors` or `tests_regressed`, a **second tick that names the problem** is needed too: a bad check needs a stronger confirmation, it does not block (the same rule as Apply, decided by the same code).
- When it is refused: the reasons, in words: every file with a problem, each with the **first** reason found for it (a file that has two problems shows one; fix it and look again).

The commit message is made by code: your subject, then "Made by SkillForge from task run `<run8>`, apply `<apply8>`.", then each file with its added and removed line counts (a new file is marked), then the sentence above. No word a model or a person wrote reaches the message except the subject, which is checked; a file name is checked too and a name that is not printable text is refused. The branch's own history records where it came from ("SkillForge: branch made from an apply").

## When it is refused (every file with a problem is listed; nothing is written when there is any)

A file is judged by a fixed order of checks and the first one that fails is the reason shown for it, so a file that is both handled by a filter and carries your own uncommitted edit is shown with the filter reason only. The problems with the repository itself and with the apply are listed together with the files'.

**About the apply and the run**

- The change has not been applied, or the apply was undone, kept, interrupted, failed or is still writing (each has its own sentence). A branch is made from a change that is **applied and not yet kept or undone**: only then does the backup exist that proves the repository's file is what the run read.
- A check or another commit of this run is still working.
- The run read a copy of a GitHub repository, so there is no repository of yours.
- The saved record of the run or of the apply is damaged.
- The change on the page is not the change the server holds ("reload and read it again").

**About the repository**

- The folder is not in a git repository, or the repository is bare. The repository has no commit yet.
- **The folder and the top of its working tree belong to different repositories** (a `core.worktree` setting, or a `.git` file, points from one to the other): the step cannot tell which one a commit belongs in, so it changes nothing ("commit with git itself").
- git does not trust the folder's owner (the "dubious ownership" case: mark the folder safe in your own git settings).
- Git has no `user.name` or no `user.email`, so the commit could not say who made it.
- The branch name is invalid, or **a branch of that name already exists**.
- **Your branch moved** (its last commit changed) after the repository was checked and before the commit was built: nothing is written ("look again, then try once more").

**About each file** (named in single quotes, as your project knows it)

- It is not exactly what Apply wrote any more (edited, moved or deleted since), or it changed while it was being read.
- The copy of the original that Apply kept is missing or damaged.
- It differs from a file the repository already holds **only by upper and lower case**.
- It is inside something the repository holds as a link or a submodule, or it is itself a link, a submodule or a folder in the last commit.
- A new file is **already in the last commit**, or an edited file **is not in it** (git does not track it).
- It has a **git filter** setting of any value (for example Git LFS): made by hand it would be stored wrongly, so "commit it with git itself".
- Git's answer about the repository's attributes could not be understood (it did not match the question), so no file is passed.
- A new file is **ignored** by the repository's ignore rules (`git add` would refuse it too).
- It **had changes of your own that are not committed** before the change was applied, so the commit would carry your edit as well.
- The last commit holds it **with its line endings exactly as they are on disk, while your settings (`core.autocrlf` or `core.eol`) would store them converted**, so a commit made here would change every line ending: refused with that reason (this used to be shown, wrongly, as "changes of your own"; the independent review found it). Commit it with git itself, or change the setting.
- It could not be prepared the way git would store it (for example a line-ending setting refused it).
- The last commit **already holds** the whole change, so there is nothing to commit.

## The record and the states

The apply's record (`task_applies`, migration 0018) gains five columns: `commit_state`, `commit_branch`, `commit_id`, `committed_at` and `commit_error`. The apply's own `status` and `error` are not reused.

| `commit_state` | Meaning | What the page does |
|---|---|---|
| (empty) | No commit has been made, or a try ended cleanly before the branch existed (the words of why are kept) | Shows the form. You may try again. |
| `committing` | Claimed under the one shared lock; git is running | Shows the progress words. Undo and Keep are not offered and refuse, a check cannot start, and erasing a person waits for it. |
| `committed` | The branch and its commit exist | Shows the branch, the short commit id, `git log <branch>` to copy, and how to reach the branch. No second commit of the same apply. |
| `interrupted` | A failure after the branch could have been made, or the server stopped part-way | Says the branch **may exist**, how to look at it, how to delete it (`git branch -D <name>`) and that you may then try again, or commit by hand. Never retried by itself. |

A server that stops while a commit is `committing` marks it `interrupted` when it starts again, the way an `applying` row is handled. Because a branch that already exists is always a refusal, an unfinished commit can never leave an apply stuck for good.

## Two ways to reach the branch

The commit is on the new branch; your own branch still has the change as uncommitted edits. The page shows only the ways that work for **this** change, and it never runs either of them:

1. **`git switch --merge <branch>`**, shown **only when no file of the change is new**. (git refuses it for a new file: seen with real git, exit code 128.)
2. **Press Undo in section 10, then `git switch <branch>`.** Undo puts your folder back; the commit stays on the branch. This works for edited and new files, and **your own staged and unstaged edits are kept** (seen with real git).

After **Keep** the backup is gone and so is the offer: the page says to commit by hand and shows the commands. After **Undo** the branch stays and the page says so; it shows `git branch -D <branch>` for you to run if you do not want it.

A copyable command is shown **only when every file name and the branch are plain text** (letters, digits, `_`, `.`, `-`, `/`, not starting with `-` or `.`, no `..` part). Otherwise the page describes the step in words, so a name cannot become a command.

## The routes

- `GET /api/task-runs/{id}/apply/commit`: the preview. It says whether a commit is allowed, every reason, the branch name, the default subject, the files, the author and the fingerprint of the change. It **starts git for reading** (nothing is written, no scratch index is made): the earlier preview of Apply started nothing, so this is new and is said on the page.
- `POST /api/task-runs/{id}/apply/commit`: the commit. The body carries `confirm_commit` (a strict boolean: a word or a number is a 422), `digest` (the fingerprint of the change you read: a moved change is a 409), `branch` (must equal the one shown), `subject` and `acknowledge` (the code of a bad check of these proposals, else an empty string). It answers 201 with the apply as it now stands, or 409 with every reason.
- Both are off in the hosted version, like every task-run route.

## What was measured with the real model and real git

Four runs through the page's own routes, with the configured model, real git, scratch repositories and a scratch data folder (nothing of the author's was used and no key appeared in any output or data file; four environment values were looked for and none was found).

| Run | What it was | Result |
|---|---|---|
| **R1** | A run edited `calc.py` and added `TRIPLE.md` in a repository with a hook of every kind and an fsmonitor command planted as markers | Plan 5.2 s, run 10.2 s (4 steps). Preview 0.73 s, commit 1.45 s. The branch holds exactly those two files, one commit whose parent is `HEAD`. **The product started 37 programs, every one an allowed git call, every one with the overrides, none passing `safe.directory`, and 0 marker programs ran.** A control with plain git on a copy started 6 of the markers, so the markers do work. Your checkout changed only in its branch list. `git switch --merge` was refused (new file), and Undo then `git switch` worked with the person's staged and unstaged edits kept. |
| **R2** | A project that is a **sub-folder** of the repository, a file with Windows line endings | Plan 2.6 s, run 6.1 s. Apply kept all 6 CRLF line endings. The branch holds `proj/calc.py` (the path counted from the top of the repository). The stored file is byte for byte what `git add` would store. Your checkout changed only in its branch list. |
| **R3** | A repository where `calc.py` has a `filter` attribute (as Git LFS sets), and the person had also edited `calc.py` without committing | Plan 2.2 s, run 14.2 s. The preview was refused with exactly one reason naming `calc.py` and Git LFS (the filter reason is found first, so the own-edit reason is not shown for the same file). A commit asked for anyway was a 409, no branch was made and the checkout did not change. |
| **R4** | The person's own uncommitted edit to the file the run changes, no filter | Plan 2.6 s, run 11.1 s. The preview was refused with exactly one reason naming `calc.py`: it "had changes of your own that are not committed", with the way out (commit your edit first, or undo this apply). A commit asked for anyway was a 409, no branch was made and the checkout did not change. |

R1's 37 programs by sub-command: `rev-parse` 9, `config` 6, `hash-object` 8, `check-attr` 2, `check-ignore` 2, `check-ref-format` 2, `ls-tree` 2, `update-index` 2, `commit-tree` 1, `read-tree` 1, `update-ref` 1, `write-tree` 1.

The first try of R1 stopped at once with "This API answers only on localhost": the test client sent a host name of `testserver`, which the API rightly refuses. That was a fault in the test driver, not in the product, and it was fixed in the driver.

## What was checked

- **Tests:** backend **6,041 passed / 12 skipped**, web **742** with a clean typecheck, and the real-browser suite **192 of 192** (it drives section 11: the preview, the confirmation, a commit, the refusals, an interrupted commit, and that a model's or a project's words are shown as plain text). All tests are offline; the git ones run real git in scratch repositories under a temporary home, so no test reads the machine's own git settings.
- **207 deliberate breaks** of the rules (one exact change to one rule, then the tests must fail), by area: the git wrapper 36, the commit rules and the repository look 58, the record's columns and what a commit in progress blocks 9, the service 42, the routes 16, the page's rules 45, and one in the real browser. **Every one was caught in the end.** 19 survived the first time (the old tests proved what git *does*, or faked the process call whole) and were strengthened; two of them, "a bare repository" and "not inside a work tree", can be told apart only by a test that fakes git's answer, because real git, run with our settings, refuses first.
- **Four real runs** with the configured model and real git (above): 37 programs started by the product, all allowed git calls, 0 planted markers ran against 6 for plain git as the control.
- **One independent review** by a fresh reviewer on the most capable model, who ran its own experiments against the product's real code and real git: **1 Critical, 2 Important, 9 Minor** (eight are listed above and left; the ninth was this page's own wrong claims, which are corrected), and ten behaviours it declined to judge (each weighed and kept, see the limits). The Critical (git fetched in a partial clone and started the repository's own fetch program) and both Important findings (a filter program started by the *preview* when another file had an empty `filter=`; a file the repository holds with Windows line endings was refused with a false reason) were reproduced, then **fixed test-first, each test watched failing first**: `test_a_partial_clone_never_makes_git_fetch_a_missing_file` (a real `blob:none` partial clone with a marker program as its fetch program), `test_an_empty_filter_setting_does_not_hide_the_next_files_filter` (a real clean-filter marker) with eight faked attribute answers that do not match the question, and `test_a_file_stored_with_crlf_while_git_would_now_convert_it_is_refused_for_the_true_reason`. One of my first fixes was wrong (git refuses `--no-filters` together with `--path`) and the test I had written first showed it. **The three fixes were then broken on purpose, 11 breaks: 10 caught first time and 1 survivor** (trailing text after git's last separator was accepted) **strengthened with a test and caught.** The Minor findings are listed above.
- **Not checked:** another git version or system; a partial clone with a real network remote (the test uses git's local file transport); the hosted version (it has no section 11); a real phone.

## Limits

- **Not a security boundary and not version control.** The overrides name the settings known to start a program in these calls. A setting nobody listed could still start one from the repository's own `.git/config`. They are a net, not a proof.
- **The commit is unsigned and made without your hooks.** A project that requires either must commit by hand. A server-side hook or CI may still refuse the branch later.
- **The change stays uncommitted on your own branch** until you undo it or switch. Section 11 never does that for you.
- **The ignore rules read** are the repository's own (`.gitignore` files and `.git/info/exclude`) and the one file outside it: the file `core.excludesFile` names (git itself expands a `~`: `config --type=path`), or, when no setting names one, git's default `$XDG_CONFIG_HOME/git/ignore` (else `<home>/.config/git/ignore`). A setting replaces the default file, as in git. *Fixed in slice BA, task 2: before that, a `~` and git's default file were not read (the isolation's home folder is empty), so a new file that only the person's own rules exclude could have been committed; found by the independent review and reproduced.* A setting git itself cannot expand (`~someone` it does not know) is refused in words, because plain git stops on every command then. The default location is worked out by three lines of ours, not by git: a future git that moves it would not be followed until this is updated.
- A file stored through a filter, or whose repository version is not what the run read, is refused, and a file with mixed line endings may be refused by caution. A file the repository holds with Windows line endings while your settings convert them is refused with its own reason (above).
- Tested with git 2.53 on Windows only. Another git version or another system was not tried. In particular, the guarantee that git never fetches a missing file needs **git 2.45 or newer**; on an older git, in a partial clone, it was not tried and may not hold.
- Folder runs only; a run on a GitHub link, and the hosted version, have no section 11.
- **A commit you make on your own branch in the very moment between the last check and the write** is caught only if it changes `HEAD` before the write reads it again. The commit is built on the commit id that was checked, never on the word `HEAD`, so a `HEAD` that moves later cannot change what it is built from; the window is short but not zero.

## Known smaller issues (found by the independent review, deliberately not fixed in this slice)

The review found one Critical (git fetched in a partial clone) and two Important problems (a filter program started by the preview; a false reason for a file the repository holds with Windows line endings). All three are fixed, each with a test that failed first. These eight smaller ones were graded Minor and were left, so the owner could choose. **Items 7, 1, 2 and 3 are fixed (slice BA, tasks 1 to 4, 2026-12-08); four are still open.**

1. **FIXED (slice BA, task 2; [design](superpowers/specs/2026-12-08-global-ignore-design.md)).** *Was: a global ignore file written with `~` was not read, and neither was git's default global ignore file, so a new file that only those rules exclude could be committed.* `gitrun.py` now asks git to expand the one setting (`config --type=path --get core.excludesFile`, where the person's settings really are) and passes the full path on; with no setting it looks for git's default file the way git does and passes it only if the file exists. The empty home is kept for every call, so nothing the person's settings name can start a program (a real test with a planted fsmonitor program in the same global settings). 16 new tests (7 with real git, 9 with a recorder of how git is asked) and one updated; the 5 real-git tests that show the problem were watched failing first. With the whole fix switched off, 11 tests fail (those 5, five of the recorder tests and the updated one); the other 6 new tests pass either way **on purpose**: they pin what must NOT change (no file means nothing is added, a folder is not an ignore file, a setting replaces the default, a full path still works) and are each caught by their own break. **16 deliberate breaks, all caught.**
2. **FIXED (slice BA, task 3; [design](superpowers/specs/2026-12-08-split-index-design.md)).** *Was: `core.splitIndex` in a repository made git write `.git/sharedindex.<id>` while the scratch index was built.* Reproduced first with real git: the read-only look left nothing, but building the commit left **two** `sharedindex.*` files in the person's `.git`. Now `-c core.splitIndex=false` is a **fifth override on every call** (the settings read too), so git writes a plain scratch index and no shared file; the commit is the same commit. The "four" in this page, `CLAUDE.md`, the roadmap, the README and the recorder tests became "five". 1 real-git test (watched failing first, then green) and the recorder test that every call carries all five overrides, with the slices that skip the overrides moved from `[4:]` to `[5:]`; the deliberate breaks are listed in the design note's result. Nothing is ever deleted from the person's `.git`.
3. **FIXED (slice BA, task 4; [design](superpowers/specs/2026-12-08-two-repositories-design.md)).** *Was: a `core.worktree` setting that points at a folder which is itself another repository made the look read that other repository's `HEAD`.* The review had understated it. Reproduced with real git before the change (a project folder whose `.git` file points at a git folder whose `core.worktree` names the other repository's folder, both with the same last commit): the look came back **clean**, and `make_commit`, given that look, **created the new branch in the OTHER repository**. Now `commit.py::same_repository` asks both the project's folder and the top it reported for `rev-parse --absolute-git-dir` and refuses when the answers differ (a failed or empty answer also means "not the same"): the look returns one problem in words that name no path and reads nothing, and `make_commit` makes the same check **before any write** and raises `CommitFailed`, because it must not trust the look it is given. The layouts that resemble it still work and have their own tests: a plain repository (project at the top and in a sub-folder), a linked worktree and a repository whose git folder is kept elsewhere (`--separate-git-dir`). 14 new tests (6 of them with real git; the pure rule has its own with a stand-in for git, including letter case and slash direction on Windows); **17 deliberate breaks, all caught** (2 survived at first, both asking git for the relative `--git-dir` spelling, because the only tests selected were the odd layouts, so an explicit control for an ordinary repository was added). The preview now starts two more git processes and a commit two more.
4. **If the database fails right after git finished**, the apply's row stays `committing` until the server restarts (then it becomes `interrupted`), and Undo and Keep refuse meanwhile.
5. **A file whose original cannot be hashed at all** (for example `core.safecrlf=true` refuses it) is reported as "had changes of your own", which is not the true reason.
6. **In a project that is a sub-folder, the sentences about a case-only clash and about a link name the other path as the repository counts it** (from its top), while the file is named as the project knows it. It is never an absolute path.
7. **FIXED (slice BA, task 1; [design](superpowers/specs/2026-12-08-git-wrapper-design.md)).** *Was: on Windows, if the `git` found on the `PATH` is a `.cmd` or `.bat` wrapper, file names would reach `cmd.exe` as arguments (not reproduced: Git for Windows ships `git.exe`).* `gitrun.py` now refuses a `git` whose name ends in `.cmd` or `.bat` (any letter case) in plain words and **before any process or scratch folder exists**, for every call path (`_need_exe`). It is **not** "must end in `.exe`": a bare `git` is still allowed (Windows resolves it by adding `.exe` only), and it never quietly switches to a `git.exe` found elsewhere on the `PATH`. 21 new tests (the 11 that refuse a wrapper were watched failing first; the 10 that show a real `git` name is still allowed pass before and after, by design); **15 deliberate breaks, all caught** (the suffix list, letter case, each call path, the words, the order of the check, the exception type, and "quietly prefer `git.exe`", which needed a stronger test first).
8. **A project folder whose name begins or ends with a space** would be damaged where the repository's prefix is read (not possible on Windows).

Weighed by the review and kept as limits: names that differ only by Unicode normalisation are not told apart (only case is); a folder whose listing is over 1,000,000 bytes of output (about 15,000 entries) is refused as "too much output"; a git killed by its 30-second limit can leave a `tmp_obj_*` file or a `.lock` in `.git`; the author is read from `user.name` and `user.email` only (not `author.name`, `user.useConfigOnly` or `i18n.commitEncoding`); a check that finishes between the look and the claim is not read again (the same as Apply); the preview starts about twenty-two short git processes on every page read.
