# Slice CM: change one item of the requirement (plan)

Design: [2026-12-18-edit-requirement-design.md](../specs/2026-12-18-edit-requirement-design.md). Test-first in every task: write the tests, watch them fail for the expected reason, write the code, watch them pass, then break the code on purpose and watch a test fail.
Executed inline. Nothing is pushed until the gates have run and the owner's rule (tests pass, docs true) is met.

## Task 1: the rule in code (`build/requirements.py`), no server yet

- `label_change(slot, text)` writes `[change to <slot>] <text>`; `person_words` takes both labels off (a quote that is only a label is still refused).
- `read_change(slot, text)` is pure: it returns the item's values (a list for the four list items, one sentence for goal and failure behavior) or raises `BuildError` in words: unknown slot, empty text, a control character, more than 20 entries, an entry over 500 characters (a single item over 1,000), a plain "none" for an item that does not take one.
- `apply_change(spec, words, slot, text)` returns `(new_spec, new_words, note)`: values set, quote = the text, `user_words` = the person's words with the change in them, and **`check_completeness` must not name the item as missing** and `quote_is_theirs` must accept the quote, else `BuildError` and nothing is returned.
- Tests (`tests/test_requirement_change.py`): each item kind, bullets dropped, blank lines dropped, "none" only for inputs and constraints, every refusal, the quote is the person's own words and the label is never part of it, completeness refusal names the rule, the other items are untouched, a hostile text (`</requirement>`, prompt-looking words) reaches `requirement_json` as data only.

## Task 2: the service and the route

- `Builder.change_requirement(sid, slot, text, user)` under `self.space.lock`: row must be `awaiting_approval` (`WrongState` otherwise), at most 20 changes, `apply_change`, one conditional write (`_claim` with `awaiting_approval`) of `spec`, `words`, `notes`; no model, no job, no disk check, no allowance.
- `get()` gains `edited`: the items changed so far, read from the labelled lines of the words.
- `POST /api/builds/{sid}/requirement` body `{slot, text}` (`text` at most 5,000 characters); 404 / 409 / 400 like the other routes.
- Tests (`tests/test_requirement_change_api.py`): the whole conversation (start, change, approve, the built skill carries the changed item and `spec.json` holds the typed words as evidence), the change is refused after approval and while working, another person's session is a 404 identical to a missing one, two changes then approve, the limit of 20, a change racing an approval (`HoldingRunner`-style: the approval wins, the change is a 409 and writes nothing), the model is never called (the mock's call count does not move), usage rows unchanged.

## Task 3: the web

- `lib/types.ts` (`edited: string[]`), `lib/api.ts` (`changeRequirement(id, slot, text)`), `lib/builder.ts` (`changeText(values)`, `isChanged`), `components/builder/RequirementCard.tsx` (the Change button, the box, Save change, Cancel, the error, "Changed by you").
- Tests: unit for the helpers; component tests (jsdom) for open, cancel, save (calls the client with the right text, hands the session back), an error is shown and the box stays open, only one box open at a time, "Changed by you" appears for an edited item, the approve button still works while a box is open (it does not lose the text silently: Approve is disabled while a box is open, said in words).

## Task 4: the browser suite

- New steps in `e2e/run.mjs` against the fake-model server: change the constraints item, see the new text and "Changed by you", approve and build, the built skill's file holds the new rule; a refused change (a goal under 10 characters) shows the sentence.

## Task 5: docs

- `docs/edit-requirement.md` (what it does, rules, limits, the numbers), `docs/ui.md` (the old limit becomes a statement of what is built), `docs/build.md` (the labels), `docs/roadmap.md` (row and "Next"), the README line if it lists what the Builder does; guard tests in `tests/test_docs_facts.py` for the route and the limits named in the doc.

## Task 6: proof

- Deliberate breaks of the new code (each rule, the label, the conditional write, the 409, the "Changed by you" read, the 404), all caught or a test added.
- A fresh independent review; fix what it finds test-first.
- Gates: web typecheck, web tests, backend (`-n 6`), the browser suite. Linux git and live are run too if the machine allows (`python scripts\gates.py --live`), else said as not run.
