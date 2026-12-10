# Slice BM: permission suggestions for an approved plan (record)

Date: 2026-12-10. Design: [specs/2026-12-10-permissions-design.md](../specs/2026-12-10-permissions-design.md). Doc: [permission-suggestions.md](../../permission-suggestions.md).

## What was built

- **Rules** (`conductor/permissions.py`, new): `suggest(listed, sensitive)` makes the three lists; `rule(name)` is the one place a rule is made (`Edit(/<plain name>)`); `denied_by_net(name)` and `DENY_RULES` are the fixed net; `sensitive_names(plan, listed)` finds the sensitive files from the plan's own tier decision; `prove(files, name)` is the check; `not_run()` is the "Claude Code applied it" line.
- **Suite** (`conductor/suite.py`): builds `skills/<task>/files/suggested-permissions.json` in every suite, from the same list as `rules.md` and the hook's policy; adds the check and the not-run line to `check_suite`; a README paragraph; `describe()` gives the page a `permissions` object (lists, the files the net left out with its reason, the file's own text). The file is in `_data_files`. `suite.json` format stays 2: its `files` hashes already include the new file.
- **Shared names:** `sizing.SENSITIVE_SIGNAL` (the signal the tier decision writes and the permission rules read) and `enforce.rules_allowed` (the reader of `rules.md`, now used by two checks).
- **Page** (`lib/permissions.ts`, `components/plan/PlanPermissions.tsx`, `PlanSuite.tsx`, `lib/types.ts`): a block in section 7 between the files and the checks: the intro, the headline, the three groups, the sentence about the files the net left out, the exact settings text with **Copy**, where to save it, and what the rules do not do. The block is given a new key when the suggestion changes, so "Copied." never describes text that is no longer on screen.
- No route, no model, no migration, no new library.

## Tests

- **Order:** the design came first and was written from real Claude Code runs (seven facts); then `test_permissions.py` and `test_suite_permissions.py` were written and run to see them fail for the right reason (the module did not exist); then the module. The web tests (`permissions.test.ts`, `PlanPermissions.test.tsx`, the new block of `PlanSuite.test.tsx`) were written before the rules module and the component, and the component test file was run once to see it fail on the missing component. The web rules test was not run on its own before `lib/permissions.ts` existed; the deliberate breaks below are what show those tests can fail.
- **Numbers:** backend **6,700 tests**: 6,696 passed, 28 skipped and 4 that timed out in a full run that took **73 minutes instead of about 7** (`test_commit_make.py::test_a_subfolders_own_attributes_apply_to_its_files`: "git did not answer in time"; `test_sandbox_live.py::test_each_interpreter_language_runs_with_no_network[python]` and `[ruby]`: "WSL did not answer in time"; `test_startup_imports.py::test_the_anthropic_provider_is_still_there_when_it_is_asked_for`: a subprocess timeout). **All four pass alone** (9 of 9 with the other languages of the sandbox test), and none is in a file this slice touched. **132 new tests** (67 in `test_permissions.py`, 65 in `test_suite_permissions.py`). Linux git: 6,673 passed / 55 skipped / 0 failed in 3 min 13 s. Web **982** tests (35 new: 17 + 12 + 6) and a clean typecheck. Browser **212 of 212** (2 new steps; the first run failed only the Copy step, because Windows returns clipboard text with `\r\n`, and passed once the step made the line endings alike).

## Real Claude Code

- The seven facts of the design, each a real run (about $0.003).
- **The product's own suite in a real session:** the suggestion a suite built by `build_suite` holds was saved as a scratch project's `.claude/settings.local.json`, and one session ($0.0097, 14 turns) tried eight files: the allowed ones changed (including a name with `@` and `+`), the sensitive one and the unlisted one were refused and unchanged, the file the net blocks was refused, `.env` and `sub/.env` could not be read. Full table: [permission-suggestions.md](../../permission-suggestions.md).
- **A probe for slice BN:** a `UserPromptSubmit` hook logged the person's typed prompt word for word in a real `-p` session.

## Deliberate breaks

**66 deliberate breaks** (35 in the rules and the check, 9 in the suite, 12 in the page's wording, 7 in the component, 3 in the page): each changes one thing in the real code and runs the tests that guard it; the harness restores every file and compares the SHA-256 of each before and after (restored byte for byte: yes). **64 were caught the first time; 2 survived, were fixed test-first, and were then caught:**

- **P32, another top-level key accepted.** The shape test only asserted "does not have exactly", words the inner check's message also begins with, so a missing top-level guard hid behind it (a rule hidden behind another that refuses the same input is the usual cause of a weak test). Each case now asserts the sentence only its own guard says, and new cases give a file whose `permissions` are exactly right and that carries one more top-level key (a hook, a mode), or none of the right key.
- **P35, a long list of problems not cut.** No test had more than five problems. Two new tests: eight bad rules show five problems and `(and 3 more)`; exactly five show all of them and no "more".

One more break, made while fixing a parallel flake, removed the cleanup of the hook's proof and failed the rewritten test. **No break was made in the real browser this time** (the browser steps passed, and the component test already guards the exact clipboard text): that gap was not filled.

## Found while doing it

- **Slice AQ's note was wrong about hooks.** It said a hook cannot read the person's reply. A `UserPromptSubmit` hook receives it (`prompt`, with the session id, the transcript path and the working folder). Recorded in the design and in the docs; it is the basis of slice BN.
- **A deny rule does not stop a program.** A plain `cat .env` was refused, but a one-line Node script read the file. This is why the page says "not a security boundary" with the real test, not a general warning.
- **Two existing invariant tests listed the data files by hand** and failed when the new file arrived (a marker planted in a file name must be found only in data files). They were updated, and one now also asserts the marker really reaches the new file, so the one legitimate channel is documented by a test.
- **A latent parallel-test flaw:** `test_the_proof_runs_in_a_folder_of_its_own_and_leaves_nothing_behind` compared the machine's whole temp folder before and after, so another worker running the hook's proof at the same moment showed up as a leftover (it failed once in a `-n 4` run and passed alone three times). It now looks only at a temp folder of its own, and a deliberate break (the proof's cleanup removed) still fails it.
- **The browser suite found two things the unit tests could not:** the older steps read the open file with `locator("pre")`, which became two elements with the new block (strict mode) and now use one helper that ignores the block's own text; and Windows returns clipboard text with `\r\n`, so the Copy step compares with line endings made alike (the component test already checks that the exact text is written).
- A first plan to put `not_plain` in the page's data was dropped: the suite's list is already filtered, so it would always have been zero; `left_out` says it once.

## Not done / limits

- No independent review (a data file and a page block built on reviewed code; the real-Claude-Code runs and the breaks were the checks). The interactive question of an `ask` rule and other permission modes were not tried.
- The net is four patterns; no Bash rules; no merge into an existing settings file.
