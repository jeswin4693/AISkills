# The audit of documented limits (2026-12-14)

The second end-to-end walk ([record](2026-12-14-second-walk.md)) ended with "next: a fresh audit of the documented limits, ranked".
This is that audit. The owner asked for it on 2026-12-14 ("start the audit") and then asked for the record to be saved and for the first item to be built.

## How it was done

- Six read-only agents read the **limits sections** of the docs (and grepped the rest), one area each: Understand and Suggest; Build, safety and library;
  engine, API, UI and environment; Task Conductor planning; Task Conductor run, check, apply and commit; the roadmap's own "Not built / Not verified" sentences.
- Every agent used the same scale. **Reach**: daily, sometimes, rare, never-locally. **Harm**: silent-wrong (worst), blocked-with-message, cosmetic, none-yet.
  **Still true?** (a later slice may have closed it; each agent had to check). **Size**: S (hours), M (about a day), L (days). **Honesty**: does a doc or the UI claim more than the product does?
- **Scope** was the owner's: local use only. Limits that matter only on a host, for other people or on a phone were counted, not ranked. Deliberate safety refusals
  ("generated code never runs on the host", "a guess never counts as proof") were counted as by design. The dropped MCP builder and Ollama are never gaps.
- About 950 statements were read in total, with many repeats across docs. About 170 are real gaps before the repeats are removed. The roadmap alone had 260 statements:
  105 real gaps still true, 71 by design, 39 out of scope, 45 **stale** (said "not built", built later).
- The agents' full catalogues (one line per limit) were written to a scratchpad folder, which is not kept. This record keeps the ranking and the next tier.

## What was checked by hand (not only reported by an agent)

- `checks.py:119` refuses vitest 5 and later, and `frontend/package.json` pins vitest `5.1.1`: **true**.
- `conductor/rules.py:22` has `MAX_TEXT = 500`, the cut of a rule's text: **true** (the agent measured 4 of this repo's 28 rules longer than that).
- `graph/files.py` and `graph/history.py` start `git` themselves. They use the graph's own cleaned environment (`graph/gitenv.py`) but only one `-c` override, not the five
  that CLAUDE.md lists for `conductor/gitrun.py`: **true**; whether that can be abused was **not tested**.
- `docs/database.md:59` says "Two migrations exist now"; there are **18**: **true**.
- A built skill records `provider.name` and `provider.model` of the default profile (`build/pipeline.py:77`, `ai/service.py:116`): **true**; that the model that really answered after a
  fallback is not recorded elsewhere was **not checked to the end**.

Everything else rests on the agents' reading of code. Nothing was run live. Reach and size are the agents' estimates. Only item 3's rule cut was measured by an agent.

## The ranked list (the order is my judgement)

Order: silent wrong answers first, then how often the owner meets it, then how many agents found the same thing, then how small the fix is.

| # | Gap | Why it ranks here | Size |
|---|---|---|---|
| 1 | **TypeScript `@/` imports are not resolved when the graph root is above the web app** | The graph is silently wrong on this repo's own web app: 237 imports and 1,095 call edges, against 575 and 1,994 when the folder is read directly (measured by an agent). `resolve.py` tried only `src/` or the top of the folder read and never read `tsconfig.json`. | S for `@/`, M for the rest |
| 2 | **Hooks, approval and the suite were never tried in a real Claude Code session** | 5 of 6 agents list it. The owner works in the VS Code extension. No hook guard was probed against Monitor, Grep, Glob or MultiEdit. A guard that never fires fails silently. | S to M (a manual run) |
| 3 | **Silent cuts and wrong labels** | Rule text cut at 500 characters; a built skill records the default model, not the one that answered after a fallback; files over 1 MB and git history beyond the newest 1,500 commits skipped with no note. | S each |
| 4 | **The quality checks can pass a bad skill** | No rule asks for a check of what a good reply contains, so a do-nothing reply passes; the worked example in SKILL.md is never run against its own test; a scan defaults to one run and one real miss showed only on a repeat. | S each |
| 5 | **The plan and the runner say more than they do** | The plan lists 9 "stops and asks" triggers, 5 have code. The in-app runner ignores the plan's phases and their approvals. "Enforcement comes with the hooks step" is stale. | S to relabel, L to build |
| 6 | **"Check the change" cannot check this repo itself** | vitest 5 refused (the frontend pins 5.1.1); a report over about 800 tests is cut (the frontend has 1,016); a 120 s test cap (the backend suite takes 6 to 17 minutes); `src` layouts and `dev-requirements.txt` are not read. | S, S, M |
| 7 | **W3 and W2** (unstable guess of the kind; questions the code already answered) | Each was found by 3 agents. | M each, a design change |
| 8 | **The graph starts git itself** | See the hand check above. Either route it through `gitrun.py` or write the exception into the rule. A decision for the owner. | S |
| 9 | **No single "run every gate" command or CI** | The browser suite stayed red for several slices (W4, W5). | S |
| 10 | **Stale docs** | About 20 roadmap rows, `database.md` (2 migrations vs 18, 5 of 12 tables), `ui.md`, `api.md:152,155`, `README.md` (Node 22 vs 24; an MCP builder that was dropped), `trace-page.md:121` (unfilled `{N['be_win']}`), `github-link.md:101`, `how-it-works.md:128`, `differentiators.md:99`, `check-loop.md`, `agent-builder.md:61` (says no live agent run; a live-built agent exists), `suggest.md:22` (provider claims). The product also prints a false note about rules files in GitHub-link plans (`builder/plans.py:23`). | S, rides along with any slice |

## The next tier (not ranked)

- File names with `[ ]` (this repo has `frontend/src/app/library/[name]`) can never be allowed in a plan (`suite.py:96`).
- The Dashboard does not show Task Conductor items (plans waiting for approval, runs waiting for Apply).
- The runner has no delete, rename or move action; at most 30 steps against up to 20 files per run; a stopped run cannot be continued.
- A running build, suggestion run, Lab run or scan cannot be cancelled (task runs and checks can).
- The Builder cannot edit a requirement, so a wrong reading means starting over.
- `graph impact`, `path`, `duplicates` and `symbols` exist only on the command line.
- The Groq backup model fails on the canary prompt, so a scan stops when Gemini is overloaded.
- Receivers of unknown type are not resolved (on `backend/`, 1,872 guesses and 1,209 ambiguous against 25,814 resolved call sites).
- A guide from "How it works" is not saved; the agent builder, the scripts checkbox and the behaviour scan page were never run with a real model or sandbox in a browser.
- The model asked check inside a run cannot be stopped.
- A copy is refused over 5,000 files or 50 MB.
- Compile checks use Python 3.13 and Node 22 only (a project on newer syntax gets a false red).

## Bigger bets (the owner decides)

- The Testing Lab, `eval` and scripts cannot run a skill that uses tools, which is most skills about code (3 agents).
- The tier benchmark (A4): which model for which kind of work is still a guess.
- The risk diff and the static checks were never measured on real third-party skills.
- AL (Business Central) is only a `basic` language: no calls, no impact.

## Not ranked on purpose

- Deployment, a real Google sign-in, other people, a phone (out of scope since 2026-12-08).
- The real `.env` sits in the OneDrive-synced folder. Keeping keys in `.env` is a settled decision; this is only a fact about where the folder lives.

## Status

| # | Status |
|---|---|
| 1 | **Built: slice BW** (commit `3a663b7`, [graph.md](../../graph.md), "TypeScript path aliases"). The audit's "before" numbers were reproduced first (237 import edges and 1,095 resolved call edges from `src/` with the repository root as the root and `frontend/src` as the focus). After: 575 and 1,774, the same as reading `frontend/` directly. 25 new tests, 15 deliberate breaks of the code all caught; the whole backend suite 9,078 passed, 42 skipped, 0 failed. Not read, and said so: `extends`, `tsconfig.app.json` and `references`, bundler-only aliases. **Independent review (2026-12-14, a fresh reader, 158k tokens):** the core holds (AISkills root 2,310 to 2,648 import edges, 0 lost and 0 changed; RIA unchanged; the compiler's own rules agreed on about 1,900 resolvable random configs; 17 of 20 mutants caught, the 3 survivors are an unobservable one and two equivalent ones). 4 real problems, all fixed test-first, then 8 more deliberate breaks, all caught: (1) the comment cleaner took 33 s for a 40 KB hostile file (a string or comment that is never closed made it start again at every quote), against its own comment's claim of linear time; (2) a config nested thousands deep raised `RecursionError`, which is not a `ValueError`, and stopped the whole graph; (3) `builder/graphcache.py` fingerprinted only source files, so an added or edited tsconfig left the function explorer on a stale graph, against the doc's "never stale"; (4) an entry that matched but found no file still fell through to the old `src/` guess, which could link to another project's file. Also fixed: backslashes in a target. **Stated in [graph.md](../../graph.md), not fixed:** a repository given by a GitHub link never gets its aliases (its unpacker keeps source and docs only; adding the config files is a change to a strict counted list, left as a follow-up), a config with only `baseUrl`, a jsconfig used beside a broken tsconfig, three small differences from the compiler, and a config with thousands of entries being slow. |
| 3 | **Built: slice BX** ([ai-engine.md](../../ai-engine.md), [graph.md](../../graph.md), [task-conductor.md](../../task-conductor.md)). Designed after reading the code, then built test-first in three parts: (1) `conductor/rules.py` cut a rule to 500 characters with no marker and dropped rules over 200 with no note; now a cut rule ends with a marker and the plan's notes name it (file and line) and count the dropped ones. (2) `build/pipeline.py`, `build/agent.py`, `guide/pipeline.py`, `suggest/pipeline.py` and `conductor/plan.py` recorded the model that was asked first (`ai/service.py`), not the one that answered; the service now remembers who answered, and each names it (a plan lists all of them). (3) `graph/files.py` skipped files over 1,000,000 bytes and `graph/history.py` stopped at the newest 1,500 commits and 4,000 pairs, all without a note; each now adds one, only when it really cut. 66 new tests, 37 deliberate breaks all caught (one boundary was missed first and got its own test), backend 9,159 passed, 42 skipped, 0 failed. A diagnostic caught one slip of mine while building: a new variable `found` in `graph/build.py` would have overwritten the one the config loop already used. Not fixed: the answer cache is keyed by the model asked first even when a backup wrote the answer; a skill names the model of the LAST answer before it was put together. **Independent review (2026-12-14, a fresh reader, 225k tokens, 97 tool calls): no serious problem.** Held on real runs: the history reader at exactly 1,499, 1,500 and 1,501 commits (0.05 s each), merge and empty commits, a subfolder (`--relative`), the file cap at exactly 1,000,000 bytes, in a git repository too, the rule caps across CLAUDE.md and AGENTS.md, escalation provenance, no cross-request mix of models (`env_provider()` builds a fresh service per job, a person's own key a fresh one from three entries), and no code anywhere (backend or frontend) that parses the changed `model` string. 29 of the 43 tests then in the slice failed on the old code; the other 14 are the "no false alarm" and "exactly at the limit" guards. **Found and fixed test-first, 12 more breaks all caught:** (1) a suggestion list makes two calls and named only the last model: its notes now say when more than one answered; (2) a cut rule was read back from its text, so a short rule ending with the mark's words was reported as cut: the flag is now kept beside the rule; (3) `splitlines` also splits on U+2028, U+0085 and a form feed, so the note's line was too far down: only `\n`, `\r\n` and `\r` count now; (4) "its functions and imports is missing"; (5) the docs said the mark is shown "wherever the text is shown" but the plan's markdown table cuts every rule to 220 characters: reworded; (6) a shallow clone gave no note: noticed by git's `shallow` file. **Six test gaps closed** (exactly six cut rules, the singular note, the git path with a tracked file in a skipped folder, shared counters of an escalated service, the type check on who answered). **Stated, not fixed:** with the answer cache on, the model named can be wrong in three ways ([ai-engine.md](../../ai-engine.md)); commits over 40 files are dropped from co-change with no note; a git call over 120 s reads as "No git history"; the shallow note is only given for the top folder of a repository. Not checked by the reviewer: the full suite, the front end, symbolic links, Linux git, real providers. |
| 4 | **Built: slice BY** ([evaluate.md](../../evaluate.md), [canary-scan.md](../../canary-scan.md), [testing-lab.md](../../testing-lab.md), [build.md](../../build.md); plan [2026-12-15-quality-checks-slice-by.md](2026-12-15-quality-checks-slice-by.md)). The three parts, test-first: (1) an empty or blank reply now fails every check, and a test whose checks all say only what a reply must not do (or can match nothing) is marked weak and does not count toward the 3 cases a verdict needs; (2) a text-only skill's quality report warns about a weak test and about a worked example that fails its own test's checks; (3) a clean behaviour scan of one run per task says it was one run (the default stays 1, the outcome code is unchanged, the owner chose this on 2026-12-15). |
| 5 | **Built: slice BZ** ([task-conductor.md](../../task-conductor.md#when-it-stops-and-asks); plan [2026-12-15-plan-says-what-code-does-slice-bz.md](2026-12-15-plan-says-what-code-does-slice-bz.md)). Relabelled, not built: a table in code says, for each of the plan's nine stop triggers, what code does in the in-app run and in a Claude Code suite (stops, partly, not checked, cannot happen), tied to the tests that show it; the in-app run's skipping of the phases is said under the phases table; the stale "Enforcement comes with the hooks step" is gone (also from the suite's `rules.md`, found by the review). The audit's count held: the in-app run stops for 4 of the 9, partly for 2, cannot do 1 and does not check 2; a Claude Code suite stops for 1, partly for 2 (only with the hook, once the task folder exists) and does not check 6. **Not built (the "L to build", the owner decides):** the runner walking the phases and their approvals, a check of any rule, a stop for a destructive action or a new dependency in a suite. Independent review: 0 Critical, 8 Important, all fixed (one was a regression of mine: the table pushed a tier 3 plan over the 24,000 characters the run shows its model). **Next: slice CA**, then CB, CC in the order of the list above. |
