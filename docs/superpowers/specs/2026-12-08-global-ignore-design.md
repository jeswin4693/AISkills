# Slice BA, task 2: read the person's own ignore file (review item M1 of slice AZ)

Short design (a small change). Written 2026-12-08. Source of the problem: the independent review of slice AZ, item 1 in [docs/branch-commit.md](../../branch-commit.md).

## Intent and why

Before a commit is made, the look checks that no NEW file in the change is one git would refuse to add because of an ignore rule (`check-ignore`). Git reads ignore rules from three places: the
repository's `.gitignore` files, `.git/info/exclude`, and **one file outside the repository**: the one `core.excludesFile` names, or, when that is not set, git's default
`$XDG_CONFIG_HOME/git/ignore` (else `$HOME/.config/git/ignore`).

Every git call of this step runs with an **empty "home"** on purpose, so that nothing in the person's own git settings can start a program (a hook, an fsmonitor command, a signing program).
That same empty home made git look for the outside file in the wrong place. A setting written the usual way, `core.excludesFile = ~/.gitignore_global`, pointed at a file that is not there, and
git's default file was never found. **A new file that only the person's own rules exclude (a `*.secret` rule, say) would have been committed on the new branch.** Reproduced with real git
before the fix: five new tests failed, listed in the result below.

## Goals

- The person's outside ignore file is honoured exactly as plain git honours it: a `~` is expanded, git's default location is found (the XDG folder first, then `.config` under the home folder), and a
  written setting **replaces** the default file (never both), as in git.
- Still nothing the person's settings name can start a program. The fix may not give git the real home back for any call.
- A setting git itself cannot expand (`~someone` it does not know) is refused in words, because plain git then stops on every command (checked with git 2.53: exit 128 on `rev-parse` too).

## Non-goals and anti-goals

- Not a way to read other things from the person's home. In particular git's default **attributes** file (`~/.config/git/attributes`) stays unread, as before.
- Not our own reading of ignore rules. We never open the ignore file; git does.
- Not a new override: `core.excludesFile` was already one of the five stored-text settings passed on. Only its value changes.

## Approaches considered

1. **Ask git to expand the one setting, and find the default file the way git does (chosen).** `git config --type=path --get core.excludesFile`, run where the person's settings really are (the same
   read that already finds the other four settings), returns the full path; it is passed on as before. With no setting, the default path is worked out from `XDG_CONFIG_HOME` and `HOME`
   and passed only if that file exists, so every other call stays exactly as it was. Small, and git does the hard part.
2. Give `check-ignore` the person's real home. Fixes both cases with no new code, but widens what the person's own files can influence in that call (git's default attributes file and other
   home-based reads), which is the very thing the empty home is for.
3. Read and apply the ignore file ourselves. Re-implements git's ignore rules (patterns, negation, directories): more code, and it would disagree with git in corner cases.
4. Do nothing and document it. Honest, but a `~` is the usual way to write this setting, so the check would be wrong for most people who have one.

## The design

- `gitrun.py::Git._global_ignore_file(written)`, called once from `_stored_text_settings` (so once per `Git`, as before):
  - setting present: `config --type=path --get core.excludesFile` through the existing `_read` (same overrides, the person's real settings). Exit not 0 means `GitRefused("git could not read its settings.")`, which the look already turns into a problem in its own words. The answer replaces the raw value in the pair passed on.
  - setting absent: `$XDG_CONFIG_HOME/git/ignore` if `XDG_CONFIG_HOME` is non-empty, else `<HOME>/.config/git/ignore` (`HOME`, else the platform's home folder); passed as `core.excludesFile=<that path>` (forward slashes) only if it is a file. A location that cannot be looked at (`OSError`) counts as no file.
- Tests (real git first, watched failing; unit tests with a recorder for how git is asked): see the result.
- Docs: `docs/branch-commit.md` (item 1 fixed, the limit about the ignore file rewritten), the roadmap, `CLAUDE.md`'s status line.

## Left to the builder

The wording of the refusal (the existing sentence is reused). The set of deliberate breaks.

## Known remaining difference

The default location is worked out by our own three lines, not by git. If a future git changes where its default ignore file lives, this step would not find it until updated. A `core.excludesFile` set in a repository's own settings with a `~` is expanded under the person's real home, as plain git does.

## Result (2026-12-08)

Built as designed (approach 1). Real git settled two things first: plain git expands the `~` and ignores the file; `config --type=path` returns the full expanded path; a `~someone` git does not know stops plain git on every command (exit 128), so refusing is what git itself does.

- `conductor/gitrun.py`: `_global_ignore_file` (about 20 lines), one call in `_stored_text_settings`, a sentence in the module's own description. Every call still runs with the empty home.
- **Tests:** 7 new with real git in `tests/test_commit_look.py` (a `~` setting, a full-path setting, git's default file under the XDG folder, the default under `.config` with no XDG folder, a setting that replaces the default, a setting git cannot expand, and that a program named in the same global settings still does not start) and 9 new with a recorder in `tests/test_gitrun.py`, plus one existing test updated (its fake git answered the new read with the wrong blob), plus an autouse fixture so no test in that file reads the machine's own home. The 5 real-git tests that show the problem failed before the fix was written. With the whole fix switched off 11 tests fail; the other 6 new tests pass either way on purpose (they pin behaviour that must not change).
- **16 deliberate breaks, all caught, 0 survivors** (the fix off; a written setting never expanded; the read without `--type=path`; the read in the emptied home; a failed expansion ignored; the line break kept; the XDG folder ignored; the home fallback without `.config`; the default passed when the file is missing; a folder taken for the file; backslashes in the path; an unreadable location raised; another exception type; the path read with no setting; the raw `~` kept; the default winning over a written setting). The file was restored byte for byte and the tests were green again. 247 tests of the 8 git and commit test files pass.
- Not done, on purpose: git's default **attributes** file stays unread (the empty home is the point); a `~` in a repository's own `core.excludesFile` is expanded under the real home, as plain git does.
