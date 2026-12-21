# Slice CN: the small clean-up after slice CM (plan)

Design: [2026-12-21-cleanup-after-cm-design.md](../specs/2026-12-21-cleanup-after-cm-design.md). Test-first in every task: write the tests, watch them fail for the expected reason, write the code, watch them pass, break the code on purpose and see a test catch it.
Executed inline on `main`. Nothing is pushed until the gates have run and the owner says so.

**Global constraints:** offline tests (`MockProvider`); Python is `C:\dev\venvs\aiskills\Scripts\python.exe` and pytest runs from `backend/` (`pyproject` already has `-q`, never add another); web checks run from `frontend/` (`npm run typecheck`, `npx vitest run <file>`); the browser suite runs on side ports `E2E_UI_PORT=3100 E2E_API_PORT=8100` and needs the UI built with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8100 npm run build`; never touch ports 3000/8000; do not read `.env`; commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Task 1: the checklist, the surrogate, the wording (backend)

- `_none_only(values)` is `all(is_none_word(v) for v in values)`. Tests (`tests/test_requirement_none.py`, new): `check_completeness` names `outputs` as missing for `["None."]`, `["N/A"]`, `["nil", "no"]`, `["not applicable"]`; names `acceptance_criteria` as missing for `["not applicable"]`, `["None, there are none."]` is NOT a none word and stays a criterion; `inputs=["none"]` and `constraints=["none"]` still complete (existing test); an output that merely starts with a none word (`"none of the files are changed"`) still counts; a model's reading with outputs `None.` is asked again through `verify_extraction`/the question flow (use the existing round helpers in `tests/test_skill_requirements.py`).
- Lone surrogate: for the start, answers and change routes a body holding `\ud800` is a 422 whose detail does not repeat the text, no exception reaches the client and nothing is written (`tests/test_requirement_change_api.py` and the answers tests: find where the existing answer test lives with `grep`). Watch which of the three raise first, then fix with ONE shared validator in `api/builds.py`.
- `CHANGE_RULES["outputs"]` without "skill": the table in `docs/edit-requirement.md` follows (the guard test reads the code).
- Run `tests/test_requirement_*.py`, `tests/test_skill_requirements.py`, `tests/test_agent_*.py`, `tests/test_answer_labels.py`, `tests/test_builder.py`, `tests/test_docs_facts.py`.

## Task 2: the card (web)

- Tests first in `RequirementCard.test.tsx` and `lib/builder.test.ts`: focus returns to the Change button after Save and after Cancel; Escape cancels (and does not while saving); the textarea is read-only while saving; a 409 from Save calls `api.build` and hands that session to `onSession`, a 404 keeps the box and shows the sentence; a multi-line quote keeps its line break (the class `whitespace-pre-line`, and the two lines in separate text); over `CHANGE_MAX` Save is off and a counter line says "N of 5,000 characters"; the Change buttons are disabled while Approve is busy; Save is disabled while saving.
- Then `RequirementCard.tsx` and `lib/builder.ts` (`canSaveChange` false over the limit).
- `npm run typecheck`, the card and builder tests, then the whole web suite.

## Task 3: the browser

- One step in `frontend/e2e/run.mjs` after the CM steps: open a Change box, press Escape, the box is gone and the focus is on that item's Change button (`document.activeElement`); open it again, Save a real change, the focus is on the Change button again.
- Build the UI for the side ports and run the whole suite; then one run with the card's focus code broken on purpose: the new step must fail.

## Task 4: docs

- `docs/edit-requirement.md` ("What you see" and "What it does not do"), `docs/build.md` (one line: one definition of none), `docs/roadmap.md` (the slice in the D2 row), a short README section, and a guard in `tests/test_docs_facts.py` for the numbers and sentences the slice names.

## Task 5: proof

- Deliberate breaks of every new line; one fresh independent review of the whole range; fix Critical and Important test-first in one pass; ALL GATES (`python scripts\gates.py --live`); ask the owner before pushing.
