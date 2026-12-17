# Slice CI: the Dashboard shows the Task Conductor's work (design)

Date 2026-12-17. Owner's choice "A" out of three (A: this, B: cancel a running build/suggestion/scan, C: edit a requirement in the Builder). Built the way slice AC (the Dashboard) was: **no new server code**.

## Why

The Dashboard answers "does anything need me, what do I have, where do I start?". It looks at the library's checks, the builds, the model and the sandbox. It knows nothing about the **Task Conductor** (plans, runs), the largest feature since it was built.
The third walk (2026-12-17) showed it: after two kept plans, two runs and one change applied and undone, the Dashboard said "No builds yet" and "Nothing needs you right now" (true for what it looks at, silent about the rest).
ERP example: a purchasing screen that lists open orders but not the requisitions waiting for your approval.

## Goals

1. **Needs attention** also lists what waits for the person in the Task Conductor, in plain words, with a link.
2. A **Task Conductor card** says how many plans and runs there are and lists the newest few.
3. The existing promises stay: a part that cannot be read says so and is **never shown as zero or as "nothing needs you"**; every part loads on its own; nothing is asked of a model; nothing is run.

## Non-goals and anti-goals

- No new server route, no new column, no migration. (Reading `GET /api/plans` and `GET /api/task-runs` only.)
- No "applied to your folder, not kept or undone" item: the run list does not carry that state, and getting it needs one more call per run. Listed as a limit.
- No "a run finished with a change you have not read" item: the list cannot say whether a person read it, so such an item would stay on the page for ever (an old run applied and undone would nag). The card shows a finished run with its number of proposed files instead. **Anti-goal: an item that can never go away.**
- No deep link into one plan (the Task Plan page opens a plan from its own list; that page has no address for a single plan). The Dashboard links to the page and names the plan by its words.
- Not B, not C.

## What the person sees

**Needs attention** (same tones and ordering as today: problem, warning, to do; at most ten and a count of the rest). New items, after the builds:

| From | When | Tone | Title |
|---|---|---|---|
| a kept plan | open, and a blocking question has no answer or an assumption has no decision | to do | Waiting for your answers: *the request's first words* (detail: "2 blocking questions and 1 assumption still to settle before it can be approved.") |
| a kept plan | open, nothing missing | to do | Ready for your approval: *…* |
| a kept plan | its record cannot be read | warning | A kept plan cannot be read: *…* (detail: open Task Plan to delete it or plan again) |
| a run | paused with a question | to do | A run is waiting for your answer: *…* (detail: the question, cut) |
| a run | paused at a budget | to do | A run is waiting for your decision: *…* |
| a run | failed | problem | A run failed: *…* (detail: the error, cut; "You can try again." when it can be retried) |

An approved plan, a working run, a stopped run and a finished run are **not** items (progress, or the person's own act, or unknowable, see the anti-goal).
All of them link to `/plan`.

**Task Conductor card** (next to Recent builds, so the grid becomes three cards on a wide screen; two columns and a wrap on a narrow one): one line of counts ("3 plans (1 open, 2 approved) · 4 runs (1 paused, 2 finished, 1 failed)"), then the five newest of plans and runs together by last change, each with a word for its state, the time, and a link to the page. Empty: "No plans yet. Describe a task in Task Plan."

**The "nothing needs you" sentence** names only what was read: "…today's checks on 5 stored versions, 0 builds, 2 plans, 4 runs, the model and the sandbox." Plans and runs are named only when they could be read.

**Unreadable or off:** a read that fails says so in the card and in "Something could not be checked" (like the builds). A **403** (the hosted version turns the Task Conductor off, [hosting.md](../../hosting.md)) hides the card and says nothing about plans and runs anywhere: it is "off here", not "broken".

## How (parts, all in the web app)

- `lib/dashboard.ts` (pure functions, tested without a browser): `attentionItems` takes `plans?` and `runs?` (absent: not asked yet, or not readable, nothing said); new `conductorOverview(plans, runs, limit)`; a `taskLabel` shared with `buildLabel`.
- `lib/api.ts`: `allTaskRuns()` (the existing `taskRuns(plan)` needs a plan).
- `components/dashboard/Dashboard.tsx`: two more `useAsync` loads, the card, the problem lines, the 403 rule, "Check again" reloads them.
- Browser suite: the Dashboard steps learn the new items and the card (the suite's own plans and runs are on the server by then).
- Docs: `dashboard.md`, the roadmap row, the README line.

## Approaches that were weighed

1. **Web page only** (chosen): the data exists; no server change; the smallest risk.
2. A server "what needs you" route that joins everything: one call, but it moves the rules from tested pure functions into the server, and slice AC chose the other way on purpose.
3. Also deep-link one plan: better to land on, but it adds page work and tests to a page this slice does not otherwise touch. Left for later.

## Limits to say in the doc

- It sees plans and runs, not what was applied to a folder.
- A "run is waiting" item is as old as the run's last change; a run left paused for a week still shows.
- The newest runs only: the server's list is capped (`LIST_MAX`).
