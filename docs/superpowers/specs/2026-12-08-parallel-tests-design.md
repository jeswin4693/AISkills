# Slice BB, task 1: run the backend tests in parallel (`pytest-xdist`)

Short design (a small change to the development tools, no product code). Written 2026-12-08. The owner handed the choice of the next step to me ("plan as per the flow that you prefer"), so the new development library is
approved by that; it is a **development** library only and never reaches the product or the Docker image.

## Intent and why

The product runs only on the owner's computer (deployment is on hold), so the test run is the only proof that a change works, and it costs 12 to 17 minutes every time. Slice BA task 9 measured that the time is spread over about
6,000 ordinary tests (the slowest takes 9 s) and that a marker can only trim about 25 %. The remaining big gain is to run tests at the same time on the computer's other processors.

## Goals

- `python -m pytest -n 6` runs the same tests as a plain run, at the same time on 6 worker processes, with the same result.
- A plain `python -m pytest` stays exactly as it was (one after another): it is the reference run, and it is what someone without the plugin gets.

## Non-goals and anti-goals

- **No `-n` in `addopts`.** It would change every run, including one test being debugged (`--pdb` does not work in workers, start-up cost is paid for one test), and it would break a run on a machine without the plugin. It
  would also be wrong for a copy of this project checked in the sandbox, which never uses a project's own `addopts` (docs/install-packages.md).
- Not a promise that every future test is safe side by side: three clean runs are evidence, not proof (see "Limits").
- Nothing about the product, the hosted image (`Dockerfile` installs only `backend/requirements.txt`) or the browser suite.

## Approaches considered

1. **A documented command, `-n 6` (chosen).** Nothing hidden, easy to remove, easy to change the number.
2. `-n auto` (one worker per processor, 14 here). Not chosen: measured below, more workers did not help, and it would take the whole machine while the owner works.
3. `-n 6` written into `addopts`. Rejected above.
4. Other distribution modes (`--dist loadfile`, `--dist worksteal`) to shorten the tail. Not tried: the default already ran clean and a further gain is small; it stays open.
5. Do nothing. The loop stays 17 minutes.

## What was checked before building

Processes do not share Python state, so what could clash is only what lives **outside** the process: a network port, a folder or file, a settings file, a container name. Searched for in the tests (a search for the usual signs, not a proof): none listens on a fixed
port (the only matches are a host string, a string inside a lockfile test and a local socket pair), none calls `os.chdir`, every test's data folder comes from `tmp_path_factory` through an autouse fixture in
`tests/conftest.py`, and the tests of the commit step point git at a temporary home (`isolate_git`). The tests that need a Linux Docker skip when there is none.

## The design

- `backend/requirements-dev.txt`: `pytest-xdist==3.8.0` (pinned like the other two; its one dependency, `execnet`, comes with it).
- README (Setup), CLAUDE.md (Commands, a rule that tests must stay safe side by side) and the roadmap name the command and the measured times.

## Result (2026-12-08)

Installed with `uv pip install` into the project's virtual environment (pytest-xdist 3.8.0, execnet 2.1.2, pytest 9.2.0). 14 processors, about 8.5 GB of free memory.

| Run | Tests | Result | Time |
|---|---|---|---|
| Quick loop (`-m "not real_git"`), one after another (slice BA task 9) | 5,942 | 5,930 passed, 12 skipped | 12 min 25 s |
| **Quick loop, `-n 6`** | 5,942 | **5,930 passed, 12 skipped** | **3 min 32 s** |
| Full suite, one after another (the two serial runs above added: 12:25 + 4:55) | 6,174 | 6,162 passed, 12 skipped | about 17 min 20 s |
| **Full suite, `-n 6`** | 6,174 | **6,162 passed, 12 skipped** | **6 min 31 s** |
| Full suite, `-n 10` | 6,174 | 6,162 passed, 12 skipped | 6 min 15 s |

- **About 3.5 times faster for the quick loop and about 2.7 times for the full suite**, with identical counts and the same 12 skips each time. Three parallel runs in a row, none with a failure.
- **Ten workers are only 16 s (4 %) better than six**, so six is the documented number. The first 3.5 minutes (the ordinary tests) shrink well; the 232 real-git tests do not: they add about 3 minutes in parallel against
  about 5 serial, because each one starts many `git` processes and starting processes is slow on Windows and does not get faster with more workers.
- The deliberate-break practice of the earlier tasks does not fit here (there is no product code), so the proof is the three clean runs.

## Limits

- Three clean runs are not proof that every test is safe side by side. A new test that listens on a fixed port, or writes to a fixed place outside `tmp_path`, can fail only when run in parallel: the rule is in CLAUDE.md.
- A test that waits for a time limit (the regular-expression child-process tests, for example) could fail on a very busy computer. If a parallel run fails, run that test alone before looking for a bug.
- The plain serial run is still the reference. The full suite in parallel was not repeated on a different machine or on Linux.
- `-n 6` uses 6 processors and several GB of memory while it runs: the computer stays usable, but it is busy.
