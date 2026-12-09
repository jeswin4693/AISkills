# Keep a suite in the plugin library (slice BH)

An approved Task Plan becomes a **suite**, a plugin Claude Code can load ([suite.md](suite.md), slices AP and AQ). Until now the only way to keep one was to download the zip. Now section 7 of the Task Plan page has a second button, **Save to the plugin library**, and the suite goes into the same library as every other plugin, with its versions, its checks, its risk comparison between versions, export and install ([library.md](library.md)).

## In plain words

| Question | Answer |
|---|---|
| What is it? | A button and a route (`POST /api/plans/{id}/suite/save`) that keep the suite of an approved plan as a version of a **plugin** in the library, named after the approval (`task-` and 8 hex digits, the same name as the suite). |
| Why is it needed? | A zip you download sits in a folder and has no history. In the library the same plan can be kept again with the enforcement hook and the library says what got riskier; the plugin can be exported or installed into a folder like any other plugin; and the Library page lists it and the Dashboard's daily rescan of every kind includes it. (The Quality Report and the Behaviour Scan are for skills and agents, so they do not take a suite.) |
| How does it work inside? | The page sends **only** `{"hooks": true or false}`. The server builds the suite again from the approved plan (the same `build_suite` call the zip uses), runs the suite's own checks, and hands the files to the library's **checked import** (`import_source`). The bytes never come from the browser, so what is kept cannot differ from what the zip would have held. |
| Where is this used? | ERP example: a team approves a plan for "change how a sales invoice is posted". The suite for that approved plan is kept in the library. Next month a second plan for the same change is approved with the hook; keeping it makes version 2, and the library says the hook's files are what got riskier. The first version is still there, unchanged. |
| A tiny example | Press **Save to the plugin library**: "Saved 'task-ab12cd34' as v1 in the plugin library." Press it again: "Already in the library: 'task-ab12cd34' has these same files as v1, so nothing new was saved." Tick the hook, build again, press it: "Saved ... as v2, the next version after v1 ... 1 file changed since v1. Compared with v1, 1 change makes it riskier." |

## What a person sees

Under **Download zip**, for a built suite:

- the button **Save to the plugin library**, off (with the reason) while one of the suite's checks has failed, and off while a request is out;
- a paragraph said **before** anybody presses it: the copy stays in this app's plugin library on this computer; the suite holds the text of the approved plan (your request, your answers, the rules and the allowed files) and a library export hands that text on; no model is asked and nothing is sent anywhere; the files kept are the files the zip holds;
- after it, one of these, always about the suite that is on screen (building the suite again clears the sentence):
  - *Saved 'name' as v1 in the plugin library.*
  - *Saved 'name' as v2, the next version after v1, in the plugin library.* with how many files changed and what the library's risk comparison found, counted in changes (*1 change makes it riskier*, *2 changes need a look*, *no change makes it riskier*) and always followed, when nothing is riskier, by "this compares the two versions: it is not a check that the suite is harmless";
  - *Already in the library: ... has these same files as v1, so nothing new was saved.*
  - *Refused: nothing was saved.* with the library's own checks listed, in the bad tone;
  - a refusal in the server's words (the plan was reopened in another window, the record changed): *The suite could not be saved*, and the button can be pressed again;
- a link **Open it in the library** to the entry (`/library/<name>?kind=plugin`).

The save uses the choice of the hook **the suite on screen was built with**, never the checkbox as it is now, exactly as the zip does: what is kept is what was looked at.

## The route

`POST /api/plans/{id}/suite/save` with `{"hooks": false}` (a strict boolean; `"yes"`, `1`, `null` and any other field are refused with a 422). In `api/plan.py`.

| Answer | When |
|---|---|
| 200 | kept as the next version, or the same files are already the latest (`created: false`): the library's own import report (`refused`, `created`, `name`, `version`, `previous`, `checks`, `changes`, `risk`) plus `suite` (the name) and `hooks` |
| 400, in words | the approval's record changed after it was approved; a suite check **failed** ("The suite did not pass its checks, so it is not saved: ..." with each failed check and its detail, the zip's list) |
| 409 | the plan is not approved |
| 422 | the library refused the import (the same report, `refused: true`, nothing kept), or the body is not exactly `{"hooks": <boolean>}` |
| 403 | the hosted version (like every route of the Task Plan page) |
| 404 | an id that is not there, or is another person's |

It asks **no model**, starts **no program**, reads and writes nothing in the person's project, and needs no migration and no new library. Order of refusals: hosted, not approved, record changed, a failed suite check, then the library's own import.

## What is kept, and what is not written by a person or a model

- The library's version has `source_kind` **saved** and the fixed note **"saved from an approved task plan"**. The note is a constant: not one word a person or a model wrote goes into it (the suite's own name is made of the approval's fingerprint alone, as for the zip).
- The files are the suite's files **byte for byte** (a test reads the zip route and compares every file). The suite already holds the approved plan's text as data files and no word of it in any skill ([suite.md](suite.md)); saving it puts the same data files in the library, which is why the page says so before the button.
- The library keeps the version only after its **own checks** pass, so a plugin the library would refuse from an upload is refused here too (a 422).
- The same plan saved again without a change makes **no second version**. Saved with the hook after saving without it, it is the next version, and the library's risk comparison names what got riskier (the hook's files). Version 1 is never touched.

## Limits (said plainly)

- **A saved suite is not a safe suite.** The suite's checks and the library's checks passed; nothing was run in Claude Code, and the risk comparison compares two versions of the files, it does not judge either. The page never says "safe".
- It is the owner's plugin library on this computer. The Task Plan page is off in the hosted version, and so is this route.
- Only the **latest** state of an approved plan can be saved: there is no "save version 3 of the plan's answers"; a plan changed after approval (the record no longer matches) is refused until it is approved again.
- No history of saves beyond the library's own versions, and deleting the plan does not delete the plugin (the library is its own place; delete it there, [data-removal.md](data-removal.md)).
- A saved suite carries the approved plan's text. A library **export** of it hands that text on, and the page says so.

## How it was tested

See the record at the end of the slice's entry in [roadmap.md](roadmap.md). Design: [2026-12-09-suite-to-library-design.md](superpowers/specs/2026-12-09-suite-to-library-design.md).
