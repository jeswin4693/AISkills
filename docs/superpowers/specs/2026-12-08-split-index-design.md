# Slice BA, task 3: keep git from leaving a shared index file behind (review item M2 of slice AZ)

Short design (a small change). Written 2026-12-08. Source of the problem: the independent review of slice AZ, item 2 in [docs/branch-commit.md](../../branch-commit.md).

## Intent and why

The commit step builds its commit in a **scratch index** (a file in the server's own folder, named by `GIT_INDEX_FILE`), so the person's own index is never touched. A repository can ask git for a
"split index" (`core.splitIndex = true`). Git then stores the bulk of an index in a **shared index file in the git folder**, `.git/sharedindex.<id>`, and the index file itself only holds the
changes on top of it. The shared file goes to the git folder, **not next to the scratch index**. So every index write of the step left a `sharedindex.*` file in the person's `.git`.

Reproduced with real git before the change: a repository with `core.splitIndex = true` set after its set-up, one look and one commit: the look left nothing, the commit left **two** `sharedindex.*` files. Nothing was wrong with the commit itself, and the person's index, branch and files were
untouched, but the step had promised to change only the new branch's ref and git's object store, and `.git` is the person's.

## Goals

- The look and the commit leave no `sharedindex.*` file in the person's `.git`, with `core.splitIndex = true` in the repository's own settings (or the person's).
- The commit is the same commit as without a split index.

## Non-goals and anti-goals

- Not a cleanup of files other tools left. Nothing is deleted from the person's `.git`, ever.
- Not a promise that git writes nothing else there: loose objects are expected (the commit's own objects), and a git killed by its time limit can leave a `tmp_obj_*` file or a `.lock` (already listed as a limit).

## Approaches considered

1. **A fifth override on every call, `-c core.splitIndex=false` (chosen).** Git then writes a plain index and no shared file. It is the fix the review named. It keeps the rule that **every call carries the same overrides**, so there is no list of "calls that write an index" to keep in step with the allowed sub-commands.
2. The override only on the calls that write the scratch index (`read-tree`, `update-index`, `write-tree`). Fewer processes carry it, but the rule "every call is the same" is lost and a sub-command added to the allowed list later could leak a shared index unnoticed.
3. Delete the `sharedindex.*` files the step made. Deleting inside the person's `.git` is the kind of action this module exists to avoid, and a file named by an id could be mistaken for the person's own.
4. Point `GIT_DIR` somewhere else for the index calls. Git would then not find the repository's objects: not workable.

## The design

- `gitrun.py::Git._overrides`: one more pair, `core.splitIndex=false`, so the pairs are five and every call carries them before its sub-command (the settings read too).
- Tests: a real-git test (the repository's `core.splitIndex` turned on after its set-up; the look and the commit each leave no shared index file, and the commit still holds the files), and the recorder test that every call carries all five overrides, with the slices that skip the overrides moved from `[4:]` to `[5:]`.
- Docs: "four overrides" becomes "five" in `gitrun.py`'s own description, `CLAUDE.md` (the project rule and the slice AZ status line), the roadmap and `docs/branch-commit.md`; item 2 is marked fixed.

## Left to the builder

The set of deliberate breaks; the wording of the comment on the override.

## Result (2026-12-08)

Built as designed (approach 1), and the problem was reproduced with real git before any change.

- `conductor/gitrun.py`: one more pair in `_overrides` (`core.splitIndex=false`), a comment saying why, and the module's own description now says five overrides.
- **Tests:** 1 new real-git test in `tests/test_commit_make.py` (`core.splitIndex` turned on after the set-up; the look and the commit each leave no `sharedindex.*` file, and the commit still holds the files). It failed first (the commit left **two** shared index files; the read-only look left none) and fails again, on its own, when the override is removed. The recorder test now checks all five overrides on every call (renamed from "four"), and the two helpers that skip the overrides moved from `[4:]` to `[5:]`; 7 recorder tests were red until the override existed.
- **8 deliberate breaks, all caught, 0 survivors** (the override removed; its value `true`; its key misspelled; missing on the settings read; missing on `run`; present only on the index-writing sub-commands, which is approach 2; missing only on `update-index`; missing only on `write-tree`). The file was restored byte for byte and the tests were green again.
- Docs: "four" became "five" in `gitrun.py`, `CLAUDE.md` (the project rule; the slice AZ status line says "four, five since slice BA task 3" because that is what AZ built), the roadmap, the README and `docs/branch-commit.md`.
- Not done, on purpose: nothing is deleted from the person's `.git`; other settings that could make git write files there were not found by the review and none is guessed at (`GIT_OPTIONAL_LOCKS=0` already stops git from refreshing the person's own index during the look).
