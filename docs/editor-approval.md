# The approval phrase in the VS Code extension (slice CH)

Design: [2026-12-17-editor-approval-design.md](superpowers/specs/2026-12-17-editor-approval-design.md). Plan: [2026-12-17-editor-approval.md](superpowers/plans/2026-12-17-editor-approval.md). Found by audit item 2: [hook-manual-run.md](hook-manual-run.md). The rest of the approval flow: [approval-marker.md](approval-marker.md).

## In plain words

A plan's phase (the design, the review) can need **your** approval before Claude goes on. You give it by typing `approve <task> <phase>` in the chat. A small program (the **recorder**, a `UserPromptSubmit` hook) sees what you send and, when it is exactly those words, writes a marker file that holds a fingerprint of the file you approved. The **guard** keeps the later files locked until that marker exists.

In the terminal that worked. **In the VS Code extension it did not**, because the extension puts a note in front of what you type (which file you have open, or what you selected) and the recorder wanted the *whole* message to be the phrase. You typed it, nothing was recorded, and the guard kept saying "type exactly: approve ...": a dead end with no error. Think of an ERP approval button that ignores your click because the app stamped extra text on it.

## What was measured

The owner typed `approve task-5ed0a76b design` twice in the extension's chat box (2026-12-17, extension 2.1.351) with `notes.txt` open. A logging hook wrote what it received, both times, 186 characters:

```
<ide_opened_file>The user opened the file c:\dev\hook-run\chatbox\notes.txt in the IDE. This may or may not be related to the current task.</ide_opened_file>\napprove task-5ed0a76b design
```

The chat's own transcript shows the extension sends two text blocks (the note, then the typed words); the hook receives them joined by a line break. The real recorder ran, printed `not recorded: that is not exactly the approval words`, and wrote nothing. No selection block was seen (nothing was selected, or the extension did not add one), and the case with no file open was not measured.

## The rule now

`typed_text(prompt)` in `hookcatalog/scripts/record_approval.py` takes off the blocks `<ide_NAME>...</ide_NAME>` at the **very start** of the prompt, then the old rules apply to what is left, unchanged: at most 400 characters, spaces and line breaks at the two ends ignored, and a full match of `approve <this task> <phase>`.

A block counts only when:

- it starts at the first character (a space before it, or text before it, and nothing is taken off);
- its tag is `ide_` plus 1 to 30 lower-case letters or underscores (not `system-reminder`, not `task-notification`, not `IDE_...`);
- its closing tag is found, and **the first closing tag ends it**, so a closing tag inside a selection ends the block early and the rest (the extension's own trailer and what the person typed) is no longer the phrase: it fails closed;
- there are at most 8 of them.

`near_miss` (the one fixed line for a slip such as a full stop or a capital letter) looks at what is left too: a typo after a long selection still gets the line, and a selection that only contains the words does not make the recorder speak.

What did **not** change: the phrase, the marker and its six keys, the fingerprint of the file, the guard, the one line it prints, never blocking a prompt, no program started, no network, no new library.

## Consequences

- The recorder is **catalogue revision 2**. The first one is safe and only older, so it stays in `earlier` (a suite made before this slice is still described, as the guard's first revision is). It still works in a terminal; to work in the extension a suite must be **built again** from the plan.
- The suite's README and the Task Plan page now say that what you type must be exactly the words, and that the lines an editor puts in front of your message (the open file) are ignored.
- The model-facing text ("the person types exactly ... and nothing else in that message") is unchanged: it is true from the typist's side, and the model only relays it.

## Limits, said plainly

- Only blocks at the start are read. A form of editor context that is not an `<ide_...>` block at the very start (another tag name, text before it, a block at the end) is refused, with the fixed line when the typed words are there.
- A selection block as a **hook receives it** was not seen. The rule does not depend on its exact form, only on its being an `<ide_...>` block that closes with its own tag; if the extension uses another form for a selection, the approval would be refused again and this doc is where to look.
- A prompt over the event limit (1,000,000 bytes) is not looked at.
- **The recorder knows a block by its tag, not by who wrote it.** A pasted `<ide_x>any text</ide_x>` followed by the phrase records an approval, which the first recorder refused. It adds nothing the exact phrase alone did not already allow (the phrase must still be all that is left), and it is the narrow form of the option the owner did not choose ("accept the phrase as the last line"). The suite README and the page notes now say so.
- **A typed closing tag can eat typed text.** If a selection holds `</ide_selection><ide_x>` and the person types `see </ide_x>` and then the phrase, the phrase is what is left and records. The person did type the phrase last; the sentence "what you type is exactly the phrase" is then not strictly true of that odd message.
- **A suite saved before this slice still carries the first recorder.** The catalogue and the plugin checks still accept it (it is safe), and nothing on any page tells the person it records nothing in the extension; the way out is to build the suite again from its plan (a terminal run still works). A warning when a saved suite carries it was weighed and not built: it needs a second kind of result in the plugin validator, which today only passes or fails a hook.
- The recorder still cannot tell typed text from other text that reaches it (documented in [approval-marker.md](approval-marker.md)): this slice adds no way to forge an approval that did not exist (what is left must still be exactly the phrase, after a block the extension's own trailer and the real closing tag must have closed), but it does mean a prompt that begins with a well-formed `<ide_...>` block followed by the phrase now counts.

## Tests and deliberate breaks

- `tests/test_record_approval_editor.py`, 51 tests, run against the real script as a child process: the owner's exact string; a selection holding angle brackets and the words; two blocks; a 50,000 and a 900,000 character selection; eight blocks; the refusals (a polite word, a full stop, words after, a capital, the phrase then the block, text then the block, a space before the block, other tags, capitals in the tag, an unclosed block, a block closed by another tag, nine blocks, a name too long, a space in the tag, the same tag twice, a closing tag inside a selection with the phrase after it); silence for a selection that only contains the words, an unclosed block 100,000 times, fifty thousand closed blocks and a selection over the event limit (each under 15 s); and the function's own table. They failed first (24 of them) and pass now.
- `test_enforce_catalogue.py`: the recorder is revision 2 and the first one is still described. `test_suite_approvals.py` and `suite.test.ts`: the README and both page notes say the open-file lines are ignored.
- **14 deliberate breaks of the recorder, 13 caught, 1 an equivalent mutant (removed):** blocks taken off anywhere; any tag name (two ways); no limit on blocks; the last closing tag instead of the first (caught by the two hostile closing-tag tests and the nesting one); the end stripped; `near_miss` reading the raw prompt; no length limit on what is left; the space after a block kept; spaces before the first block allowed; the name too long; `match` instead of `fullmatch`; an unclosed block taken off; any closing tag. The one survivor was the `ide_` prefix enforced twice (a gate and the name pattern), so breaking either alone changed nothing; one gate now remains.
