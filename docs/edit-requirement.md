# Change one item of the requirement (slice CM)

On **Check the requirement** the Builder shows six items it read from your words: the goal, the inputs, the outputs, the rules it must respect, the acceptance criteria and the failure behavior. Until this slice, if **one** item was
read wrongly the only way out was **Start over**, which throws away every answer you gave and costs another round of model calls. Now each item has a **Change** button.
Design: [specs/2026-12-18-edit-requirement-design.md](superpowers/specs/2026-12-18-edit-requirement-design.md). The reading itself: [build.md](build.md). The page: [ui.md](ui.md).

## The idea in five parts

| Question | Answer |
|---|---|
| **What is it?** | A way to replace **one** item of the requirement with your own text, before you approve. No model is asked. |
| **Why is it needed?** | A model can read one item wrongly (a rule you never gave, an output you did not mean). Starting over to fix one line wastes your answers and your daily allowance. ERP example: the goal of "reorder-point report" is right, but the model wrote "never edit files" as a rule when you also need it to write a CSV; you change that one rule and approve. |
| **How does it work inside?** | The text you type becomes the item **and** its own evidence. Code reads the text into the item's shape (a list or one sentence), adds it to your words behind a label code writes, and then runs the same two judges as always: the completeness checklist and the "is this quote really the person's own words?" rule. If either refuses, nothing is saved. |
| **Where is it used?** | The **Change** button on each item of the card. Over HTTP: `POST /api/builds/{id}/requirement`, body `{slot, text}`. |
| **Example** | You press **Change** on *Rules it must respect*, add a second line, press **Save change**. The item now says **Changed by you** and shows your text as "Your words". **Approve and build** builds with it, and `spec.json` keeps your text next to the item. |

## What you see

- Each of the six items has a **Change** button (its name says which item: "Change Goal"). It opens a box under the item holding the present text. A list item (inputs, outputs, rules, acceptance criteria) is **one entry on each line**; the goal and the failure behavior are one sentence.
- Under the box: a hint for that item (for the rules: *One rule on each line. Say "none" if there are none.*; only the inputs and the rules mention "none"). **Save change** is off until the text is not empty and is different from the present text. **Cancel** closes the box and changes nothing.
- **One box at a time**: while a box is open the other Change buttons and **Approve and build** are off, and the card says *"Save or cancel your change before you approve."* so that what you typed is never silently left out of what you approve.
- A saved item shows **Changed by you**. Its "Your words" block is the text you typed, with its line breaks (a change of several lines is shown as several lines). The change is saved on the server, so it is still there after a reload.
- **Keyboard:** when the box closes (after **Save change**, **Cancel** or **Escape**) the focus goes back to that item's **Change** button, so you can go on from where you were, unless you moved it to something outside the requirement card while the change was being saved (then it stays where you put it). **Escape** cancels the box from the box itself, from **Save change** and from **Cancel**. It does nothing while a save is on its way (the box is read-only until the server has answered, so nothing typed then is lost), and it does nothing while an input method (IME) is composing text, because that Escape belongs to the input method.
- **Over the limit:** the box stops typing at 5,000 characters, and a paste is cut at 5,000 characters (the browser does it, without a word). A text that is already longer when the box opens (a long reading by the model: a list item can hold 20 entries of 500) keeps **Save change** off and says, under the box, how long it is: *This text has 5,001 characters; the limit is 5,000.* Cut it shorter and the line goes. The page counts in the units JavaScript counts (an emoji is two), so it can refuse a little earlier than the server.
- A refused change shows its reason in a **This change was not saved** box, keeps the box open with your text in it, and changes nothing. One kind of refusal is different, a **409** (you approved it in another tab or the build started: *There is no requirement waiting for approval in this session, so there is nothing to change.*, or, only in a very close race, *This session just moved on. Reload it.*): the page does not show that sentence in the box. It loads the session as it is now, so you are not left on a card that is no longer true, and it says what happened in a **Your change was not saved** notice above the cards (slice CO): the build had already been started, so the item was not changed, and the text you typed for that item is shown there so you can copy it. The keyboard focus moves to the notice when it appears, and the typed text sits outside the part a screen reader announces, so only the short explanation is read out. The notice stays, also when the build finishes, until you press **Dismiss**, leave the page or reload it: it is not stored anywhere, so copy the text first. If the session cannot be loaded, or the loaded session is still waiting for approval (the server then said *The saved requirement cannot be read, so it cannot be changed. Start over.*), the page keeps the box open with your text and shows the sentence, and there is no notice.

## How it works

1. **Where it is allowed.** Only while the session is **awaiting approval**. Anything else is a 409 with the sentence "There is no requirement waiting for approval in this session, so there is nothing to change." (a build that works or ended, questions still waiting for answers). Another person's or an unknown session is a 404, like every route.
2. **The text is read into the item** (`read_change`, `build/requirements.py`, pure: nothing is stored). A **list** item is one entry for each non-blank line; a leading `- `, `* ` or `• ` is dropped (a dash is a bullet only with a space after it, so `-5 degrees` is a rule). A **single** item (goal, failure behavior) is the lines joined into one sentence. A plain "none" (`none`, `n/a`, `na`, `nothing`, `no`, `nil`, `not applicable`, `n.a`, `n / a`; capitals, spacing and any closing full stop, comma, exclamation mark, semicolon or colon do not matter), on one line **or on several** (`none` and `None.` on two lines is still only "none"), is the entry `none` for the **inputs and the rules** only; for the other four it is refused. The checklist uses the same test for the outputs and the acceptance criteria (a skill has to produce something, and a criterion cannot be "none"); for the goal and the failure behavior it counts length and, since slice CO, at least three letters or digits, so the "none" check is made here, before it.
3. **The text is its own evidence.** It is added to the session's words behind a label code writes, `[change to constraints] ...` (like `[answer to constraints] ...` in [build.md](build.md)). The label is **never** your words: `person_words` takes it off, so a quote, `spec.json` and the library only ever hold what you typed. The item's quote becomes the text, and the **same** `quote_is_theirs` rule that judges every model quote must accept it. (A lone "none" is its own quote, as in `settle_none_answers`.)
4. **Completeness stays a checklist in code.** The whole requirement goes through `check_completeness` again. A change that would leave the item unanswered is refused in words, naming the rule (`CHANGE_RULES`):

   | Item | The sentence after "That change would leave the … unanswered:" |
   |---|---|
   | goal | it needs at least 10 characters, and at least 3 of them must be letters or digits. |
   | inputs | it cannot be empty (write "none" if it receives nothing). |
   | outputs | it has to produce something, and "none" is not an output. |
   | constraints | it cannot be empty (write "none" if there are no rules). |
   | acceptance criteria | at least one criterion needs 10 characters or more, at least 3 of them letters or digits, and "none" does not count. |
   | failure behavior | it needs at least 5 characters, and at least 3 of them must be letters or digits. |

5. **One conditional write.** The change is saved only if the session is still `awaiting_approval`, under the same lock as answer and approve (`_claim`). A change and an approval cannot both win: the loser gets 409 "This session just moved on. Reload it." and **nothing** is written. A change cannot reach a build that has started.
6. **What is saved.** The new requirement (`spec`), the grown words, and a note in the session's notes: *"constraints: you changed this item yourself; your words now back it (no model was asked)."* The session answers with `edited`: the items you changed, read from the change labels in the words, so **no new column and no migration** (`edited_items`). The answers you gave before are kept.
7. **No model, no job, no allowance.** A change asks no model, starts no job and adds no usage row (a test counts all three).

## Limits (all in code)

| Limit | Value | Over it |
|---|---|---|
| Text sent in one change | 5,000 characters | 422 (the request is refused before it is read) |
| Entries in a list item | 20 | 400, in words |
| One entry | 500 characters | 400, in words |
| The goal or the failure behavior | 1,000 characters | 400, in words |
| Changes in one session | 20 | 400: "You have changed this requirement 20 times already. Approve it, or start over." |
| Control characters | none except tab and line breaks | 400, in words |
| A line that starts like a code label (`[answer to ...]`, `[change to ...]`) | refused | 400: such a line could pose as the answer to, or the change of, another item |
| A lone surrogate (an invalid half of an emoji: a broken paste, or a hostile client) in the first description, in a cited place of a start from an idea, in an answer or in a change | refused | 422, never a server error; the answer does not repeat the text and nothing is written |
| A hidden or direction-changing character (a zero-width space, a right-to-left override, a tag character, a byte-order mark inside the text) | refused | 400, in words: your rules are carried into `SKILL.md` word for word, and the checks on a built skill refuse such a character. It is the same rule (`is_hidden_at`, `validate/static.py`), so a change is never approved that the build would then refuse. A joiner between two non-ASCII characters (an emoji sequence) is ordinary text |

The 20-changes limit is counted from the labels in the words, and it bounds how large one session's words and notes can grow.

## What it does not do (on purpose)

- It does **not** ask the model to read the change again or to check it against the other items. A change can contradict another item: that is yours; the builder never judged contradictions between items, and a changed item says **Changed by you**, never "understood".
- It does not edit the first description ("You asked for"), add a seventh item, or edit after approval (**Start over** and **Try again** remain).
- It is not in the command line's approval prompt (`skillforge build`): that is a terminal question, not a page.
- There is no Undo: change the item again. `spec.json` keeps every text you typed in `user_words`, also one you later replaced; `quotes` says which text backs each item now.
- One label-looking line in the **first description** or in an **answer** is not refused (only change text is); it can be read as a change label. It is your own text and nothing is trusted from it, but it can: make the page say **Changed by you** for an item you did not change; drop that label's text from the words `spec.json` keeps (`person_words` takes it off); and, with 20 such lines, make every real change answer "You have changed this requirement 20 times already".
- **Left after slice CO (found by the reviews of slices CM and CN and by the fourth walk; ruled on purpose, or not worth a change):**
  - The lone-surrogate refusals do not use the same words: an answer and a cited place get our own sentences; the first description, the focus and a change get the validator's own. All are a 422 and nothing is written.
  - The letters-or-digits check is for the goal, the failure behavior and the acceptance criteria only: an input, an output or a rule made only of punctuation (`...`) is still kept.
  - The goal and the failure behavior are not tested for "none" by the checklist (a model's `None.` as the failure behavior passes: it has letters). The "none" words are the ones above: another spelling (`not available`, `none at all`, a word of another language) is read as an ordinary entry.
  - Escape is ignored while a save is on its way, on purpose. What the keyboard focus does after a 409 reload, and when you tab away during a save, was read from the code and the tests but not heard in a real screen reader.
  - A criterion that is too short or only punctuation is still numbered (AC1, AC2, ...) and covered by a test, as long as one other criterion counts. `none stated` and `no constraints` are "none" only for the quality checks: a criterion that is one of them is numbered but left out of "Done when".
  - The ten-character count of a goal or a failure behavior typed on several lines is made after the lines are joined with one space, so it can be a little less than the characters you typed.
- Skill and agent requirements both work; the other kinds have no items and are never awaiting approval. The hosted version gets the same route (no model call, nothing written on the server's disk), untried on a real host.

## Code and tests

- `build/requirements.py`: `read_change`, `apply_change`, `changes_made`, `edited_items`, `label_change`, `CHANGE_RULES`, the limits. `build/models.py`: `BuildError` (moved there so the two files do not import each other).
- `builder/service.py::change_requirement`; `api/builds.py`: the route and its body (`ChangeBody`).
- Web: `RequirementCard.tsx` (the buttons and the box), `LostChangeNotice.tsx` (the notice of a change that was too late; the page `app/builder/[id]/page.tsx` keeps it), `lib/builder.ts` (`CHANGE_HINT`, `canSaveChange`, `isChanged`), `lib/api.ts` (`changeRequirement`).
- Tests: `tests/test_requirement_none.py` (one definition of none, for the checklist and the change), `tests/test_surrogate_bodies.py` (a lone surrogate in a start, an answer or a change), `tests/test_cited_place_surrogate.py` (a lone surrogate in a cited place), `tests/test_none_everywhere.py` (the two older "none" lists, `n.a`, the outputs question), `tests/test_words_not_punctuation.py` (letters or digits), `tests/test_requirement_change.py` (the rules), `tests/test_requirement_change_api.py` (the whole conversation over HTTP, the race, the refusals, the limits), `tests/test_accounts_isolation.py` (another person's session), `RequirementCard.test.tsx`, `LostChangeNotice.test.tsx` and `builder.test.ts` (the page), the Builder steps of `frontend/e2e/run.mjs` (real Edge, fake model), and guards in `tests/test_docs_facts.py` (this page names the route, the limits and the sentences the code really has).
