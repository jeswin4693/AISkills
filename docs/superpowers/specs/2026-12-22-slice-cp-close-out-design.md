# Slice CP close-out: review, fix the held list, one full gate run (design)

Date: 2026-12-22. Owner's words: "Start to work on next phase of working", then "Yes, go with that" to the design below.
Local use only; no deployment. This work changes no model prompt and adds no library. Size: **a small change** (a list of
known items, no new feature), so this is the short design.

## Why

Slice CP was pushed in part on 2026-12-21 (e2a5ffb, `main == origin/main`). It has had **no independent review** and **no full
`gates.py --live` run**, which every earlier slice had. The list of what is held is in
[the CP status page](../plans/2026-12-21-slice-cp-status.md). This phase closes the slice honestly, so the project can be called
"complete for local use" with evidence instead of a promise.

## Goals

1. A **fresh reviewer**, given the code and not my conclusions, reads the combined CP change.
2. Every held item the owner approved is done, **test first**, then broken on purpose to prove the test catches it:
   - **A3**: the Linux gate prints its skip reasons (`-rs` in `scripts/linux-tests.ps1`), and one Linux run teaches the reasons for
     its 130 skips, which then go on the allow-list in `scripts/gates_skips.py`.
   - **B**: the Settings page prints "one tiny question passing does not prove a real-size job will" (the note `models --test`
     already prints); the two doc sentences and the guard test that wait for it are updated in the same change.
   - **C**: bold in `ui.md` and `try-it-yourself.md` means only text on the screen (the strict `xfail` marker is then removed);
     the 3 old roadmap phrases ("details in the next column", "see the next column", "(see the end of this row)") point to the
     right place; the git-version mismatch is settled in every place (see Decisions).
   - **D**: the checks not finished: the listed guards and widened tests are broken on purpose; the Linux branch of the lock
     (`fcntl`) runs in the Linux gate.
   - **Two small E items**: the hint for a bad *backup* model names `LLM_FALLBACKS` (it says `LLM_MODEL`), and the provider's own
     reason is kept for the owner (see Decisions).
3. **One** full `python scripts\gates.py --live` run on the final commit, in a fresh clone, with the PC kept awake.
4. The real numbers go into the README, the roadmap, the CP page and `docs/run-every-gate.md`. Then logical commits, push,
   and a fetch to confirm.

## Non-goals and anti-goals

- The rest of E stays "not started" on the roadmap, in words: a sixth walk with a real Agent Builder run, about 20 messages that
  still show Python type names, a log file, `--version`, "install into a folder" on a network path, port 3000 trust, pruning the
  28 MB `graphs\` cache, the Ctrl+C hang, the symlink read in `conductor/rules.py`, the grammar download on first use, the
  half-broken API docs page. They are features or investigations, not close-out.
- **Failure even if it technically works:** a number in a doc that no run measured; a skip reason added to the allow-list
  without reading why the test skipped; a guard test weakened to get green; a second full run caused by fixing things one at a
  time.

## Constraints

- The rules of `CLAUDE.md` apply as written. In particular: tests are offline; a person never sees provider text, an
  organization id or a billing link; a check is "passed" only if it ran.
- The owner's rule of 2026-12-21: **any failure means fix everything pending first, then one complete gate run**. No full run
  after each single change.
- A full `--live` run takes about 52 minutes (51:39 on 2ab1cfe) and Modern Standby froze earlier runs, so the PC is kept awake and
  a Monitor watches the run.

## Approaches considered

- **A. Review first, then fix everything in one batch, then one full run (chosen).** Costs one 52-minute run. The review
  findings and the held list are fixed together, so the run tests the final commit.
- **B. Fix the held list first, review later.** Rejected: a review after the fix finds more, and then a second full run is
  needed (about 52 minutes more).
- **C. Also do all of E.** Rejected by the owner's choice: it is mostly new features and a real-model walk, which is a new
  slice, not a close-out.

## Decisions

Owner's (said or approved): scope is A to D plus two small E items; order is review, batch, one run.

Mine, with what each costs if wrong:

- **The git version for `GIT_NO_LAZY_FETCH` is 2.45 everywhere.** The tests (`needs_lazy_fetch_switch`, 2.45), `commit.py`,
  the README and `docs/linux-tests.md` already say 2.45; three places say 2.44 for the *same* switch (`graph/gitenv.py` line
  102, `docs/guarded-git-reads.md` lines 45 and 72). I cannot run an older git here (this machine has 2.53, the Linux run
  2.47.3), so I do not claim 2.44 works. Cost if wrong: a doc says "needs 2.45" when 2.44 would do; that is the safe side.
  The other versions in those sentences (`safe.bareRepository` 2.38, the filter question 2.28) are different switches and stay.
- **The provider's own reason goes to the owner only**, redacted and cut short, in the place errors are already recorded, never
  in text a person sees. If no such place exists without a new log file, the smallest honest answer is to show it in
  `models --test` (the owner's CLI) and say so. Cost if wrong: a reason is missing from one place; no key, id or link can leak.
- **Skip reasons are read, not copied.** A reason joins the allow-list only after I have read the test that skips with it.
- **The review is independent in fact:** a fresh agent gets the diff `a082439..HEAD` and the rules in `CLAUDE.md`, with no
  summary of what I think is right.

## What is left to the builder

The exact files and test names, the order of the batch, and which D breaks go in which test file. These go in the plan
(`superpowers:writing-plans`), which is the next step.
