# Slice BA, task 1: refuse a git that is a `.cmd` or `.bat` wrapper (review item M7 of slice AZ)

Short design (a small change). Written 2026-12-08. Source of the problem: the independent review of slice AZ, listed as item 7 in [docs/branch-commit.md](../../branch-commit.md).

## Intent and why

The commit step starts **only** `git`, and only through `conductor/gitrun.py`. Every file name reaches git as a plain argument. That guarantee holds when the program is a real executable, because Windows
then builds the process directly. It does **not** hold when the program is a `.cmd` or `.bat` file: Windows starts `cmd.exe` to run the script, and `cmd.exe` reads the arguments as shell text
(`&`, `^`, `%` and quotes mean something to it). A project file named `a&calc.py` would then be a command, not a name.

How a wrapper can be chosen: `Git.__init__` uses `shutil.which("git")`, and on Windows that follows `PATHEXT`, so a `git.cmd` in an earlier `PATH` folder is returned ahead of the real `git.exe`
in a later one. The review could not reproduce a real failure (Git for Windows ships `git.exe`), so this is a hardening of a path that is wrong in principle, not a bug anyone has hit.

## Goals

- A `git` whose file name ends in `.cmd` or `.bat` (any letter case) is refused with plain words **before any process is started**, for every call path: `run` and the settings read both go through `_need_exe`.
- The words say what to do: put the real `git.exe` first on the `PATH`.
- The refusal reaches the person the way "git was not found" already does (`GitRefused`, turned into a problem in `commit.py`). No new route, column or page.

## Non-goals and anti-goals

- **Not** "the file must end in `.exe`". The tests, and a person who sets `exe`, pass a bare `git`; Windows resolves a bare name by adding `.exe` only, so it can never be a wrapper. A stricter rule would break them for no gain.
- **Not** a silent switch to another `git` found elsewhere. Quietly running a different program than the person's `PATH` names is the kind of surprise this module exists to avoid.
- Not a claim of a security boundary: [docs/branch-commit.md](../../branch-commit.md) already says the overrides are a net.

## Approaches considered

1. **Refuse a `.cmd` or `.bat` name (chosen).** Smallest change, matches the review's own fix, and the person is told what to fix. The rule does not depend on the operating system, so one test proves it everywhere.
2. Search for `git.exe` explicitly (`shutil.which("git.exe")`) and skip wrappers. Works without bothering the person, but it runs a different program than the one `PATH` names, and hides that a wrapper exists.
3. Require an `.exe` suffix on Windows. The review's wording, but it fails for the bare name the tests and `Git(exe=...)` callers use; fixing that means resolving the bare name first, which is more code for the same protection.

## The design

- `gitrun.py`: a constant `WRAPPER_SUFFIXES = (".cmd", ".bat")` and a check in `_need_exe`: if `str(self._exe).lower().endswith(WRAPPER_SUFFIXES)` (a plain string test, so a Windows-style path is judged the same on every system), raise `GitRefused("The git found on this computer is a .cmd or .bat script, which this step does not start. Put git.exe first on your PATH, then try again.")`.
- Tests (written first, each watched failing): a `.cmd` and a `.BAT` path are refused by `run` and by `config_value`, **no process is started** (a spy on `subprocess.run` and `Popen`), the message holds no path, a bare `git` and a `.exe` path are not refused, and `commit.py` shows the refusal as a problem in its own words.
- Docs: `docs/branch-commit.md` (item 7 moves from "known smaller issues" to fixed, and the "Not checked" line is updated), the roadmap, `CLAUDE.md`'s status line.

## Left to the builder

The exact wording of the sentence, as long as it names no path and says what to do. Deliberate breaks of the one rule (the suffix list, the lower-casing, the place of the check) as in earlier slices.

## Result (2026-12-08)

Built as designed, with one addition to the tests: the "quietly prefer `git.exe`" anti-goal needed a fake `PATH` that has a real `git.exe` later than the wrapper, and only then did the matching break fail.

- `conductor/gitrun.py`: `WRAPPER_SUFFIXES`, one check in `_need_exe`, one line in the module's own description. Four lines in all.
- 21 new tests in `tests/test_gitrun.py`: 9 wrapper names refused on four call paths (`run`, `config_value`, `at`, `with_index`) with no process and no scratch folder, 10 real names still allowed, a wrapper found by `shutil.which` refused while a real `git.exe` sits later on the `PATH`, and the commit step showing the refusal as a problem in its own words. The 11 refusing tests failed first; the 10 allowing tests pass before and after, by design.
- **15 deliberate breaks, all caught, 0 survivors** (suffix list x2, letter case, "everything but `.exe`", the settings read and `run` each unprotected, the path in the words, `PATH` and `git.exe` missing from the words, the check after the scratch folder is made, `.at()` using another git, another exception type, quietly preferring `git.exe`, the check off, and refusing only full paths). The file was restored byte for byte and the tests were green again.
- Not done, on purpose: a trailing dot or space after the suffix (Windows ignores them when opening a file) is not handled, because `shutil.which` never returns such a name and no caller passes one.
