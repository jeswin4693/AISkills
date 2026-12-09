# Design: "Do the task files line up?" on the Task Plan page (slice BF)

Date: 2026-12-09. Builds on slice AR ([traceability.md](../../traceability.md)): the checker `conductor/suite_assets/trace_chain.py` and the command `skillforge trace`. Calls below are mine: the owner handed the choice of the next step to me and said to go on with the pending items.

## Intent, in plain words

When an approved plan's suite is used in a project, the agent writes four files in `.skillforge/tasks/<suite name>/` (requirements, design, tasks, test results). Slice AR made a checker that says whether those files **refer to each other correctly**: every requirement has a criterion, a design section naming allowed files, a task, a test that exists in the repository and one reported result. Today that checker is only a command and a script, so a person who works from the web page cannot see it. This slice adds it to the page.

**Goal:** an approved plan's page can say, from the project's own files, whether the chain lines up, in the checker's own words and numbers.

**Non-goals:** checking that the work is right (the checker never does and the page never says it); making or editing the files; asking a model; saving a result; plans of tier 0 or 1 (no requirements phase, so no files); running the tests.

**Anti-goal:** a green headline that reads like approval. `complete` must be worded as "the references line up", with the checker's "not checked" sentence always on screen.

## What a person sees

For an **approved** plan, a new section **12. Do the task files line up?** under the run sections:

```
12. Do the task files line up?
    Reads the files the agent wrote in your project. Nothing is run, asked, saved or changed.
    Project folder [ C:\work\shop-api            ]   [ Check the task files ]

    The references line up.          (or: 3 gaps / nothing to trace yet / a file cannot be read)
    4 requirements · 4 traced · tests: 6 passed, 1 failed, 0 not run, 0 without a result
    R1  2 criteria · src/cart.py · T1 · tests/test_cart.py::test_total  found, passed       traced
    R2  ...                                                                                  gap: no test
    Reported failed or not run: tests/test_cart.py::test_empty (failed)
    Not checked: that the work is right, that a test tests what its name says, ...
```

## How it works

- `POST /api/plans/{id}/trace` with `{folder}` (a POST because the CORS policy allows GET, POST and DELETE only and a path does not belong in a URL). The plan must be **approved and intact**: the same gate as the suite (`PlanSessions.suite_source`), so a plan whose record changed is refused in words.
- The server **derives** what the command needs from the approved plan, with the functions the suite itself uses: the task folder's name `suite_name(approval.fingerprint)`, and the allowed-files list `allowed_files(plan)` (the same list as the suite's `rules.md`). The folder the person gave is also the **repository** the named tests are looked up in. So the run covers every check (outcome `partial` is not expected here, but is shown as such if it happens).
- `conductor/trace_view.py` finds `<folder>/.skillforge/tasks/<name>`, refuses it if it is not really **inside** the project (a link or junction there that leads elsewhere), and calls `trace_chain.check(task_folder, allowed, folder)` and `trace_chain.as_json(report)` **unchanged**, so the page and the command cannot disagree.
- Off in the hosted version (a folder on the server is not the person's folder), like every route that reads a folder. No model, no sandbox, nothing stored, no migration, no new library.
- The person's folder path is never in an answer: the answer names the task by its suite name only. Errors say what is wrong without printing the path.
- The checker already prints only strict tokens (ids, plain file and test names, counts, fixed sentences) because the files are an agent's; the page shows exactly those and as **plain text**.

## Approaches considered

| Approach | Verdict |
|---|---|
| **A. A new `/trace` page** that takes the task folder, an unpacked suite and a repository, like the command | Rejected. Three paths to keep in sync, and an unpacked suite is something the page never has. The approved plan already holds the allowed list and the task name. |
| **B. A section on the Task Plan page for an approved plan**; the server derives the name and the allowed list; the person gives only the project folder (prefilled from the form's repository box) | **Chosen.** Fewest inputs, the same list the suite shipped, and it sits where the plan, its suite and its runs already are. |
| **C. Watch the folder and update the section live** | Rejected for now. A button is simpler, cheaper and shows exactly when the files were read; live updating can be added later without changing the route. |

## Decisions that follow

1. **Plans of tier 0 or 1 are refused in words** ("this plan's tier has no requirements phase, so there are no task files to trace"): the suite for them has no trace script either.
2. **A task folder that does not exist yet** is not an error: the checker's own `not_started` outcome says "nothing to trace yet", which is what a person sees before the agent has begun.
3. **`.skillforge` or `tasks` being a link** that leaves the project is refused in words and nothing is read.
4. **The page never invents a verdict.** Its headline is chosen by a table in `frontend/src/lib/taskTrace.ts` from the checker's outcome code; the words never say "correct", "done", "safe" or "tested".

## Tests and checks

Backend: the task name and allowed list come from the plan; a complete chain, a chain with gaps, `not_started`, `unreadable`; tier 0/1 refused; a link out of the project refused; the answer holds no path; the route's gates (not approved, record changed, hosted, another person's plan, an extra field, a folder that is not a folder, a GitHub link typed in the box, no model asked). Web: the rules in `taskTrace.ts`, and the component in jsdom. Browser: one step with a real task folder (a complete chain, then a gap). Deliberate breaks for every rule above.

## Left to the builder

Exact wording of the sentences (kept plain), the list's caps (the checker already caps rows at 200 and failed-or-not-run tests at 30), and where in the page the section sits (after the run sections).
