# Slice BA, task 9: a `real_git` marker for a quicker test loop

Short design (a small change to the test setup). Written 2026-12-08.

## Intent and why

The backend suite takes **16 min 31 s** (6,144 passed, 12 skipped, measured 2026-12-08 on the tree at `6c72b5b`). While working on the review items of slice AZ, every change to the commit step needed
the 8 git test files and, before a commit, the whole suite. The note that started this task said: "a marker for the slow real-git tests so they run only before a commit".

Measured before building anything, because a marker only helps if it covers what is slow:

- **No single test is the problem.** The slowest is 9 s; 70 tests take over 2 s each (about 200 s together); the rest of the time is spread over about 6,000 tests at roughly 0.15 s.
- **The real-git tests are 232 of 6,174 tests (3.8 %) and take 4 min 55 s of the 16 min 31 s (about 30 %).** So they are few, but they are the slow ones per test (a repository is made, git is started many times).
  A quick loop without them is about 11 to 12 minutes (the measured number is in the result below). That is a real gain, not a big one: the other 70 % is the rest of the suite.

## Goals

- A marker, `real_git`, on every test that starts a real git, so `python -m pytest -m "not real_git"` is the quick loop and `python -m pytest -m real_git` runs just those.
- **A plain `python -m pytest` still runs every test.** "All tests, offline" in `CLAUDE.md` stays true, and the full run is the check before a commit.
- No edit to the 8 test files that declare real-git tests, and a new test written the usual way is marked for free.

## Non-goals and anti-goals

- Not a different default. Making the real-git tests opt-in would change what a plain run means and make it easy to commit without ever running them: rejected.
- Not a claim that the marker finds every test that starts git. It marks the tests that **declare** it, by the standard skip reason (a test that calls the `git()` helper in `conftest.py` and has no skip is not marked).
- No new library (see "Approaches", item 4).

## Approaches considered

1. **A hook that recognises the standard skip reasons (chosen).** Every real-git test already says "I need git" by skipping itself when there is none, in four forms: `@needs_git` (92 uses in four files), a
   module-level `pytestmark` (two files), a `skipif` on one test (two files), and one version gate. One `pytest_collection_modifyitems` in `conftest.py` turns that sign into the marker. About 15 lines, nothing else edited.
2. Add `@pytest.mark.real_git` (or a shared decorator) to every declaration. About 110 edits across nine files, and a new test could forget it.
3. Make the real-git tests opt-in (a flag or an environment variable). Changes the meaning of a plain run: rejected above.
4. **Run the suite in parallel** (`pytest-xdist`). Probably the largest gain of all (the work is spread over 6,000 tests), but it is a **new development library** and it needs the tests to be safe to run side by side (the
   Docker-based ones and anything with a fixed port or folder). Not done here: it needs the owner's decision first.
5. Do nothing. The loop stays 16 minutes.

## The design

- `tests/gitkit.py`: `GIT_SKIP_REASONS` (the two wordings the suite uses today: "git is not on this machine" and "git is not installed") and `mark_real_git(items)`: for every collected item with a `skipif` whose reason is one of
  those (read through `item.iter_markers("skipif")`, so a decorator, a module's `pytestmark` and a class's both count), add `pytest.mark.real_git`; it returns how many it marked. It reads the reason, not whether git is
  here, so it marks the same tests on a machine with no git.
- `tests/conftest.py`: the hook that calls it. `pyproject.toml`: the marker is registered (a misspelling under `--strict-markers` is an error, not silence).
- Tests, `tests/test_real_git_marker.py`: the rule on stand-in items (both wordings, a test that would run and one that would skip, other reasons, a plain skip, no reason); a real pytest collection over two small
  probe files in `tests/probes/` (not collected by a normal run) that shows which of their tests land in `-m real_git` and in `-m "not real_git"` with `--strict-markers` on; and a **guard** that reads every
  skip reason in the suite and fails if one talks about git in a wording the rule does not know, so a new wording cannot quietly leave a real-git test unmarked.

## Left to the builder

The names of the probe tests; the set of deliberate breaks; where the commands are documented.

## Result (2026-12-08)

**Built as designed.** One rule and one hook, a registered marker, 18 new tests (`tests/test_real_git_marker.py`) and two probe files (`tests/probes/`). No existing test file was edited.

**Measured, on the final tree:**

| Run | Tests | Result | Time |
|---|---|---|---|
| The full suite before this task (`6c72b5b`) | 6,156 | 6,144 passed, 12 skipped | 16 min 31 s |
| `python -m pytest -m real_git` | 232 | 232 passed | 4 min 55 s |
| `python -m pytest -m "not real_git"` (the quick loop) | 5,942 | 5,930 passed, 12 skipped | **12 min 25 s** |

The quick loop is about **4 minutes (25 %) shorter**. The 232 marked tests are the 232 of 6,174 that declare a real git: 66 in `test_commit_look.py`, 59 in `test_commit_make.py`, 38 in `test_task_commits.py`, 33 in `test_task_commits_api.py`,
20 in `test_task_commits_record.py`, 7 in `test_checks.py`, 5 in `test_gitrun.py`, 2 in `test_task_commits_db.py` and 2 in `test_runner_actions.py`. The two runs together are the full suite on the final tree: **6,162 passed,
12 skipped, none failed** (the quick loop shows the same 12 skips as the earlier full run; none of the 232 marked tests skipped, because git is here).

- **The 12 minutes that remain are not git.** The time is spread over thousands of ordinary tests (the slowest of all takes 9 s), so no marker can cut it much further. The honest next step is running the suite in
  parallel, which is a new development library and so the owner's decision.
- **What the marker does not cover.** A test that starts git through the `git()` helper in `conftest.py` (the graph-history tests) and has no skip is not marked: the marker follows the sign a test already gives, and
  the guard test only checks the skip reasons that exist.
- **A cost to know about.** The marker test file takes about 7 s (it starts a few `pytest --collect-only` processes of its own and pays the one-time 4.5 s import every pytest process pays).

**Deliberate breaks: 12 meaningful, all caught the first time** (the hook never called; the second wording forgotten; only a test's own marks read, not its module's or class's; the marker misspelled; the marker not registered; the rule
inverted; any reason that mentions git counting; the count off by one; only a test that would run marked; a plain skip treated as a skipif; nothing counted; every test marked). A 13th (removing the description from the
registration) was **invalid**: my replacement left stray text and made `pyproject.toml` unreadable, so it "failed" for the wrong reason; registration itself is covered by the "not registered" break, and the 13th was dropped.

**Mistakes on the way, kept for the record.** The first version of the integration tests started seven `pytest --collect-only` processes and took 60 s; restructured to three runs over light probe files, it takes 7 s. The first
version of the real-file checks collected heavy test files (7 to 8 s each of imports); the probe files are light (under 1 s).
