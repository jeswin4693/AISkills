# Slice CH: the approval phrase works in the editor extension (design)

Approved by the owner on 2026-12-17 ("Then build that", after the three options below were put to them).

## Why

Audit item 2's run in the VS Code extension ([hook-manual-run.md](../../hook-manual-run.md)) found that **the approval recorder never records an approval typed in the extension's chat box while a file is open**. The extension puts the editor's own note in front of what the person types, and the hook receives both as one string (measured twice, 2026-12-17, extension 2.1.351):

```
<ide_opened_file>The user opened the file c:\dev\hook-run\chatbox\notes.txt in the IDE. This may or may not be related to the current task.</ide_opened_file>\napprove task-5ed0a76b design
```

The recorder accepts a prompt only if the whole of it is the phrase, so it refuses this one, and the guard keeps saying "type exactly: approve <task> <phase>": a silent dead end. In a terminal (`claude -p`) the phrase arrives alone, which is why every earlier proof passed. The owner works in the extension, so the approval step of a tier 2 or 3 plan did not work in their own editor.

## Goals, non-goals, anti-goals

- **Goal:** the phrase, typed in the extension with a file open or a selection, records the approval.
- **Non-goal:** loosening what counts as the phrase. What the person types must still be, in full, `approve <task> <phase>`.
- **Anti-goal:** an approval recorded from text the person did not type as the phrase (a sentence that holds the words, the words followed by more text, a pasted block that ends with them).

## Approaches (the owner chose A)

- **A. Take off the extension's own leading blocks, then require the rest to be exactly the phrase.** Chosen.
- B. Accept the phrase as the last line whatever comes before it. Rejected: a pasted message that ends with the phrase would count.
- C. Change no rule, only the refusal message ("close all tabs or use the terminal"). Rejected as the whole answer: the extension stays awkward and "closing every tab removes the note" was never measured.

## The rule (A)

`typed_text(prompt)` returns the prompt without the blocks `<ide_NAME>...</ide_NAME>` at its very start, each taken off together with the spaces and line breaks right after it. A block counts only when:

- it starts the text at its **first character** (spaces before it make it not count), and its tag name is `ide_` followed by 1 to 30 lower-case letters or underscores (the opening tag is at most 40 characters);
- its closing tag `</ide_NAME>` is found (the first one), so a closing tag inside a selection ends the block early and what follows is no longer the phrase: **it fails closed**;
- there are at most 8 of them.

`phase_of` then applies the rules it always had to what is left: at most `MAX_PROMPT` (400) characters (so the phrase followed by 5,000 spaces stays refused: the length limit is the rule), spaces and line breaks at the two ends ignored, and a full match of `approve <this task> <phase>`. `near_miss` looks at what is left as well, so a typo after a long selection still gets the one fixed line, and a selection that merely contains the words does not. Everything else stays as it was: the marker, the hash, the policy, the one printed line, never blocking a prompt, no new library, no program started.

Nothing is stripped from the end, from the middle, or under any other tag (a `<task-notification>`, a `<system-reminder>`, `<IDE_...>`).

## Consequences

- The recorder is a **new revision** (the catalogue pins each script by hash): revision 2. The first one is safe and only older, so it stays described as the guard's first revision does (`earlier`); a suite built before this slice keeps working in a terminal and must be **built again** to work in the extension.
- Wording that says "the whole prompt is exactly ..." changes to "what you type is exactly ... (the lines your editor puts in front, such as the open file, are ignored)": the suite's README, the Task Plan page's note, the docs.
- Limits, said plainly: only blocks at the start are read; a selection longer than the event limit (1,000,000 bytes) is refused; a form of editor context that is not an `<ide_...>` block at the start is refused (with the near-miss line when the typed words are there); the form of a selection block as a hook receives it was not measured (the rule does not depend on it); the recorder still cannot tell typed text from any other text that reaches it.

## Verification

Tests first (the exact string from the owner's log, a selection, two blocks, the refusals above, a long selection, a hostile closing tag, time bound). Deliberate breaks of the rule. Every gate (`scripts/gates.py --live`). A real `claude -p` run with the owner's exact string as the prompt. **The owner repeats the 5-minute chat-box check once** (a file open, a selection, no file open): that is the proof, because only a person can type in the extension.
