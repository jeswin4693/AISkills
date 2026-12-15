# Slice CA: stale docs and the false statements the product prints (plan)

> For agentic workers: use superpowers:executing-plans (native, inline). Steps use `- [ ]`.

**Goal:** the product and its docs stop saying what the code does not do (and stop denying what it does).
**Spec:** [2026-12-15-stale-docs-design.md](../specs/2026-12-15-stale-docs-design.md). **Audit:** item 10 of [the audit](2026-12-14-limits-audit.md).
**Tests:** backend `/c/dev/venvs/aiskills/Scripts/python.exe -m pytest -n 6 -p no:cacheprovider <files>` from `backend/` (never add `-q`: `pyproject.toml` has it); web `NEXT_TELEMETRY_DISABLED=1 npx vitest run <files>` from `frontend/`.

## Global constraints

- Check a claim (code or a probe) before changing a word. A check that gives no answer leaves the doc as it is and is written in the Result.
- An old roadmap or history row is never rewritten: it gets "(built later: slice X, ...)".
- `cli.py` is CRLF: edit single lines only. Docs are LF.
- No number of migrations or tables is stated in a doc any more (it goes stale); the guard test names the tables instead.

## Review Focus

- A rules file inside a copy that is over 200,000 bytes, or `.claude/CLAUDE.md`: the note must still say it is not read (the note is shown for every link, so it is a fixed true sentence).
- A link whose copy holds NO rules file: no wrong claim that rules were read.
- The page's sentence for a link must not say "no rule lines are sent" in any form.
- A table added later without a paragraph in `database.md` must fail a test.

## Task 1: the three false statements (test first)

**Files:** `backend/skillforge/builder/plans.py` (`GITHUB_COPY_NOTE`), `backend/skillforge/cli.py` (line ~744), `frontend/src/lib/plan.ts` (`sentSummary`);
tests `backend/tests/test_plan_api.py`, `backend/tests/test_cli_github.py`, `frontend/src/lib/plan.test.ts`.

- [ ] Backend RED: in `test_plan_api.py` replace the old note test with `test_a_link_whose_copy_holds_a_rules_file_reads_its_rules_and_does_not_say_it_was_not_downloaded`: serve `SMALL` plus `CLAUDE.md` (two bullets) and `AGENTS.md` (one bullet) with `no_ai: True`; assert `doc["rules_found"] == 3`, every rule's source is `CLAUDE.md` or `AGENTS.md`, and no note contains "are not downloaded". Add `test_the_note_for_a_link_names_what_a_copy_really_leaves_out` (the note names `.claude/CLAUDE.md` and "200,000 bytes", and keeps the word "top"). Add the same two assertions for the command in `test_cli_github.py` (`plan ... --no-ai` on a served archive with `CLAUDE.md`: stderr says the note, stdout lists the rules). Run: expect FAIL.
- [ ] Web RED: `plan.test.ts` `sentSummary` for a link: `toContain("CLAUDE.md / AGENTS.md at the top")`, `toContain(".claude/CLAUDE.md")`, `not.toContain("no rule lines are sent")`. Run: expect FAIL.
- [ ] GREEN: `GITHUB_COPY_NOTE` becomes an f-string from `github.MAX_DOC_FILE`; `cli.py` uses it (import from `.builder.plans`); `plan.ts` link sentence.
- [ ] Break checks (see Task 5).

## Task 2: `database.md` (12 tables) and the two guards

**Files:** `docs/database.md`; new `backend/tests/test_docs_facts.py`.

- [ ] RED: `test_every_table_is_described_in_database_md` (each name in `Base.metadata.tables`, with `user_models` and `users` imported, appears backticked in `docs/database.md`); `test_no_document_holds_an_unfilled_template_placeholder` (no `{N[` and no `{N['` in `docs/*.md`, `README.md`). Expect FAIL on 7 tables and `trace-page.md:121`.
- [ ] GREEN: write the 7 paragraphs from the models (`suggest_runs`, `users`, `user_models`, `plan_sessions`, `task_runs`, `task_checks`, `task_applies`); drop "Two migrations exist now"; fill or reword `trace-page.md:121`.

## Task 3: the stale statements in docs (each checked above)

`api.md:155`, `ui.md:87`, `differentiators.md:99`, `install-packages.md:14`, `task-plan-page.md:61`, `suggest.md:22` (providers), `README.md` (Node line 19; the MCP builder lines 51, 57, 120; line 549 workspaces; lines 402, 414 per-person limits), `enforcement.md:12`, `suite.md:67`, `github-link.md:101`, the four docs that repeat the rules-files claim (`cli-github-links.md:39,49`, `github-link.md:106`, `task-plan-page.md:33`, `README.md:313`), `roadmap.md:42` (row AA).

## Task 4: old rows get a pointer

`roadmap.md` rows 23, 26, 44, 48, 60 and the "next slices" sentence in row D2; `README.md` where a section says "Not built" about what a later section built.

## Task 5: gates

- [ ] Deliberate breaks of Task 1 and 2 (note back to the old text; the page sentence back; the guard tests with a table removed from the doc).
- [ ] Whole backend suite (`-n 6`, exit code kept), `npm test`, `npm run typecheck`, browser suite on side ports 3100/8100 (rebuild first; the plan page text for a link is in the page).
- [ ] Docs: roadmap, README, audit row 10, this plan's Result. One fresh review. Then push (the owner, 2026-12-15: "push it after the final tests pass").

## Result (2026-12-15)

Built in five tasks, test-first, on `main` (the owner's one-branch rule), with the independent review's fixes in their own commits.

| Check | Result |
|---|---|
| Backend, the whole suite (`-n 6`, no `-q`, exit code kept) | **9,301 passed, 42 skipped, 0 failed** (slice BZ ended at 9,290). The run before the review fixes: 9,297 passed. |
| Web unit tests, typecheck | **1,035 passed** in 50 files (BZ: 1,035; one test changed, none added), `npm run typecheck` exit 0 |
| Browser suite (Edge, side ports 3100 and 8100, the real API, rebuilt first) | **215 passed, 0 failed** |
| Deliberate breaks | **32 caught**: 12 on the first build, then 21 against the code after the review fixes (20 caught, 1 changes nothing false). Two needed work: break 17 never ran (its anchor text had moved, so it was re-anchored and caught), and break 19 was NOT caught, which showed the review's fix 2 had no guard (see below). |
| Independent review (a fresh reader, read-only, 34 tool calls, 170k tokens) | 0 Critical, 4 Important (all fixed, each reproduced first), 8 Minor (6 fixed with them, 1 stated, 1 is this Result) |

### What the audit missed

The audit's agents only read the documents. Checking each claim against the code found two that were wrong (`how-it-works.md:128`: the guide really has no function graph; `repository-page.md:88`: cite and refresh are not on a page) and one that was worse than stale: **a copy made from a GitHub link keeps `CLAUDE.md` and `AGENTS.md`** (`guide/docs.py::is_doc_path` takes them as doc files, `rules.RULE_FILES` reads them, 3 rules read from a probe archive), while the plan's note, `plan --help` and the page's "what is sent" sentence said they are not downloaded and that no rule lines are sent. The old test used a copy that held a `CLAUDE.md` and still asserted "not downloaded": it pinned the wording, not the fact. What a copy really leaves out is now said and tested one claim at a time: `.claude/CLAUDE.md`, a symbolic link, a rules file over 200,000 bytes, any document past the first 60.

### Final review

| # | Finding (reproduced by me first) | Fix |
|---|---|---|
| I1 | **A regression of mine.** `plan` on a plain folder imported the builder and SQLAlchemy only to print the note | The note is fetched in the link branch only (`rules_note=True`); a child-process test |
| I2 | My `database.md` sentence said `0006` uses `batch_alter_table`; only its comment mentions it (`0003` and `0004` call it). The older how-to advised a rebuild the project's migrations avoid on purpose (it cascade-deletes rows) | Sentence and how-to corrected; **then a guard** that reads the migrations with `ast` and compares (added after break 19 was not caught) |
| I3 | Two more copies of the false claim: `task-plan-page.md`, `cli-github-links.md` | Corrected |
| I4 | The note was still false for a rules file that is a symbolic link (the unpacker skips every link) | Wording "keeps a CLAUDE.md or AGENTS.md ... but not ... a symbolic link"; a test builds such an archive |
| M1 to M5, M8 | "holds" implied the files exist; the table guard could pass with no paragraph; the placeholder guard missed near shapes and most files; migration lists incomplete; older "source files only" lines; `api.md` hotspots | All fixed (they were the same sentences as an Important one, or one-line guards) |

**Deferred minors:** (M6) a plan saved before this slice keeps the old note in its stored notes (local data only, nothing re-reads it as a claim).

### Rulings I made

1. Worked on `main` (the owner's one-branch rule), no per-task subagents, one fresh review at the end. Cost if wrong: none seen.
2. `agent-builder.md:61` stays: the audit's "a live-built agent exists" is unconfirmed (the library holds `sec-pr-reviewer`, but nothing records which model wrote it). Cost if wrong: one doc sentence.
3. `how-it-works.md:128` and `repository-page.md:88` stay, because they are still true.
4. Old roadmap rows keep their text and gain a pointer ("built later: slice X"), not a rewrite.
5. No document states a number of migrations or tables any more (a number goes stale the next day); a test fails if one comes back.
6. The README's "limits set per person" stays: custom per-person limits are still not built (`person-limits.md`).
7. Fixed the six Minor findings that touched the same lines as an Important one, instead of only listing them. Cost if wrong: a little more to read in the diff.
8. Break 15 (the document limit 60 to 600) is an equivalent change: the note and the test both read one constant, so nothing becomes false. No test added; the typed-in copy of the number is break 5, which is caught.

### Stated, not fixed

- The search for stale phrases is not exhaustive: about 180 documents cannot be proven clean by search.
- Tests of the 60-document limit build their archive from the constant, so they follow the limit; they do not pin the number 60.
- `graphify-out/` appeared in the working folder during the session (not made by this slice); it is not committed.
