# Answering and approving a Task Plan (slice AN), and planning again from the answers (slice AO)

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
- **An answer typed on this page does not change what the plan measured.** The size of the change, the tier and the token plan were measured *before* the answers on this page. An answer such as "I mean `cli.py::build`"
  does not change them; the page and the Markdown say so. **Plan again with my answers** (below, slice AO) is the explicit step that measures them.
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
| `POST /api/plans/{id}/replan` | Makes the plan again from the same request and the saved answers, as a new kept plan (slice AO, below). Refused before a model is asked when there is no saved answer, the most plans are kept, or the repository is not the one the plan was made for. |
| `POST /api/plan` | Stays as "a plan that is not kept" (the command line's plan behind one request). |

- Answers and decisions are kept **by position** in the plan's own list of questions and assumptions (fixed once the plan is made). A position that is not there is refused.
- **`rev` counts saves.** A save and an approval must name the `rev` the person saw; a different one is a 409 *"This plan was changed in another window. Reload it"*. So a second tab cannot silently overwrite the first, and an approval is always of the screen the person looked at.
  The write itself is a single `UPDATE ... WHERE rev = ? AND status = 'open'`, so two requests that arrive together cannot both win.
- Saving the same answers again changes nothing (no new `rev`, no history line).
- An answer has the ASCII control characters (a NUL, a terminal escape) and the bidirectional overrides, embeddings and isolates (U+202A to U+202E, U+2066 to U+2069) removed; line breaks and tabs are kept. **Other invisible characters are kept**: the C1 controls
  (U+0080 to U+009F), the left-to-right and right-to-left marks (legitimate in mixed-direction text) and the byte order mark. **The page removes the same characters** (slice BB task 3; it first only mirrored the length and the "has a word" rules, so an answer pasted with one of them was saved without it while the page kept saying "You have changes that are not saved" and counted the removed characters toward the 2,000): the page's `kept` in `lib/planSession.ts` removes the same ranges, in the server's own order. The ranges are copied by hand, so
  a backend test (`test_the_pages_copy_of_the_removed_characters_is_the_servers`) reads the page's file and compares every code point up to U+3000 with the server's own `clean`: a copy that drifts fails the build.
- Another person's plan is a 404 identical to a missing one (services take `user`, default the owner). A plan's id is a random 32-hex string this server made.

## Plan again with my answers (slice AO)

After answering, the person can press **Plan again with my answers**: the same request is read again **together with the answers**, measured again against the repository, and kept as a **new plan**. Design: [superpowers/specs/2026-11-30-replan-design.md](superpowers/specs/2026-11-30-replan-design.md).

- **A new plan, never an edit.** The earlier plan, its answers and its approval stay exactly as they were, even if it was approved. The new plan starts **not approved**, and says where it came from: a block **Made again from your answers** lists the answers it was made from (verbatim) and how many answers and decisions were carried over, with a button to open the earlier plan while it is still kept. The list of kept plans tags it. The earlier plan can be deleted; the new one stays whole and says the earlier plan is no longer kept.
- **The request is the same, word for word.** To change it, make a new plan. The page shows the request alone, never with the answers added.
- **What is measured again:** the size, the tier, the rules and the token plan. The model that picks which of the repository's rules apply is shown the request **and the answers**, so an answer such as "this touches the login code" can make a rule apply that the request alone did not. **A name in backticks in an answer is looked up in the graph**, exactly like the request's: an answer "return it from `tax` in `pricing/core.py`" makes the plan measure `tax`. This works with **no model at all** (tick *Don't use a model*).
- **What the model sees (with a model):** the request, then the answers, each after the earlier question it answers, with a line saying the question was written by a program and not by the person. Names and places only, as always: never a file's contents, never the folder's path.
- **What counts as the person's own words:** the request and **the answers**, nothing else. A quote the model gives must be found **inside** the request or **inside one answer**: a quote of the model's own earlier question is dropped (with a note), and so is one that runs from the request into an answer. A name the model says you wrote (a "named target") must likewise sit inside one piece. The answers cannot close the blocks they sit in: the tags that mark a block are removed in any case and with spaces inside, and **again and again until none is left**, because removing one tag can join the text around it into another (`<user_<user_words>words>`). At most 20 answers are used, and a note says when more were left out.
- **What is carried over (code, not the model):** if the new plan asks a question **word for word** again (after tidying spaces and capitals), it starts with the earlier answer; if it makes an assumption word for word again, it starts with the earlier decision. Nothing fuzzier: two that only look alike are two. A model that words a question differently simply gets it answered again. **A carried answer or decision is marked "Carried over from the earlier plan"** on the page and in the Markdown ("_(carried over from the earlier plan)_", with a sentence that says nobody typed it on this plan), and the history says how many were carried ("1 answer and 1 decision were carried over from the earlier plan"). Change one and it becomes the person's own: the mark goes. A plan whose every question and assumption was carried is ready to approve at once, so the page tells the person to **read the marked items before approving**; the record shows exactly which items were carried.
- **The folder is not kept, so it is given again.** The page uses the folder or link, the model setting and the options in the form above. When the earlier plan was measured against a repository, the one given must have **the same name**, or the request is refused with both names (a plan is not silently moved to another project), and with **no** repository it is refused too (it would silently lose its measurement). When the earlier plan had none, any repository may be given now: that is the way to get the size measured after answering "Which files should change?". The button says why it is off.
- **A chain keeps every answer.** A plan made again from a plan made again is read with the answers the second plan was made from (it does not ask what was already answered, so they are not among its own questions), then with the answers to its own questions; a question asked again under the same words is listed once, with the newer answer. At most 20 are used, and the first 20 in that order are kept.
- **Refused before a model is asked:** no such plan, no answer to **this plan's own questions** ("Answer at least one question first": the answers it was made from do not count),  the most plans kept, a repository that is not the one the plan was made for. A bad folder or link is refused before the model too.
- **Unsaved typing is saved first**, as Approve does, so the new plan is made from what is saved, never from what is only on the screen. That save **does change the earlier plan's answers** (its revision and history), as any save does; the route that makes the new plan never writes the earlier plan.
- **What leaves the computer** is said under the button before anything is sent: with a model, the request, **the answers and the earlier questions they answer**, and the names and places (never the contents), file and language counts and the names of up to 10 files that hold tests; with no model, nothing.

### The route

`POST /api/plans/{id}/replan` (201 and the new plan, as `GET /api/plans/{id}` gives it, with an `origin`). The body is the options of making a plan **without `task`**: `repo`, `no_ai`, `kind`, `tier`, `budget`, `sensitive`. A body that carries a `task` is a 422, not ignored: the request is the earlier plan's own. Off in the hosted version.

`origin` is `{from, from_kept, answers_used, carried_questions, carried_assumptions}`, null for a plan made from the request alone. `from` is a plain id, not a foreign key (table `plan_sessions`, column `origin`, migration 0012), so deleting the earlier plan leaves the new one whole. A plan made again can be planned again, and a plan can be planned again more than once.

`TaskPlan.earlier` (empty for every plan made from the request alone, including every plan kept before this slice) holds the question and the answer, verbatim, for each answer the plan was made from. The command line's `plan --json` therefore has one new key, `earlier: []`; the command took no answers when this slice was built (slice BJ added `plan --again`: [plan-again-cli.md](plan-again-cli.md)).

## What is kept, and what never is

A kept plan holds the **request**, the **plan as made** (never changed afterwards), the answers, the decisions, the approval and a small history (the newest 200 lines). **It never holds a file's contents and never the person's folder path:** the plan names a
folder by its name and a GitHub link as `owner/repo`, and the repository itself is not stored. Table `plan_sessions` (migration 0011). Code: `backend/skillforge/conductor/approval.py` (the pure rules: what counts as an answer, what stops an approval, the fingerprint, the Markdown),
`builder/plan_sessions.py` (the rows), `api/plan.py` (the routes); page: `frontend/src/components/plan/PlanPage.tsx`, `PlanAnswers.tsx`, `KeptPlans.tsx`, with the page's own rules in `frontend/src/lib/planSession.ts` (pure, unit-tested; it mirrors the server's rules to say what is
missing as the person types, and the server's word is final).

## Limits (said plainly)

- **An answer is recorded, not checked.** "Yes, return 0" and "banana" are both answers if they contain a word.
- **The fingerprint is not a signature.** Anyone who can write to the database can change a plan and recompute it; the "intact" check only catches a record that changed without its fingerprint being recomputed.
- **Planning again is not a check of the answers either.** The model re-reads the request with the answers; code verifies the quotes, finds the names and carries over what is asked word for word. It still checks that an answer *exists*, never that it is *right*, and the new plan is as good as the model's reading.
- **The options are not kept.** The page sends the form's folder, model setting and options again; if they differ from those the earlier plan was made with (a raised tier, a budget), the new plan is made with the new ones, and says so only through what it shows. Only the repository's **name** is checked.
- **Carry-over is word for word.** A question the model rewords is asked again and answered again; the page says how many were carried.
- **Smaller things the review found.** Two were fixed in slice BB task 3: a name found only in an answer was listed under "Code your request names" (for a plan made again the heading, in the Markdown and on the page, now says "Code your request and answers name"; it is still one list, so a name from an answer is not marked as such), and a link to a different GitHub repository was downloaded before it was refused (the link is now read, not downloaded, and compared with the plan's repository first; a folder is still compared after it is found). **Still open:** a question the model starts with `# ` can render as a heading inside a list item of the Markdown (the Task Plan's own questions are printed the same way; it is a record to read, and fixing it means cleaning model text in about ten places); only the first 20 answers of a very long chain are used. **Fixed in slice BB task 5:** the button did not check that a model is set up (the server refused before anything was sent, but only after the click, and for a GitHub link after the download). The page now reads the model's status it already reads for *Plan it* and the button is off, with the reason beside it, when none is set up and *Don't use a model* is not ticked; a status that could not be read leaves the server to decide (`replanBlocked` in `lib/planSession.ts`, tested as a function and on the whole page).
- **A re-planned plan is read by a model with the answers**, which costs one or two model calls like any plan (none with *Don't use a model*).
- **A kept plan is the request and the plan, in this app's database.** Deleting it removes it; there is no export of the history.
- **A one-line answer is quoted as written.** Markdown or an HTML tag inside it (`**bold**`, `<div hidden>`) is shown by a viewer as it would show any text, so a permissive viewer could style or hide what follows it in the file. A heading or a forged "APPROVED" section cannot be made this way
  (a line break forces the fence). The file is a record to read, not a page to run.
- **Reopen names no revision.** A window that still shows an approved plan can withdraw a newer approval it never saw (the history records it, and the answers stay). A save and an approval are guarded; a reopen is only logged.
- **Plans are not yet part of erasing a person or of the usage clean-up.** The routes are off in the hosted version, so no signed-in person has plans today; if they are ever turned on there, erasing a person must delete their `plan_sessions` rows too.
- **At most 200 kept plans** per person; past that the person is asked to delete some.
- No phase skills, hooks, traceability or runner (C2 to C5): the approved plan is only the file they would start from.
