# Slice BT: stop a running check (design)

**Size: a small change, written short.** Owner's request (2026-12-11): "start to work on the next phases of the pending things". The order came from the audit of documented limits
(stale docs, A8, A3, A12, A5, A6). Two of the six turned out smaller than the audit said and one was re-ranked by measurement, so the first real slice is A6.

## Why

**Check the change** can hold a person for up to about ten minutes, and one of the server's two background workers with it: the longest sandbox calls are the install (300 s) and a test run (120 s),
and today the only way out is to wait ([check-the-change.md](../../check-the-change.md), "A check cannot be stopped once it has started"). A run of the model can already be stopped; the check is the one
long job a person cannot end.

## What was found (not guessed)

- A8 (clean up Lab runs): **measured and not built.** This machine's database, 208 KB after three weeks, holds one Lab run of 3 KB and no scan runs. Written in `testing-lab.md`.
- A3 (the sandbox's 200,000-byte cut): **mostly closed by slice BD.** What remains is a flag shared by two streams for compile complaints only.
- The seam for a stop already exists: `_Deadline` in `conductor/checks.py` wraps every sandbox call to refuse one that would START after 480 s; `DockerRunner.run` already kills a container by name on
  a timeout; `run_install` already polls every 2 s and kills by name when the install grows too large.
- **A trap found while reading:** `PackageInstaller.install` has `except Exception` (`conductor/install.py`) that turns any surprise into "could not run", and `PackageInstaller` calls the sandbox
  directly, not through `_Deadline`. A stop that is an ordinary exception would be swallowed there and the check would go on as if nothing happened.

## Goals / non-goals / anti-goals

- **Goal:** a "Stop this check" button; the check ends within about two seconds, whatever it is doing (making the copy, installing, compiling, running tests); the container is killed; the copy is removed.
- **Goal:** an honest record. A stopped check has status `stopped`, **no verdict and no partial result**, and is never counted by the apply step (it only counts `done` checks). A half a check is not a check.
- **Non-goal:** the model's own `check_change` action inside a run (it ends by its limits; stopping the run still works as before). **Non-goal:** the two short git steps of the patch check (30 s at most,
  they end first; the stop is seen at the next sandbox call).
- **Anti-goal:** a stop that reports "stopped" while a container still runs, or that turns into "could not run" (a lie about why) or into a pass.

## Approaches

| | What | Trade-off |
|---|---|---|
| A | Look for a stop only **between** sandbox calls (the way `_Deadline` looks at the clock) | About 20 lines, but the call in progress still runs to its limit (up to 5 minutes): the main complaint stays |
| **B (chosen)** | A, **and** end the call in progress: the wait loop of `bounded_run` and the install's poll loop both look at the stop and kill the container by name, as a timeout already does | A little more, in the sandbox's wait loop, but it is the same kill path a timeout takes |
| C | Run each check in its own process and kill that | A new process model for one button; heavy |

## Design (my calls, stated)

1. **The signal is a `threading.Event` held in memory by `TaskChecks`**, one per working check, made in `start()` before the job is handed over (so a stop can never miss it) and dropped when the job ends.
   No new column and no migration: a check lives only in this server's thread pool, and a restart already fails every working check. `status` is a free `String(16)`, so `stopped` fits.
2. **`Cancelled` derives from `BaseException`**, like `KeyboardInterrupt`, so no `except Exception` on the way up (there is one in the installer) can swallow it. `TaskChecks._execute` catches it by name.
3. `bounded_run(..., cancel=Event)` waits in short steps (0.25 s) instead of one long `wait`, and on a stop kills the client, drains its readers and raises `Cancelled`. `DockerRunner.run(..., cancel=)` then
   kills the container by name (the timeout path) and re-raises. `Watch` gets an optional `stop` that `run_install` reads in its existing poll loop (so at most `poll_s`, 2 s).
4. `_Deadline` takes the event: a stop raises `Cancelled` before any call starts and passes `cancel=` to the one that does. The installer gets it as `install(..., stop=)`, passed only when given, so every
   existing fake of the sandbox keeps working.
5. `POST /api/task-runs/{rid}/checks/{cid}/stop`: 200 with the check (still `working` until its job ends, normally under two seconds), 409 when it is not working, 404 for another person's or a missing one.
6. The page shows **Stop this check** while a check works, says "Stopping…" after the press, and shows a **Stopped** badge and one sentence when it ends. No result is shown for it.

## Left to the builder

Names of the new tests and the exact words (they follow the page's plain style); the live proof with a real container (a test that sleeps, stopped, the container gone); deliberate breaks of each rule above.

## Honest limits to write down afterwards

A stop during the two git steps waits for them (30 s at most). The model's own check is not stoppable by the person except by stopping the run. A server restart still fails a working check, as before.
