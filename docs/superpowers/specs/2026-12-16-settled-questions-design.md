# Slice CE: questions the code already answered (audit item 7, W2)

Design, 2026-12-16. Approved by the owner in conversation ("Yes, go ahead with approach 1"), including that a settled question is shown as a fact the code found, with nothing for the person to approve.

## Why

A Task Plan lists the questions the request leaves open. Some are **blocking**: the plan cannot be approved until the person answers each. The second end-to-end walk ([record](../plans/2026-12-14-second-walk.md), W2; the first walk saw it too) found blocking questions the code had already answered. Real ones, read from the walk's own saved plans:

| Question the model asked (blocking) | What the code already knew |
|---|---|
| "Which file contains the `remove_stock` function and where should the new test be placed?" | The plan had matched `remove_stock` to `inventory.py`, and the model was told so (`named_in_the_request` carries the file). The project had one test file. |
| "Which test file should contain the new test case?" | The project had one test file. The model is shown file and language counts only, nothing about tests. |

The system prompt already says "Do not ask what the text already answers". The model ignored a fact it was given, so wording alone is not a fix. And "too many questions is a failure too" is already in the Task Conductor doc.

## Goals

1. A question that code can answer from facts it computed is **not asked**. It is listed as answered by the code, with the fact, so the person sees what was set aside and why. Nothing disappears silently.
2. Code judges, never the model: the model only **labels** each question with a kind from a short fixed list; code decides, from the graph, whether that kind of question is settled.
3. Fewer redundant questions in the first place: the model is told how many test files there are, and to ask one thing per question.
4. A plan made before this slice still loads and shows.

## Non-goals

- Questions of any other kind (the goal, the framework, what must not break, how to verify). Only the two kinds the graph can settle: **where a named thing is** and **where a new test goes**.
- The model's assumptions (they keep their approve or reject decision) and the questions that code itself raises (an ambiguous name stays a blocking question).
- W3 (the unstable guess of the kind of task). Not touched.
- Any new library, any new model call, any change to the stored answers (they are kept by position in `reading.gaps`, which is fixed when the plan is made).

## Anti-goals (what would make this a failure even if it works)

- A question that really needed an answer is dropped. So code settles only with **exactly one** candidate, only a question the model labelled, and the settled list shows the **whole original question** next to the fact.
- The plan claims more than the graph proved. A fact is a sentence the code built from graph data (a path, a count), never the model's words.

## Constraints

- What the model returns is sent as a **strict schema: no defaults** (`conductor/models.py`). The two new fields on `GapAsked` are therefore required, and the existing tests that build a `GapAsked` get the two fields.
- The plan-side models (`Gap`, `Reading`) are stored as JSON: new fields have defaults, so an old stored plan still loads.
- Models see only facts that code computed: names, places and counts, never file contents.
- `graph/` stays deterministic, with no AI.
- Tests are offline (`MockProvider`).

## Approaches considered

1. **The model tags, the code judges (chosen).** Each question carries a kind (`where_is_code`, `where_does_the_test_go`, `other`) and, for the first, the name it is about. Code checks the kind against graph facts.
2. Only more facts and stronger wording in the prompt. Cheapest, but the first sample shows the model ignoring a fact it had, and no code checks the result. Rejected (it also breaks "models answer, code judges"). Its useful part, telling the model about the test files, is kept inside approach 1.
3. Code reads the question's words with patterns. The wording varies and a false match would drop a real question without anyone noticing. Rejected.

## The design

### The model's side (`conductor/models.py`, `conductor/intake.py`)

- `GapAsked` gains `kind: Literal["where_is_code", "where_does_the_test_go", "other"]` and `about: str` (for `where_is_code`: the file or function name exactly as the person wrote it; otherwise an empty string).
- `INTAKE_SYSTEM` adds: ask **one** thing per question, never two joined by "and"; what each kind means; do not ask where a test goes when the facts show one test file.
- `facts_for_model` adds `test_files`: the count and up to 10 paths of the files that hold tests (the rule below). Names and counts only.

### What counts as a file that holds tests

A file the graph calls a test file (`is_test`), **except** `conftest.py`, `__init__.py`, and anything inside a folder named `fixtures`, `mocks`, `__mocks__` or `testing`. (`is_test_path` is left as it is: test counts, risk and coverage depend on it. Without the exceptions a project with `tests/__init__.py` and one real test file would count two.) More candidates always means "not settled", so a doubtful file only keeps a question.

### The code's side (new `conductor/settle.py`, called from `make_plan`)

`settle_gaps(gaps, mentions, reach, test_files) -> (kept, settled)`, run after the mentions and the reach are known, before the questions are sorted. It looks only at questions with `source == "model"`:

- **`where_is_code`**: `about` is normalised (backticks, quotes, a trailing `()`, capital letters). If exactly one **resolved, unambiguous** mention matches it by its written text, the question is settled with: "`NAME` is in `FILE`" (and the line). An ambiguous mention is never used, so the question that asks which of several places stays.
- **`where_does_the_test_go`**: settled when the repository has **exactly one** file that holds tests ("The repository has one file that holds tests: `X`"), or else when the test files tied by proven links to the named code (`reach[*].tests_tied`, filtered to files that hold tests) are exactly one ("The tests that call `NAME` by a proven link are all in `X`"). Zero or several: the question stays.
- Anything else, or a wrong label, or an empty `about`: the question stays, exactly as today.

A settled question leaves `reading.gaps`, so the blocking count, the answer boxes and the stored answers (by position) never see it. It goes to a new `reading.settled` list.

### The plan's side

- `Gap` (stored) gains `kind: str = "other"` and `about: str = ""`, carried from the model's question by `verify_reading`.
- New `Settled(question, kind, answer)` and `Reading.settled: list[Settled] = []`.
- `render_markdown` (the CLI, the file a suite gets, what the in-app run shows its model) adds, in section 2 when the model read the request: **Answered by the code, not asked** (each question with its fact), and says that a person who meant something else says so in the request and plans again.
- The web plan page (`PlanView`) shows the same list under the questions, and `lib/types.ts` gets the type.

## How it will be shown to work

- Offline tests: `settle_gaps` on made-up facts (every branch and every "stays" case); `make_plan` with a `MockProvider` on a temporary repository (one test file; two; a named function; an ambiguous name); an old stored plan without the new fields; the strict schema keeps no default; the prompt text and the facts the model gets.
- Web tests for the new list; the API passes the field through.
- Deliberate breaks of the code.
- A **real model run** on the walk's two sample projects, before and after, with the result written down as it came (a model can label wrongly: then the question simply stays, which is today's behaviour).

## Limits to state, not hide

- The model's label decides which check runs. A wrong label can only keep a question (nothing in the graph matches) or settle a question with a fact that answers a narrower question than the one asked; the settled list shows the whole question beside the fact so that is visible. A question that joins two asks under one label is handled by the prompt (one thing per question), which code cannot verify.
- "One file that holds tests" is a default, not a promise that the new test belongs there: a person who wants a new file says so in the request.
- The cap of 8 questions is applied before settling, so a redundant question can take a slot.

## Left to the builder

Names inside the files, the exact wording of the prompt lines and the settled sentences (tested by what they must contain), and the web layout of the list (follow the existing question list).

## Amendments after the fresh review (2026-12-16)

The design above is kept as it was approved. A reviewer who had not seen the work found three Important problems; the first two change what the design said, so they are written here, not hidden:

1. **"A wrong label can only keep a question" (Limits, first bullet) is false.** A label that does not fit can settle an unrelated question (measured with made-up examples). Added: a question is judged only if it also uses a word that asks where (file, where, folder, directory, path, module, suite, located, defined, placed) and, for `where_is_code`, names the thing. These guards only keep more questions, never settle more. Added: a settled question remembers that it was blocking, and the Markdown and the page say so.
2. **The test rule looked at all named targets together.** One tested function could settle a question about an untested one. Now every named target must have proven tests, and all in one file. Also: "proven link" for a function includes a test that only imports its file, so the sentence says "reaches", not "calls".
3. **A plan made again could settle a question the person had already answered.** Such a question is now never settled, so the answer is carried over.

