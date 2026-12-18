# Slice CK: stop a working build, suggestion run or behaviour scan, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person can press **Stop** on a working Builder build, suggestion run or behaviour scan; it ends as `stopped` (never failed, nothing half-done kept, the allowance never refunded) and can be tried again.

**Architecture:** A per-job in-memory stop signal (`JobStops`, like slice BT's `CheckStops`) is attached to the job's own copy of the model service (`AIService.with_stop`), which raises `Cancelled` (a `BaseException`) before each attempt, after each attempt's usage row, and in the retry wait. Each job's `_execute` catches `Cancelled` by name and records `stopped`. Three `POST .../stop` routes, a `stopped` status in the web types and every status switch, a shared Stop button, and one browser step per page.

**Tech Stack:** Python 3 / FastAPI / SQLAlchemy / pytest (backend); TypeScript / React / vitest / Playwright (web).

**Spec:** [superpowers/specs/2026-12-18-stop-a-job-design.md](../specs/2026-12-18-stop-a-job-design.md)

## Global Constraints

- **Work on main** (owner's standing rule, CLAUDE.md and memory "work on main, one branch"): this overrides the executing-plans default "never on main". Commit as each task's last step says, with the trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. **Do not push**: the owner is asked after the gates.
- Tests are offline (fake providers, `MockProvider`), safe side by side (`-n 6`: no fixed port, no fixed place outside `tmp_path`). No new library, no database migration (status columns are plain text), nothing persisted across a restart.
- Every model call still names its task and goes through `ModelAccess.provider_for`; `provider_for` is **not changed**: the stop is put on the copy it returns, inside the job.
- `Cancelled` stays a `BaseException`. Every job function that can receive a stop catches it **by name**.
- A stopped item is **never red**, never says "failed", keeps nothing half-done (a stopped build: no files; a stopped run: no ideas; a stopped scan: no result), and **its usage rows are kept** (the allowance is never given back).
- Only the person's own job can be stopped: another person's, an unknown or a malformed id is a 404 identical to a missing one (`SessionNotFound`); a job that is not `working` is a 409 (`WrongState`).
- The three sentences (exact, the server writes them and the web falls back to the same words): build `You stopped this build before it finished. Nothing it made is kept.`; suggestion run `You stopped this run before it finished. No ideas were kept.`; scan `You stopped this scan before it finished. Nothing it found is shown, because part of a scan is not a scan.`
- Commands. Backend, from `backend/`: `C:\dev\venvs\aiskills\Scripts\python.exe -m pytest <file>` (pyproject already has `-q`: never add another). Web, from `frontend/`: `npx vitest run <file>`, `npm run typecheck`, `npm test`. Before a multi-line edit of a frontend file check its line endings with `file <path>` (some are CRLF: use a small script in the scratchpad, never a bare `python -`).
- Browser suite (Task 9 and the closing steps): from `frontend/`, `NEXT_PUBLIC_API_URL=http://127.0.0.1:8101 npm run build`, then `E2E_UI_PORT=3101 E2E_API_PORT=8101 SKILLFORGE_PYTHON='C:\dev\venvs\aiskills\Scripts\python.exe' NEXT_PUBLIC_API_URL=http://127.0.0.1:8101 npm run e2e` (one log, one Monitor, never ports 3000 and 8000).

## Review Focus

- Stop pressed twice (a double click): both answer 200 while the job works; after it ended the next is a 409. (Task 3)
- A person presses Try again the moment a job is marked `stopped`, while the old job is still ending: the new job must run, never start already stopped, and the old job's end must not remove the new event. (Tasks 1 and 3)
- The call in flight fails (not just answers) in the moment of the press: the job ends `stopped`, not `failed` and not retried. (Task 2)
- A stopped build leaves no `builds/<id>` folder, keeps its approved requirement (`spec`), and its usage rows stay counted. (Task 3)
- A stop that reaches a session that waits for answers or approval, a finished one, another person's or a malformed id: 409 / 404, nothing changes. (Task 3)

---

### Task 1: the neutral `Cancelled` and the `JobStops` registry

**Files:**
- Create: `backend/skillforge/cancelled.py`, `backend/skillforge/builder/job_stops.py`
- Modify: `backend/skillforge/sandbox/docker.py` (the class at line 28 moves; keep the name importable from `skillforge.sandbox`)
- Test: `backend/tests/test_job_stops.py`

**Interfaces:**
- Produces: `skillforge.cancelled.Cancelled(BaseException)` (the docstring of slice BT moves with it; say that the jobs of builds, suggestion runs, scans and checks catch it by name). `sandbox/docker.py` does `from ..cancelled import Cancelled` so `skillforge.sandbox.Cancelled is skillforge.cancelled.Cancelled` and slice BT's imports are untouched.
- Produces, in `builder/job_stops.py`:
  - `class JobStops` with `begin(key: str) -> threading.Event` (a NEW unset event, replacing any earlier one for `key`), `request(key: str) -> bool` (sets the current event; `False` when none is held), `asked(key: str) -> bool` (the current event is set), `end(key: str, event: threading.Event) -> None` (forgets `key` **only if its current event is this very object**), `__len__`.
  - `look(stop: threading.Event | None) -> None`: raises `Cancelled()` when `stop` is set.
  - `STOPPED_BUILD`, `STOPPED_RUN`, `STOPPED_SCAN`: the three sentences of Global Constraints, verbatim.

- [ ] **Step 1: Write the failing tests** in `test_job_stops.py`: `test_the_sandbox_re_exports_the_one_cancelled` (`sandbox.Cancelled is cancelled.Cancelled`; subclass of `BaseException`, not of `Exception`); `test_begin_makes_an_unset_event_and_request_sets_it`; `test_request_with_no_job_holding_one_says_false`; `test_asked_is_true_only_after_a_request`; `test_a_new_begin_replaces_the_event_and_the_old_job_ending_late_removes_nothing` (e1=begin(k), request(k), e2=begin(k): `e2 is not e1`, `not e2.is_set()`; `end(k, e1)` leaves `len(stops)==1` and `request(k)` still sets `e2`; `end(k, e2)` leaves `len==0`); `test_look_raises_cancelled_only_when_set` (`look(None)` and `look(unset)` return; `look(set)` raises `Cancelled`).
- [ ] **Step 2: Run** `pytest tests/test_job_stops.py`. Expected: FAIL (modules missing).
- [ ] **Step 3: Implement** the two modules and the re-export as specified in Interfaces (a lock around a `dict[str, Event]`, as `CheckStops` does; `CheckStops` itself is left alone).
- [ ] **Step 4: Run** `pytest tests/test_job_stops.py tests/test_sandbox_stop.py tests/test_checks_stop.py tests/test_task_checks_stop.py`. Expected: all PASS (slice BT unchanged).
- [ ] **Step 5: Commit** `feat: the neutral Cancelled and the JobStops registry (slice CK, task 1)`.

---

### Task 2: the model service stops (`with_stop`)

**Files:**
- Modify: `backend/skillforge/ai/service.py`
- Test: `backend/tests/test_ai_service_stop.py` (reuse `Fake`, `Recorder`, `boom`, `gen` and `service` from `test_ai_service.py`: read their signatures first)

**Interfaces:**
- Consumes: `Cancelled` (Task 1).
- Produces, in `ai/service.py`:
  - `AIService.__init__(..., stop: threading.Event | None = None)` (keyword-only, attribute `self.stop`); `with_recorder` and `escalated` pass `stop=self.stop` on.
  - `AIService.with_stop(self, event: threading.Event) -> AIService`: a copy with the same profiles, policy, recorder, sleep, rng, `max_calls`, cache, gate, reword and **the same `_counters`**, and `stop=event`.
  - `stoppable(provider: LLMProvider, event: threading.Event) -> AIService`: `provider` if it is an `AIService`, else `AIService.single(provider)`, then `.with_stop(event)`.
  - In `_run`: `self._look()` at the top of each loop turn **before** `self._guard(...)` (no gate slot is taken); again right after the attempt's usage row is written, on the error path (before the retry decision) and on the success path (after `_record(... "ok" ...)`, before `return generation`: the late answer is thrown away, still counted); the retry wait goes through `self._pause(seconds)`, which with a stop is `if self.stop.wait(seconds): raise Cancelled()` and otherwise `self._sleep(seconds)`.

- [ ] **Step 1: Write the failing tests** in `test_ai_service_stop.py`: `test_a_stop_set_before_the_first_attempt_calls_no_model_takes_no_gate_slot_and_writes_no_row` (provider not called, gate not called, recorder empty, `Cancelled` raised); `test_a_stop_set_during_a_call_throws_the_answer_away_but_keeps_the_row_and_the_count` (the provider sets the event while it answers: `Cancelled` raised, one recorder row with status `ok`, `svc.usage.calls == 1`); `test_a_stop_set_during_a_failing_call_ends_with_cancelled_and_is_not_retried` (retryable `boom()` while the event is set: `Cancelled`, provider called once, one `error` row); `test_a_stop_ends_a_backoff_wait_at_once` (default `Policy()` and the real sleep; a provider that always raises `boom("overloaded")`; `threading.Timer(0.3, event.set)`; `Cancelled` within 1.2 s while the first wait would be at least 1.5 s; provider called once); `test_with_stop_shares_the_counters_and_later_copies_carry_the_stop` (`svc.with_stop(e).generate(...)` then `svc.usage.calls == 1`; `svc.with_stop(e).with_recorder(Recorder()).stop is e`); `test_stoppable_wraps_a_bare_provider_and_leaves_a_service_a_service` (a provider with only `generate_structured` answers through `stoppable(bare, e)`, which is an `AIService`; `stoppable(svc, e)` is not `svc` but shares its counters).
- [ ] **Step 2: Run** `pytest tests/test_ai_service_stop.py`. Expected: FAIL (`with_stop` missing).
- [ ] **Step 3: Implement** as in Interfaces; `_look(self) -> None` is a two-line check in the service itself (`raise Cancelled()` when `self.stop is not None and self.stop.is_set()`): `ai/` must not import `builder/job_stops.py`, so it does not use `look` from there.
- [ ] **Step 4: Run** `pytest tests/test_ai_service_stop.py tests/test_ai_service.py tests/test_ai_engine.py`. Expected: PASS, existing tests unchanged.
- [ ] **Step 5: Commit** `feat: AIService.with_stop looks at a stop before, after and between attempts (slice CK, task 2)`.

---

### Task 3: a working build can be stopped

**Files:**
- Modify: `backend/skillforge/builder/service.py`, `backend/skillforge/api/builds.py`
- Create: `backend/tests/stopkit.py` (shared by Tasks 3 to 5): `HoldingRunner(JobRunner)` whose `submit(fn, *args)` only appends `(fn, args)` to a list, with `release()` that runs them; and a provider wrapper whose first call presses Stop (a callable given to it) and then answers as the wrapped provider does (override whichever of `generate` / `generate_structured` `MockProvider` implements)
- Test: `backend/tests/test_build_stop.py` (use `Env`, `make` and the response scripts of `test_builder.py`, and `stopkit.py`)

**Interfaces:**
- Consumes: `JobStops`, `look`, `STOPPED_BUILD` (Task 1); `stoppable` (Task 2).
- Produces on `Builder`: attribute `stops: JobStops` (made in `__init__`, next to `check_stops`); `stop(self, sid: str, user: str = LOCAL_USER_ID) -> dict`; `_execute(self, job_id: int, stop: threading.Event | None = None) -> None`; `_understand` / `_build` / `_provider` take `stop` last (default `None`) and `_provider` returns `stoppable(self.access.provider_for(...), stop)` when a stop is given.
- Produces route `POST /api/builds/{sid}/stop` returning the session as now (still `working`).
- A stopped session: `status="stopped"`, `retryable=True`, `error=STOPPED_BUILD`; its `Job` row `status="stopped"`; a stopped **build** job also removes `builds_root/<sid>`; the approved `spec`, `words` and usage rows stay.

- [ ] **Step 1: Write the failing tests** in `test_build_stop.py`:
  1. `test_a_stop_in_the_first_call_ends_the_reading_step_as_stopped_and_keeps_the_count` (status `stopped`, `retryable`, `error == STOPPED_BUILD`, latest job `stopped`, `result is None`, `questions == []`, the model rows of the session still counted).
  2. `test_a_stop_in_a_build_call_removes_the_folder_and_keeps_the_approved_requirement` (reach `awaiting_approval`, approve with the pressing provider: `status == "stopped"`, no `builds/<sid>` folder, `spec` unchanged).
  3. `test_a_stop_pressed_before_a_worker_takes_the_job_makes_no_model_call` (HoldingRunner: `start`, `stop`, `release`: provider never called, session `stopped`).
  4. `test_try_again_after_a_stop_runs_the_same_step_and_is_not_stopped_by_the_old_signal` (stop in the reading step, then `retry`: it ends `awaiting_approval`; the retry's `error` is empty).
  5. `test_pressing_stop_twice_is_fine_and_after_the_end_it_is_a_409` (HoldingRunner: two presses return `working`; after `release` a third raises `WrongState`).
  6. `test_stop_is_a_409_for_a_session_that_waits_or_is_done_and_a_404_for_anybody_elses_or_a_bad_id` (`WrongState` for `awaiting_answers`, `awaiting_approval`, `done`; `SessionNotFound` for `user="someone-else"`, for `"x" * 32`, for `"not-an-id"`).
  7. `test_a_working_session_nobody_holds_a_signal_for_is_ended_by_a_stop` (set the row `working` directly in the database: `stop` ends it `stopped`).
  8. `test_a_stopped_session_can_be_discarded_and_is_not_working_for_the_limits` (`discard` works; `working_for(user) == 0` after the stop).
  9. API: `test_the_stop_route` (404 unknown id; 409 on a session that is not working; 200 with `status == "working"` on a held working one).
- [ ] **Step 2: Run** `pytest tests/test_build_stop.py`. Expected: FAIL (`stop` missing).
- [ ] **Step 3: Implement** in `service.py`: in `start`, `answer`, `approve` and `retry`, inside the same `with self.space.lock, self.db.session() as s:` block, after the claim and `_new_job`, `stop = self.stops.begin(sid)`; submit `self._execute, job_id, stop`; if `submit` raises, `self.stops.end(sid, stop)` and re-raise. `retry` accepts `status in ("failed", "stopped")` (claim `("failed", "stopped")`) and its refusal sentence gains ", or one you stopped,"; update any existing test that matches the old sentence. `_execute`: `look(stop)` first inside the `try`; `except Cancelled:` (by name, listed first) calls `_stopped(sid, job_id, kind)` (claim `("working",)` to `stopped` with `error=STOPPED_BUILD, retryable=True`; `_finish_job(job_id, "stopped", STOPPED_BUILD)`; for `kind == "build"` `shutil.rmtree(self.builds_root / sid, ignore_errors=True)`); `finally: self.stops.end(sid, stop)` when `stop` is not None. `stop()` is the `TaskChecks.stop` pattern: `_row` by user, `WrongState("This session is not working, so there is nothing to stop.")` unless `working`, `if not self.stops.request(sid): self._stopped(sid, latest_job_id, latest_job_kind)`, return `self.get(sid, user)`. Add the route.
- [ ] **Step 4: Run** `pytest tests/test_build_stop.py tests/test_builder.py tests/test_skill_build.py tests/test_limits.py tests/test_person_limits.py`. Expected: PASS (a test that called `_execute(job_id)` still works: `stop` defaults to `None`).
- [ ] **Step 5: Commit** `feat: stop a working build (slice CK, task 3)`.

---

### Task 4: a working suggestion run can be stopped

**Files:**
- Modify: `backend/skillforge/builder/suggestions.py`, `backend/skillforge/builder/service.py` (the `suggestions` property passes `self.stops`), `backend/skillforge/api/repos.py`
- Test: `backend/tests/test_suggest_stop.py` (the repository helper and provider of `test_repository_review.py`, and `stopkit.py` of Task 3)

**Interfaces:**
- Consumes: Task 1 and 2 names.
- Produces: `SuggestRuns.__init__(db, runner, provider_for, stops: JobStops | None = None)` (none: a private registry, so existing direct callers keep working); `SuggestRuns.stop(self, rid: str, user: str = LOCAL_USER_ID) -> dict`; `_execute(self, rid: str, stop: threading.Event | None = None)`; route `POST /api/suggestions/{rid}/stop`.
- A stopped run: `status="stopped"`, `result=None`, `retryable=True`, `error=STOPPED_RUN`. `retry` claims `("failed", "stopped")` and its refusal sentence says "Only a run that failed or was stopped can be run again."

- [ ] **Step 1: Write the failing tests** in `test_suggest_stop.py`: `test_a_stop_in_the_first_call_ends_the_run_as_stopped_with_no_ideas`; `test_a_stop_before_a_worker_takes_the_job_fetches_nothing_and_asks_no_model` (HoldingRunner; assert `resolve_repo` and the provider were not used); `test_try_again_runs_it_again_and_ends_done`; `test_starting_the_same_run_while_a_stop_is_ending_hands_back_that_run` (HoldingRunner: start, stop, start again: same id, `working`); `test_stop_is_a_409_when_not_working_and_a_404_for_anybody_elses`; `test_the_stop_route`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement**: `begin(rid)` inside the `with _START` block after `s.add(...)` (not on the "hand back the running one" path), in `start` and `retry` (`retry`: `begin` inside the session block that claims); `_execute`: `look(stop)` before `resolve_repo` and before `build_graph`, `provider = stoppable(self.provider_for(owner), stop)` when a stop is given, `except Cancelled` listed first calling `_finish(rid, "stopped", error=STOPPED_RUN, retryable=True)`, `finally` ends the signal. `stop()` as in Task 3 (the no-signal path ends the row with `_finish(...)`).
- [ ] **Step 4: Run** `pytest tests/test_suggest_stop.py tests/test_suggest.py tests/test_repository_review.py tests/test_model_wiring.py tests/test_build_stop.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: stop a working suggestion run (slice CK, task 4)`.

---

### Task 5: a working behaviour scan can be stopped

**Files:**
- Modify: `backend/skillforge/builder/scans.py`, `backend/skillforge/builder/service.py` (the `scans` property passes `self.stops`), `backend/skillforge/api/scans.py`
- Test: `backend/tests/test_scan_stop.py` (the library and provider setup of `test_scan_runs.py`, helpers from `stopkit.py`)

**Interfaces:**
- Produces: `ScanRuns.__init__(..., stops: JobStops | None = None)` as the last parameter; `ScanRuns.stop(rid, user=LOCAL_USER_ID) -> dict`; `_execute(self, rid, stop=None)`; route `POST /api/scans/{rid}/stop`.
- A stopped scan: `status="stopped"`, `result=None`, `retryable=True`, `error=STOPPED_SCAN`, `tasks_done` left as it was. `retry` accepts `failed` and `stopped` (the claim and the "going" check both); when another scan of the same version is working **and a stop was asked for it** (`stops.asked(going.id)`) the refusal says `The last scan of this version is still stopping. Try again in a moment.`; otherwise today's sentence. Its not-retryable sentence becomes "Only a scan that failed or was stopped can be run again."

- [ ] **Step 1: Write the failing tests** in `test_scan_stop.py`: `test_a_stop_in_the_first_call_ends_the_scan_as_stopped_with_no_result`; `test_a_stop_before_a_worker_takes_the_job_asks_no_model`; `test_try_again_resets_the_progress_and_ends_done` (`tasks_done` back to 0 at the claim); `test_starting_a_scan_while_a_stop_is_ending_hands_back_that_scan`; `test_trying_again_an_older_scan_while_the_newer_one_is_stopping_says_so` (exact sentence) `and_otherwise_says_already_going` (today's sentence unchanged); `test_stop_is_a_409_when_not_working_and_a_404_for_anybody_elses`; `test_the_stop_route`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** as Task 4 (`begin` inside the `with _START, self._room(), ...` block of `start` and `retry`; `except Cancelled` listed first; `_finish(rid, "stopped", error=STOPPED_SCAN, retryable=True)`).
- [ ] **Step 4: Run** `pytest tests/test_scan_stop.py tests/test_scan_runs.py tests/test_scan_api.py tests/test_scan_storage.py tests/test_suggest_stop.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: stop a working behaviour scan (slice CK, task 5)`.

---

### Task 6: the guard test: no job swallows a stop

**Files:**
- Test: `backend/tests/test_every_job_catches_a_stop.py` (no product file changes)

**Interfaces:**
- The test reads the code with `ast` (never by searching for a word). It finds every `X.runner.submit(self.<method>, ...)` call under `backend/skillforge/builder/` and names its target `Class.method`. Two lists live in the test: `CAN_RECEIVE_A_STOP = {"Builder._execute", "SuggestRuns._execute", "ScanRuns._execute", "TaskChecks._execute"}`, each of which must contain an `except` clause whose type is the name `Cancelled`; and `NEVER_GIVEN_A_STOP = {"EvalRuns._execute": "...", "TaskRuns._execute": "..."}` with a one-line reason each (the Testing Lab and task runs get no stop signal in this slice), whose files must not call `stoppable(` or `with_stop(`. A target in neither list fails the test and says to choose.

- [ ] **Step 1: Write the test** with two small helpers, `submitted_targets(source: str) -> set[str]` and `catches_by_name(func_node) -> bool`, and tests of the helpers on literal source strings (`except Exception` only: False; `except Cancelled:`: True; `except (Cancelled, X):`: True; a `submit` of an unlisted method: reported) plus the real test over the real files.
- [ ] **Step 2: Run** `pytest tests/test_every_job_catches_a_stop.py`. Expected: PASS (Tasks 3 to 5 did the work). Then remove `except Cancelled` from `SuggestRuns._execute` for a moment: Expected FAIL naming it; restore it.
- [ ] **Step 3: Commit** `test: every job that can receive a stop catches it by name (slice CK, task 6)`.

---

### Task 7: the web knows `stopped` (types, API, pure functions)

**Files:**
- Modify: `frontend/src/lib/types.ts`, `frontend/src/lib/api.ts`, `frontend/src/lib/builder.ts` (`statusInfo`, `progressSteps`), `frontend/src/lib/repository.ts` (`runInfo`), `frontend/src/lib/testing.ts` (`pollAfterAnswer`), `frontend/src/lib/scan.ts` (`scanLine`), `frontend/src/lib/dashboard.ts` (read `fromBuild`: a stopped build is not an attention item)
- Create: `frontend/src/lib/stopJob.ts`
- Test: `frontend/src/lib/builder.test.ts`, `repository.test.ts`, `testing.test.ts`, `scan.test.ts`, `dashboard.test.ts` (add to the existing files)

**Interfaces:**
- `types.ts`: `BuildStatus` gains `"stopped"`; `JobInfo.status` gains `"stopped"`; new `export type JobRunStatus = "working" | "done" | "failed" | "stopped"` used by `SuggestRun.status` and `ScanRun.status` (and so their summaries). `RunStatus` is **left as it is** (the Testing Lab's `EvalRun` uses it).
- `api.ts`: `stopBuild: (id: string) => post<BuildSession>(`/api/builds/${encodeURIComponent(id)}/stop`, {})`, `stopSuggest(id): Promise<SuggestRun>`, `stopScan(id): Promise<ScanRun>`, in the style of `stopTaskCheck`.
- `stopJob.ts`: `STOPPED_BUILD_SENTENCE`, `STOPPED_RUN_SENTENCE`, `STOPPED_SCAN_SENTENCE` (the three sentences of Global Constraints, exactly).
- `statusInfo("stopped")` is `{ label: "Stopped", tone: "warn" }`; `runInfo("stopped")` the same; `progressSteps` shows the current step of a stopped session as `"current"`, never `"failed"`; `pollAfterAnswer` takes `"working" | "done" | "failed" | "stopped"` and returns `null` for `stopped`; `scanLine` of a stopped scan is `"stopped by you"`.

- [ ] **Step 1: Write the failing tests**: one per function above (`statusInfo`, `runInfo`, `progressSteps` for a stopped session on the reading step and on the build step, `pollAfterAnswer`, `scanLine`), and in `dashboard.test.ts` `a stopped build is not an attention item and Recent builds names it Stopped` (build the `fromBuild` input the way the neighbouring tests do).
- [ ] **Step 2: Run** `npx vitest run src/lib` and `npm run typecheck`. Expected: FAIL.
- [ ] **Step 3: Implement.** Change the types first and run `npm run typecheck`: every exhaustive switch or `Record` the compiler flags gets its `stopped` case (this is the safety net). Then grep the web for `=== "failed"` and `status !== "done"` on these three types (`rg` in `frontend/src`) and read each hit: a branch that would show a stopped item as red, as "did not finish" or as nothing gets its own case (the pages are wired in Task 8, the pure functions here).
- [ ] **Step 4: Run** `npm run typecheck`, `npm test`. Expected: clean, all PASS (the count rises; record it).
- [ ] **Step 5: Commit** `feat: the web knows a stopped build, run and scan (slice CK, task 7)`.

---

### Task 8: the Stop buttons and the stopped states on the three pages

**Files:**
- Create: `frontend/src/components/StopButton.tsx`
- Modify: the build page (`frontend/src/app/builder/[id]/page.tsx`: the per-status branches near lines 92 to 103), the Repository page (`frontend/src/app/repository/page.tsx`: where a run works, fails and finishes), `frontend/src/components/scan/ScanResult.tsx` (the `failed || !result` branch near line 92 would show a stopped scan as a red alert) and the Behaviour Scan page that shows a working scan, the three hooks `useBuildSession`, `useSuggestRun`, `useScanRun` if a polling condition is anything but "while `working`", `frontend/src/components/dashboard/Dashboard.tsx` only if "Recent builds" does not already use `statusInfo`
- Test: `frontend/src/components/StopButton.test.tsx` (jsdom, in the style of `PlanCheckStop.test.tsx`)

**Interfaces:**
- `StopButton({ label, working, onStop }: { label: string; working: boolean; onStop: () => Promise<unknown> })`: a button with `label`; on click it sets local `stopping`, calls `onStop`, and on a rejection shows the error words in a `role="alert"` and clears `stopping`; while `stopping && working` it is disabled and reads `Stopping…`; when `working` turns false the state is cleared. Copy the state handling of `PlanCheck.tsx` (`stopping` / `stopError`, Stopped badge tone `warn`).
- Labels: `Stop this build`, `Stop`, `Stop this scan`.
- Each stopped item shows a `Stopped` badge (warn tone), its sentence from `stopJob.ts` (the server's `error` first, the constant as fallback), never a red alert, and the retry control of that page (a build: Try again and Start over, Discard enabled; a run: Try again; a scan: Run it again).

- [ ] **Step 1: Write the failing component tests** in `StopButton.test.tsx`: `shows its label and calls onStop once`, `after the press it is disabled and says Stopping… until working turns false`, `a rejected stop shows its words in an alert and the button works again`, `a second click while stopping does nothing`.
- [ ] **Step 2: Run** `npx vitest run src/components/StopButton.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** `StopButton`, then wire the three pages (each page: read it whole first; show the button only while `working`; add the stopped branch next to the failed one, never inside it).
- [ ] **Step 4: Run** `npm run typecheck`, `npm test`. Expected: clean, all PASS. (The pages themselves are proved in the browser in Task 9: there are no component tests for them.)
- [ ] **Step 5: Commit** `feat: Stop buttons and stopped states on the Builder, Repository and Scan pages (slice CK, task 8)`.

---

### Task 9: browser steps with a model that is slow on demand

**Files:**
- Modify: `frontend/e2e/mock_server.py`, `frontend/e2e/run.mjs`

**Interfaces:**
- `mock_server.py`: `SLOW = Path(os.environ.get("E2E_MODEL_SLOW_FLAG", "no-such-flag"))` and `SLOW_EXTRA = float(os.environ.get("E2E_MODEL_SLOW_SECONDS", "8"))`; where it already does `time.sleep(DELAY)` it also sleeps `SLOW_EXTRA` while the flag file exists (as `E2E_CHECK_REGRESS_FLAG` does for the check). `run.mjs` makes the flag path next to the others, passes `E2E_MODEL_SLOW_FLAG` in the server's environment, and each step below creates the flag file before the press and removes it in a `finally`.

- [ ] **Step 1: Write the three steps** in `run.mjs`, in the style of the neighbouring ones (read two first): `a build that works can be stopped: it says Stopping…, then Stopped in words that never say failed, shows no red alert, and Try again finishes it`; `a suggestion run can be stopped and tried again, and the stopped run shows no ideas`; `a behaviour scan can be stopped, shows no result and "stopped by you" in the list of earlier scans, and Run it again finishes it`. The build step also opens the Dashboard and asserts the stopped build is **not** in the attention card and appears in Recent builds with the badge `Stopped`.
- [ ] **Step 2: Run the browser suite** (command in Global Constraints) on the code of Tasks 1 to 8. Expected: the new steps PASS, every old step still PASS (count goes up by 3; record it).
- [ ] **Step 3: Deliberate breaks, one at a time, each must turn exactly its step red, then be restored:** (a) `statusInfo("stopped")` returns tone `bad`; (b) `JobStops.request` returns `True` without setting the event; (c) the Repository page's stopped branch is removed.
- [ ] **Step 4: Commit** `test: browser steps that stop a build, a suggestion run and a scan (slice CK, task 9)`.

---

### Task 10: the docs, with a guard

**Files:**
- Create: `docs/stop-a-job.md` (in the style of `docs/stop-a-check.md`: what it is, the three jobs, the signal and where it is looked at, what is kept and what is not, the routes, the honest limits of the design doc, how it is proved)
- Modify: `README.md` (the feature list), `docs/roadmap.md` (slice CK; the "Next" sentence: C, "edit a requirement in the Builder", is what remains), `docs/api.md` (the three routes), `docs/ui.md` (the Stop buttons; a stopped item is never red), `docs/dashboard.md` (a stopped build is the person's own act), `docs/stop-a-check.md` (a link), `CLAUDE.md` (only the "Where things are" line if it lists the docs of the Builder; no slice history), and every doc that says a working build or run "must be waited for" (`rg -n "Wait for it to finish|still running" docs README.md`)
- Test: `backend/tests/test_docs_facts.py` (add one guard)

- [ ] **Step 1: Write the failing guard** `test_the_stop_a_job_doc_names_the_routes_and_the_server_sentences`: `docs/stop-a-job.md` exists; contains the three routes `/api/builds/{id}/stop`, `/api/suggestions/{id}/stop`, `/api/scans/{id}/stop`; contains each of `STOPPED_BUILD`, `STOPPED_RUN`, `STOPPED_SCAN` verbatim; the roadmap links to it.
- [ ] **Step 2: Run** `pytest tests/test_docs_facts.py tests/test_guide_docs.py`. Expected: the new guard FAILS.
- [ ] **Step 3: Write the docs** (true to the code as built; the gate numbers are filled in at the closing steps).
- [ ] **Step 4: Run** the same tests. Expected: PASS.
- [ ] **Step 5: Commit** `docs: stop a working build, suggestion run or scan (slice CK, task 10)`.

---

## Closing steps (after Task 10; the executor reads and runs every one)

1. **Break proofs** (each: make the break, run the named test, see it fail for the expected reason, restore): `_look` after the `ok` row removed (Task 2 test 2); `_pause` uses `_sleep` (Task 2 backoff test); `begin` reuses an existing event (Task 3 test 4); `end` without the identity check (Task 1 test); `except Cancelled` removed from `Builder._execute` (Task 6 guard and Task 3 test 1); the `rmtree` on a stopped build removed (Task 3 test 2); the stop route no longer calls `request` (Task 3 route test); `statusInfo("stopped")` tone `bad` (Task 7 test). A break that survives is a test gap: add the test.
2. **Independent review**: a fresh reviewer on the most capable model, read-only, given the review package, the spec and the plan, and told the Review Focus above; fix Critical and Important findings test-first in ONE pass; Minor ones are listed, not fixed.
3. **All gates**: keep the machine awake (`scratchpad/keep-awake.ps1`), then `python -u scripts\gates.py --live` from the repository root with one log and one Monitor. Record the numbers (typecheck, web, backend, browser, Linux git, live) in `docs/stop-a-job.md` and `docs/roadmap.md`; a polluted run (Modern Standby) is recorded as polluted, not green.
4. **Memory**: write `slice-ck-stop-a-job.md` and one line in `MEMORY.md`.
5. **Commit** the docs and notes by path. **Do not push**: ask the owner, who decides.
