# Slice CO plan: the 409 notice and the small things left after slice CN

Design: [specs/2026-12-21-cleanup-after-cn-design.md](../specs/2026-12-21-cleanup-after-cn-design.md). Local use only. Work on a
worktree (`C:\dev\wt-co`, branch `slice-co`), merged into `main` only after the gates pass and the owner approves the push.

## How the work is split (the same SDLC split as slice CN)

| Role | Who | Rule |
|---|---|---|
| Design, rulings, docs, browser step, commits, gates, push | me | the owner said "Work as of your own"; every ruling is in the design |
| QA (backend, web) | two agents, in parallel | write FAILING tests from the design only; no production code |
| Dev (backend, web) | two agents, in parallel, after QA | make the tests pass; may not edit a test; no docs |
| Review | two fresh read-only agents with different lenses | A: correctness and tests; B: docs truth, contract, accessibility |

## Tasks

1. **B1** a lone surrogate in a cited place is a 422 (`api/builds.py::short_nodes`).
2. **B2** one definition of "none" for the architect's criteria and `quality.is_none_like`.
3. **B3** `n.a` and `n / a` count as "none"; the outputs question says none is not an answer.
4. **B4** an item made only of punctuation is not an answer (3 letters or digits at least).
5. **F1** `LostChangeNotice` and the `onLost` prop: a 409 that moved the session on says the change was not saved and keeps the text.
6. **F2 to F4** focus is not stolen; Escape from the buttons; not during an IME composition; two test gaps closed.
7. **Browser step** (real Edge): the 409 notice end to end; the focus step waits instead of reading at once.
8. **Docs**: `edit-requirement.md` (the "Left after" list shrinks to what is really left), `build.md`, `api.md`, `ui.md`, README, roadmap, and the guards in `test_docs_facts.py`.
9. **Gates** on the finished commit (`python scripts\gates.py --live`), then the review, the fixes, and the owner's approval to push.

## Done when

- every new test failed first for the right reason and passes now; a deliberate break of each production change is caught by a test;
- all gates pass (`--live` too), and the numbers in the README and the roadmap are the measured ones;
- both reviews are read, every Important finding is fixed test-first or ruled on in words;
- the push waits for the owner.
