# Slice AN: answering and approving a Task Plan: the record

Spec: [the design](../specs/2026-11-27-plan-approval-design.md). User-facing doc: [plan-approval.md](../../plan-approval.md). There was no separate plan file: the design record was the spec and the work was done in three parts, the last of which (the page, the browser checks, the review and its fixes, the docs) is written up here.

## What was built, in order

1. **Backend** (`640de18`): `conductor/approval.py` (what counts as an answer, what stops an approval, the fingerprint, the Markdown), `builder/plan_sessions.py` + migration 0011 (`plan_sessions`), the routes in `api/plan.py`. 97 tests.
2. **Web logic and parts** (`bd0aa7c`): `lib/planSession.ts`, `PlanAnswers.tsx`, `KeptPlans.tsx`, types and API calls. 26 unit tests.
3. **The page, the browser checks, the review, the docs** (this record): `PlanPage.tsx` keeps every plan it makes, lists the kept plans, opens and deletes them, asks before unsaved typing is given up; 13 new browser steps; one independent review and its fixes.

## The independent review (a fresh context, read-only)

**No Critical.** Verified by the reviewer: no plan of one person reaches another (every method goes through `_row(s, pid, user)` with no default); a save that lands between an approval's read and its write gives a 409, never an approval of an answer the person did not see; migration 0011 goes down and up; the fingerprint is always computed from what is read back, so an honest record is never "not intact"; no folder path is kept; a hostile answer cannot forge a heading or a section in the Markdown (a line break forces the fence).

| # | Finding | Grade | What was done |
|---|---|---|---|
| 1 | Typing in the open plan while a new plan is being made was wiped when the new plan arrived, with no question | Important | **Fixed.** The answer boxes cannot be typed in, and nothing of the open plan can be sent, while a new plan is made or another opened or deleted (`frozen`). Browser step, with the reply held back so the window is certain. |
| 2 | Typing during a Save was wiped when the reply started the boxes again | Important | **Fixed.** The boxes are read-only while anything is in flight (save, approve, reopen, reload). Browser step. |
| 3 | After "changed in another window. Reload it" the page offered no way to reload | Important | **Fixed.** The message offers **Reload this plan** (`movedOn`: a 409 with nothing missing; 2 unit tests); a browser step runs two windows on one plan. |
| 4 | Wrong claims in the doc (the list "newest 50", "a plan's folder name", "never thrown away silently", the README's "nothing is saved") | Important (a wrong claim) | **Fixed.** The list was also a real bug: `GET /api/plans` returned 50 while 200 may be kept, so a person at the limit could not reach the oldest plans to delete them (found while writing the doc; test first, RED then GREEN). A browser reload or tab close now asks too (browser step), and the doc says plainly that leaving by the menu does not. |
| 5 | `_UNSAFE` keeps C1 controls, the left-to-right and right-to-left marks and the byte order mark | Minor | Left open. The doc now says exactly which characters are removed and which are kept (the marks are legitimate in mixed-direction text). |
| 6 | A one-line answer goes into the Markdown with its inline formatting (`**bold**`, `<div hidden>`) | Minor | Left open, documented. A heading or an "APPROVED" section cannot be forged. |
| 7 | The page does not strip what the server strips, so a box can keep saying "not saved", and the page's length check can be stricter than the server's | Minor | Left open, documented. |
| 8 | `reopen` names no revision and does not move it, so a stale window can withdraw a newer approval | Minor | Left open, documented. The history records it and the answers stay. |
| 9 | Keys `"01"` and `"1"` in one request both mean position 1; the last wins | Minor | Left open. The page never sends this. |
| 10 | Erasing a person and the usage clean-up do not touch `plan_sessions` | Minor | Left open, documented. Not reachable: the routes are off in the hosted version. If they are ever turned on there, erasing a person must delete their plans. |
| T1 | No test reached the revision guard in the approval's write (the existing race test runs two approvals one after the other, so the second never gets there) | Test quality | **Fixed.** A save is made to land between the read and the write; the approval must be refused. **Break check:** removing `PlanSession.rev == rev` from the write makes this test fail (and nothing else did). |
| T2 | No component tests for `PlanAnswers` and `PlanPage` | Test quality | Not added: the project has no component tests; the browser suite drives these (13 new steps). |

## Rulings I made

- **No plan file.** The design record is the spec; the remaining work was small and ordered, so it was done inline and is recorded here. *Cost if wrong:* none to the product.
- **The plan's own section 2 still lists the questions, and section 6 lists them again with boxes.** I did not hide either: section 1 to 5 are the plan as made, section 6 is the person's side. A link under the questions leads to the boxes. *Cost if wrong:* a longer page.
- **Boxes are locked while anything is sent, instead of merging typing that arrives meanwhile.** A merge could keep text the person did not mean to keep. *Cost if wrong:* a person cannot type for a second.
- **Minors 5 to 10 are left open and written into the doc's Limits**, not fixed: none loses data in the local app, and each fix touches the rules the page mirrors.
- **The list shows every kept plan (at most 200), the page shows the newest five and a button for the rest.** *Cost if wrong:* one more click.

## Checked

- **Backend:** **4,169 passed, 4 skipped** (the 4 are symlink tests: this account cannot create symbolic links), 4,173 collected, 99 of them new. **Web:** 554 unit tests (28 new in all, 2 of them in the fix pass), clean typecheck. **Browser:** the real-Edge suite is **134 of 134** (13 new steps; the first run found one older step that had not expected the question to appear twice, and two of my new steps whose own checks were wrong: a pattern anchored on text that begins with a space, and a read taken before the reply arrived; a reproduction on its own showed the page was right each time).
- **Deliberate breaks: 4, all caught.** (1) The revision guard in the approval's write: removed, and exactly the new race test failed. (2) The lock on the boxes while a request is sent: the browser step for a plan being made failed with its own message. (3) The Reload button after a 409 hidden, and (4) the browser's leave-the-page question removed: each failed its own step and nothing else. **A lesson about the suite:** with 2, 3 and 4 broken together, 8 steps failed, 7 of them knock-on (the failed step left no plan open, and the next step navigated away while a plan request was still held back, so the plan was never made); the browser suite is one long flow whose steps depend on each other, so breaks that can derail the flow have to be tried one at a time, or the later ones prove nothing. The restored files were checked byte for byte against copies taken before the breaks, and the 134 of 134 run is of that same code.
