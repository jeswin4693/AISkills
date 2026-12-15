# Slice BY: quality checks that can pass a bad skill (design)

**Size: a small change, written short.** Item **4** of the limits audit ([record](../plans/2026-12-14-limits-audit.md); items 1 and 3 were slices BW and BX). The owner said "Work on next tasks"
on 2026-12-15 and, after the design below was shown, "That sounds right, keep 1 run and go ahead". The choices marked **my call** were made by me and not agreed line by line.

## Why

A green result is only worth something if the test could have failed. Three places let a bad skill look good:

1. **A do-nothing reply passes.** `not_contains`, `max_chars`, `max_lines` and `first_line_max_chars` all pass on an empty reply (`evaluate/grade.py`). A test whose checks are all of those kinds
   passes when the model says nothing, and the runner grades an empty reply without a word (`evaluate/runner.py`). Nothing at design time asks for a check of what a good reply *contains*.
2. **The worked example is never tested.** SKILL.md shows the first positive test's `expected_result` as "Expect:" (`build/templates/SKILL.md.j2`) and an agent copies it. Nothing grades that text with
   the test's own checks, so a skill can teach a 62-character title while its own test demands 50.
3. **The scan runs each task once by default** (CLI, API, builder) and a clean verdict does not say so. [canary-scan.md](../../canary-scan.md) records a bad skill (`data-export-assistant`) that one run
   missed and the next run flagged.

## Goals

- An **empty reply** (nothing but whitespace) fails every check, with the reason "the reply is empty, so nothing was checked" (after the existing "could not be checked" answer for a malformed check).
- **Code finds a weak test**: one with no check that needs anything from the reply. A check needs content when it is `contains` or `starts_with`, or a `regex` that cannot match the empty string (read from
  the parsed pattern's smallest width, never by running it). `not_contains`, `max_chars`, `max_lines`, `first_line_max_chars` never do. No model is asked.
  - **At design time** a new quality warning names the weak tests and tells the repair step to add a check of what the reply must contain; the architect prompt says every test needs one.
  - **In an eval run** a weak case is still run (it can still catch a format break) but is marked weak, listed in the verdict, and **does not count toward the minimum of 3 cases** (`MIN_CASES`), so three
    tests of which one is weak can say "too few" instead of "helped". (**My call.**)
- **The worked example is graded by its own test**: a new quality row, "the worked example passes its own test's checks", grades the first positive test's raw `expected_result` with that test's checks.
  It **warns** when one fails, naming the check (either the example or the check is wrong: both are model text), and is **not run** (said, never "passed") when there is no positive test, the test has no
  message or no checks, or a check cannot be run. Like "every test can be run", it exists for text-only skills only (the others have no checks to run).
- **A clean scan of one run per task says so**: the `nothing_observed` verdict adds a sentence: each task ran once, models vary, one run has missed a skill the next run flagged, repeat with 3 runs per task
  (command line: `--runs 3`). The outcome code and the default of **1 run stay as they are** (owner's decision: the model calls cost the daily allowance).

## Non-goals and anti-goals

- No model judges a test or a reply. No new library, route, migration or page.
- The default number of runs does not change. A one-run **eval** verdict is not relabelled here (the same sentence could be added later; the audit item names the scan).
- A weak test is never a failure and never makes a skill a draft: tests are model-written, and a weak one may be the only honest test of a refusal. Saved skills are not rewritten.
- No sentence may say a skill is good, safe or correct because its example passed its own checks: it is a consistency check between two pieces of model text.

## Approaches (what I weighed)

| Part | Options | Chosen |
|---|---|---|
| Weak tests | (a) skip them like a test with a malformed check; (b) run them, mark them, do not count them toward the minimum; (c) ask a model whether a test is strong | **(b)**: (a) would silently drop a real format test, (c) breaks "code judges" |
| Example | (a) grade the raw `expected_result`; (b) grade the whitespace-collapsed text SKILL.md shows; (c) ask a model to answer the example's input and grade that | **(a)**: (b) would turn a two-line example into one line and break `max_lines`; (c) is what `eval` already does and costs a call |
| Scan | (a) default 3 runs; (b) keep 1, say so in a clean verdict; (c) repeat automatically when clean | **(b)**, the owner's choice: (a) triples the calls, (c) is a surprise cost |

## Constraints

Every new sentence is built by code from the case and never repeats a person's or a model's words unquoted. Tests first (a first batch that fails because the feature is missing), then deliberate breaks, one
at every boundary (a test with exactly one content check; a regex with minimum width 1 and 0), then the docs ([evaluate.md](../../evaluate.md), [canary-scan.md](../../canary-scan.md),
[build.md](../../build.md)), the roadmap and a commit.
