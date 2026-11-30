# Answering and approving a Task Plan (slice AN)

The Task Plan ([task-plan-page.md](task-plan-page.md), command line: `python -m skillforge plan`) ends with **questions** the request left open (some of them *blocking*), **assumptions** the work would otherwise make silently, and a promise
that "none is used until you approve it". Until this slice nothing could be answered, approved or kept: the page was gone on a reload and nothing recorded what the person decided.

Now **every plan the page makes is kept**. The person answers each question in their own words, approves or does not approve each assumption, and approves the plan. The approval is a record of **exactly what was on the screen**.
It is the file the next Task Conductor steps (C2 to C5, [task-conductor.md](task-conductor.md)) start from. Design: [superpowers/specs/2026-11-27-plan-approval-design.md](superpowers/specs/2026-11-27-plan-approval-design.md).

Off in the hosted version, like `POST /api/plan` (it reads a folder on the server and uses the server's model). No model is asked anything in this slice except to make the plan, as before: the checklist, the fingerprint and every state change are code.

## What you see

```
 Kept plans    [Approved] Make `route` in ...   shop-map · 2026-11-30 10:12 · Tier 2 · 1 of 2 questions answered (1 of 1 blocking) · 1 of 1 assumption decided   [Open] [Delete]
 Task plan  ... (sections 1 to 5 as before, with Copy as Markdown / Download .md)
 6. Your answers and approval   [Not approved yet]
    Not ready to approve: 1 blocking question has no answer, and 1 assumption has no decision.
    [Blocking] What should route return when the tax is zero?       [ your answer ................ ]
    Prices are whole cents.   ( ) Approve (the work may rely on it)   ( ) Do not approve (the work must ask instead)
    [ Save answers ]  [ Approve this plan ]            > History of this plan
```

- **Answers are your own words.** Code checks that an answer *exists* (at most 2,000 characters, at least one letter or digit), never that it is *right*. The page and the Markdown both say so.
- **Approve is allowed only when code's checklist is met:** every *blocking* question has an answer and every assumption has a decision (approve or do not approve). A question that does not block may stay unanswered; the approved plan says it was left open.
  If something is missing, the refusal lists each missing item.
- **Approve saves what is on the screen first**, then approves that saved state. What is approved is never only on the screen.
- **An approved plan is locked.** Its boxes become read-only. **Reopen to change** withdraws the approval; the answers stay and the history records that it happened. It can then be changed and approved again.
- **The approval records** the time, the tier and a **fingerprint** (SHA-256 of the plan as made together with the answers and decisions). The fingerprint names one record in this app. **It is not a signature and it does not say who approved.**
  Every time the plan is read, code checks that the kept plan and answers still make the fingerprint; if they do not, the page says the record was changed after the approval.
- **The plan is not measured again.** The size of the change, the tier and the token plan were measured *before* the answers. An answer such as "I mean `cli.py::build`" does not change them; the page and the Markdown say so.
  Making a plan again from the request plus the answers is a later step.
- **Unsaved typing is not thrown away without a question, in the ways the page can see.** Making another plan or opening another one while the open plan has unsaved answers asks first: *Stay and save them* or *Leave them out and carry on*.
  Reloading the browser page or closing the tab asks too (the browser words that question). **While anything is being sent** (a save, an approval, a new plan being made, another plan opened or deleted) the boxes cannot be typed in, because the answer to a save
  starts the boxes again from the server's state and typing done meanwhile would be wiped. **Leaving the page by the menu does not ask:** unsaved answers on that page are lost.
- **Two windows on one plan.** If another window saved, approved or reopened the plan first, a save or an approval here is refused with "changed in another window", and the message offers **Reload this plan**, which brings in the server's state
  (what was typed since the last save is left out, and the button says so). Nothing is overwritten, and a refusal never throws the typing away by itself.
- **Kept plans** lists the newest five (a button shows all). Each row says where the plan stands. *Open* brings a plan back with its answers; *Delete* asks a second time and removes the plan and its answers. A plan that an older version of the app made, and that can no longer be read, says so and can be deleted.
- **Copy as Markdown / Download .md** now include the section **"6. Your answers and approval"**: the answers word for word (an answer of several lines, or with a backtick, sits in a fence long enough that it cannot start a heading or a section; a one-line answer is quoted as written), what was left unanswered,
  the assumptions approved and not approved, and the approval with its fingerprint. A plan that is not approved says **NOT APPROVED yet** and is a draft.

## The routes

All are off in the hosted version (403). Changes are POSTs because the CORS policy allows GET, POST and DELETE only.

| Route | What it does |
|---|---|
| `POST /api/plans` | The body of `POST /api/plan`: makes the plan and keeps it (201). Refused **before a model is asked** when the person already keeps 200 plans. |
| `GET /api/plans` | Every kept plan (at most 200), newest first, a short summary of each (the request cut at 200 characters, the repository's name, the tier, how many questions and assumptions are answered). It is never shorter than what is kept: a person at the most is told to delete some, so each must be on the list. |
| `GET /api/plans/{id}` | One plan as the page reads it: the plan (with its Markdown including the answers), each question with its answer, each assumption with its decision, what stops an approval, the approval, the history. |
| `POST /api/plans/{id}/answers` | **Replaces** the whole set of answers and decisions (a blank answer or a null decision removes one). Takes the `rev` the person saw. |
| `POST /api/plans/{id}/approve` | Approves the state `rev` names. 409 with `missing` while the checklist is not met. |
| `POST /api/plans/{id}/reopen` | Withdraws an approval. |
| `DELETE /api/plans/{id}` | Deletes the plan and its answers. |
| `POST /api/plan` | Stays as "a plan that is not kept" (the command line's plan behind one request). |

- Answers and decisions are kept **by position** in the plan's own list of questions and assumptions (fixed once the plan is made). A position that is not there is refused.
- **`rev` counts saves.** A save and an approval must name the `rev` the person saw; a different one is a 409 *"This plan was changed in another window. Reload it"*. So a second tab cannot silently overwrite the first, and an approval is always of the screen the person looked at.
  The write itself is a single `UPDATE ... WHERE rev = ? AND status = 'open'`, so two requests that arrive together cannot both win.
- Saving the same answers again changes nothing (no new `rev`, no history line).
- An answer has the ASCII control characters (a NUL, a terminal escape) and the bidirectional overrides, embeddings and isolates (U+202A to U+202E, U+2066 to U+2069) removed; line breaks and tabs are kept. **Other invisible characters are kept**: the C1 controls
  (U+0080 to U+009F), the left-to-right and right-to-left marks (legitimate in mixed-direction text) and the byte order mark. **The page does not remove what the server removes** (it only mirrors the length and the "has a word" rules): an answer pasted with one of the removed characters is saved without it, and the page
  can keep saying "You have changes that are not saved" until the box is typed over, and it counts the removed characters toward the 2,000 (a Minor finding of the review, left open).
- Another person's plan is a 404 identical to a missing one (services take `user`, default the owner). A plan's id is a random 32-hex string this server made.

## What is kept, and what never is

A kept plan holds the **request**, the **plan as made** (never changed afterwards), the answers, the decisions, the approval and a small history (the newest 200 lines). **It never holds a file's contents and never the person's folder path:** the plan names a
folder by its name and a GitHub link as `owner/repo`, and the repository itself is not stored. Table `plan_sessions` (migration 0011). Code: `backend/skillforge/conductor/approval.py` (the pure rules: what counts as an answer, what stops an approval, the fingerprint, the Markdown),
`builder/plan_sessions.py` (the rows), `api/plan.py` (the routes); page: `frontend/src/components/plan/PlanPage.tsx`, `PlanAnswers.tsx`, `KeptPlans.tsx`, with the page's own rules in `frontend/src/lib/planSession.ts` (pure, unit-tested; it mirrors the server's rules to say what is
missing as the person types, and the server's word is final).

## Limits (said plainly)

- **An answer is recorded, not checked.** "Yes, return 0" and "banana" are both answers if they contain a word.
- **The fingerprint is not a signature.** Anyone who can write to the database can change a plan and recompute it; the "intact" check only catches a record that changed without its fingerprint being recomputed.
- **No re-planning.** The answers do not feed a new plan, and nothing is measured again.
- **A kept plan is the request and the plan, in this app's database.** Deleting it removes it; there is no export of the history.
- **A one-line answer is quoted as written.** Markdown or an HTML tag inside it (`**bold**`, `<div hidden>`) is shown by a viewer as it would show any text, so a permissive viewer could style or hide what follows it in the file. A heading or a forged "APPROVED" section cannot be made this way
  (a line break forces the fence). The file is a record to read, not a page to run.
- **Reopen names no revision.** A window that still shows an approved plan can withdraw a newer approval it never saw (the history records it, and the answers stay). A save and an approval are guarded; a reopen is only logged.
- **Plans are not yet part of erasing a person or of the usage clean-up.** The routes are off in the hosted version, so no signed-in person has plans today; if they are ever turned on there, erasing a person must delete their `plan_sessions` rows too.
- **At most 200 kept plans** per person; past that the person is asked to delete some.
- No phase skills, hooks, traceability or runner (C2 to C5): the approved plan is only the file they would start from.
