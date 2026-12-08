# Slice BA, task 4: refuse a folder whose working tree belongs to a different repository (review item M3 of slice AZ)

Short design (a small change). Written 2026-12-08. Source of the problem: the independent review of slice AZ, item 3 in [docs/branch-commit.md](../../branch-commit.md).

## Intent and why

The look (`look_at_repository`) and the commit (`make_commit`) both start the same way: ask git for the **top of the working tree** (`rev-parse --show-toplevel`) and then run git again **from that
top**, so every path is spelled relative to the top. Normally the top belongs to the same repository as the project's folder. A repository's own settings can say otherwise: `core.worktree`
can name the working tree of **another** repository (or a `.git` file can point at a git folder whose `core.worktree` does). Git, run from that top, then finds the OTHER repository's own `.git`.

The review had said this makes the look read the other repository's `HEAD`. Reproduced with real git before any change, it is worse than that:

- The look returned a **clean** result (no problem at all): the last commit, the author and the file facts were all read from the other repository.
- `make_commit`, given that look, built the commit **and created the new branch in the other repository**, not in the repository the project's folder belongs to.

It needs an odd layout, and both repositories needed the same last commit for nothing to look wrong. But the whole point of the step is that it changes **only** the person's own repository (and only a new branch's ref and git's object store), so a way for it to write somewhere else is closed, not left.

## Goals

- The look refuses this layout, in words that name no path, with `head`, `blobs`, `modes` and `author` left empty: nothing was read from either repository.
- `make_commit` refuses it too, with `CommitFailed`, **before any write**, even when it is given a look that was clean (the layout could change between the look and the commit).
- The ordinary layouts that look similar still work: a **linked worktree** (`git worktree add`), a repository whose git folder is **kept elsewhere** (`git init --separate-git-dir`), and a project folder that is a sub-folder of its repository.

## Non-goals and anti-goals

- Not a general check that the layout is "sensible". Only: do the project's folder and the top it reported belong to one repository.
- Nothing is repaired, moved or written to make the layout work. The person is told to commit with git itself.
- Not a security boundary (see the limits in [docs/branch-commit.md](../../branch-commit.md)); it closes a way to write in the wrong place by mistake.

## Approaches considered

1. **Compare `rev-parse --absolute-git-dir` from the project's folder and from the top (chosen).** Each repository has exactly one absolute git folder, so two different answers mean two repositories. It is what the review recommended. It costs two more git processes in the look and two in the commit.
2. **Pin the git folder explicitly** (`--git-dir=<the first answer>`) on every later call. Then the top could never lead somewhere else. But it changes every call's arguments (the allowed list and the recorder tests change with it), and it would silently work in a layout the person did not expect instead of saying so.
3. **Only fix the look.** The look is what a person sees, but `make_commit` is the one that writes, and it is given a look by its caller: the two must not trust each other, so the check is made in both.

## The design

- `conductor/commit.py::same_repository(git, top) -> bool`: asks both for `rev-parse --absolute-git-dir` and compares the answers with `os.path.normcase` (git already resolves the real path, so one repository is spelled the same way from both places; `normcase` is a second net for Windows, where letter case and slash direction are not a difference). A failed call, an empty answer or a difference all mean "not the same".
- `look_at_repository`: right after the top is found, if the two are not the same repository, return a `RepoLook` with one problem (`DIFFERENT_REPOSITORIES`) and nothing read.
- `make_commit` (`_build`): the same check right after `top = git.at(...)`, raising `CommitFailed(DIFFERENT_REPOSITORIES)` before the scratch index or any object exists.
- The words name no path and no setting's value. They say what was found (the folder and the top of its working tree belong to different repositories), that nothing was changed, and what to do (commit with git itself).
- Tests: a helper `split_repository` in `tests/gitkit.py` builds the layout with real git; three look tests (the layout refused in words, a linked worktree allowed, a separate git folder allowed from a sub-folder), one commit test (no branch in either repository, nothing in the words that names the scratch folder), and pure tests of `same_repository` with a stand-in for git (the same, different, a failed answer on either side, an empty answer, and on Windows letter case and slash direction).

## Left to the builder

The wording of the problem; the set of deliberate breaks.

## Result (2026-12-08)

Built as designed (approach 1). The problem was reproduced with real git before any change (a one-off script, not a test): the look was clean, and `make_commit` created its branch in the other repository.

- `conductor/commit.py`: `same_repository`, the constant `DIFFERENT_REPOSITORIES`, and the check in `look_at_repository` and in `_build`. The first version compared `normcase(normpath(answer))`; `normpath` was dropped (it turns an empty answer into `.`, which needed its own guard; the comparison is now `normcase` and "not empty").
- `tests/gitkit.py`: `split_repository`, the contrived layout built with real git.
- **Tests: 14 new** (6 with real git, 8 pure). The layout test and the commit test each fail when their own guard is removed (breaks T1 and T2). The controls (a plain repository from its top and from a sub-folder, a linked worktree, a repository with its git folder kept elsewhere) pass before and after **on purpose**: they pin what must keep working.
- **17 deliberate breaks, all caught in the end.** 15 were caught the first time (the look's check gone, the commit's check gone, the verdict inverted, always the same, never the same, an empty answer counted as the same, no `normcase`, a failed answer ignored, only one of the two failures checked, each side asked through the wrong object, the wrong exception, the words changed, a look that keeps what it read). **2 survived** (T13 and T14: asking git for the relative `--git-dir` spelling on one side or on the first): the tests I had selected for the run were the odd layouts only, and a relative spelling is only wrong in an ordinary repository seen from its top. A control test for an ordinary repository (from the top and from a sub-folder) was added, and both breaks were then caught. The original file was restored byte for byte after each break.
- Docs: `docs/branch-commit.md` (item 3 fixed, the refusal list, the process count), `CLAUDE.md`, the roadmap, and the README, whose sentence about a shared index file (fixed by task 3) was still saying "a known smaller issue".
- Not done, on purpose: the person's `.git` and `core.worktree` setting are never changed or repaired, and the layout is refused, not worked around.
