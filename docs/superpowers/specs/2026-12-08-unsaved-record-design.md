# Slice BA, task 5: when the database refuses the write that ends a commit (review item M4 of slice AZ)

Short design (a small change). Written 2026-12-08. Source of the problem: the independent review of slice AZ, item 4 in [docs/branch-commit.md](../../branch-commit.md).

## Intent and why

Putting a change on a branch has three parts: **claim** the apply (its row says `committing`, so nothing can undo, keep or check it while git works), **do the git work** (outside the shared lock, it can take seconds), and
**write how it ended** (`committed`, `interrupted`, or back to the earlier state). The last write comes AFTER git has finished. If the database refuses it, nothing can be taken back: the branch exists.

Reproduced with the current code before any change (a test that makes the database refuse the ending write, real git):

- The call raised the database's own error. Over HTTP that is a bare "Internal Server Error": the person is **not told that a branch was made**.
- The branch existed, and the apply's row stayed `committing`. Keep, Undo, a check, a second commit and the erase of the person all refused ("a commit is being made right now") **until the server restarted**; only the start-up recovery turns `committing` into `interrupted`.
- The write was tried exactly once. (SQLite already waits up to 5 seconds for a lock on each try, so a short lock is not the case that matters; a database that stays unwritable is.)

## Goals

- A short failure costs nothing: the ending write is tried again.
- If it still fails, the person is told **what is true** in plain words: the branch (and its commit) were made, or may exist, or nothing was made; the change is still applied; reload the page. The words carry nothing the database said (it can hold a path).
- The row does not stay stuck once the database accepts writes again, without waiting for a restart.
- The answer is a server error (500), not a bad request: it is not the person's mistake.

## Non-goals and anti-goals

- Not a general retry of every database write. Only the one that ends a claimed commit, because it is the only one that happens after an action that cannot be taken back.
- Nothing is kept on disk. If the server stops first, the start-up recovery (`Database.recover_interrupted`) still turns `committing` into `interrupted`, and its words claim only what it knows ("may or may not exist").
- No sleeping inside the shared lock (`task_runs.CLAIM`): the tries happen after the claim has been given back.
- No new background thread, timer or table.

## Approaches considered

1. **Retry, honest words, keep the ending in memory and write it on the next read (chosen).** It fixes all three findings with one small store, and it needs no reader of `committing` (Undo, Keep, a check, erase) to learn a new rule: the row itself becomes true again.
2. Retry and honest words only. Simpler, but the row stays `committing` until a restart: the third finding stays.
3. Treat a `committing` row as stale when no commit is running (an in-memory set of running commits). Every reader of `committing` (Undo, Keep, the check's start, erase, the preview) would need the same rule, in classes that do not know each other. Too many places to keep in step.
4. A background thread that retries until the database answers. A thread to start, stop and test for a rare event; a server that is shutting down would have to wait for it.

## The design

- `builder/errors.py`: `RecordNotSaved(BuilderError)`; `api/app.py`: its handler answers **500** with `{detail}`.
- `task_commits.py`:
  - `SAVE_PAUSES = (0.3, 1.0)`: three tries, the pauses before the second and third (about 1.3 s, on top of SQLite's own wait on each try).
  - `TaskCommits._finish(aid, branch, how, **values)` replaces `_set` for the five writes that end a claimed commit. After the last failed try it **keeps** the ending, **logs** it for whoever runs the server (the branch and the commit are named in the log, and the database's error text rides on the log record only), and raises `RecordNotSaved` with `unsaved_words(branch, how, commit_id)`. `how` is what happened to the branch: `made`, `interrupted` or `none`.
  - `UnsavedEndings`: a small thread-safe store, **one per `Builder`**, handed to every `TaskCommits`. This matters: `Builder.task_commits` makes a **new** `TaskCommits` for every request, so a store on the object was lost between the failing request and the page's reload. The first version of the tests found this.
  - `TaskCommits._settle()` runs at the start of every read of a commit (`_see`: the preview and the commit). For each kept ending it calls `_write_pending`, which updates **only the row it was made for**: still `committing`, still the same branch (a restart's recovery, or anything else, may have moved it on, and then the kept words are no longer true). A failed write keeps the ending for the next read and never breaks the read; a row that no longer matches is left alone and the ending is forgotten.
- Words (`unsaved_words`): `made`: "The branch 'X' was made (commit abcdef123456), but this server could not save the record of it." `interrupted`: "The branch 'X' may exist (git did not finish), and this server could not save that either." `none`: "No branch was made and your repository was not touched, but this server could not save that." Each ends: "Your change is still applied. Reload the page: the server tries again to save the record then."
- Tests (`tests/test_task_commits_record.py`, 20, and one over HTTP in `test_task_commits_api.py`): the words for each outcome, three tries and no more, the waiting between tries, a success that waits for nothing, the heal on the next read and then Keep and Undo work, a heal that never overwrites a row that moved on (another state, another branch), a database that still refuses (the read goes on, the ending is kept), every request finding what an earlier one kept, and no path or database text in any answer.

## Left to the builder

The wording; the set of deliberate breaks; whether the heal also runs from other readers than the commit's own. It does not, and no page change is needed: `frontend/src/lib/useTaskCommit.ts` reloads the commit's preview after EVERY commit ("worked or refused, show what is true now"), which is the read that heals the row, so the row is normally true again a moment after the failed click; and `lib/api.ts` shows the `detail` of any non-OK answer, so the words reach the person. The heal makes the row true for every other reader (Undo, Keep, a check, erase) at once, because they all read the same row.

## Result (2026-12-08)

Built as designed (approach 1). The problem was reproduced with the unchanged code first (a throwaway test, deleted again): the call raised a raw database error, the branch existed, the row stayed `committing`, Keep was refused after the database worked again, and the write was tried once.

- **Code:** `RecordNotSaved` (`builder/errors.py`, exported, answered 500 in `api/app.py`); `SAVE_PAUSES`, `unsaved_words`, `UnsavedEndings`, `TaskCommits._finish`, `_settle` and `_write_pending` in `builder/task_commits.py`; `Builder.unsaved_commits` handed to every `TaskCommits` in `builder/service.py`. The five writes that end a claimed commit go through `_finish`. No frontend change.
- **A flaw the first tests found in my first version:** the kept ending lived on the `TaskCommits` object, and `Builder.task_commits` makes a new one for every request, so the page's reload never found it. It now lives on the builder (`test_every_request_finds_what_an_earlier_one_could_not_write` pins it).
- **Tests: 21 new** (20 in `tests/test_task_commits_record.py`, 1 over HTTP in `tests/test_task_commits_api.py`), all with real git.
- **37 deliberate breaks, all caught in the end.** 36 were caught the first time (the tries: two, one, four, no waiting, a success not returned at once, only one kind of failure caught; the ending not kept, no error raised, each of the five endings labelled wrongly or written once with no retry; every sentence of the words; the heal ignoring the row's state, its branch or both, never running, escaping when it fails, forgetting a healed or a failed ending; the store not shared between requests; a 400 instead of a 500; the log quiet or without the commit). **1 survived**: the heal that did not stamp the row (`updated_at`); the heal test now asserts the row is stamped later than the commit and than the claim, and the break is caught. Every file was restored byte for byte after each break (two of the three are CRLF in the working copy, so the multi-line breaks use CRLF).
- **Wider run:** 667 tests passed in the task, builder, commit and git test files (the whole backend suite is run once at the end of slice BA).
- **Docs:** `docs/branch-commit.md` (item 4 fixed, the route's 500), `CLAUDE.md`, the roadmap.
- **Not done, on purpose:** the ending is not kept on disk (a restart's own recovery stays the last resort); other writes that follow an action that cannot be taken back were not found by the review, and none is guessed at. A database that never works again leaves the row `committing` until the server is restarted, and then `interrupted`: the words in that case say the branch "may or may not exist".
