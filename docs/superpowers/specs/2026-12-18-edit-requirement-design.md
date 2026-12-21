# Change one item of the requirement in the Builder (slice CM)

Date 2026-12-18. Owner's option C of three (A was slice CI, B was slice CK). The owner said "do those" on 2026-12-18, which is a go-ahead without further questions, so the calls below are mine and are listed as such.

## Intent and why

The Builder reads the person's words, fills a checklist of six items (goal, inputs, outputs, constraints, acceptance criteria, failure behavior) and shows it on **Check the requirement**. If one item is read wrongly the person today can only
**Start over**, which throws away every answer they gave and costs another round of model calls ([ui.md](../../ui.md), "The Builder cannot edit a requirement"). They should be able to fix the one item that is wrong and approve.

## What the person sees

On the card, each item gets a **Change** button. It opens a text box under that item holding the item's present text (a list item per line). **Save change** replaces the item; **Cancel** closes the box.
A changed item carries the label **Changed by you** and its "Your words" block shows the text they typed. **Approve and build** works as before. Nothing is built until it is pressed.

```
Rules it must respect                                   [Change]
  - never edit a file
  Your words: "It must never edit a file."

Rules it must respect  (editing)
  [ never edit a file                         ]
  [ always show amounts with two decimals     ]
  One rule on each line. Say "none" if there are none.
  [Save change] [Cancel]
```

## How it works (all in code, no model)

- `POST /api/builds/{id}/requirement` with `{slot, text}`. Allowed only while the session **awaits approval** (409 otherwise, also when an approval won the race), for the session's own person (404 for another's or an unknown id, like every route).
- Code reads `text` into the item the way the model's items are read: a **list** item (inputs, outputs, constraints, acceptance criteria) is one entry per non-blank line (a leading `- `, `* ` or `• ` is dropped, at most 20 entries, each at most 500 characters); a **single** item (goal, failure behavior) is the lines joined into one sentence (at most 1,000 characters). A plain "none" (`none`, `n/a`, `nothing`, `no`) is the entry `none` for inputs and constraints only (the two items that accept it).
- **The text is the person's own words, so it is its own evidence.** It is appended to the session's words behind a label code writes (`[change to constraints] ...`, never shown, never counted as their words: `person_words` takes it off, like the label of an answer), the item's quote becomes the text, and the same `quote_is_theirs` rule that judges every model quote must accept it, or nothing is saved.
- **Completeness stays a checklist in code.** After the change the whole requirement goes through `check_completeness`; a change that would leave the item missing (a goal under 10 characters, outputs that are only "none", acceptance criteria that are all under 10 characters, a failure behavior under 5) is refused in words, naming the rule, and the saved requirement is untouched.
- The change is one conditional write under the same lock as answer and approve (`status = awaiting_approval`), so a change and an approval cannot both win, and a change cannot reach a build that has started.
- A note is added to the session's notes (`constraints: you changed this item yourself; your words now back it (no model was asked)`), the session view says which items were changed (`edited`, read from the labelled lines of the words, so no new column and no migration), at most 20 changes per session.

## Goals

1. Fix one wrong item without starting over, at no cost in model calls or allowance.
2. Keep every promise the builder makes today: every item has a quote that is the person's own words and that code verified; completeness is decided by code; spec.json keeps the words next to each item.

## Non-goals

- Editing the first description ("You asked for"), adding a seventh item, or editing after approval (the build has started; **Start over** and Try again remain).
- Asking the model to re-read the change, or to check the change against the other items (a person's contradiction between two items is theirs; the builder never judged those).
- The command line's approval prompt (`skillforge build`): it is a terminal question, not a page; stated, not built.
- Undo: the person changes the item again.

## Anti-goals

- A changed item must never read as if the model understood it: it says **Changed by you**.
- No change may make the requirement incomplete (the checklist stays the only judge) and nothing the model wrote may stand behind a changed item.

## Approaches considered

1. **Replace the item, judged by code (chosen).** Free (no call), instant, deterministic, and the invariant holds by construction because the person's text is its own quote. Cost: the text is taken as typed, so a change can contradict another item; the model is not asked to notice.
2. **Add a correction to the words and read them again with the model.** Keeps one path for every requirement, but costs a round of calls and allowance, and a model can ignore or half-apply the correction (the second walk's finding W1 was exactly a model losing an answer); a change would not be certain to appear.
3. **One text box for the whole requirement, read again.** The most freedom, the least control: it gives up the item-by-item checklist that is this product's point.

## Constraints

Skill and agent kinds share the six items and the spec shape (`RequirementSpec`), so both are covered; the other kinds have no items and are never awaiting approval. The hosted version gets the same route (no model call, nothing written on disk), untried on a real host. Offline tests only.

## Calls I made (not agreed, for the owner to read)

- Limits: 20 entries, 500 / 1,000 characters, 20 changes per session, and the bullet characters dropped.
- A separate label `[change to <slot>]` rather than reusing `[answer to <slot>]`, so a change is never mistaken for the answer to a question (`settle_none_answers` reads answers only).
- "Changed by you" is read from the words, not stored in the requirement, so the saved `spec.json` keeps its shape.
- The route name `requirement` and one request per item (not several items at once).
