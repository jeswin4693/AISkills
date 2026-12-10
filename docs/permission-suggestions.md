# Permission suggestions for an approved plan (slice BM, Task Conductor step C3, second part)

Design: [the design](superpowers/specs/2026-12-10-permissions-design.md). Record: [the plan](superpowers/plans/2026-12-10-permissions-slice-bm.md). Where it fits: [task-conductor.md](task-conductor.md) (step C3), next to [the enforcement hook](enforcement.md) (slice AQ).

## What it is

Claude Code enforces two things by itself: **hooks** and **permissions**. Slice AQ used a hook. This slice uses the second: every suite now carries **one data file**, `suggested-permissions.json`, that is valid Claude Code settings JSON, made by code from the approved plan.

**It is a suggestion. Nothing applies it.** The app never reads or writes a person's settings. The person reads it on the Task Plan page (section 7), copies it, and puts it in `.claude/settings.local.json` in their project (the file that is theirs alone, not `.claude/settings.json`, which everyone who clones the project shares). If they already have that file, they merge the three lists by hand.

## The three lists

| List | Rule | Which files | What Claude Code does |
|---|---|---|---|
| `allow` | `Edit(/<file>)` | Every file the plan allows that its tier decision did not mark sensitive | Changes them with its file tools without asking |
| `ask` | `Edit(/<file>)` | The allowed files the plan's tier decision marked sensitive (`auth`, `payment`, `migrations`, an environment file, a CI workflow, a pattern the person gave) | Asks before each change, because an `ask` rule beats an `allow` rule |
| `deny` | `Read(...)` and `Edit(...)` of `**/.env`, `**/.env.*`, `**/*.pem`, `**/*.key` | **A fixed general net, the same in every suite, not from the plan** | Refuses to read or edit them with its file tools, anywhere in the project |

- **One list of files.** The files come from `allowed_files(plan)`, the call that also makes `rules.md` and the hook's policy, so the suggestion, the rules file and the hook cannot disagree. A **check** (below) proves it on every build.
- **A file the net blocks is left out** of `allow` and `ask` and shown on the page with the sentence "a deny rule wins": a rule for it would promise something that cannot happen. `rules.md` still lists it (this slice does not change the list the person was shown).
- **Only plain names become a rule.** A plain name is ASCII letters, digits and `_ . @ + -` with `/` between parts, so it cannot hold `* ? [ ] ! #`, a backslash, a space or a bracket, the characters that would change what a rule means. The suite already filters its list that way; the module checks again, because a rule is a permission.
- **Case is ignored by the net, and every part of a path counts** (a folder named `.env` holds files the pattern covers). Both err toward leaving a file out: the page says too much, never too little.
- **Which files are sensitive:** the signals named "sensitive code" that the plan's own tier decision kept (this is the only place a pattern the person gave survives), plus `sizing.sensitive_reason` on each listed file. Only a listed file counts: a signal cannot add a file to the list, and only the first word of the signal's text, the path, is read.

## What was tried in real Claude Code

Claude Code 2.1.325 on Windows, the model `haiku` (about $0.003 a run), in a scratch project with the rules in `.claude/settings.local.json`, before any code was written.

1. `allow Edit(/src/a.py)`: the file was changed. **The single-slash form means the project folder**, on Windows too.
2. A file on no list was refused. (These runs are non-interactive, so a question nobody can answer is a refusal; an interactive session shows the question. **That interactive question was not seen in this slice**, only the refusal.)
3. A file on **both** `allow` and `ask` was refused the same way: **`ask` beats `allow`**.
4. An `Edit` rule also let the model **create** a new listed file with the Write tool, and a Write to an unlisted new file was refused.
5. `deny Read(/.env)` blocked Claude's Read tool, and a plain `cat .env` through an allowed shell was refused too.
6. **A one-line Node script printed the secret.** `node -e "console.log(require('fs').readFileSync('.env','utf8'))"` through an allowed shell printed `SECRET=abc123` while the deny rule was in force. **A deny rule governs Claude's own file tools and simple file-reading commands, not any program Claude can start.**
7. The four patterns of the net, as `Read` and as `Edit` rules, each blocked the root file and a file in a sub-folder (`sub/.env`, `keys/server.pem`), blocked the edit of `.env.local` (unchanged afterwards), and left `notes.txt` readable.

**Then the real suite.** A suite built by the product itself (no model, the same builder the page uses) for a project with eight files, its own `suggested-permissions.json` saved as `.claude/settings.local.json`, and one real session asked to try each file:

| File | In the suggestion | Real Claude Code |
|---|---|---|
| `src/util.py` | `allow` | changed |
| `src/@types/a+b.ts` | `allow` (a name with `@` and `+`) | changed: those characters are literal in a rule |
| `docs/v1.2-notes.md` | `allow` (a name with dots) | changed |
| `src/auth.py` | `ask` (sensitive) | refused, file unchanged |
| `src/other.py` | not listed | refused, file unchanged |
| `deploy/.env.example` | left out (the net blocks it) | read refused, file unchanged |
| `.env` and `sub/.env` | the net | read refused |

14 turns, $0.0097. The suite's checks had no failure.

## What it does not do (the page says these in the same words)

- **Not a security boundary.** See fact 6: a program can read what a Read rule denies. The rules cut the questions and ask about sensitive code.
- **Claude's own file tools only.** A shell command or a program Claude starts can still read or change these files.
- **Nothing was applied by the product.** The check below reads the file; Claude Code was not started by the build. That is listed as **not run** on the page and in the check list.
- **A file the plan does not list gets no rule here**, so this file adds nothing for it. (The hook can block it: slice AQ.)
- **Other permission modes were not tried** (for example a mode that accepts edits by itself): the runs used the default mode.
- **The net is a net.** Four patterns of secrets in files with those names. A secret in another file, a `.npmrc`, a cloud credentials file or a token in source code is not covered.
- **No Bash rules.** Which test command a project uses is a guess, and a command rule is a bigger permission than a file rule.
- **A per-suite file, not a team policy.** It describes one approved plan.

## The check

**"the permission suggestion lists the files rules.md lists, once each, in rules of the one allowed shape."** It reads the file the suite holds and `rules.md`, and it fails, in words and naming the file, when: the file is missing, is not JSON, is not an object with exactly `permissions`, or its `permissions` does not have exactly `allow`, `ask` and `deny` as lists of strings; a rule is not exactly `Edit(/<plain file name>)`; a file has two rules; a rule names a file `rules.md` does not list; a rule names a file the net blocks; a file `rules.md` lists has no rule and is not blocked by the net; or the `deny` list is not the fixed net. It is passed only if it ran. A failed check blocks the zip and the save to the library, as every check does.

The new file is **data**, like `rules.md` and the hook's policy: it holds the repository's own plain file names inside its rules, and no skill holds them (a test plants a marker in a file name and finds it only in the data files). It is exempt from the check for a machine-specific path for the same reason: `Edit(/home/views.py)` is a repository's file, not somebody's computer.

## Where it is

- `conductor/permissions.py`: the pure rules and the check. `conductor/suite.py`: it builds the file, adds the check and the "not run" line, adds a short README paragraph, and gives `describe()` a `permissions` object for the page. `conductor/sizing.py`: one name, `SENSITIVE_SIGNAL`, for the signal both read.
- No new route: `GET /api/plans/{id}/suite` already sends every file, and the zip and the save to the plugin library carry the new file with the others. No model, no migration, no new library.
- The page: `lib/permissions.ts` (what is said, never "protected", "secure", "safe", "enforced"), `components/plan/PlanPermissions.tsx` (draws it; Copy puts exactly the file's text on the clipboard) and a place for it in section 7 between the files and the checks.

## Tests

- **Backend:** `tests/test_permissions.py` (67: the pure rules, the net, sensitivity, the text, the check) and `tests/test_suite_permissions.py` (65: the file in every suite and tier, its hash in `suite.json`, every way the file or the rules can be wrong, what the page is given, the zip, the library save, the marker test). 132 new in all; the suite's two older tests that list the data files now include the new file.
- **Web:** `lib/permissions.test.ts` (17), `PlanPermissions.test.tsx` (12) and six new tests in `PlanSuite.test.tsx`: 35 new, 982 in all, typecheck clean.
- **Browser:** 212 of 212 (2 new steps: the block next to `rules.md`, and Copy putting exactly the file's text on a real clipboard).
- **Linux git:** 6,673 passed / 55 skipped / 0 failed in 3 min 13 s.
- **66 deliberate breaks**, all caught in the end (64 the first time; 2 weak tests of mine strengthened). Real Claude Code runs: the seven facts above, then the product's own suite in one real session.
- **Not done:** no independent review; no break in the real browser; the interactive `ask` question and other permission modes were not tried. Record: [the plan](superpowers/plans/2026-12-10-permissions-slice-bm.md).

## Not built, and what comes next

- **The approval marker (slice BN).** Slice AQ wrote that a hook cannot read the person's reply. This slice's first probe showed that is **not true** for this Claude Code version: a `UserPromptSubmit` hook receives the text the person typed. **Built since as slice BN ([approval-marker.md](approval-marker.md)), with a correction to this paragraph's first reading:** the event also fires for prompts Claude Code injects itself (a finished background command arrives as a `<task-notification>` text) and does not say where a prompt came from, so a marker the person creates by typing a phrase is a record, not a signature: a shell command or a prompt sent to the model by itself can still forge it.
- Bash rules from the project's own test command, a different `deny` net per ecosystem, a way to merge the suggestion into an existing settings file: not built.
