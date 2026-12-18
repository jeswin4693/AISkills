# Stop a running check (slice BT)

**Check the change** can run for up to about ten minutes. Until this slice the only way out was to wait. Now a check you started has a **Stop this check** button.
Design: [specs/2026-12-11-stop-a-check-design.md](superpowers/specs/2026-12-11-stop-a-check-design.md). Background: [check-the-change.md](check-the-change.md). The same idea for a build, a suggestion run and a behaviour scan: [stop-a-job.md](stop-a-job.md) (slice CK).

## The idea in five parts

| Question | Answer |
|---|---|
| **What is it?** | A button that ends a check that is still working. The program running inside the sandbox is killed, no further step starts, the throwaway copy is deleted, and the check is kept as **Stopped**. |
| **Why is it needed?** | A check can hold you for minutes and holds one of the server's two background workers. If you pressed Check by mistake, or chose the wrong test folder, waiting was the only choice. |
| **How does it work inside?** | See "How it works" below: one on/off flag per check (a Python `threading.Event`), looked at in every place a check waits. |
| **Where is it used?** | On the Task Plan page, section 9 ("Check the change"), while a check works. Over HTTP: `POST /api/task-runs/{run}/checks/{check}/stop`. |
| **Example** | A project's test sleeps for 100 seconds. You press Stop. Within about two seconds the container is gone (`docker ps` shows nothing), the page says "Stopped", and the copy of your project is deleted. |

## What you see

- While a check works: the spinner, and **Stop this check**. After the press the button says **Stopping…** (it is a couple of seconds, not instant: the page asks the server again every 1.5 s).
- When it has ended: a **Stopped** badge and one sentence: *"You stopped this check before it finished. Nothing it found is shown, because part of a check is not a check."* You can delete it, or press Check again.
- In the list of checks: "You stopped this check". It is **never** shown as a failure, and it has **no verdict**.
- If the server refuses (the check ended just before your press): its sentence is shown and the button comes back if the check is still going.

## How it works

**A flag, not a database column.** Each working check has a `threading.Event`: a flag that is either "not set" or "set", and that code can look at from any thread. The flags live in `CheckStops`
(`builder/task_checks.py`), one per `Builder`, because the server makes a new `TaskChecks` object for every web request, and your press arrives in a different request from the one that started the check.
No database change was needed: a check only ever lives inside the running server (a restart already fails every working check).

**Everywhere a check waits, it looks at the flag:**

1. **Before it copies your project**, and **after** (a big project takes a while to copy).
2. **Before every sandbox call** (`_Deadline` in `conductor/checks.py`, which already refused a call after 480 seconds).
3. **While a sandbox call runs**: the program that waits for the container (`bounded_run`) used to wait in one long step; it now waits in steps of 0.25 s and looks at the flag between them. On a stop it
   kills that program, and `DockerRunner.run` then kills the container **by name**: the same path a timeout already took.
4. **While the package install runs**: the install already polled every 2 seconds to watch its size; the flag is one more reason to kill it. Nothing is saved for a stopped install.
5. **Before the patch check** (it starts `git`, up to 30 seconds).

**Why the stop is not an ordinary error.** A stop is raised as `Cancelled`, which derives from `BaseException` (like `KeyboardInterrupt`) and not from `Exception`. The package installer has an
`except Exception` that turns any surprise into "could not run"; a normal exception would have been swallowed there and the check would have gone on, while the page said "stopping". Only the job that
owns the check catches `Cancelled`, by name, and records `stopped`.

**What is recorded.** Status `stopped`, no outcome, no result, and what the check was asked for. The apply step counts only `done` checks, so a stopped check can never be read as "the change was checked".
A stop that arrives just after the check finished changes nothing: the update runs only on a row that is still `working`.

## What the tests prove

- The sandbox end: a real program is killed within the 0.25 s step (heartbeat file stops changing); the container is killed by name; the install container stops; a stop already set starts nothing;
  `Cancelled` is not an `Exception`.
- The check end: a stop before the copy, during it, between two sandbox calls, inside a call and inside the install each end the check, remove the copy, and start nothing more. A runner that was written
  before stopping existed is handed nothing new when no stop is asked for.
- The service and route: stopped is its own ending; a press through another service object still reaches the check; 404 for another person's check (the same words as a missing one), 409 for one that has
  ended; a "working" row nobody is working on is ended by the press instead of staying working for ever; off in the hosted version.
- **Real Docker** (`tests/test_checks_stop_live.py`): a real test that sleeps 100 s is stopped, the check returns in under 15 s, and `docker ps` no longer lists the container; the same for the install container.

**Numbers (2026-12-11):** 33 new backend tests (9 sandbox, 9 check layer, 9 service, 4 route, 2 real Docker) plus 7 new web tests (6 in `PlanCheckStop.test.tsx`, 1 in `taskCheck.test.ts`, and one new assertion inside an existing `taskCheck` test).
The whole backend suite: **8,795 passed, 42 skipped, 0 failed** (9 min 8 s, `-n 6`); web: 48 files, 1,016 tests, `npm run typecheck` clean. The browser (Playwright) suite was **not** run and there is no browser test
for the Stop button yet. The two real-Docker tests were run on the final code (2 passed, 16 s, no `skillforge-` container left behind).

**Deliberate breaks: 24, all caught.** Each break makes one small wrong change (a stop that is never looked at, a container that is not killed, a late stop that overwrites a finished report, a stopped check
that the apply step counts, a route that ignores whose check it is, ...), runs the tests that should notice, and puts the file back byte for byte. One break survived the first time: "`bounded_run` starts the
program though the stop is already set". The test only looked for a marker file, and a program that is started and killed a moment later never gets to write one. The test now spies on `Popen` and asserts it
was never called; the same break is caught. (The harness's first run also died on one hung run; it now kills a hung run's whole process tree and counts it as a failure.)

## Limits, plainly

- **Not instant:** the page polls every 1.5 s, and an install is looked at every 2 s, so expect up to about 2 to 4 seconds.
- **Your own check only.** A check the run's *model* asks for inside a run is not given the stop (stopping the run still ends it, but only after the check, within its time limits). Giving it the run's stop is a
  possible next step.
- **The two git steps** of the patch check (30 seconds at most) finish before a stop is seen.
- **A check that waits for another check's install of the same packages** (one lock per package list) is ended when that install ends; the stop is seen right after.
- **A restart** still fails a working check, as before; a stopped check is not "failed".
- **Only the first press counts.** Pressing again while it is stopping is refused in the page; over HTTP a second press just sets the same flag again.
