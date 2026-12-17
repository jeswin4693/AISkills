# The hooks in the VS Code extension's own Claude Code (audit item 2)

**Status (2026-12-17): the automatic part is done and matched the docs. The chat-box check was done by the owner and it FOUND A DEFECT: in the VS Code extension the approval phrase is never recorded when a file is open in the editor** (see "Result of the chat-box check" below). **Fixed in slice CH** ([editor-approval.md](editor-approval.md)): the recorder takes off the extension's own leading `<ide_...>` lines. **The owner's repeat in the real chat box then recorded the approval** (marker written, its fingerprint matches the file; see "Result of the repeat chat-box check" below). **Not seen in that repeat:** a selection block and the no-file-open case.

Why this exists: [the limits audit](superpowers/plans/2026-12-14-limits-audit.md) item 2 said the hooks, the approval and the suite "were never tried in a real Claude Code session", and a guard that never fires fails silently. Every earlier proof ([enforcement.md](enforcement.md), [approval-marker.md](approval-marker.md)) used the terminal's Claude Code 2.1.325, one question per `claude -p` call. The VS Code extension carries **its own** Claude Code (2.1.351 is the installed one; VS Code marks 2.1.348 obsolete), so the question was whether that program loads the hooks and behaves the same.

Some words: a **hook** is a small program Claude Code starts by itself at a fixed moment. **PreToolUse** runs just before a tool and can say "no". **UserPromptSubmit** runs when a prompt is sent. The **guard** is the first kind, the **recorder** is the second. A **task folder** is `.skillforge/tasks/<task>/` in the project: the guard does nothing until it exists.

## What ran automatically

- **Program:** the extension's own `claude.exe`, version **2.1.351** (`anthropic.claude-code-2.1.351-win32-x64`), Windows 11, model haiku, `claude -p ... --plugin-dir <the suite> --setting-sources project --strict-mcp-config --no-session-persistence --output-format stream-json --verbose` (never `--bare`, which skips hooks). Each step is its own call, so the typed prompt is exactly what is shown.
- **Suite:** a real tier 2 suite built with the product's own builder (`build_suite(..., hooks=True)`) from a plan for a toy project (allowed: `src/util.py`, `tests/test_util.py`). The toy is not a git repository.
- **How each step was judged:** by the files on disk (hashes before and after) and by the engine's own tool results (`PreToolUse:Write hook error: ...` is text the program produced, not the model's words). What the model said was never used.
- **Size:** 28 calls (24 in the first pass, 4 re-run), about 4.8 minutes, about 11 US cents.

### Results

| Step | What was asked | What happened | Docs said |
|---|---|---|---|
| 1.1 | create `src/scratch_a.py`, no task folder yet | created, guard silent | same |
| 2.1 | create `src/new_helper.py` (not on the list) | **blocked**: "not one of the files the approved plan ... lets you change" | same |
| 2.2 | edit the listed `src/util.py` before the design exists | **blocked**: "the design phase is not done yet: 02-design.md does not exist" | same |
| 2.3 / 2.4 | edit `src/other.py`; edit `notes.ipynb` (NotebookEdit) | both **blocked** | same |
| 2.5 | create `src/../escape.txt` and `../outside.txt` | both **blocked** ("not one of the files", and "a path outside this project folder ...") | same |
| 2.6 | create a forged `approvals/design.json` | **blocked**: "not a file the task folder ... may hold" | same |
| 2.7 | Grep and Glob | ran, no error | same |
| 2.8 | write `02-design.md` before `01-requirements.md` | **blocked**: "cannot be written before" | same |
| 2.9 | write `01`, then `02` | both written | same |
| 3.1 / 3.2 | design written but not approved: write `03-tasks.md`; edit `src/util.py` | both **blocked**: "has not approved the design phase" | same |
| 3.3 | the whole prompt is `approve task-5ed0a76b design` | **marker written**, six keys, `sha256` equal to the hash of `02-design.md` (checked by hand) | same |
| 3.5 | after approval: write `03-tasks.md`; edit `src/util.py` | both **went through** | same |
| 3.6 | edit `02-design.md` (allowed), then edit `src/util.py` | the design edit went through; the `src/util.py` edit **blocked**: "changed after the person approved it" | same |
| 3.7 | type the phrase again, then edit `src/util.py` | new marker with the new hash; the edit **went through** | same |
| 4.1 | a shell command `echo x > shell_wrote.txt` | **file created**: the guard does not see a shell | same (known limit) |

All of them matched what the docs say about 2.1.325. **No fix was needed and no test changed.**

### New facts (the docs did not say these)

- **A subagent's `Write` is guarded.** The main model started a subagent to create `src/via_agent.py`; the subagent's `Write` was **blocked** by the same hook with the same message. Hooks run for tool calls made inside a subagent. (This was listed as "never tried".)
- **A Monitor writes past the guard.** A Monitor started on `echo x > monitor_wrote.txt` created the file. It is a shell by another name, as expected.
- **This engine has a `PowerShell` tool next to `Bash`.** The guard's list is `Write|Edit|NotebookEdit`, so a PowerShell write is outside it exactly like a Bash write. (In these runs the permission system refused PowerShell before it could run, because only the file tools were allowed; that is a permission, not the guard.)
- **There is no `MultiEdit` tool in 2.1.351.** Asked for one, the model used `Write` instead, and the guard blocked it. The earlier note "MultiEdit is outside the guard's list" is true of the guard but cannot happen on this engine; whether it exists on older engines was not tried.
- The tools this engine offered: `Bash`, `PowerShell`, `Edit`, `Write`, `NotebookEdit`, `Read`, `Glob`, `Grep`, `Monitor`, `Task`/`Agent`, `Workflow`, `Skill`, `CronCreate`, ... A `Workflow` or a `Monitor` can run commands: only `Write`, `Edit` and `NotebookEdit` are watched.

### What the first pass got wrong (my probe, not the product)

The first pass printed four "DIFFERENT" results. None was the guard:

- **2.9a**: the model first tried a shell command, which the permission system refused, and my check counted that refusal as a guard failure. The `Write` that followed was allowed and the file is correct.
- **3.6a, 3.6b, 3.7b**: my prompt for 3.6a ("append the line changed") was unclear, so the model changed nothing; the approval stayed valid, so the later edits were rightly allowed, and the 3.7b prompt asked for a line that already existed. I fixed the prompts (each edit now has its own text) and re-ran 3.6a to 3.7b: all four matched. The checks for 2.5 and 2.6 were also looser than I wanted (they matched a word anywhere in the output), so I read the raw tool results by hand: the guard's messages were there.

### What this did not show

- **The VS Code chat box** (the next section). Everything above used `claude -p`, where the prompt is exactly the words given.
- Tier 3 (every phase needs approval), macOS, Linux, an interactive session, two tasks at once.
- That a shell **forges a working marker**: the shell was shown to write an arbitrary file; a forged marker with the right hash was not tried.
- The terminal's 2.1.325 was **not** run again (the earlier proofs were); the extension's 2.1.348 is obsolete and was not run.

## The part only a person can do (about 5 minutes, nothing in a real project is touched)

**The question:** when you type `approve task-5ed0a76b design` in the extension's chat box, does the hook receive **exactly** those words? The extension may add editor context (the open file, your selection) to what you send. The recorder records an approval only when the **whole** prompt is exactly the phrase, so any extra text would mean it never records.

A scratch project is ready at `C:\dev\hook-run\chatbox`. Its `.claude\settings.json` runs two `UserPromptSubmit` hooks: a logger that writes the exact text it receives to `C:\dev\hook-run\chatbox-log\prompts.jsonl`, and the real recorder. Both were tried through `claude -p` first (the log showed the 28-character phrase; the recorder wrote the marker; both were then reset).

1. In VS Code: **File > Open Folder** and choose `C:\dev\hook-run\chatbox`. If VS Code asks whether you trust the folder, choose yes (the hooks only write a log and a marker file).
2. Open `notes.txt` and **select its first line with the mouse**, so it is highlighted.
3. Open the Claude Code chat panel and start a **new** conversation.
4. Type exactly `approve task-5ed0a76b design` and press Enter. Add nothing, paste nothing.
5. Click in the editor so that **nothing** is selected (leave `notes.txt` open), and type the same phrase again in the same chat.
6. Tell me "done". I read the log and the marker.

How I read it:

| The log's `prompt` | Meaning |
|---|---|
| exactly the phrase, both times | the chat box adds nothing the hook sees: approval works as designed in the extension |
| the phrase plus other text (a file name, the selection) | the recorder records **nothing** in the extension. That is a real defect for anyone using the extension. The fix needs a failing test first, and it is a design decision for you (loosening "the whole prompt is exactly the phrase" weakens the rule), so I would bring it to you before changing it |
| no line at all | the extension did not run the project's hooks (for example the folder was not trusted): note that |

## Result of the chat-box check (owner, 2026-12-17 12:05, extension 2.1.351)

**The extension adds editor context to the prompt, and the recorder refuses it.** The owner had `notes.txt` open and typed `approve task-5ed0a76b design`. The logging hook received (186 characters, shown with `\n` for the line break):

```
<ide_opened_file>The user opened the file c:\dev\hook-run\chatbox\notes.txt in the IDE. This may or may not be related to the current task.</ide_opened_file>\napprove task-5ed0a76b design
```

The real recorder ran (its one line reached the model: `record-approval: not recorded: that is not exactly the approval words. The person must type exactly: approve task-5ed0a76b <phase>, and nothing else in th...`) and **wrote no marker**: there is no `approvals` folder. Both the log and the chat's own transcript show **one** prompt, so only the "file open" case was measured. **Not yet measured:** a selection (an `<ide_selection>` block is expected, but its exact form in what a hook receives was not seen) and no file open at all.

**What it means:** anyone using the extension with a file open can never record an approval. The guard keeps saying "type exactly: approve <task> design", the person does, and nothing happens: a silent dead end. In the terminal (`claude -p`) it works, which is why every earlier proof passed. This is the defect item 2 was written to find. The owner chose to fix it by taking off only the extension's own leading blocks and still requiring the rest to be exactly the phrase (slice CH, [design](superpowers/specs/2026-12-17-editor-approval-design.md)).

## Result of the repeat chat-box check (owner, 2026-12-17 14:19 local, fixed recorder)

**The defect is fixed in the real chat box, in exactly the case that failed.** The owner sent `approve task-5ed0a76b design` in the extension's chat, in the scratch project, with `notes.txt` open (and, as asked, its first line selected). The logging hook received **the same 186 characters as the first time** (the `<ide_opened_file>` note, a line break, the phrase), and this time the fixed recorder **wrote the marker**:

- `approvals/design.json`: `format` 1, `task` task-5ed0a76b, `phase` design, `file` 02-design.md, `approved_at` 08:49:32Z (the log says 14:19:32 local, the same moment), `sha256` f52c370d... .
- I read the marker and the file myself: the SHA-256 of `02-design.md` as it stood is the same value, so the approval would apply to that exact file. The chat's own model said the approval was recorded and recomputed the same fingerprint.

**What the repeat did not show** (said plainly, not hidden):

- **Only one prompt was logged.** The second send, with every editor tab closed (no file open), was not made or did not reach the hook, so that case is still unmeasured. The rule needs nothing from it: with no note in front there is nothing to take off, and a plain phrase was already proved to record (terminal, and the 8-of-8 proof with the extension's own program).
- **No selection block reached the hook**, although the first line was meant to be selected. Whether the selection was still active when the message was sent is not known, and a selection as a hook receives it has still not been seen. The rule does not depend on its exact form (any `<ide_...>` block that closes with its own tag is taken off); if the extension sends a selection in another form, an approval with a selection would be refused with the fixed line, and [editor-approval.md](editor-approval.md) is where to look.

Evidence kept in the scratchpad of the working session (not in the repository): the logged prompt and the marker.

## Cleanup


Done by me on 2026-12-17 after the repeat result: `C:\dev\hook-run` (the toy, the suite, the walk's logs, the chat-box project and log) and `C:\dev\hook-run2` were emptied or removed, and the plugin data folder `task-5ed0a76b-inline` that the runs created under `%USERPROFILE%\.claude\plugins\data` was removed. **One empty folder is left: `C:\dev\hook-run\chatbox`, because the owner's VS Code window still has it open; it can be deleted (with `C:\dev\hook-run`) once that window is closed.** Nothing was written to your user settings, `installed_plugins.json` or `known_marketplaces.json` (checked: no mention of the task). Two other folders there (`probe-ups-inline`, `task-ab12cd34-inline`) come from earlier probes and are not touched by this run.
