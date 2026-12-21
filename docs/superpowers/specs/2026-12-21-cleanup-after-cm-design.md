# The small clean-up after slice CM (slice CN)

Date 2026-12-21. The owner said "do the small clean-up slice" after I listed what slice CM's independent review left open. Nothing here adds a feature: it closes the Minor findings of that review that are cheap and real, and the one hole the review found in the checklist itself.

## Intent and why

Slice CM's review (a fresh reviewer, 0 Critical, 2 Important both fixed) deferred nine smaller things ([edit-requirement.md](../../edit-requirement.md), the ledger of that slice). Six of them are worth a small slice of their own, because each one is a place where the page or the code says or does something slightly less than it should:

1. **The checklist's own "none" test is narrower than the one slice CM wrote.** `_none_only` (`build/requirements.py`) knows three exact words and no full stop, `is_none_word` knows seven and ignores capitals and a closing full stop. A MODEL that answers the outputs with `None.` or `N/A.` passes completeness, and an acceptance criterion `not applicable` (14 characters) counts as a real one. Slice CM closed this for a person's change; the model's own path still has it. "Completeness is a checklist in code" should hold for both.
2. **A lone surrogate in an answer ends in a server error** (a 500), found by the reviewer; the change route answers a clean 422. A lone surrogate (an invalid half of an emoji, which only a broken paste or a hostile client can send) cannot be written to the database.
3. **The Change box, as a keyboard user meets it**: after **Save change** or **Cancel** the box disappears and the focus falls to the top of the page (it should return to that item's **Change** button), **Escape** does not close the box, and the box stays editable while a save is in flight (what is typed then is lost when the box closes).
4. **A refused save that means "this session moved on"** (409: the build was started in another tab) shows the sentence but leaves the person on a card that is no longer true until they reload.
5. **"Your words" of a multi-line change** shows its line breaks collapsed into one line; a prefilled text over the 5,000-character limit (a long model reading) cannot be sent, and the page says nothing about it until the server answers 422.
6. **A refused change of the outputs says "a skill has to produce something" for an agent too.**

## What the person sees

- Focus goes back to the **Change** button of the item they were editing after **Save change** or **Cancel**; **Escape** in the box does the same as Cancel (not while a save is in flight); the box is read-only while it saves.
- If the server says the session moved on (409), the page loads the session as it is now (the build that started, the result) instead of leaving the old card; any other refusal keeps the box open as before.
- A multi-line "Your words" keeps its line breaks. A text over 5,000 characters keeps **Save change** off and says how many characters it has and what the limit is.
- The refusal for the outputs reads "it has to produce something, and "none" is not an output." for every kind.
- A model's `None.` as the outputs is no longer an answer: the person is asked again, as for an empty one.
- A lone surrogate in an answer, in the first description or in a change is a clean 422 in words.

## How it works

1. `_none_only(values)` becomes `all(is_none_word(v) for v in values)`. One definition of "this is a none" for both paths (the model's and the person's). The criterion test `not _none_only([c])` follows.
2. The three body models of `api/builds.py` (`StartBody.description`, `AnswersBody.answers`, `ChangeBody.text`) refuse a string that cannot be encoded as UTF-8, with one shared validator, as a 422 whose message says so (and does not repeat the text).
3. `CHANGE_RULES["outputs"]` loses the word "skill".
4. `RequirementCard.tsx`: a ref to each item's Change button and an effect that returns the focus when the box closes; `onKeyDown` on the textarea (Escape); `readOnly={saving}`; on `ApiError` with status 409 the card calls `api.build(id)` and hands the session to `onSession`; the quote block gets `whitespace-pre-line`; `canSaveChange` is false over `CHANGE_MAX` and a counter line says why.

## Goals

1. Each of the six has a test that failed before and passes after, and a deliberate break of the new code that a test catches.
2. No change to what is saved, built or approved apart from items 1 and 2 (a model's "None." is no longer an answer; a lone surrogate is refused).

## Non-goals

- The label-looking line in the first description or an answer (it can show **Changed by you** falsely): a behaviour change to the first description for a self-inflicted case; stays deferred and documented.
- A goal or an acceptance criterion made only of punctuation (`..........`): the checklist is length-based on purpose; a rule about letters is a design decision, not a clean-up.
- Anything about the Testing Lab's Stop, the Builder's risk diff, other browsers. They are in the roadmap's limits.

## Approaches considered

1. **One definition of none (chosen).** `_none_only` calls `is_none_word`. Smallest, and the two paths cannot drift again. Cost: a model's `None.` now sends a question round (the checklist working as written).
2. Keep two lists and add the missing words to `_none_only`. Two lists to keep equal: the way this hole was made.

## Constraints

Offline tests only. The web card's focus and Escape are also checked in the real browser suite (jsdom models focus loosely). Nothing is pushed until the gates pass and the owner says so.

## Calls I made (not agreed, for the owner to read)

- A 409 reloads the session; a 404 or any other error keeps the box and the sentence.
- Over the limit the page keeps Save off and counts; it does not cut the owner's text.
- The 422 for a lone surrogate names the field and never repeats the text.
