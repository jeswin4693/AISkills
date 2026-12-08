# Slice BB, task 2: run the git-branch tests on Linux git

Short design (a check of what already exists, one script, a few tests). Written 2026-12-08. The owner handed the choice of the next step to me and then said "go ahead with task 2".

## Intent and why

Slice AZ (apply, then put the change on a new git branch) was written and tested on Windows with git 2.53, and its docs said so: "tested on Windows only". Linux differs in ways that matter to a commit built from files:
an executable bit, folder names that may end in a space or hold a tab, a quote or a line break, and a backslash that is only a letter. A test written on Windows can hide a Linux-only failure, and a Windows-only
test can pass only because of how Windows reads a path. The M8 item of the review said a trailing space "cannot be made on Windows but can on Linux", and it was never tested.

## Goals

- Run the tests that start a real git (the 232 marked `real_git`) on real Linux git, and then the whole backend suite on Linux, and find out what differs.
- Make it **one command**, repeatable, that changes nothing in the repository and needs no secret.
- Turn what the Linux run shows into permanent tests, and prove those tests can fail.

## Non-goals and anti-goals

- Not a CI service and not a matrix of git versions or systems (macOS, an older git): one Linux, one git version. A run on an older git (Debian 12 has 2.39) would test the "needs git 2.45" claim and stays open.
- Not a way to test uncommitted work: the script tests the last commit (`git archive HEAD`).
- No change to the product. No new library.
- Nothing about the user's own containers: the script uses only its own image and `docker run --rm`.

## Approaches considered

1. **A throwaway container in the Docker that already exists inside WSL (chosen).** `python:3.13-slim` is already there; the image adds git, a non-root user and the dev requirements. Nothing is installed in the WSL distribution itself.
2. Install Python and the requirements inside the WSL Ubuntu and run there. Rejected: it fills the distribution that hosts Docker, and a leftover from an earlier run could hide a missing dependency.
3. A hosted CI run (GitHub Actions). Rejected: it needs a push and a hosted runner, and the product is developed locally.
4. Mount the working folder and run on it. Rejected: the Windows working copy is CRLF for some files and sits on a slow Windows drive; the export of the last commit is exactly what a Linux checkout holds.

## The design

- `scripts/linux-tests/Dockerfile`: Python 3.13 slim (Debian 13), git, a user `tester` (id 1000, not root: root would ignore file permissions), `requirements-dev.txt`. No secret, no project code.
- `scripts/linux-tests.ps1`: exports `HEAD` with `git -c core.autocrlf=false archive` (this machine's `autocrlf=true` would otherwise write CRLF into the export), builds the image once per set of requirements (the tag is made from the two requirements
  files, so a change builds a new image), mounts the export **read-only** and copies it inside the container, runs `python -m pytest <args> -rfE`, and exits with pytest's exit code. Details and use: [docs/linux-tests.md](../../linux-tests.md).
- Tests: a Windows-only test fixed; ten Linux-only tests added (they skip on Windows) in `tests/test_commit_make.py`.

## What the first runs found (2026-12-08)

| Run | Result |
|---|---|
| The 232 `real_git` tests on Linux git 2.47.3, 6 workers | **232 passed, 0 skipped, 0 failed, 26.6 s** (the same tests took about 5 min on Windows) |
| The whole suite on Linux, first run | 6,125 passed, 48 skipped, **1 failed**, 2 min 26 s |

- **The one failure was a Windows-shaped test, not a product bug.** `test_a_folder_with_dot_dot_is_named_by_the_folder_it_is` built `…\sub\..` with a backslash. On Windows that is "the parent folder"; on Linux it is one oddly named folder that does not
  exist, so the product rightly answered with an error. It now tests `/` everywhere (new coverage on Windows too) and the backslash only where it is a separator. **A deliberate break** (the product stops calling `.resolve()`) makes both variants fail on Windows.
- **The 48 skips are all expected on Linux:** 35 need the Docker sandbox (the container has no Docker; on Windows they ran through WSL), 7 are Windows-only (short names, junctions, drive paths, letter case), 3 need `node`, 3 need the internet.
- **Awkward folder names, on real Linux git (a throwaway probe first, then permanent tests).** A trailing space, two trailing spaces, a trailing space in a parent folder, a tab, a quote, a backslash and spaces around a folder: the look is clean, the prefix
  is exact, and the commit holds exactly the right files at the right paths. A repository whose own folder ends in a space is read exactly. **A line break inside a folder name is refused in words** (the shape check of M8), and no branch is made.
  So the M8 fix holds for the case it could not test on Windows. **Ten new tests** (7 + 1 + 2), skipped on Windows.
- **Not a finding, but checked:** `apply.py` already copies the original file's permissions onto the new file, so an executable file stays executable (a test for it exists and runs on Linux).

## Result (2026-12-08)

**Built as designed.** After the fixes, the script ran on commit `78827c8`: **6,136 passed, 49 skipped, 0 failed in 3 min 16 s** (the 49th skip is the backslash variant of the `..` test); 229 s with the one-time image build. The same commit on Windows
(6 workers): 6,163 passed, 22 skipped (the 12 from before and the 10 new Linux-only ones), 0 failed, 7 min 19 s. Both add up to 6,185 tests.

**Deliberate breaks, on Linux git, in a scratch copy of `commit.py`: 4 of 4 caught** (control run first: 147 passed): the look trims the top of the repository (2 tests fail), the commit step trims it (2), the prefix is trimmed (3), the
line-break guard is switched off (8). The new Linux-only tests are among those that catch the first two. **One honest gap:** the seven awkward-name tests passed under all four breaks; none of my breaks is a regression they alone catch (a name
containing a tab, quote or backslash would be mishandled if the code ever parsed git's text output instead of its NUL-separated output, which I did not simulate). They pin the behaviour; I cannot say they have been seen to fail.

## Mistakes on the way, kept for the record

- The first export had CRLF in every file: `git archive` applies the machine's `core.autocrlf=true`. Found by counting CR bytes in the export against the stored file (0); the script now passes `core.autocrlf=false`.
- The first image build failed in 3 seconds: this Docker (Ubuntu's `docker.io`) has no `--progress` option.
- GNU tar (the one in Git for Windows) reads `C:` in a file name as a remote host, so the script runs `tar` from inside its work folder with relative names.

## Limits

- One Linux (Debian 13) and one git version (2.47.3). Not macOS, not an older git, not a different file system (the container's files live on Docker's own file system).
- The 35 Docker-based tests cannot run inside the container; they are covered by the Windows run (through WSL).
- It tests the last commit, so commit first. The export stays in `%TEMP%\skillforge-linux-tests` until the next run.
- A container `tender_brown` (created 2026-11-23, exited with an error) was already in the WSL Docker; it is not from this work and was left alone.
