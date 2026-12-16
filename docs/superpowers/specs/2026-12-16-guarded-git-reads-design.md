# Guarded git reads (slice CD): design

Audit item 8 ([limits audit](../plans/2026-12-14-limits-audit.md)): "The graph starts git itself". The audit said whether that can be abused was **not tested**. It was tested on 2026-12-16 and it can.

## Why

CLAUDE.md says the only program the product starts for git is `conductor/gitrun.py` (five `-c` overrides, a cleaned environment, never a write to the person's repository). Four read-only launches do not follow it:
`graph/files.py` (`rev-parse`, `ls-files`), `graph/history.py` (`log`), `evidence/snapshot.py` (`rev-parse`, `status --porcelain`). A repository's own files can name a program, and git starts it.
Measured with a harmless marker script, a plain git as the control for each route, and the product's own calls on a throwaway repository (probes kept in the session scratchpad; each becomes a test):

| Route (what the repository holds) | Product call that started it |
|---|---|
| `core.fsmonitor` in `.git/config` | `git status` (evidence), `git ls-files` (graph) |
| a clean filter: `.gitattributes` + `filter.X.clean` in `.git/config` | `git status` |
| a `post-index-change` hook in `.git/hooks` (fired because `git status` refreshes and WRITES the index) | `git status` |
| `log.showSignature` + `gpg.program` in `.git/config`, on a commit with a signature | `git log` (graph history) |
| a submodule whose own config has `core.fsmonitor` (the outer `git status` runs a child in it) | `git status` |

`rev-parse` started nothing on any route. Reach is rare (a folder with a hostile `.git/config` or `.git/hooks`, which a normal `git clone` does not bring over) but the harm is a program run as the owner, and the project's own rule says this must not happen.

## Goals

1. None of the five routes starts a program through any of the four launches, proved by a test per route that has a working control (plain git starts the marker) and then runs the product's calls.
2. The read-only calls never write into the person's `.git` (no index refresh: `GIT_OPTIONAL_LOCKS=0`), proved by the index file being byte-for-byte the same after `git_dirty`.
3. Normal repositories behave as before: same file list, same history numbers, same dirty answer.
4. The rule in CLAUDE.md says what is true, and the audit and the roadmap are corrected ("nothing audited is left" was wrong: items 2, 7 and 8 were open).

## Non-goals

`conductor/gitrun.py` and `conductor/checks.py` (a scratch repository, reviewed in slice AU) are not changed. No new library. No trust prompt (VS Code's Workspace Trust is the model but is a UI feature for a product with other users; this one is local only). No change to what the graph computes.

## Approaches considered

1. **One guarded launcher for the read-only calls (chosen; the owner said "work as per your wish" after I recommended it).** Fixed switches, one place, one test per route.
2. Refuse git on a folder whose config can start a program (strict allow-list, fail closed; the graph walks the files itself and skips history). Rejected for now: Git LFS and unusual but harmless configs would lose history facts, and a config parser that disagrees with git is itself a hole.
3. Only write the exception into the rule. Rejected: the hole is measured and real.

## The design

In `graph/gitenv.py` (already used by the graph and the evidence code; `git_env` is not changed, a test pins it):

- `run_git(root, *args, timeout)`: starts `git` with `-c core.hooksPath=<an empty folder>`, `-c core.fsmonitor=false`, `-c log.showSignature=false`, `-c core.quotepath=false`, then `-C root`, and the environment of `git_env` plus `GIT_OPTIONAL_LOCKS=0`. `-c` reaches the child processes git starts (measured: it stopped the submodule's child), so `GIT_OPTIONAL_LOCKS` and the overrides apply to them too.
- The four launches use it. `git status` also gets `--ignore-submodules=dirty` (no child `status` in a submodule at all).
- A clean filter cannot be switched off by a fixed setting, because its name is chosen by the repository. So `git_dirty` first asks git (`git config --show-scope --name-only --get-regexp ^filter\.`, which starts nothing) whether the repository's OWN settings (scope `local` or `worktree`; the person's global and system settings are trusted) define a filter. If so, `status` is **not run** and the answer is `True`: uncommitted changes cannot be ruled out. That is the safe direction for the evidence note ("a commit id does not describe a working tree with uncommitted changes"), and it is said in the doc as a limit. Outside a repository, or when git cannot read the settings, the answer stays `False` (as a failed `status` gave before); an old git that does not know `--show-scope` gives `True`.

## What is left to the builder

The exact wording of the doc; the name of the empty hooks folder (a per-process temporary folder, removed when the program ends); how the tests plant each route (a marker script, one per route, portable to the Linux run).

## Risks

A route nobody measured stays open: the doc lists the five that were measured, the ones reasoned away (a pager needs a terminal; `diff.external` and textconv are not used by these commands; credentials and ssh need a network) and says the list is not a proof. A different git version may arm a route differently: a test whose control does not start the marker skips itself with a reason, it never passes by doing nothing.
