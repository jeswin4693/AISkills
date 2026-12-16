# Settled questions: the plan does not ask what the code already knows

Slice CE (2026-12-16), item 7 (the W2 half) of the [limits audit](superpowers/plans/2026-12-14-limits-audit.md). Design: [settled-questions-design](superpowers/specs/2026-12-16-settled-questions-design.md). Plan: [settled-questions-slice-ce](superpowers/plans/2026-12-16-settled-questions-slice-ce.md).

## The problem in plain words

A [Task Plan](task-conductor.md) lists the questions a request leaves open. A **blocking** question stops the plan from being approved until the person answers it.

The second end-to-end walk found blocking questions that the code had **already answered**. Two real ones, from the walk's own saved plans:

- "Which file contains the `remove_stock` function and where should the new test be placed?" The plan had already matched `remove_stock` to `inventory.py`, and the project had one test file.
- "Which test file should contain the new test case?" The project had one test file.

ERP example: it is like a purchasing clerk asking "which warehouse holds item 4711?" while the ERP screen in front of them already shows it. The question wastes the person's time, and a blocking one also stops the work.

The prompt already said "do not ask what the text already answers". The model ignored a fact it was given, and wording alone is not a fix, because nothing checks the result.

## What happens now: three lines of defence

1. **The model is told more.** The facts it gets now include how many files hold tests, and up to ten of their names (names and a count, never contents). The prompt says: ask one thing per question (never two joined by "and"), and do not ask where a test goes when there is one test file, or where a named thing is when the facts already show it.
2. **The model labels each question.** `kind` is one of `where_is_code`, `where_does_the_test_go` or `other`. For `where_is_code`, `about` is the name exactly as the person wrote it. The schema it must follow has no default, so a label is never missing.
3. **Code judges the label** (`conductor/settle.py`, called from `make_plan`). The model never decides that a question is answered. Code decides, from the graph:

| Label | The question is settled only when | The fact shown |
|---|---|---|
| `where_is_code` | exactly **one** resolved, unambiguous mention of the plan matches `about` (after removing backticks and quotes, a trailing `()` and capital letters), **and** the question itself names that thing and asks where (a word such as file, where, folder, path, module) | "`remove_stock` is in `inventory.py` (line 17)" |
| `where_does_the_test_go` | the question asks where (the same words), **and** the repository has exactly **one** file that holds tests; or else **every** named code target has proven tests, and all of them are in exactly one file | "The repository has one file that holds tests: `tests/test_inventory.py`", or "Every test that reaches `remove_stock` by a proven link (an import of its file, or a call) is in `X`" |
| anything else | never | the question stays, as before |

Zero candidates, several candidates, an ambiguous name, an empty `about`, a question that does not ask where, a question the code itself raised, or **a question the person already answered on an earlier plan this one is made again from** (so their answer is carried over and the code's fact never sits beside it): **the question stays**, exactly as it was before this slice.

"Proven link" is the graph's own word and means less than it sounds: a test file counts as tied to a function when it **imports the file** that holds the function (up to three steps) or calls it. It need not call that function. So the sentence says "reaches", never "calls". And one named function with no such test (say in a file no test imports) keeps the question, even if another named function has one.

## What a file that holds tests is

The graph's own rule (`is_test_path`) counts everything inside a `tests/` folder, even `tests/__init__.py`. That rule is **not changed**, because test counts, risk and coverage depend on it. For this slice a file holds tests when the graph calls it a test file **and** it is not `conftest.py`, not `__init__.py`, and not inside a folder named `fixtures`, `mocks`, `__mocks__` or `testing`. A doubtful file only makes the count bigger, and a bigger count only keeps a question.

## Nothing disappears

A settled question is **not dropped**. It is listed under **Answered by the code, not asked**, with the whole original question and the fact that answered it, and **"(was a blocking question)"** when it had been blocking, so a question that stopped blocking stands out. There is nothing to approve or answer there. A person who meant something else says so in the request and plans again.

```
## 2. What it does NOT say

**Questions** (1 blocking, 0 other). Answer these before work starts:
- **[BLOCKING]** What should happen when the stock goes below zero? ...

**Answered by the code, not asked** (nothing to approve; if you meant something else, say so in the request and plan again):
- Which test file should contain the new test case? — The repository has one file that holds tests: `tests/test_inventory.py` (was a blocking question)
```

It appears in the Markdown plan (the command, the file a suite gets, what the in-app run shows its model) and on the Task Plan page, under the questions. The settled list lives in the stored plan as `reading.settled`. A plan stored before this slice has none, and still loads and shows as it did.

Answers are stored by **position** in `reading.gaps`. A settled question is removed before the plan is stored, so the blocking count, the answer boxes and the stored answers never see it, and a plan made again from answers still lines up (tested).

## What was measured (real model, 2026-12-16)

The walk's two requests, three runs each, with the model the project had set up (`gemini/gemini-3.5-flash-lite`), on the code before the slice and after it. A third, vague request was added to see that the model is not silenced. Written down as it came:

| Request | Before the slice (3 runs) | After the slice (3 runs) |
|---|---|---|
| `remove_stock` bug, a test must cover it | asked 1, 2, 2 questions; **every run asked where `remove_stock` is or which test file** | **0 questions** in every run |
| `join_tags` bug, a test must cover it | asked 1, 1, 2; **every run asked which test file** (one also asked which test framework) | **0 questions** in every run |
| "Add an export of the stock report…" (vague) | asked 4, 5, 5 | asked 4, 3, 3 |

**What this shows, and what it does not.**

- The redundant questions are gone, and the vague request still gets its questions.
- **The judge had no work in these runs**, because the new prompt lines stopped the model from asking. The three-line design means the prompt does the first job and the code is the second line. So the code was also measured on its own with a **probe**: the two "do not ask" sentences were cut out in memory only (never in the product), so the model asked such questions again. Result, in 8 runs (4 for each request): the model asked **12 questions in all, and labelled every one correctly** (`where_is_code` or `where_does_the_test_go`). It also split the old "which file, and where does the test go" question into two, and the code settled all 12 with the right fact. Nothing was settled wrongly, and nothing was left to ask. The model's own wording of the questions varied from run to run, the labels did not.
- **A cost.** On these two precise requests the model now asks nothing at all. Before, it also asked, in some runs, a question that was not redundant ("what error message should the ValueError contain?"). These requests are precise, so asking nothing is defensible, but it is a change, and a model that asks too little is as real a failure as one that asks too much. With one small model and three runs this is a measurement, not a promise.

## Limits (stated, not hidden)

- **The label decides which check runs, and a wrong label can settle a question it does not fit.** The fresh review showed it: "should `remove_stock` raise ValueError or return False?" labelled `where_is_code` would have been settled with where `remove_stock` is, and "which test framework?" labelled `where_does_the_test_go` with "one file holds tests". Two guards now keep those (the question must name the thing and use a word that asks where), but they are guards on words, so they keep more questions, never fewer, and a question that asks where in an odd way is simply kept. What is left is visible: the whole question is shown beside the fact, with "(was a blocking question)". A question that joins two asks under one label is handled by the prompt ("one thing per question"), which code cannot verify.
- **"One file that holds tests" is a default, not a promise** that the new test belongs there. A person who wants a new test file says so in the request.
- **The cap of 8 questions** is applied before settling, so a redundant question can take a slot that a real one could have had.
- **Only two kinds are judged.** Questions about the goal, the framework, what must not break, or how to verify stay with the person. The model's assumptions keep their approve or reject decision, and an ambiguous name (a question the code itself raises) stays blocking.
- **The ten names are the first ten in alphabetical order**, so in a big repository they may all come from one folder. The model may take them as typical. The judge uses the full list, never the ten.
- **The notice before anything is sent** (command, page, and the plan's own note) now says the model is also told the names of up to 10 files that hold tests. Before, it said only the names of what the request mentions, and file and language counts.

## What the fresh review found (and what was done)

A reviewer who had not seen the work found no Critical problem and three Important ones, all fixed test-first: (1) a settled test question could be answered with a fact about a *different* named function; (2) this document and the design claimed "a wrong label can only keep a question", which was false (see Limits); (3) a plan made again could settle a question the person had already answered, and show the code's fact beside their own opposite answer. The same pass made the prompt say that a question that offers choices is still one question ("or" was being read as two), and added a test for a name written with brackets.

## Where it is

- `conductor/settle.py`: `holds_tests`, `files_holding_tests`, `settle_gaps` (the judge). No model, no new library.
- `conductor/models.py`: `GapAsked.kind` and `about` (required, no default: the model's schema), `Gap.kind` and `about`, `Settled`, `Reading.settled`.
- `conductor/intake.py`: the prompt lines, `facts_for_model(..., test_files)`, `verify_reading` carries the label.
- `conductor/plan.py`: `make_plan` settles before sorting; `render_markdown` writes the list.
- `frontend/src/components/plan/PlanView.tsx`: the list on the page.
- Tests: `tests/test_settle.py`, `tests/test_settled_models.py`, `tests/test_plan_api.py`, `tests/test_conductor.py` (the notice), `PlanView.test.tsx`, `plan.test.ts`, and one browser check inside the existing Task Plan step.
