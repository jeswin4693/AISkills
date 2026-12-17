# Slice CJ: the small clean-up after slice CI (design)

Date 2026-12-17. The owner asked for it ("Do the small clean-up slice first", then "Yes, go ahead with that design") after the question "what is still pending to make it 100%?". Same kind of slice as CG: no new feature, only loose ends that are known.

## Why

Slice CI's independent review and the third walk left a short list of known loose ends. None blocks "complete" (a fresh setup works, the journeys were walked, all gates are green, the docs are true), but each is a small way the app is rougher than it needs to be. This slice closes every one that can be closed without the owner's chat box or a decision.

## Goals

1. **`graph stats` names the unresolved relative imports.** The third walk saw "1 unresolved relative import" in the whole repository and could not find the file. It is `frontend/src/app/layout.tsx` importing `./globals.css` (a stylesheet: the graph only knows code files). Stats shows up to three (file and import) and `docs/graph.md` says what can be in the count.
2. **The Dashboard's "what was looked at" sentence is a tested function** (`lib/dashboard.ts`), not code inside a component.
3. **Plans and runs are ordered by real time** (`Date.parse`), not by comparing text (plans have milliseconds, runs microseconds); a missing or unreadable time sorts last.
4. **One odd row cannot blank the Dashboard**: an unknown run status, a missing pause text, a missing error or a missing task shows what it can and never throws.
5. **Wording**: "Ready for your approval" also says every assumption is decided; a failed run's detail always has a full stop before "You can try again."
6. **Titles**: a title cut at 60 characters never splits an emoji (count code points, not UTF-16 units); a truncated row shows its whole title on hover (`title` attribute).
7. **Two browser checks get stricter**: the "task runs could not be read" step looks at the alert that names it and is no longer vacuous (it fakes an empty attention list, so "Nothing needs you right now." would be said by a page that hid the problem); and the order of the five rows (newest first) is asserted in the browser, not only in unit tests.
8. **The roadmap's stale "Next" sentence** (it still says development goes on with the limits audit, which is finished) is corrected.

## Non-goals and anti-goals

- **No change to what the graph counts as unresolved.** `./globals.css` exists on disk but is not a code file, so "match no file" is not exact for it; changing the rule touches the graph's core and thousands of tests for one stylesheet. The doc says it instead.
- Not the hosted version's "Loading" flash before a 403 hides the card (the hosted version is out of scope).
- Not the two VS Code cases of slice CH (text selected; no file open): they need the owner's real chat box. They stay a manual check on the owner's side.
- Not a new feature. **Anti-goal:** a fix that makes a test pass without a test that failed first.

## Constraints

Web: pure functions in `lib/dashboard.ts` and `lib/*.ts`, tested without a browser; the browser suite on side ports; the rules in CLAUDE.md (the graph is deterministic, no AI in `graph/`; tests offline; no new library).

## Approaches

One real choice: the unresolved stylesheet. **(a) name it and document it** (chosen: small, honest, nothing that counted before changes); (b) stop counting files that exist but are not code (more exact, but it changes `graph stats`, the per-file note and the language rules, for a case that is harmless); (c) leave it alone (the walk already lost time on it). Everything else has one sensible way.

## Left to the builder

The exact words of the new notes; where the hover title goes; how many examples stats shows (three).
