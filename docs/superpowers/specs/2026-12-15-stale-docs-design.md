# Slice CA: stale docs and the false statements the product prints (design)

Date: 2026-12-15. Audit item 10 ([the audit](../plans/2026-12-14-limits-audit.md)); "Start to work on next" (owner, 2026-12-15).

## Why

A document that says "not built" about something that is built, or "N migrations" with the wrong N, sends the owner (and the next session, which reads the docs first) the wrong way. The audit
found about 20 such places. Its agents only READ the docs; none ran anything. So this slice checks every claim against the code (or a probe that runs it) BEFORE a word is changed, and
changes only what is shown to be wrong.

## What the check found that the audit did not say

- **The product prints a false statement in three places, not one.** A copy made from a GitHub link keeps `CLAUDE.md` and `AGENTS.md` from the top of the repository (`guide/docs.py::TOP_NAMES`,
  kept by `builder/github.py::extract_sources`, up to 200,000 bytes each), and `plan` reads their rules from the copy. A probe (an archive built in memory with both files) gave 3 rules read.
  Only `.claude/CLAUDE.md` is left out. Yet `builder/plans.py::GITHUB_COPY_NOTE`, `cli.py` (`plan`'s `extra=` note) and the Task Plan page (`frontend/src/lib/plan.ts::sentSummary`) all say the
  rule files "are not downloaded" / "no rule lines are sent". The page's sentence is about **what leaves this computer for a model**, and it says less than what is sent (the rule lines go to
  `rules.select_rules`). Graded by effect: Important, a wrong statement about what is sent, not only a stale doc. Two tests pin the wording (so they passed) and none pins the truth.
- **Not stale, left alone:** `how-it-works.md:128` (the guide really does not use the function-level graph) and `repository-page.md:88` (cite and refresh from a page are still not built; only
  recheck is). **Not confirmed, left alone:** `agent-builder.md:61` ("nothing has run the agent builder against a live model"): the owner's library holds a built agent, `sec-pr-reviewer`
  (2026-11-20), but nothing records which model wrote it, so there is no evidence either way.
- **Two of the audit's "open risks" were closed long ago** (`github-link.md:101`: a copy in use is never pruned and git never looks above the data folder, both slice AK).

## Goals

1. The three false statements say what is true, test-first, and a test now serves a real archive that holds a `CLAUDE.md` so the truth is pinned, not the wording.
2. Every stale statement the audit named, and every one a phrase search of the docs, README and roadmap found and a check confirmed, says what is true now.
3. A stale statement in an old roadmap row is not rewritten (a row records what was true when its slice shipped). It gets a short pointer to the slice that built it.
4. Two checks that keep the worst kinds from coming back (a test): every database table is described in `database.md`, and no document holds an unfilled template placeholder.

## Non-goals and anti-goals

- No feature is built. No row is rewritten to look as if it was never wrong.
- No claim is changed that was not checked. Where a check gives no answer (the agent builder), the doc stays and this record says so.
- Not a full read of every doc (about 950 statements): the sweep is by phrase ("not built", "next slice", "not yet", "later step", ...) plus the numbers a doc states about the code, so it can
  miss a stale statement that uses other words. The record says so.

## Approaches considered

- **A. Fix only the audit's named list, docs only.** Cheapest, but it would keep the false "no rule lines are sent" and trust the audit's unchecked claims (two were wrong).
- **B. Check first, fix what is false (code and docs), sweep by phrase, add two small guards.** Chosen (my call, the owner said "work as per the best approach" for the slice before).
- **C. B plus agents reading every doc.** About 950 statements again, mostly repeats; the reports would still need checking. Not worth it for an S-sized item.

## Design

- One sentence, one place: the rules-file note lives in `builder/plans.py` (built from `github.MAX_DOC_FILE`, so the size never goes stale) and the command imports it.
  Wording: a GitHub copy holds `CLAUDE.md` and `AGENTS.md` from the top of the repository, but not `.claude/CLAUDE.md` and not a file over 200,000 bytes, so rules that live only there are not read.
- The page's "sent to the model" sentence for a link says the lines of the `CLAUDE.md` / `AGENTS.md` at the top of the repository are sent, and that a copy has no `.claude/CLAUDE.md`.
- `database.md` describes all 12 tables (the 7 missing ones read from `db/models.py`, `user_models.py`, `users.py`) and states no count of migrations or tables.
- The guard tests read `docs/` (read-only, safe in parallel, no fixed port or place outside the repo).

## What is left to the builder

- The exact words of each corrected sentence (short, plain, true; no claim beyond what was checked).
- Which old rows get a pointer: the ones a check shows were built later.
