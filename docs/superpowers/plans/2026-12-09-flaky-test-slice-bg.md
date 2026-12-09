# Slice BG: the second GitHub-link timing test made deterministic (2026-12-09)

No product code changed. The full backend run after the slice BF review had one failure, `tests/test_github_link.py::test_simultaneous_requests_for_a_fresh_copy_share_one_download`, which passed alone 3 of 3 and on Linux in the same round. This is the same class slice BE fixed for another test in the same file: a test that depends on how fast threads start.

## Root cause (found before any fix)

- The test starts six threads that each ask for a **fresh** copy of one repository and expects **two downloads in all** (the first read, then one shared fresh download). The fake download sleeps 20 ms.
- `open_snapshot` notes which copy it saw (a "generation" number) when a request **enters**, then waits for the repository's lock. A request that was waiting when a download finished is handed that copy; a request that **enters after** the download finished noted the new generation, wants a copy newer than its own start, and **rightly downloads again**.
- So the product is correct. The test assumed all six threads would enter within 20 ms. On a busy computer a thread that starts late makes it three downloads: the failure's exact signature (`len(fetch.calls) == 3`).
- **Shown by forcing it:** with the sixth thread 0.1 s late the product made 3 downloads, with no delay 2. With every thread start delayed 50 ms the **old test failed 10 of 10 runs**.

The other threaded tests of the file do not have the flaw: the eight-request test asks for a copy that is *not* fresh, so a late request reuses the young copy whatever the timing, and the other two use `join` with a generous limit.

## The fix (test only)

The first download is **held until all six requests are inside the repository's lock**. A small stand-in for the lock (`Arrivals`) counts the requests that reach it and sets an event when the sixth has; the fake download waits for that event. A request reaches the lock only after it has noted the copy it saw, so by then none of the six can be a late arrival. (`_lock_for` is called *before* the copy is noted, so counting there would have been too early: the count is at entering the lock.) The test also asserts the hold really happened (`fetch.held`) and that six requests arrived, so the scaffolding cannot be removed without a failure.

## Evidence

- **Forced lateness (every thread start delayed 50 ms):** the old test failed **10 of 10**, the new one **0 of 10**.
- The whole link test file: **193 passed** on 6 workers; the test alone 5 of 5.
- **Deliberate breaks: 7, all caught.** In the product: a request never notices a download made while it waited; a finished download is never counted; a request notes the copy it saw only after it got the lock (the real race the test protects). In the test: the lock stand-in unused; seven requests expected where six are made; the stand-in lets a request through without the real lock; the hold removed. The last was a **survivor at first** (without the hold the test is just the old timing-dependent one, which passes on a quiet machine), so the test now asserts `fetch.held`, and then it was caught. An eighth idea, deleting the test's own final assertion, is not a valid break (a test cannot catch the removal of its own assertion) and is not counted.
- **The full backend run on Windows, 6 workers, after the fix: 6,461 passed / 26 skipped / 0 failed** in 7 min 40 s (6,460 passed and 1 failed before: the same tests, the one failure now passes). Not run again: Linux, web and the browser (a change to one backend test file; their last runs are in [2026-12-09-trace-review-fixes.md](2026-12-09-trace-review-fixes.md)).

## Limits

- The same process-wide `time.sleep` patch in `test_ai_service.py` that slice BE listed is still there.
- This test still has a 20 ms sleep inside the fake download (it keeps the first download "in progress" long enough for the others to queue); that is no longer the thing that decides the result.
