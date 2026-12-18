# The Dashboard (slice AC)

The first page of the app. Until now `/` only redirected to the Builder, and the original vision (docs/START_PROMPT.md) lists a Dashboard among its nine pages. It answers
what a person wants to know on opening the app: **does anything need me, what do I have, and where do I start?** Design: [superpowers/specs/2026-11-25-dashboard-design.md](superpowers/specs/2026-11-25-dashboard-design.md).

It needs **no new server code**: everything it shows already has an endpoint, and nothing here asks a model or runs anything.

## What a person sees

```
 Dashboard                                                        [Check again]

 Needs attention
   Problem   agent-x v2 fails 2 checks today          (a link to the skill)
             no wording that matches known attack patterns, file sizes are within limits
   Warning   No AI model is set up                    (a link to Settings)
   To do     Waiting for your answers: todo-counter   (a link to the build)

 Your library                        Recent builds
   Skill          3 saved · 7 versions     todo-counter   Built   saved v1   2 min ago
   Agent          1 saved · 1 version      ...
   Plugin         0 saved
   Saved most recently
     todo-counter v2          2 min ago

 Start something   [Build something] [Read a repository] [Import into the library] [Combine into a plugin]
```

* **Needs attention**, worst first. From today's rescan of every kind (`GET /api/rescan?kind=`): a version whose files are **damaged** or that **fails** checks now is a *Problem*; one whose
  checks **got worse** since it was imported is a *Warning*. From the builds: waiting for your answers or approval and finished-but-not-saved are *To do*; a failed build is a *Problem*; a
  draft that was never saved is a *Warning*. A build **you stopped** (slice CK, [stop-a-job](stop-a-job.md)) is not an item: stopping is your own act, and nothing is waiting for you. From the system: no model set up (*Warning*, links to Settings) and no sandbox (*To do*, nowhere to go).
  At most **ten** are listed, the rest are counted. Inside one severity the order is the order the data came in (builds newest first).
* **When nothing needs the person**, the page says what it looked at ("today's checks on N stored versions, M builds, the model and the sandbox"), so "nothing" is a checked statement.
* **Your library**: per kind how many are saved and how many versions in all, and the five versions saved most recently across kinds. Each links to its page.
* **Recent builds**: the last five, with the Builder's own status words (a stopped build shows the amber **Stopped** badge, never the red one).
* **Start something**: four links.

## The rules (all in `lib/dashboard.ts`, all tested without a browser)

| Rule | Why |
|---|---|
| A failure to read a part is **said in that part**, never shown as zero or as "nothing needs you". A kind whose library cannot be read has a *could not be read* row with the reason; a kind whose checks cannot be run adds "Something could not be checked". | The anti-goal of this slice: a dashboard that hides a failure. |
| Every part loads **on its own**: one slow or failing endpoint does not blank the page. | Robustness. |
| Severity order is bad, warning, info; a tone keeps the data's own order; at most ten. | Predictable, and the worst is never pushed off the list by something minor. |
| Two kinds with the same name stay apart (the key and the link carry the kind). | The library is per kind. |
| A build that is still **working** is not an item (that is progress), and a saved build is not either. | Only what the person can act on. |
| What is not yet known (the model, the sandbox still being asked) is **not** reported as a problem. | No false alarms while loading. |

## Checked

**Tests (2026-11-25).** Web: **259 unit tests** (238 before; 21 new in `lib/dashboard.test.ts`: every item kind and its tone and link, the order, the cap, two kinds with one name, an unknown model or sandbox, the library counts and the recent list) and a clean
typecheck. The server was not touched (the last full backend run, 2,842 passed, is from slice AB's follow-up). Browser: the real-Edge suite is **76 of 76** on free side ports (72 before; the first step used to expect the redirect and now expects the dashboard with the
model not set up and nothing saved; four new steps): what is saved, with the newest version taken from the real API (a first version of this step insisted on a fixed name and failed because newer things had been saved: a test of mine was wrong, not the page); what needs
the person, with every unfinished build on the list and "Check again"; **an endpoint made to fail on purpose** (`page.route` answers 500 for the agent library and its rescan), which proves the page says "could not be read" and "Something could not be checked", never shows
"0 saved" for it, never says "Nothing needs you right now", and recovers when the API does (the two deliberate 500s are accounted for exactly, so the suite's console check still means something); and phone width with no sideways scroll. Both screenshots (empty and populated) were read by eye.

**Deliberate breaks: 26, all caught** (damaged only a warning, failing counted wrongly, the kind or the encoding missing from a link, a key without the kind, a saved build listed, a draft only information, severity ignored, the order reversed within a tone, no cap, the rest not counted,
an unknown model or sandbox reported as missing, a long reason not cut, the label rules, versions counted as one each, the newest listed last, a tie not broken, the recent list not limited, a skill with no latest version listed, and an unreadable library looking empty). The first run caught 25:
nothing tested that a very long reason from the model or the sandbox is cut to 200 characters, and a test now does.

**Not verified:** a library of hundreds of skills (the page rescans everything in the browser on every visit); the hosted version's sign-in with this page (the page itself is unchanged by it); a screen reader and keyboard use beyond what the shared components give; any browser but Edge.

## Limits (said plainly)

* **It reads everything in the browser, on every visit**, including a rescan of the whole library (it only reads; nothing is run or changed). That is fine for a personal library and would not suit hundreds of skills. A server-side summary would be the next step then.
* **"Checked" means today's static checks** (the same ones the skill page's rescan runs), not that a skill works: that is what the Testing Lab ([testing-lab.md](testing-lab.md)) is for. The Dashboard does not show a skill's test results; the **Quality Report** ([quality-report.md](quality-report.md)) does, for one version at a time.
* Not a history: nothing is saved, charted or compared over time.
* No sandbox is a *To do* with no link: it cannot be fixed from a page (see docs/sandbox-wsl.md).

## The Task Conductor on the Dashboard (slice CI)

Until slice CI the Dashboard knew nothing of the **Task Conductor** (kept plans and task runs): after a plan was kept and a run made it still said "Nothing needs you right now", which was true for what it looked at and silent about the rest
(found by the third walk, 2026-12-17). Like slice AC it needs **no new server code**: it reads `GET /api/plans` and `GET /api/task-runs`, nothing is asked of a model and nothing is run.
Design: [superpowers/specs/2026-12-17-dashboard-conductor-ci-design.md](superpowers/specs/2026-12-17-dashboard-conductor-ci-design.md), plan and result: [superpowers/plans/2026-12-17-dashboard-conductor-slice-ci.md](superpowers/plans/2026-12-17-dashboard-conductor-slice-ci.md).

```
 Needs attention
   Problem   A run failed: Merge the duplicate customer records
             The model's answer could not be read. You can try again.
   To do     Waiting for your answers: Add the tax column to the invoice export
             1 blocking question and 1 assumption still to settle before it can be approved.
   To do     Ready for your approval: Round stock counts to whole units
   To do     A run is waiting for your answer: Send the stock report by email
             Should the tax also appear in the summary line?

 Task Conductor
   3 plans (2 open, 1 approved) · 4 runs (1 paused, 1 finished, 1 stopped, 1 failed)
   RUN   Merge the duplicate customer records            (each row is two lines:
         [failed]  1 min ago                              the title, then where it stands)
   RUN   Show the tax on its own line
         [finished]  2 min ago  2 files with a proposed change
   ...   (the newest five, plans and runs together)
```

* **Needs attention** gets these items, each linking to **Task Plan**: an open plan **waiting for answers** (a blocking question with no answer, or an assumption with no decision: both are counted in words), an open plan **ready for your approval**,
  a run **waiting for your answer** or **for your decision** about a limit (the run's own question or sentence is shown; a run that is paused with neither is "A run is paused"), and a **failed run** (a *Problem*, with the reason, and "You can try again." when a retry is offered). A plan that cannot be read is a *Warning*.
  They come after the scans and builds in the same list (plans, then runs), so the ten-item cap and the worst-first order are unchanged. Because they come last, they are the first cut when there are more than ten items: the "...and N more items" sentence therefore names **Task Plan** with the Library and the builds (a first version sent the person only to the Library and the builds; found by the review).
* **The Task Conductor card** says how many plans and runs there are, by state, and lists the **newest five** (plans and runs together, by when each last changed), each row linking to Task Plan. It is a card, not an item list: it is where a **finished run** is shown, with how many files it proposed a change to.
* **A part that cannot be read is said**: if the run list fails, the card and the page's "Something could not be checked" say *The task runs could not be read: ...*, the plans that did arrive are still counted, the runs are **not counted as zero**, and "Nothing needs you right now." is not said.
  When "nothing needs you" is said, its sentence names only what was really read ("... 3 builds, 2 kept plans, 4 task runs ...").
* **Turned off is not broken**: the hosted version answers 403 for these routes (the Task Conductor is off there). A 403 on **either** list hides the whole card and says nothing about plans or runs anywhere (it is one switch on the server).

### The rules (in `lib/dashboard.ts`, tested without a browser)

| Rule | Why |
|---|---|
| A plan is **ready** only when every blocking question is answered **and** every assumption is decided (the server's own approval rule). A plan with no counts (stored before those fields existed) is neither waiting nor ready: nothing is said. | Never tell a person a plan can be approved when the server would refuse. |
| A run paused at a **budget** reads differently from one paused with a **question**. | They ask for different things: a decision about a limit, an answer. |
| An **approved** plan, a run that is **working**, one the person **stopped** and one that **finished** are not items. | Working is progress, stopped is the person's own act, approved waits for nothing. A finished run is not an item because the list cannot say whether its change was read: the item could never go away. |
| A task's words are shown as **plain text**, cut at 60 characters (counted in code points since slice CJ, so a cut never leaves half of an emoji; a combined emoji such as a flag or a family can still be cut between its parts); a missing or blank task is "(untitled)". | Text from a request is never markup. |
| One failed list does not hide the other. | Every part loads on its own. |

### Checked

**Tests (2026-12-17).** Web: **31 new unit tests** in `lib/dashboard.test.ts` (52 in the file; every item and row, the counts, the wording, the 403, one list failing, plans with no counts, very long words and markup in a task, an empty task) and **1,114 unit tests** in all with a clean typecheck. The first commit message says 23: that was the count of tests that failed at the red step, not of tests written.
Browser: the real-Edge suite is **221 of 221** (216 before, five new steps): the card counts the plans and runs as the real API lists them and shows five rows; a faked list (`page.route`) of seven items shows the waiting, ready, paused and failed ones on the attention list with the right words and links and leaves the approved plan, the finished run and the stopped run off it, with the card counting seven and listing five;
a 500 on the run list is said in the card and the page's note and never becomes "nothing needs you"; a 403 on both lists leaves no card and no complaint; a plan whose title starts with a 55-character file path does not make the phone-width page scroll sideways. On the old page the first four steps fail (216 passed, 4 failed), and five deliberate breaks of the new page were each caught by the step meant for them.
**Eight deliberate breaks of the logic, all caught** by the unit tests.
**All gates passed in one run with `--live` on `c249d90`** (exit 0): web 1,114, backend 9,736 passed / 48 skipped, browser 221 of 221, Linux git 9,655 passed / 129 skipped, live 63 passed. Not run: `npm run e2e:phone` (the hosted sign-in; the hosted version is out of scope) and any browser but Edge.
**Not verified:** the Dashboard with hundreds of plans and runs, the Dashboard on a real hosted server (only a faked 403 was seen), and a screen reader. (A plan title that is mostly emoji was listed here until slice CJ counted characters instead of UTF-16 units.)
The browser suite also found a **real layout fault**: with the card in place the phone-width page scrolled 43px sideways (a one-column grid grows to the widest line that cannot wrap, here a plan's title). It is fixed with `grid-cols-1`, and each row now has two lines because a three-column desktop gave one-line titles only three letters. The phone-width step used to measure the page while "Needs attention" still said *Loading*; it now waits for the page to settle. **The independent review found a second one**: the attention list's titles could not break inside a word, so a plan whose words start with a file path pushed the phone page 111px sideways (confirmed by a step that failed first, then fixed with `break-words`; a first version of that step measured before the page had finished loading and passed on the broken page: a test that can pass because it looked too early proves nothing).

### Limits (said plainly)

* **It sees plans and runs, not what was done to a folder.** A change applied to your folder and not kept or undone is not an item: the run list does not carry that state, and getting it would need one more call per run.
* **There is no link to one plan**, only to the Task Plan page, which opens a plan from its own list; the Dashboard names the plan by its first words (60 characters), so two plans that start alike look alike.
* **An item is as old as the run's last change**: a run left paused for a week still shows.
* **The newest 50 runs only** (the server's list is capped, newest by when the run was made). Plans: every kept plan is on the list (a person at the limit is told to delete some).
* **A finished run is only in the card**, never on the attention list (see the rules): a finished run whose change you have not read is not flagged.

## The small clean-up after slice CI (slice CJ)

No new feature: the loose ends that slice CI's independent review and the third walk left, closed without a decision from the owner. Design: [superpowers/specs/2026-12-17-cleanup-cj-design.md](superpowers/specs/2026-12-17-cleanup-cj-design.md), plan: [superpowers/plans/2026-12-17-cleanup-slice-cj.md](superpowers/plans/2026-12-17-cleanup-slice-cj.md).

What changed on the Dashboard (all in `lib/dashboard.ts`, tested without a browser, plus one prop on the page):

* **Plans and runs are ordered by the real time** (`Date.parse`), not by comparing the text of the time: a plan's `...00.500+00:00` and a run's `...00.000000+01:00` are the same kind of thing spelled differently, and text order put them wrong. A row whose time is missing, empty or not a date is listed **last**, and the rows before it keep their order (equal times keep their order too).
* **One odd row cannot blank the page.** A run status the page does not know is shown by its own word with a neutral tone (and is not an item); a paused run with no text says "Open Task Plan to answer it."; a failed run with no error, or one that is only spaces, says "Open Task Plan to see why."; a plan or run with no words is "(untitled)".
* **Two sentences are exact.** "Ready for your approval" now says what the server's rule needs: *every blocking question is answered and every assumption decided*. A failed run's detail always has exactly one full stop before "You can try again." (an error ending in a digit or a bracket gets one; one that already ends in `. ! ? …` does not get a second).
* **A cut never leaves half of an emoji.** The 60-character title cut and the 200-character detail cut count code points, so a title of emoji is never ended with half of one (a combined emoji such as a flag or a family is several code points and can still be cut between them). A row link carries its **label as a hover title**, because the card cuts a long title by width; the label is already cut at 60 characters, so a longer task still ends with "…" on hover.
* **"What was looked at" is a tested function** (`lookedAt`), not code inside the page: it names the lists that were really read, in a fixed order.

Two browser steps became stricter, none was added (still 221): the five rows are now **read in order** (newest first), and the "task runs could not be read" step gives the page no other problem (no builds, one approved plan), so the alert that names the failure is the only thing it can be looking at; it also makes the run list readable but empty and checks that the sentence under "Nothing needs you right now." names *1 kept plan, 0 task runs*.

**Checked (2026-12-18).** Web: **8 new unit tests** (60 in `lib/dashboard.test.ts`, **1,122** in all) and a clean typecheck. Browser, the real-Edge suite: on the old page with the new checks, 220 passed and **1 failed** (the missing hover title); on the new page **221 of 221**. **Four deliberate breaks, all caught**: the hover title removed (the row step), the page's problems list without the Task Conductor's (the stricter 500 step, which waits for the alert and times out), `lookedAt` ignoring the plans (its unit test; the browser suite alone did not catch this one), and the page no longer handing `lookedAt` the plans and runs (caught by nothing at first: the sentence check above was added because of it, and now catches it with the sentence the page actually said). **The independent review** found no Critical problem and one Important one: the stricter "cannot be read" step still depended on the machine (with no sandbox the sentence "Nothing needs you right now." never appears, and with any other item on the card the "not nothing" check passed whatever the page did). A run that pretended there was no sandbox showed the step failing (219 passed, 2 failed: the step, and the "no console errors" step that follows it); the step now also answers the sandbox, the model and the library checks as "fine" and asserts the card holds no item besides the problem, and it passes on that same pretend machine. The review's smaller findings are the docs wording above and the "not done" list. A failing step can also make the next step ("no console errors") fail, because the deliberate 500 is only taken out of the list after the first step ends: noise in a failure report, never a wrong pass.

**All gates passed in one run with `--live` on `03a5b95`** (exit 0, 43 minutes): web typecheck, web 1,122, backend 9,741 passed / 48 skipped, browser 221 of 221, Linux git 9,660 passed / 129 skipped, live 63 passed. Not run: `npm run e2e:phone` (the hosted sign-in; the hosted version is out of scope) and any browser but Edge.

**Still not verified or not done:** the hosted version briefly says "Loading" before a 403 hides the card (the hosted version is out of scope); a row's "1 min ago" shows its full time only on **hover**, which a keyboard cannot reach; a combined emoji can still be cut between its parts, and a task longer than 60 characters shows only its first 60 on hover; an error that ends with a quote or bracket after its full stop, or with `:` or `,`, gets an odd ending before "You can try again."; and **"the model and the sandbox" is named in the "Nothing needs you right now" sentence even while their answer is still loading or when it failed** (neither is in the page's list of problems; this was so before slice CJ, and the sentence's other words are only about what was read).
