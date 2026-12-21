# Evaluate: do a skill's test cases pass, and does the skill help?

Until this step the builder checked that a skill was *consistent*. Nobody had measured whether a model that has the skill
does the job better than a model that does not. `skillforge eval` does that for skills that are only text.

```
 each test case:  a message (run_input)  +  checks that code can run (assertions)
                        |
        +---------------+----------------+
        v                                v
 model WITH the skill            model WITHOUT the skill      <- same message, no tools
        |                                |
        v                                v
   code grades the reply by the checks (no model judges anything)
        |
        v
 "The skill helped: passed 6 of 6 with it, 2 of 6 without it"
```

## Run it

```powershell
cd backend
python -m skillforge eval generated-skills\my-skill                    # a skill folder
python -m skillforge eval --library my-skill [--version 2]             # a skill in the library
python -m skillforge eval generated-skills\my-skill --runs 3           # repeat each test: models vary
python -m skillforge eval generated-skills\my-skill --no-baseline      # only with the skill: half the model calls
python -m skillforge eval generated-skills\my-skill --json
python -m skillforge build "..." --eval [--eval-runs 3]                # build, then test it, in one go
```

It needs a model key in `.env` and makes **2 model calls per test case per run** (3 tests, 1 run: 6 calls). Exit code 0
when the skill passed every test, 1 when it failed one, 2 when nothing could be run.

## What is sent to the model

For each test, one request: the skill's own `SKILL.md` as instructions and the test's message (`<request>`), and the same
message with no skill. Nothing from your repository or your machine is sent: only the skill and the messages that were
written with it. The model has no tools. The text of a message or a skill cannot close its own tag to break out of it.

## The checks (code judges, not a model)

| Check | Passes when the reply... |
|---|---|
| `contains`, `not_contains`, `starts_with` | has, lacks or begins with some text (case ignored) |
| `regex` | matches a short pattern (see the limits below) |
| `max_chars`, `max_lines` | is at most that long (blank lines are not counted) |
| `first_line_max_chars` | has a first line (a title) of at most that many characters |

A test passes only when **all** its checks pass. No check asks a model whether a reply is good, because a model used as
a judge can be talked into anything by the text it is judging. The cost: only what those seven can say is checked. Tone,
correctness of facts and "is this a good summary" are not.

A pattern written by a person or a model and run on text written by a model could hang the program (`(a+)+$`, or `(a|aa)+$`, on a
long run of `a`). Python's `re` has no time limit and holds the interpreter while it runs, so a pattern is refused up front when it is
longer than 80 characters or when a repeat contains another repeat or a choice between alternatives (read from the parsed pattern), and
**every accepted pattern runs in a child process that is killed after 1.5 seconds**, because no rule about a pattern's text can see every
slow one. Only the first 20,000 characters of a reply are searched. A refused or stopped check counts as failed and says why; a check that
could not be judged never passes.

### A reply that says nothing (slice BY)

- **An empty reply fails every check.** A reply that is empty, or only spaces, tabs, blank lines or a no-break space, fails each of the seven
  checks with "the reply is empty, so nothing was checked". Before this, a model that answered with nothing (an outage, a blocked answer)
  passed `not_contains`, `max_chars`, `max_lines`, `first_line_max_chars` and any pattern that can match nothing, so it could be counted as a
  good answer. A zero-width character is not "empty" (see the limits).
- **A weak test.** Code can tell a test that needs nothing from the reply: every one of its checks is a "must not" kind (`not_contains`,
  `max_chars`, `max_lines`, `first_line_max_chars`) or a pattern that an empty reply passes: its shortest match is zero characters (`.*`, `x?`,
  `fix|`, `x{0,3}`) and it does not demand text some other way. A zero-width pattern that still demands text is **not** weak: a positive
  look-around whose own pattern must see a character (`(?=.*fix)`, `(?<=fix)`, `^(?=.*a)(?=.*b)`, the usual way to write "must contain both") or a
  word boundary (`\b`). A negative look-around (`^(?!.*TODO)`), an anchor, an optional part, and a choice with an alternative that needs
  nothing are weak. `contains` and `starts_with` always need something. A check that cannot be read counts as needing something: code
  never calls a test weak without evidence. This is read from the parsed pattern (`needs_content` and `_demands_text` in `evaluate/grade.py`);
  the pattern is never run for this.
- **What a weak test costs.** It still runs, and it can still catch a format break (a title that is too long). But it **does not count toward
  the 3 cases a verdict needs** (`MIN_CASES`): with fewer than 3 strong cases the outcome is `too_few`, whatever the weak ones scored. The
  report, the command line and the Testing Lab name how many cases are weak, in words. This is the same rule for the check, the lab and the
  command line: one place (`EvalReport.outcome`) decides.

## How the builder uses it

The design step now writes, for every test, the **exact message** a person would send (`run_input`) and 1 to 3 checks
taken from the person's acceptance criteria and rules. Checks are validated: a malformed one is a structural failure and
is repaired. A text-only skill whose tests have no message or no check gets a quality warning. The design prompt also tells the
model that every test needs at least one check that requires something in the reply.

Two more rows in the quality report (text-only skills, slice BY), both **warnings, never failures**, because the tests are written by a model:

- **"every test asks for something the reply must contain"**: warns and names the weak tests; passes with the number of tests when none is weak.
- **"the worked example passes its own test's checks"**: the first positive test's `expected_result` is graded as if it were the reply,
  with that test's own checks. An agent copies the example in SKILL.md, so an example that breaks its own test teaches the agent to fail it.
  It says "not run" when that test has no message or no check, or a check cannot be run, and gives no row when there is no positive test.
  It grades the **example against the checks** (does the text of the example satisfy them?); it does not show the skill produces it.

With `build --eval`, after the design: the tests are run with and without the skill. If the skill fails some of its own
tests, the model is shown the real message, the real reply and the failed check, and gets **one** repair; the new design
is kept only if it passed more tests and failed no more structural checks. The report then has rows for both runs and the
verdict. A failing test is a **warning, never a failure**: the tests are written by a model too, so a failing case may be a
bad test as easily as a bad skill. Nothing here makes a skill a draft. If the model cannot be reached during testing, the
finished skill is kept and the row says "not run".

## What it tells you

- **The skill helped**: it passed more tests than the model did without it. The tests it fixed are where it earns its tokens.
- **The model passed every test without the skill too**: on these tests the skill adds nothing for the tokens it costs
  each time it is used. A useful thing to learn before you ship it.
- **No difference** / **made it worse**: said plainly.
- **Too few cases** (fewer than 3 runnable that ask for something from the reply; weak ones are left out of that count): it says so instead of claiming a result.
- Per case, so you can see *which* tests the skill is for and which the model already does.

## Real result (2026-11-19, Gemini, the commit-message job)

`build --eval` on "a skill that writes a clear git commit message from a short description of what changed", with the person's
rules "title at most 50 characters, starting with a verb", "only use what was described" and "ask if no description is given":

| Test | With the skill | Without it |
|---|---|---|
| a bug fix described in one sentence | passed 2 of 2 | failed 2 of 2: titles of 52 and 54 characters (`fix: prevent crash when ...`) |
| "write a commit message for me" (no description) | passed 2 of 2 | passed 2 of 2: it asks anyway |
| a long description of a big refactor | passed 2 of 2 | failed 2 of 2: titles of 71 and 74 characters |

Verdict: *the skill helped, 6 of 6 against 2 of 6*, and the reason is visible: without the skill the model writes
conventional-commit titles that break the person's own 50-character rule. The "ask for a description" case passes without
the skill, so the skill adds nothing there. The first run of the same build said 0 of 3 without the skill and this run
2 of 6, so **single runs are noisy**: use `--runs 3` before believing a small gap.

## Limits (read these)

- **Text-only skills only.** A skill that asks for `read_files`, `run_commands` or `network`, or that has scripts, is reported
  "not run": a model with no tools cannot stand in for an agent that has them. That is most skills about code.
- **The tests are written by the same model that wrote the skill**, from your acceptance criteria. A skill can pass weak tests.
  Read `tests/cases.json`.
- **One model, a small sample.** It uses the model in your `.env` (a small free one by default), 3 tests, 1 run unless you
  ask for more. A model that is stronger than the one that wrote the skill, or a real agent, may behave differently.
- **It measures what the seven checks can express.** Format, length and required or forbidden words. Not facts, not tone.
- **It is not a Claude Code run.** The test that matters most is still installing the skill and using it for real.
- Skills saved before this step have no messages or checks: they are reported "not run", and a rebuild gives them tests.
- **Slice BY limits.**
  - A reply of only zero-width characters (U+200B and the like) is **not** treated as empty: Python does not count them as spaces, and a
    skill's own text may use them on purpose. A reply that is only those still passes the "must not" checks. A test pins this so it is a
    decision, not a gap nobody saw.
  - Where the parsed pattern cannot show that an empty reply passes it (`\B` is the example), code says the check needs text, so a test is
    called weak only when code is sure. (The first version of this slice called a lookahead alone weak; the final review found that false
    for `(?=.*fix)`, `(?<=fix)` and `\b`, and it was fixed.)
  - **The case editor does not warn about a weak case (not needed for daily use).** The Testing Lab marks it in the list of what would run (before a model is asked)
    and in the result, and the design step warns, but a person editing cases by hand sees nothing until they look at the Lab or run it.
  - **A run of one is not relabelled.** A verdict from `--runs 1` is still worded as before; only the behaviour scan says "ran once" (see [canary-scan.md](canary-scan.md)).
  - The example check grades the text of the example, so a skill whose example is a placeholder ("e") fails it on purpose: that is the finding.
- The Builder page in the browser cannot ask for `--eval` (the command line and the Testing Lab can: not needed on that page). **The Testing Lab page runs a saved skill's tests in the browser** (slice AD, [testing-lab.md](testing-lab.md)): it shows what would run and what it costs before asking, keeps the result, and says when a newer version exists.
