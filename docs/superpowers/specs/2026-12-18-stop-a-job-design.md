# Slice CK: stop a working build, suggestion run or behaviour scan (design)

Date 2026-12-18. The owner's choice "B" out of the three offered on 2026-12-17 (A was slice CI; C is "edit a requirement in the Builder"), approved as described in the conversation ("Yes proceed").

## Why

Once a person starts a **build** (Builder), a **suggestion run** (Repository page, "Ask for ideas") or a **behaviour scan** (Behaviour Scan page), the only thing they can do is wait. Each can take minutes, because it is a series of model calls. What the code does today:

- A working build cannot be discarded ("It is still running. Wait for it to finish, then discard it."). A working suggestion run or scan has no button at all.
- Each working job holds one of the **two** background workers of the server (`JobRunner`, a small thread pool), so a mistaken start delays whatever is started next.
- While anything of a person's is working, deleting a library entry (or erasing the person) is held back (`Builder.working_for` counts builds, suggestion runs, scans, Testing Lab runs and task runs).
- The same need was already met twice: **task runs** ("Stop after this step") and **Check the change** ("Stop this check", slice BT, [stop-a-check.md](../../stop-a-check.md)) end as **Stopped**, never as failed. These three jobs are the ones left without it.

ERP example: a buyer starts a "suggest reorder points" pass on the wrong repository, or a scan of the wrong version of a purchasing skill. Today they watch it run for minutes; they should be able to say "stop" and start the right one.

## Goals

1. **A Stop button** on each of the three pages while a job works. After the press it says "Stopping…" until the job has really ended (the page already polls).
2. **A new status `stopped`** on build sessions, their job record, suggestion runs and scan runs. It is **never shown as a failure**, and nothing half-done is kept: a stopped build has no draft and no files, a stopped suggestion run no ideas, a stopped scan no result ("part of a scan is not a scan").
3. **One mechanism for all three**: a per-job stop signal (a `threading.Event`, kept in memory on the `Builder` like `CheckStops`), attached to the job's own copy of the model service, looked at **before every model attempt, right after each attempt is recorded, and during the wait between retries**. The model call already in flight cannot be pulled back: it finishes, its answer is thrown away, and it stays counted.
4. **Try again** after a stop: the existing retry routes also accept a `stopped` row (it is `retryable`), and run the same step again with the same input. A stopped **build** can also be discarded (the existing Discard, now enabled).
5. **A stop is never silent**: a job that does not end after a stop is a bug, so a test reads the code and fails if a job function does not catch the stop by name (the thread pool would swallow it and the row would stay `working` for ever). *Scope (call made after the builder check):* the test finds **every** function handed to `runner.submit` and puts each in one of two lists kept in the test: "can receive a stop, so it must catch `Cancelled` by name" (the three new jobs, and the check job that already does) or "is never given a stop signal, with the reason" (Testing Lab runs, task runs). A new job function that is in neither list fails the test, so adding a job forces a deliberate choice. The two "never given a stop" jobs need no catch, because `Cancelled` can only be raised from a model service that was given `with_stop`, and they never are.
6. **The allowance is never given back**: every attempt already made keeps its usage row.
7. Only a person's **own** job can be stopped (another person's is a 404, identical to a missing one); a job that is not working is a 409.
8. The Dashboard treats a stopped build as the person's own act (not an attention item), and "Recent builds" shows a **Stopped** badge.

## Non-goals and anti-goals

- **Not** Testing Lab runs (same shape, not offered; the mechanism is built so a later slice can add them), and not task runs or checks (they already have a stop).
- **Not** a way to pull back a model request that is already sent, and **not** a thread kill (unsafe) or a process per job (a rewrite). A stop ends when the current call returns, so the worker stays busy until then.
- **No** "step back to the last question or approval": that overlaps C (edit a requirement in the Builder) and can be built on `stopped` later.
- **No** delete for suggestion runs or scans: none exists today and this slice does not add one. (Builds keep their Discard.)
- **No** new library, no database migration (status columns are plain text, 16 or 24 characters), no persistence of the signal across a restart (a restart already marks every working row failed, `Database.recover_interrupted`).
- **Anti-goals:** a stop the page reports while the job goes on (a swallowed exception); a stopped job shown as failed or as a result; a refunded allowance; a stop that leaves a half-written build folder; a stop that reaches another person's job.

## Constraints

The rules in CLAUDE.md hold: every model call still names its task and goes through `ModelAccess.provider_for` (the stop is attached to the copy that call returns, it never chooses the model); the graph stays deterministic; tests are offline (a fake provider that blocks on an `Event`), safe side by side (`-n 6`: no fixed port or place), and every new behaviour starts with a test that fails first; no new library; the hosted version gets the same routes (scoped by person) but stays untried. The web side: pure functions in `lib/*.ts` tested without a browser, the browser suite on side ports.

## Approaches

| | What | Trade-off |
|---|---|---|
| **(a) A stop flag in the model service (chosen)** | Each job's model service copy raises `Cancelled` (a `BaseException`, like slice BT) when the job's flag is set, at the places named in goal 3. | One change covers all three jobs and every future one; no schema change; the stop lands at the next model call, not instantly. |
| (b) A `stop_requested` column polled by each job (as task runs do) | A flag in the database. | Survives a restart (which fails working rows anyway) at the price of a migration (`migrate()` only goes up) and a database read per attempt. Task runs need it because their steps are saved and resumable; these jobs are one call deep. |
| (c) Kill the worker thread / run each job in its own process | A hard stop. | A killed thread can leave half-written files and held locks; a process per job rewrites how jobs, the database and the model service are shared. |

## The design

**The signal.** `JobStops` (new, `builder/`): an in-memory registry of `threading.Event`s by the job's id (a session id for a build, a run id for a suggestion run or a scan: all random 32-hex, so one registry cannot clash). It has the three operations of `CheckStops` (`event` makes one if none, `request` sets it and says whether anyone held one, `drop` forgets it) and lives on the `Builder` because the services are made again for every request and the press arrives in a different request from the start. An event is made **before** the job is submitted (at start, at each answer or approval that starts a build step, at retry) so a press can never miss it, even while the job still waits for a worker; it is dropped when the job ends. **`drop` removes an event only if it is the very same event object the ending job was given** (a build reuses its session id for every step, and a person can press Try again the moment a job is marked `stopped`: an old job ending late must never delete the event a new job just made; a test starts a second job on the same id and ends the first).

**`Cancelled`.** It exists as `sandbox.Cancelled(BaseException)` and must be raisable from `ai/` without importing the sandbox. Its home becomes a small neutral module that `sandbox` re-exports, so `sandbox.Cancelled is the-new-one` and slice BT's code is untouched. It stays a `BaseException`: the pipelines under these jobs have many `except Exception` handlers that would otherwise turn a stop into a made-up failure. A search of the job code found five `except BaseException` handlers (the GitHub download, the sandbox's process wait and its worker thread, the install cache, the start of a check); each cleans up and re-raises or hands the error to the calling thread, so none swallows a stop. The builder re-checks this once more when the code is written.

**The model service.** `AIService.with_stop(event)` returns a copy (as `with_recorder` does) that is looked at: at the top of each attempt (before the existing `gate`, so no slot of the person's allowance is taken), **after the attempt's usage row is written** (so a late answer is thrown away and still counted), and in the wait between retries (`event.wait(seconds)` instead of `time.sleep`, so a long backoff ends at once). A provider that is not an `AIService` (a test double) is wrapped with `AIService.single`, as `ModelAccess._recorded` already does for a gate. Each job calls `with_stop(self.provider_for(owner...), event)`; `provider_for` itself is not changed. The copy **shares the service's usage counters** (so the budget and the usage rows are the same as without a stop), and a copy made later from it (`escalated()`) **carries the stop too**.

**The three jobs.** Each `_execute` (builds: `builder/service.py`; `suggestions.py`; `scans.py`):
- looks at the signal first, so a job stopped while it still waited for a worker ends without a single model call;
- catches `Cancelled` **by name** and records `stopped` (a build: the session row, its `Job` row and the partly built folder removed; a suggestion run and a scan: no result, `tasks_done` and the like left as they were) with `retryable = True` and the sentence for that kind in `error` (the web falls back to its own copy, as for checks);
- ends the job's signal in a `finally`.
Between model calls a job also looks at the signal at its own step boundaries that take real time and use no model: a suggestion run before it fetches the repository and before it builds the graph; a build before a sandbox script run (the builder lists the places).

**The routes.** `POST /api/builds/{id}/stop`, `POST /api/suggestions/{id}/stop`, `POST /api/scans/{id}/stop`. Each looks the row up **by the person** (404 for another person's or a missing one), answers **409** with a sentence when the row is not `working`, otherwise sets the signal and returns the row as it is now: still `working`; it ends as `stopped` within the time of the call in flight, and the page keeps polling. A stop that arrives just after the job ended changes nothing (the update to `stopped` claims only a row that is still `working`, as `_claim` does).
The retry paths accept `stopped` as well as `failed` (`Builder.retry`, `SuggestRuns.retry`, `ScanRuns.retry`: the "only a step that failed for a reason that can pass" rule, and the `claim ... where status == "failed"` updates). `limits.py` and `working_for` count only `working`, so a stopped row stops counting at once.

**Starting the same thing again while a stop is still ending (call made after the builder check; the person can change it).** The row stays `working` until the call in flight returns, so for that time:
- a suggestion run for the same repository and focus hands back the run that is stopping (today's rule for a working run, left as it is): the page shows "Stopping…", then "Stopped" with Try again;
- a scan: starting one for the same version hands back the stopping scan (today's rule for a working scan); "Try again" on an older failed or stopped scan of that version is refused, as today, but the sentence says "The last scan of this version is still stopping. Try again in a moment." when a stop was asked for the working one (code looks at the in-memory registry), not "already going";
- the hosted version's "runs working at once" limit still counts it, which is true: the worker thread is still busy.
Starting a new job is **not** made to skip the wait. The cost if this is wrong: a person who presses Stop and starts the same thing at once waits up to one model call. Letting the new start through would have to touch `start`, `retry` and `limits.active` for each kind and would put a second job on a worker that is still busy.

**What the person sees.** (Words are the builder's; this is the shape.)
```
 Builder, a build that works:        [spinner] Reading your words ...   Working for 41 s
                                     You can leave this page: it keeps going.        [Stop this build]
 ...after the press:                 [Stopping…]  (disabled)
 ...when it has ended:               [Stopped]  You stopped this build before it finished. Nothing it made is kept.
                                     [Try again]  [Start over]                 footer: Discard this session…
 Repository, "Ideas for it":         [spinner] Asking the model for ideas…                    [Stop]
                                     [Stopped]  You stopped this run. No ideas were kept.     [Try again]
 Behaviour Scan:                     [progress 4 of 9]  ...                                    [Stop this scan]
                                     [Stopped]  You stopped this scan. Nothing it found is shown, because part of a scan is not a scan.   [Run it again]
```
A stopped item is **never red** and never says "failed" or "did not finish"; in every history list it reads "You stopped this build / run / scan". The web changes (from the recon of the code): `BuildStatus` and `JobInfo.status` gain `stopped`; the run status type is **shared with the Testing Lab** (`RunStatus`), so suggestion runs and scans get a wider type of their own and the Testing Lab's stays as it is; `api.ts` gets three stop methods; every exhaustive switch or `status === "failed"` branch that would render a stopped row as nothing, or as a red failure, gets its case (`statusInfo`, `progressSteps`, `runInfo`, `scanLine`, `pollAfterAnswer`, the build page's per-status branches, the Repository page, `ScanResult`, `fromBuild` in `lib/dashboard.ts`, the Dashboard's "Recent builds"). "Stopping…" is local page state, cleared when the status leaves `working`, as in `PlanCheck`.

**How it is proved.** Backend: the registry; `with_stop` (stop before an attempt, after one is recorded and counted, in a retry wait; a bare provider); each job with a fake provider that blocks on an `Event` (a stop before the job starts, in the middle of a call, after a build's last call; a build's partial folder removed; usage rows kept; retry from `stopped`; stop after `done` is a 409; another person's is a 404; `working_for` stops counting); the guard test of goal 5; the API routes. Web: unit tests for the pure functions and the stop button. Browser: one new step per page with the fake model made slow on demand (the fake model has one fixed delay today; a flag file, like the existing `E2E_CHECK_REGRESS_FLAG`, makes a call slow while it exists), each proved by a deliberate break. All gates, with `--live`.

## Left to the builder

- The exact words of every button and sentence; the key and shape of the registry beyond what is said; the name and place of the neutral module for `Cancelled`; the name of the slow-model flag.
- The list of step boundaries inside `kind.understand` / `kind.build` (skill, agent, plugin kinds) worth a look at the signal, and whether a stop pressed during a build's last, non-model steps ends before or after the files are written (it must never leave a half-written folder, and a build that is finished is `done`, not `stopped`).
- Whether the three Stop buttons share one small component or three copies (a shared one is preferred when the three pages' states fit it).
- The exact retry rule for a stopped **build**: it runs the same step again as the last job (`understand` or `build`), the same as a failed one.
- Where the new docs page goes (an own page, `stop-a-job.md`, in the style of `stop-a-check.md`) and which other docs say "wait for it to finish".

## Honest limits (to be written into the docs)

- A model request already sent finishes before a stop takes effect, so a stop can take as long as one model call (and the worker stays busy until then; with two workers, two such calls delay a new start). A new start of the same suggestion run or scan waits for the stop to end (see "Starting the same thing again").
- A repository download or a graph build inside a suggestion run is checked before and after, not inside.
- The Testing Lab's runs cannot be stopped yet; suggestion runs and scans cannot be deleted (they could not before).
- The hosted version gets the same routes, untried on a real host.
