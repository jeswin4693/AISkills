# Design: save a task suite in the plugin library (slice BH)

Size: a small change. Everything it needs exists: the suite builder (slice AP/AQ), the plugin library kind and its checked import (the plugin composer uses it), and the standard "import report" view. Decided by the assistant under the owner's standing delegation (2026-12-08, "proceed without re-asking"); the owner can overrule any call marked **my call**.

## Intent and why

An approved Task Plan can be turned into a **suite** (a plugin: an entry skill, one skill per phase, the plan and the rules as data, a script, a manifest). Today the only way to keep one is to download the zip and look after it by hand. The library already gives every other kind **versions, a risk diff on every new version, a rescan against today's rules, export, install and delete**. A person who works on several tasks, or who approves the same plan again with a hook, wants those for suites too, with one click and no zip in between.

## Goals

- One button in section 7 of the Task Plan page, **Save to the plugin library**, for the suite on screen (with or without the enforcement hook, as the page shows it).
- The saved suite is **exactly the bytes the zip would hold** (same builder, same checks), kept through the same **checked import** as every other plugin, so it gets a version, the library's checks and, for a second version, the risk diff.
- A repeat of the same save makes **no second version**; the same plan saved again with the hook makes version 2, and its risk diff shows what the hook added.
- Refusals in words, and nothing kept when a check fails.

## Non-goals and anti-goals

- No automatic saving: nothing is written until the person presses the button (**anti-goal**: a library that fills itself with suites nobody asked to keep).
- No model is asked, nothing is run, nothing is installed, no Claude Code setting is touched. The library is on the person's own computer, in their own data folder.
- Not for the hosted version (every plan route is off there already).
- No new library entry kind, no migration, no new dependency.

## Approaches considered

1. **A server route that builds the suite again and imports it (chosen).** `POST /api/plans/{id}/suite/save`. The server never takes bytes from the page, so what is kept cannot differ from what the zip holds; one request; reuses `_suite_of`, `check_suite`, `import_source` and `import_view`.
2. The page downloads the zip and uploads it to the library's upload route. Two requests, and the bytes come back from the browser: a suite that was built, checked and then re-sent is a thing nobody can say is the same one. Rejected.
3. Save a suite automatically when the plan is approved. Unrequested writes; rejected (anti-goal above).

## The design

- **Route:** `POST /api/plans/{pid}/suite/save` with `{"hooks": bool}` (strict body, a field it does not know is refused). A POST because it changes the library.
- **Order of refusals** (the same words as the zip download, so the two cannot disagree): off in the hosted version (403) → the plan is not approved (409) → its record changed after approval (400) → a suite check failed (400, the failed checks named, nothing imported). Only then the import.
- **Import:** `SkillSource(files, [], "saved", name, name)` into `user_library(request).for_kind("plugin")`, note `"saved from an approved task plan"`. The suite's name is `task-` and eight hex digits taken from the approval's fingerprint, so one approved plan is one library entry whose versions are its hook choices and its rebuilds. The answer is `import_view(report)` (checks, version, created, previous, changes, risk) plus `suite` (the name) and `hooks`. A refused import is a 422 with the same shape, as for the composer.
- **Page:** next to **Download zip** a second button. After it: "Saved as `task-xxxxxxxx` version N in the plugin library." / "Already in the library: version N has these same files, so nothing changed." / for version 2 or later, how many files changed and what got riskier. A refusal is shown in words. The button is off when the download is off (a failed check) and while a request is out. A link goes to the entry's page in the Library.
- **What a person must know before pressing:** the suite holds the approved plan's text (their task, their answers). The library keeps it on their computer, exactly as the zip they would have downloaded, and a library **export** hands it on again. The page says so next to the button.

## Constraints

- Backend: the CORS policy allows only GET, POST and DELETE, so POST. Tests are offline and safe to run side by side (a temporary library and database, no fixed port).
- A repeat must not write: `Library.add` already returns `created=False` for the same files; the route relies on it and a test pins it.

## Left to the builder (my calls, marked)

- **My call:** no `room` (per-person limits) check, because the hosted version, the only one with limits, refuses every plan route first.
- **My call:** the note on the version is fixed text, never anything the person wrote.
- Wording of the page's sentences.

## Tests (written first)

Service and route: saves and shows in the plugin library; the saved files are byte for byte the suite's; a repeat makes no second version; the hook choice makes version 2 with a risk diff naming the hook; 409 before approval; 400 after the record changed; a failed suite check imports nothing; the hosted version refuses; another person's plan is a 404 and nothing is saved; a body with an unknown field is refused. Page: the button, its sentences for created, unchanged and refused, the privacy sentence, off when the download is off. Browser: one real save and a second press. Deliberate breaks on each rule.
