# Slice BA, task 8: read git's answers about a folder's name exactly (review item M8 of slice AZ)

Short design (a small change). Written 2026-12-08. Source of the problem: the independent review of slice AZ, item 8 in [docs/branch-commit.md](../../branch-commit.md).

## Intent and why

The look asks git two questions whose answers are **names**: where the project sits inside the repository (`rev-parse --show-prefix`, for example `sub/`) and where the top of the repository is (`--show-toplevel`). It
read both with `.strip()`, which removes spaces from the ends of a text. For a name, a space at the end is part of the name.

The review said a folder name that "begins or ends with a space would be damaged ... (not possible on Windows)". **That is half true, and the half that is false matters.**

- **Reproduced first, on this Windows machine with real git:** a folder named `" sub"` (a **leading** space) can be made and used. The look came back **clean** with `prefix = "sub/"` and no problem, so a new file
  in that project was approved to be committed as `sub/new.py` instead of `" sub/new.py"`: a clean look followed by a commit in the **wrong folder**. An edit to an existing file was refused with a false reason
  ("not in the repository's last commit"), because `sub/a.py` is not the name the repository holds.
- A folder name that **ends** in a space cannot be made on Windows (the attempt fails with "No such file or directory"), but it can on Linux, and the Docker image the hosted version runs in is Linux. There the trimmed
  top path named a folder that is not there. That part is tested with a faked git answer, because this machine cannot produce it.

## Goals

- The prefix and the top of the repository are read **exactly as git printed them**: only the line break is removed.
- A prefix git printed in a shape it never prints (a line break inside a folder name, a line missing or added, no slash at the end, no final line break) is **refused in words**, not guessed: `PLACE_NOT_UNDERSTOOD`,
  with nothing passed on (empty head, prefix and blobs) and no path in the sentence.
- Nothing else changes: an ordinary project, a sub-folder project, a folder with a space in the middle of its name.

## Non-goals and anti-goals

- Not a way to support a line break inside a folder name: it is refused, plainly. `rev-parse` cannot print the prefix NUL-separated, so there is no exact reading to be had.
- No change to which files are refused, and no change to the commit's own writing (it already used `look.prefix`).
- `same_repository` still trims the two git-folder answers it compares: both sides are trimmed the same way, so a repository is still equal to itself, and two repositories whose folders differ only by a trailing space
  are not a case worth a rule.

## Approaches considered

1. **Read the answer exactly and refuse a shape git never prints (chosen).** Smallest change that makes the reading exact; refuses what it cannot read exactly instead of guessing.
2. Compute the prefix ourselves from the two folders (project folder relative to the top). It would handle a line break in a name, but it duplicates what git already says, depends on how the operating system spells
   and cases the two paths (Windows is the reason `normcase` exists in `same_repository`), and is a larger change than a Minor item deserves.
3. Document it as "not possible on Windows". Wrong: a leading space is possible, and the result is a clean look and a commit in the wrong folder.

## The design

- `look_at_repository`: after the existing "is this a normal repository" check, require `len(lines) == 4`, `lines[3] == ""` and a prefix that is empty or ends in `/`; otherwise return a look whose only problem is
  `PLACE_NOT_UNDERSTOOD`. Then `prefix = lines[2]`, untouched.
- `look_at_repository` reads `--show-toplevel` with `.rstrip("\n")`; `_build` reads its own `--show-toplevel` answer without trimming. The two commit ids on the same line of output are still trimmed (they are hex).
- Tests: real git for a project in `" sub"`, in `" a/b"` and in `"a/ b"` (the space inside is the control: it was never damaged); a real end-to-end commit whose branch must hold `" sub/a.py"` and `" sub/new.py"`; faked
  `--show-prefix` answers in five shapes git never prints; and two spy tests (look and commit) that the top path reaches `Git.at` with its trailing space.

## Left to the builder

The wording of the one new sentence; the set of deliberate breaks.

## Result (2026-12-08)

**Built as designed.** 12 new tests: 4 with real git (a project in `" sub"`, in `" a/b"`, the control `"a/ b"`, and a real end-to-end commit whose branch holds `" sub/a.py"` and `" sub/new.py"`) and 8 with a faked answer or a spy
(six shapes of a `--show-prefix` answer git never prints, and one spy each, in the look and in the commit, that the top path reaches `Git.at` with its trailing space). The code change is one new constant, one shape
check and two reads without a trim, all in `conductor/commit.py`.

- **Watched failing first.** The two leading-space projects failed with the false refusal "not in the repository's last commit"; the faked-answer tests failed because nothing refused those shapes; both spy tests saw the trimmed path.
  The space-inside control passed before and after on purpose.
- **A claim in the review was wrong, and the doc now says so.** "Not possible on Windows" holds for a trailing space only; a leading space works on Windows and produced a clean look followed by a commit in the wrong folder.
- **A weak test found by a break.** J4 (`len(lines) != 4` made `< 4`) survived at first: the `lines[3] != ""` test already refuses most extra lines, but not an answer whose third line looks right and is followed by an
  empty line and more (`x/`, empty, `z/`), which is exactly what a folder named `x` containing a folder whose name begins with a line break prints. That shape is now a test case.
- **A harness mistake, not a test mistake.** J9 and J10 were skipped the first time because their text occurred twice in `commit.py` (another refusal ends with the same words); they were made unique and re-run.

**Deliberate breaks: 14, all caught in the end** (the prefix trimmed again, or only its leading space; the shape check never refusing; extra lines allowed; the last piece allowed to hold something; a prefix without its
slash allowed; an empty prefix refused; every answer refused; the refusal losing its way forward, its cause, or carrying a prefix; the top trimmed again in the look, kept with its line break, or trimmed again in the commit).

**Not run for this task:** the full backend suite (planned once at the end of slice BA), web and browser suites (no frontend code was touched).
