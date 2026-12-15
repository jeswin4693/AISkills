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
- [ ] Docs: roadmap, README, audit row 10, this plan's Result. One fresh review. Then ask before pushing.
