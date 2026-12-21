# Slice CO: the 409 notice and the small things left after slice CN (design)

Date: 2026-12-21. Owner's words: "Work as of your own" (the owner left the choice of the next step to me). Everything below is
a ruling I made; each one says what it costs if wrong. Local use only; no deployment. This slice changes no model prompt and
adds no library.

## Why

Slice CN's two reviews and the fourth walk left a short list ([edit-requirement.md](../../edit-requirement.md), "Left after slice
CN"). The biggest item is the **409**: a person types a change, someone approves the same session in another tab, and
**Save change** answers 409. The page then loads the session as it is now (a build that is working) and says nothing, so the
sentence the person typed is gone without a word. The others are small gaps in the same area.

## What changes (six items, two sides)

### Backend

**B1. A lone surrogate in a cited place is a 422.** `StartBody.evidence_nodes` is a list of strings with no length limit on the
elements. A hand-made start with `repo` set and a lone surrogate (half of an emoji) in one element answers 201, and then every
read of that session answers 500 (the text cannot be written as UTF-8). Fix: the same check `AnswersBody.checked` makes, in the
`short_nodes` validator, with the same words: `an answer has a character that cannot be saved (half of an emoji, for example)` is
for answers, so the cited-place check says `a cited place has a character that cannot be saved (half of an emoji, for example)`.
Refused in words (422), nothing created. Cost if wrong: a valid place is refused; a place is a file path or a function name, so
it never holds a lone surrogate.

**B2. One definition of "none" for the older lists too.**
- `build/architect.py` drops a "none" criterion before the architect model sees the criteria. It drops only the exact word
  `none`. After: it drops every criterion for which `requirements.is_none_word` is true (so `None.`, `N/A`, `not applicable`,
  `nil` go too).
- `build/quality.py::is_none_like` has its own set. After: `is_none_like(text)` is true whenever `is_none_word(text)` is true,
  **plus** the two phrases only it knows (`no constraints`, `none stated`), with the same ignoring of case, spacing and closing
  marks (` .,!;:`). It must still be false for `none of the files`. Cost if wrong: a real criterion such as `no` is dropped; a
  criterion that is only `no` is not a criterion.

**B3. More ways to write "none", and the outputs question says it.**
- `NONE_WORDS` also holds `n.a` and `n / a` (so `N.A.` and `n / a` count, after the closing full stop is stripped and spaces are
  collapsed by `normalise`).
- The outputs question (the skill's `QUESTIONS["outputs"]`) gets one more sentence: a skill has to produce something, so "none" is
  not an answer to this question. A person who truly wants no output is then told why, before the third round.

**B4. An item made only of punctuation is not an answer.** `check_completeness` counts length only: a goal of `..........`
passes. After: the goal, the failure behaviour and the one acceptance criterion that counts must each hold **at least 3 letters
or digits** (`str.isalnum`, so any alphabet counts) in addition to their length. The refusal of a change says so: the goal and
failure-behaviour sentences of `CHANGE_RULES` and the criteria sentence name it ("some of it must be letters or digits"). Cost if
wrong: a goal in a script whose characters `isalnum` does not count; every writing system of text `isalnum` counts, and a
person who types only symbols is told to write words.

### Web

**F1. A change that could not be saved says so (the 409 notice).** When **Save change** answers 409 and the session is loaded
again and is no longer waiting for approval, the page shows a notice **above the cards** and keeps the typed text in it:
- Title `Your change was not saved`.
- Body: the build had already been started (the requirement was approved somewhere else), so the item was not changed; the text
  you typed for **<item name>** is kept here so you can copy it.
- The typed text itself, in a read-only block that keeps line breaks (`whitespace-pre-line`), with a scroll when it is long.
- A **Dismiss** button. Nothing else dismisses it. It is not shown when the 409 left the session still waiting for approval (the
  box stays open with its sentence, as now) and not for any other error.

How it reaches the page: `RequirementCard` gets a new **optional** prop `onLost?: (lost: { label: string; text: string }) => void`.
The card calls it just before `onSession(next)` in the 409 branch, with the item's label and the typed text. The page
(`app/builder/[id]/page.tsx`) keeps the notice in its own state and renders it. The other cards are untouched. Cost if wrong: a
notice stays on screen after the person has no use for it; it is one click to dismiss.

**F2. The focus goes back only if the person did not move it.** After a box closes, the focus returns to the item's **Change**
button only when the focus is nowhere (the page body) or still inside the card. If the person moved it to something outside the
card during a save, it stays where they put it.

**F3. Escape and IME.** Escape cancels from the box, from **Save change** and from **Cancel** (a keydown anywhere in the open
item's block), still not while a save is in flight. Escape pressed while an IME composition is open (`isComposing`, or key code
229) does not close the box: that Escape belongs to the input method.

**F4. Two test gaps.** `aria-describedby` of the textarea links to the over-limit line when the text is over the limit (a test
that fails if it is hard-coded to the hint only). The web tests that "type" 5,001 characters describe a state a browser cannot
reach (the box has `maxLength`); they are renamed to say the text is **prefilled** over the limit, and one test shows that a
long paste is cut at 5,000.

### Browser suite (real Edge, fake model; written by the owner of this slice, not by the QA agents)

A new step: open a change, approve the same session through the API in the background, press **Save change**: the notice appears
with the typed words and the item name; the cards show the working build; **Dismiss** removes it. And the older focus step waits
for the focus (`waitForFunction`) instead of reading it right after the save.

## What this slice does NOT do (on purpose)

- It does not change the default `canary --runs` (the owner's choice, and it costs model calls).
- It does not make the three lone-surrogate refusals use the same words (cosmetic).
- A label-looking line in the **first description** stays as it is (a non-goal since slice CM).
- Escape during a save is still ignored.
- No live-region announcement for the notice beyond what the `Alert` component already does.

## Tests (named by what breaks them)

- B1: a start with `repo` and a lone surrogate in `evidence_nodes` answers 422 with the cited-place sentence and creates no session;
  a normal list still answers 201.
- B2: the architect prompt holds no criterion that is a none word; `is_none_like` is true for `None.`, `N/A`, `not applicable`,
  `nil`, `no constraints`, `none stated`, false for `none of the files`.
- B3: `is_none_word("N.A.")` and `is_none_word("n / a")` are true; the outputs question text says none is not an answer; a
  spec whose outputs are `N.A.` is missing `outputs`.
- B4: a goal of ten full stops is missing `goal`; `failure_behavior` of `?????` is missing; a criterion of twelve dashes does
  not count; a goal in another alphabet (Chinese, Arabic) of enough characters passes; the change refusal names letters or
  digits.
- F1 to F4: component tests (React Testing Library) and the browser step above.
