# Slice BE: two tests that depended on the machine's speed (record)

Date: 2026-12-09. No product code changed: both were races in the **test**, found by the Linux suite (`scripts\linux-tests.ps1`, [docs/linux-tests.md](../../linux-tests.md)). Each had passed alone and failed once on a busy machine, so each was reproduced on purpose before it was fixed.

## 1. The GitHub link's second click (`test_github_link.py`)

**The test:** two clicks on the same link while the first run is "still being asked" must give the **same run**.

**The race:** the model was a mock that answers at once, and the run is made on a real worker thread. On a fast or busy worker the first run could be **finished** before the second click arrived. A finished run is rightly not shared (`SuggestRuns.start` shares only a run whose status is `working`), so the second click made a new run and the ids differed.

**Reproduced:** the old test with a 1-second pause before the second click failed with two different ids; the gated version below passed with the same pause.

**The fix:** the model is a function that waits on a `threading.Event` (the same idea `test_builder.py` already used) until both clicks are made, so the first run is still working at the second click on any machine. The test also asserts `b["status"] == "working"`, so it proves its own precondition. The gate is opened in a `finally`, with a 10-second bound on the wait, because a worker still held on it when the test ends would keep running (the fixture's `shutdown` does not wait for it: `wait=False`) and would make the process wait for it at exit; the test then waits for the run to end so no thread is still writing to the database when the temporary folder is removed.

## 2. The record-saving waits (`test_task_commits_record.py`)

**The tests:** `test_the_tries_wait_between_them_for_the_time_the_constant_says` (the ending write is tried three times with `SAVE_PAUSES` between the tries) and `test_a_success_waits_for_nothing` (a success waits for nothing).

**The race:** both counted the code's own waits by patching `service.time.sleep`. `service.time` **is** the process-wide `time` module, so the patch caught **every** thread's sleep. On Linux, Python's own `subprocess` code, while it waits for a `git` that is slow to finish, sleeps in a loop of `0.001, 0.002, 0.004 ... 0.05` seconds. The real `git` call these tests make (with a 30-second timeout) was slow on a busy machine, so the list held "56 more items" and `slept == [0.25, 0.75]` failed. On Windows the same wait is done another way, so it never showed there. (The second test, `slept == []`, had the same flaw.)

**Reproduced:** a "noisy neighbour" fixture, a thread that keeps calling `time.sleep`, made **both** tests fail on Windows every time, with the Linux signature (`[0.001, 0.001, ...] != [0.25, 0.75]`, "N more items").

**The fix:** `record_sleeps(monkeypatch)` replaces the module's own **name** `time` with a stand-in that records `sleep` and passes everything else on, so the real `time.sleep` is never touched and nobody else's sleep is counted. Both tests keep the neighbour thread, so a return to the process-wide patch fails on every machine, not only on a busy Linux one.

## Verification

| What | Result |
|---|---|
| Second-click test, deliberate breaks of the "share a working run" lookup (never matches the status, the repository or the focus) | 3 of 3 caught |
| Second-click test, 12 runs in a row while a Linux container loaded the machine | 12 of 12 passed |
| Waiting tests, red before the fix | both failed with the neighbour thread, with the Linux signature |
| Waiting tests, green after the fix | the whole file passes (20 tests, each with a real git) |
| Waiting tests, deliberate breaks of the retry loop (twice the wait, no wait, the first try waits, one pause only) | 4 of 4 caught |
| Windows, the two changed files together (4 workers) | 213 passed / 0 failed in 33 s (the full Windows suite ran before these two test-only changes: 6,373 passed / 24 skipped) |
| Linux git 2.47.3, the slice BD commit `6fa6e1d` | 6,344 passed / 52 skipped / **1 failed** (the waiting test above; the link test passed that time) |
| Linux git 2.47.3, the commit with both fixes `c742e1e`, on a machine with nothing else running | **6,345 passed / 52 skipped / 0 failed** in 3 min 16 s (6,345 + 52 = 6,397, the same total as Windows' 6,373 + 24: no test was lost) |

## Lessons worth keeping

- **A test that patches a process-wide function catches everybody's calls.** Patch the **name** inside the module under test (`monkeypatch.setattr(service, "time", stand_in)`), not an attribute of a shared module (`service.time.sleep`).
- **The numbers tell the cause.** `0.001, 0.002, 0.004 ... 0.05` is CPython's own polling in `Popen._wait` on Linux: it appears only when a child is slow to end.
- **A noisy neighbour makes a machine-dependent failure certain.** A first version of the neighbour spun at full speed (the patched `sleep` returns at once, so its loop never waited) and the run hit the two-minute limit while pytest tried to print a giant list. It is now paced by `Event.wait`, which the patch does not touch.
- **Do not load the machine while the Linux suite runs.** The second flake appeared because a 12-run loop was running on the same machine; the suite's own rule says to run a failing test alone first, and that is what showed it was the test.

## Limits

- `test_ai_service.py` also patches the global `time.sleep` (`monkeypatch.setattr(time, "sleep", lambda s: pytest.fail(...))`, to prove a provider never waits). It is not changed: it can only fail if its own thread sleeps, and a sleep in another thread raises there, not in the test. It is the same kind of thing, so look there first if it ever flakes.
- The gated link test waits up to 10 seconds at its end if the run never ends; a broken product would fail the test first.
- The final commit differs from the one Linux tested (`c742e1e`) by one comment in `test_github_link.py` (it first gave a wrong reason for the gate's time bound); no line of code changed.
