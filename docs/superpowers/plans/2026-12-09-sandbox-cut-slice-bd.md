# Slice BD: say when the sandbox cut a tool's output (record)

Date: 2026-12-09. Doc: [check-the-change.md](../../check-the-change.md) (the Minor list). This finishes the fix that [slice BB task 5](2026-12-09-component-tests-slice-bb-task-5.md) left half done.

## What it is

When "Check the change" runs a project's tests in the sandbox, the sandbox keeps only the **first 200,000 bytes** of what the tests print (`sandbox/docker.py::_clip`, once for the output stream and once for the error stream). A test runner prints its summary and its list of failures at the **end**, so exactly the part a person wants can be the part that was thrown away. Our own `clean_output` then keeps the **last 4,000 characters** of what was kept, so the box showed "the end" of something that was not the real end, and said nothing.

Slice BB task 5 made the page say when its own 4,000-character trim happened. It could not say the sandbox's cut, because the check item did not carry that fact.

- `conductor/checks.py`: `CheckResult` has a new field `output_cut` (default `False`) and `as_dict` returns it. **It describes the output the item SHOWS**, never "some run was cut":
  - the **tests** item shows one run's output: the run after the change, or the run before when nothing could be compared (or the run after could not be made). It carries `truncated` of **that** run, never of the other one;
  - the **compiles** item shows only the complaints of files that failed to compile, so it is cut when any of those complaints was cut. A cut run of a file that compiled does not make another file's whole complaint look cut;
  - the **patch**, **same files** and **packages** items never show sandbox output (git's text or our own sentences), so they are never cut.
- `frontend/src/lib/types.ts`: `TaskCheckItem.output_cut?` is optional. A check saved before this slice has no such key, and the page then claims nothing new for it.
- `frontend/src/lib/taskCheck.ts`: `outputCutNote(output, limit, sandboxCut)`. With the flag the page says "The sandbox keeps only the first part of what a tool prints, and this tool printed more, so the last part of its output is missing here." and, when our own 4,000-character trim also happened, adds "Of the part that was kept, only the last 4,000 characters are shown." The old sentence ("Only the last 4,000 characters are shown: whatever the tool printed before that was cut off") is never shown together with the flag, because with a cut the part that is missing is the end, not the start. **Only a real `true` counts**; the page never guesses the sandbox's cut from the text.
- `components/plan/PlanCheck.tsx`: passes `item.output_cut` to the note. The project's output is still plain text.

## Approaches that were considered

| Approach | Verdict |
|---|---|
| The page guesses a cut from the text (for example "the output is 200,000 characters long") | Rejected. The server clips **bytes**, our trim clips to 4,000 characters, and the text has no mark of the first cut. A guess would say something false or nothing. |
| Put the flag only in the report's test summary (`tests.after.truncated` already exists) | Rejected. The page reads **items**, and the compiles item shows sandbox output too. One flag per item keeps the rule "the flag is about the text beside it" in one place. |
| **A flag on each check item, set where the item is made** | Chosen. The place that picks which output an item shows is the only place that knows which run's cut applies. |

## Verification

| What | Result |
|---|---|
| Backend tests for the flag (`test_checks.py`) | 13 new tests; two of them in a real container (`test_checks_live.py`: a test that prints 3,000 lines of 100 bytes and then fails: `report.tests["after"]["truncated"]` is true and the tests item says cut and no other item does; a quiet run is never said to be cut) |
| Backend, 6 workers | **6,373 passed / 24 skipped / 0 failed** in 8 min 17 s (6,358 before this slice: 15 new, the two live ones ran in the real sandbox) |
| Web | **803 passed** (40 files, 12 new: 8 for the note's rules, 4 for the component) and a clean typecheck |
| Browser suite | **194 of 194** (a new step: the scripted sandbox says its run was cut; the page shows the sentence, the output with a project's markup is still only characters, and a run the sandbox did not cut says nothing) |
| Deliberate breaks | 24 in the server and the page, **all caught**; one more in the real browser: the server stops reporting the cut (`output_cut=after.truncated` becomes `False`): the browser suite gave 193 passed / 1 failed, and the one failure is the new step |
| Linux git 2.47.3 | First run on the slice's last commit `6fa6e1d`: 6,344 passed / 52 skipped / **1 failed**, a different timing test that has nothing to do with this slice (`test_the_tries_wait_between_them_for_the_time_the_constant_says`; it was reproduced and fixed, see [slice BE](2026-12-09-flaky-tests-slice-be.md)). Second run on `c742e1e` (the slice plus that fix): **6,345 passed / 52 skipped / 0 failed** in 3 min 16 s |
| Independent review | None. The slice adds one field and one sentence and changes no rule of what is run, written or sent. |

## Lessons worth keeping

- **A flag must say what the text beside it is.** The first thought was "was the run cut". The right question is "is the output this item shows cut": the tests item may show the run before, and a compile complaint shows only the failing files. Each test names the one production change that would make it fail.
- **A browser step that sets a flag file must clean it up in a `finally`.** The first version of the new step set the "regress" and "cut" flag files and removed them at the end. When the step failed in the middle (which is what a deliberate break makes it do), the files stayed and two later, unrelated steps failed too. Now the whole body is in `try { ... } finally { remove both files }`, and the break run shows exactly one failing step.
- **One real browser failure was seen once and not explained.** The first browser run of this slice gave 193 passed / 1 failed: a `page.reload` timeout in the step "an earlier scan is listed, and a reload shows the latest result again" (Behaviour Scan), which this slice does not touch. The next two runs without a deliberate break were clean (194 of 194 both times). It is recorded as observed once, cause not proven.

## Limits

- **A compile complaint can be marked cut when it is whole.** The sandbox gives one `truncated` flag for both streams, and a compile complaint shows only one of them (the error stream, else the output stream). If the stream it does not show was the long one, the note claims a missing end that is not missing. It errs on the safe side. The tests item shows both streams joined, so its flag is exact.
- **Only the first 200,000 bytes are ever kept.** The sandbox cannot give the end of a long output. A runner that prints its failure list at the end can still lose it, and the page now says so instead of showing the failures it does have as if they were all.
- **A saved report from before this slice** has no `output_cut`; its box says only what it said before.
