# Stop a working build, suggestion run or behaviour scan (slice CK)

A **build** (Builder), a **suggestion run** (Repository page, "Ask for ideas") and a **behaviour scan** (Behaviour Scan page) are each a series of model calls, and can take minutes. Until this slice the only
way out was to wait. Now each has a **Stop** button while it works.
Design: [specs/2026-12-18-stop-a-job-design.md](superpowers/specs/2026-12-18-stop-a-job-design.md). The same idea for a check of a run's change: [stop-a-check.md](stop-a-check.md).

## The idea in five parts

| Question | Answer |
|---|---|
| **What is it?** | A button that ends a job that is still working. The job is kept as **Stopped**: your own act, never shown as a failure, and with nothing half-done kept. |
| **Why is it needed?** | A job holds one of the server's two background workers, and while it works the library entry it uses cannot be deleted. If you started it on the wrong repository, or the wrong version of a skill, waiting was the only choice. ERP example: a buyer starts "suggest reorder points" on the wrong code base, or a scan of the wrong version of a purchasing skill. |
| **How does it work inside?** | One on/off flag per job (a Python `threading.Event`), kept in memory. The job's copy of the model service looks at it before every model call, right after each call is recorded, and while it waits between retries. When it is set it raises `Cancelled`; the job catches that **by name** and records `stopped`. |
| **Where is it used?** | The three pages above. Over HTTP: `POST /api/builds/{id}/stop`, `POST /api/suggestions/{id}/stop`, `POST /api/scans/{id}/stop`. |
| **Example** | You press **Stop this scan** during the second task run. The page says "Stopping…" until the model call that was already sent comes back (a few seconds), then "Stopped". No result is shown, "stopped by you" is in the list of earlier scans, and **Run it again** starts a new try. |

## What you see

| Page | While it works | After the press | When it has ended |
|---|---|---|---|
| Builder | **Stop this build** under the progress messages | the button says **Stopping…** and cannot be pressed again | A **Stopped** badge at the top and the words *"You stopped this build before it finished. Nothing it made is kept."* with **Try again** and **Start over**. **Discard this session…** works again. |
| Repository | **Stop** next to "Asking the model for ideas" | **Stopping…** | **Stopped** and *"You stopped this run before it finished. No ideas were kept."* with **Try again**. The list of earlier runs shows a **Stopped** badge. |
| Behaviour Scan | **Stop this scan** under the progress bar | **Stopping…** | **Stopped** and *"You stopped this scan before it finished. Nothing it found is shown, because part of a scan is not a scan."* with **Run it again**. The list of earlier scans says "stopped by you". |

A stopped item is **amber, never red**, and never says "failed" or "did not finish". The Dashboard treats a stopped build as your own act: it is **not** on "Needs attention", and "Recent builds" shows it with the
**Stopped** badge. If the server refuses a press (the job ended just before it), its sentence is shown ("It could not be stopped") and the button comes back if the job is still going.

## How it works

**A flag, not a database column.** `JobStops` (`builder/job_stops.py`) keeps one `threading.Event` for each working job, by its id, on the `Builder`. (The server makes a new service object for every web request, and
your press arrives in a different request from the one that started the job, so the flags live one level up, as in slice BT.) Nothing is saved to the database for it: a restart already marks every working row
failed, and no migration was needed (the status columns are plain text).

**Each job has its own flag, and the old one is never reused.** `begin(id)` makes a new event for every start or retry, and `end(id, event)` removes it only if it is still **that** event. So a **Try again**
pressed while the old job is still ending gets a fresh flag: the new job never starts already stopped, and the old job's ending cannot remove the new job's flag.

**Where the flag is looked at.** The job's model service is a copy made for that job (`AIService.with_stop`; it shares the counters with the original). It raises `Cancelled`:

1. **At the top of each attempt**, before the allowance is checked, so a stopped job takes no slot of your allowance.
2. **Right after each attempt's usage row is written**, on both the error and the ok path: an answer that comes back late is thrown away, but its call is still counted.
3. **In the wait between two retries** (`stop.wait(seconds)` instead of a plain sleep), so a long backoff ends at once.

A job also looks at the flag when it starts (a stop pressed while it still waited for a worker ends it without a single model call), and a suggestion run looks before it fetches the repository and before it
builds the graph.

**Why the stop is not an ordinary error.** `Cancelled` derives from `BaseException` (like `KeyboardInterrupt`, in the neutral module `cancelled.py`; `sandbox` re-exports it so slice BT's code is untouched), not from
`Exception`. The pipelines under these jobs have many `except Exception` handlers; a normal exception would be swallowed by one of them and the job would go on while the page said "stopping".

**Every job catches the stop by name.** A job runs on a thread pool, which swallows any exception it is not asked about: the row would stay `working` for ever. So `Builder._execute`, `SuggestRuns._execute` and
`ScanRuns._execute` each have an `except Cancelled`, and a test reads the code (with `ast`) and fails if a function handed to the runner is on neither list: "can receive a stop and catches it by name" or "is never
given one" (`tests/test_every_job_catches_a_stop.py`).

**What is recorded and what is kept.**

| | Status | Kept | Removed |
|---|---|---|---|
| Build | `stopped`, `retryable`, the sentence `STOPPED_BUILD` | the requirement you approved (`spec`), the usage rows | the partly built folder `builds/<id>` |
| Suggestion run | `stopped`, `retryable`, `STOPPED_RUN` | the usage rows | (no result was ever written) |
| Scan | `stopped`, `retryable`, `STOPPED_SCAN` | the usage rows, the progress as it was | (no result: part of a scan is not a scan) |

The **allowance is never given back**: every call already made keeps its usage row. The change to the row is made in one statement that only touches a row that is still `working`, so a stop that comes just after
the job finished changes nothing (this holds for the fallback that ends a row nobody holds a signal for as well, and for a build it also leaves the job record and the files alone).

**The routes.** Each one looks the row up **by the person**: another person's job, an unknown id and a malformed id are the same 404 as a missing one. A job that is not `working` is a 409 with a sentence. Otherwise
the flag is set and the row is returned **as it is now: still `working`**; the job ends it a moment later and the page's polling shows `stopped`. A `working` row that no job holds a flag for (a worker that died) is
ended by the press itself, so it is never `working` for ever. **Try again** (`retry`) now accepts a `stopped` row as well as a `failed` one and runs the same step again with the same input.

**Starting the same thing again while a stop is still ending.** The row stays `working` until the call in flight returns, so for that moment: a suggestion run or a scan started for the same thing hands back the
one that is stopping (the rule for any working one); **Try again** on an older scan of that version says *"The last scan of this version is still stopping. Try again in a moment."* A new start is **not** made
to skip the wait: the worker thread is still busy, and the hosted version's "runs working at once" limit still counts it, which is true.

## What the tests prove

- **The registry** (`tests/test_job_stops.py`): one event per job, `request` says whether anyone held one, `end` removes only its own event, a second `begin` gets a new event.
- **The model service** (`tests/test_ai_service_stop.py`): a stop before an attempt takes no allowance slot; a stop after an attempt keeps its usage row; a stop in a retry wait ends it at once; a bare provider is
  wrapped; the copy shares the counters of the original.
- **Each job** (`tests/test_build_stop.py`, `test_suggest_stop.py`, `test_scan_stop.py`, with a fake model that blocks on an event): a stop before the job starts makes no model call; a stop in the middle of a call
  and one when the call fails both end `stopped` (never `failed`, never retried); a stopped build has no folder but keeps its `spec`; usage rows stay counted; a double press is two 200s and then a 409; another
  person's job and a malformed id are 404; Try again runs a new job that is never already stopped.
- **A stop that arrives as the job finishes** (one test in each of the three job files; found by the independent review): the press has read the row as `working`, the job ends `done` before the press asks for its
  signal, and the press then changes nothing: the result, the job record and a build's files stay. The test forces that order with a held job runner.
- **The guard** (`tests/test_every_job_catches_a_stop.py`): every function handed to the runner is on one of the two lists and catches `Cancelled` by name.
- **The web** (`statusInfo`, `runInfo`, `scanLine`, `StopButton.test.tsx`, `StoppedCard.test.tsx`, `ScanResultStop.test.tsx`): a stopped item is the warn tone with the server's sentence (or the same words from
  `frontend/src/lib/stopJob.ts`), never red; the button draws nothing unless the job works, says "Stopping…" until the job ends, shows a refusal in words and comes back.
- **The browser** (three steps in `frontend/e2e/run.mjs`, with a fake model that is slow while a flag file exists): the full path on each page, the Dashboard rows of a stopped build, and the badge tone.
- **This document** (`tests/test_docs_facts.py`): it names the three routes the API declares and the three sentences the server writes, word for word, and the web's fallback sentences are the same.

## Numbers (2026-12-18)

| Gate | Result |
|---|---|
| Web typecheck | clean |
| Web unit tests | **1,145** passed in 56 files (1,122 before: 23 new) |
| Backend, one after another (the reference run) | **9,792 passed, 48 skipped** in 35:42 (9,741 before: 51 new = 46 stop tests in six files, 3 for the review's finding, 2 doc guards). The machine was about twice as slow as usual that day. |
| Browser (Edge) | **224 of 224** (221 before: 3 new steps) |
| Linux git | **9,711 passed**, 129 skipped |
| Live (real sandbox, real network) | **63 passed** |
| Deliberate breaks | **14, all caught**: 8 in the backend and web (the plan's list), 3 for the review's fix, 3 in the browser |

**Not a clean "all gates" run.** In the 6-worker backend gate one older timing test, `test_a_plan_with_two_thousand_files_is_proved_in_seconds_not_minutes` (limit 8 seconds), failed in two runs in a row
(8.2 s and 10.8 s), while every test of the run was about 76% slower than in the previous day's run (summed 2,828 s against 4,979 s; the first of the two runs also skipped 12 sandbox tests because WSL did not answer
in time). It does not touch this slice. It takes 3.1 seconds alone (three passes in three tries) and it passed in the reference run above, so the cause is the machine and the gate is recorded as **failed**, not as green. **Fixed afterwards (slice CL, 2026-12-18):** that stopwatch test was replaced by one that counts the guard's reads of
the approval records (148 for a 20-file plan and the same for a 300-file plan; the old behaviour made it 1,268), so it no longer depends on the speed of the computer ([enforcement.md](enforcement.md)).

**The independent review** (a fresh reader on the most capable model) found one Important defect, fixed in the same slice: a Stop pressed just as the job finished could overwrite the finished result (see "How it
works"). Three Minor findings are listed under the limits below.

## When the server is stopped (slice CQ)

Ctrl+C on `serve` used to seem to do nothing while a build was in a model call. The job pool's threads were ordinary threads, Python waits for those before it lets a process end, and a model call can
take minutes. Now (`Builder.close`, called when the server shuts down):

1. **Every working job is asked to stop**, with the same flags as the Stop button (`JobStops.request_all` for builds, suggestion runs and scans; `CheckStops.request_all` for checks of a run).
2. **The server waits up to 5 seconds** (`grace_s`) for the jobs to end. A job that looks at its flag ends at its next step or model call; a model call that is already sent finishes first, so a job in the
   middle of a slow one usually does not end in that time. Jobs that had not started (both workers busy) are dropped, and nothing new is started once the stop began.
3. **If every worker ended, the database is closed. If not, the database is left open**: a job that is still in a model call would write its result to a closed database. The log says so.
4. **The process ends anyway.** The pool's threads are daemon threads (they do not hold the process), so what was still working is dropped with the process; the next start marks every row that was still
   working as failed (`recover_interrupted`), and Try again is offered.

**Seen on a real server** ([sixth walk](superpowers/plans/2026-12-22-sixth-walk.md), real model, real sandbox, Windows): a Ctrl+C sent to the server's console while a build was working ended the server in **2.3 seconds**,
with the normal shutdown lines in the log and no Traceback. After a restart the build was `stopped` ("Nothing it made is kept"), with no result, and Try again was offered. When the same server was killed hard instead
(no Ctrl+C at all), the restart marked the build `failed` ("The server stopped while this was running"), and Try again ran it to the end.

## Limits, plainly

- **A request that is in the middle of its work holds the server, and a second Ctrl+C does not cut it short.** Ctrl+C asks every *job* to stop (builds, suggestion runs, scans, checks of a run); a *request*
  is not a job. Making a Task Plan, for example, calls the model inside the request, and the server waits for the request before it shuts down. A model call ends within its time limit (90 seconds by default; a plan makes one or two calls,
  and a failed call is tried again). Measured on a small stand-in server run the way `serve` runs uvicorn, with one request that works for 40 seconds and a real Ctrl+C one and a half seconds into it: the process ended
  **38.7 seconds** later and the request was answered; a second Ctrl+C 3 seconds after the first changed nothing (38.7 seconds again); and uvicorn's `timeout_graceful_shutdown` (3 seconds) cut the request with an
  error and a Traceback in the log, but the process still waited 38.6 seconds, because the thread that runs the request cannot be stopped. So `serve` sets no such timeout. If you cannot wait, close the window or
  end the process: only that request is lost, and the next start repairs a job row as above.
- **A program that starts `serve` with Ctrl+C switched off makes Ctrl+C do nothing.** Windows lets a program start a child with "ignore Ctrl+C" on, and the child keeps it; Python cannot see this (its signal handler still
  looks normal), and the server's log shows no shutdown line. A person's own terminal does not do this; some launchers, scheduled tasks and tool runners do. Then close the window or end the process: the next start repairs the rows as above.
- **Not instant.** A model request that is already sent cannot be taken back: it finishes, its answer is thrown away, and only then does the job end. A stop can take as long as one model call, and the worker
  stays busy until then (with two workers, two such calls delay a new start).
- **A build looks at the flag when it starts and at its model calls, not before its script runs.** A stop pressed while the build is running its scripts in the sandbox (no model call) is seen at the next model
  call; a build whose last model call is already done finishes as `done`, not `stopped`.
- **A repository download or a graph build** inside a suggestion run is looked at before and after, not inside.
- **A stopped item cannot be deleted** (suggestion runs and scans never could). A stopped build can be **discarded**, as before.
- **The Testing Lab's runs cannot be stopped** (not built: a run is a few model calls and ends by itself). The mechanism is the same one, so adding them later is small. Task runs and checks already have their own stop.
- **A restart** still marks every working job failed; a stopped job is not touched by it.
- **A call that crashes at the moment of the press ends `failed`, not `stopped`,** when the crash is not one of the model's own errors (an unexpected exception from a library under it, or a failure to fetch the
  repository or build its graph just after the press): the job really did crash, and Try again is offered. Rare, because the model providers wrap their errors.
- **A build removes its folder after it is marked stopped.** A Try again pressed in the last few milliseconds of the old job could, in theory, have its new files removed by that late clean-up (not seen, found by reading).
- **The progress strip of a stopped build still shows its last step as the current one,** with the same look as a step that is running, next to the amber Stopped badge.
- **A press on a job that still waits for a worker** (both are busy) keeps showing "Stopping…" until a worker is free and the job ends, which can be minutes.
- **Only the first press counts.** A second press while it is stopping is refused in the page; over HTTP a second press just sets the same flag again.
- **The hosted version** gets the same three routes, untried on a real host.
