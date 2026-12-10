# Design: `plan --again` (slice BJ)

Date: 2026-12-10. Size: a small change (one new module, two options, one small function). The owner asked for the pending items to be worked on in the order proposed, with the approach left to me (2026-12-10); the approach below is therefore **my call**, written down so it can be corrected.

## Intent and why

The Task Plan page can make a plan again from the person's answers ("Plan again with my answers", slice AO). The command `skillforge plan` cannot, so anybody who uses the command line gets a plan whose questions they can read but not answer. The goal is that the command line and the page **cannot disagree**, as they already cannot for `trace` (slices AR and BF): the command calls the page's own code, `approval.read_answers`, `approval.earlier_pairs` and `make_plan`.

## Goals, non-goals, anti-goals

- **Goal:** `plan --again PLAN.json --answers ANSWERS.json` makes the plan again from the earlier plan's own request and the person's answers, and prints it like the page shows it (the plan, then "Answers this plan was made from").
- **Non-goals:** approving a plan, keeping plans, carrying decisions on assumptions over (the command stores nothing, so there is no approval to record them on), planning again with a changed request, a new Task Conductor step.
- **Anti-goals:** a command that disagrees with the page about what an answer is (length, characters, what counts as an answer); a refusal that repeats what a file held (a file can come from anybody); a plan quietly moved to another repository; a model asked, or a link downloaded, before a bad file is refused.

## Constraints

- Local use only; no new library; no migration; no change to a plan's saved shape (`plan --json --save` already writes everything needed: the request in `prompt`, the questions in `reading.gaps`, the repository's name in `repo`, earlier answers in `earlier`).
- A saved plan is read **as data**: a file the person did not write could hold anything, so it is size-limited, must validate as a `TaskPlan`, and nothing from it is echoed except a repository name, shown cleaned.

## Approaches

1. **A saved plan file plus an answers file keyed by the question's own words (chosen).** `plan --again first.json --answers answers.json`; the file is `{"<question as printed>": "<answer>"}`. The printed plan lists questions as plain bullets with no numbers, so the words are what a person can see and copy; capitals and spacing do not matter (the rule `carry` already uses). The request comes from the saved plan, so it cannot drift.
2. **The same, keyed by position (`{"0": "..."}`, the page's own request body).** Exactly the page's shape and no new matching code, but a person cannot tell which number belongs to which printed bullet, and numbering the bullets would change the plan's Markdown, which the page's Copy button and many tests also use. Rejected.
3. **Keep plans for the command in a store, like the page's database, and give each an id.** Closest to the page (`plan --again <id>`), but it adds state, a migration and a place for old plans to pile up, for a command whose strength is that it is read-only and keeps nothing. Rejected: the saved JSON file *is* the store, and the person owns it.

## Decisions (as taken)

- The new module `conductor/again.py` holds only what a command adds: reading the two files (2,000,000 bytes at most each, read as text with a byte-order mark allowed, never the system's own error message), checking a plan file is a plan, checking the answers file is an object, and the repository rule. The matching of words to questions is `approval.read_answers_by_question`, which hands everything to `read_answers`.
- **Repository rule (copied from the page):** a plan that was measured against a repository is made again only against the same one, checked before a model is asked; a plan that had none may be made again with one.
- **The notice before anything is sent** now also says the person's answers go to the model.
- The printout shows the earlier answers (`approval.render_made_again`); the page and the command share one helper for "the plan, then the answers it was made from".
- Options (`--type`, `--tier`, `--budget`, `--sensitive`, `--repo`, `--no-ai`) are given again, as the page's replan does; the plan does not keep them.

## Left to the builder

Nothing that changes what is built. Wording of refusals is the builder's, under the rule that they say what is wrong and never repeat what a file held.
