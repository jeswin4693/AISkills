# Permission suggestions for an approved plan (slice BM, Task Conductor step C3, second part): design

Date: 2026-12-10. Status: started on the owner's standing instruction ("start to build on next phase of development"), so every call below is mine and is recorded as such.

## Why

Slice AQ made a small part of an approved plan **enforced** with one hook. The rest of step C3 listed two things as not built: **permission suggestions** and an **approval marker**. This slice is the first. (The approval marker is slice BN: see the last section, because the first probe of this slice corrected a claim slice AQ made about it.)

Claude Code has a second thing it enforces by itself besides hooks: **permissions** (`permissions.allow`, `ask` and `deny` in a settings file). A plan already knows two things a permission can use: the files the work may change (the same list `rules.md` shows and the hook enforces) and which of those files are sensitive code (tier sizing marks them: `auth`, `payment`, `migrations`, an `.env` file, a CI workflow, a pattern the person gave). So the suite can **suggest** the permission rules that match the plan.

## What was tried first, in real Claude Code 2.1.325 on Windows (haiku, about $0.003 a run, a scratch project, rules in `.claude/settings.local.json`)

1. `allow Edit(/src/a.py)`: the file was changed. The single-slash form means **the project folder**, on Windows too.
2. A file **not** on any list (`src/b.py`) was refused. (In a non-interactive run an unanswered question is a refusal; an interactive session would have asked.)
3. A file on **both** `allow` and `ask` was refused the same way: **`ask` beats `allow`**.
4. `allow Edit(/src/new.py)` also let the model **create** that new file with the Write tool, and a Write to an unlisted new file was refused: an `Edit` rule covers all of Claude's file-changing tools.
5. `deny Read(/.env)` blocked Claude's Read tool, and a plain `cat .env` through an allowed shell was refused too.
6. **But** `node -e "console.log(require('fs').readFileSync('.env','utf8'))"` through an allowed shell **printed the secret**. A deny rule governs Claude's own file tools and simple file-reading commands, not any program Claude can start. This is the limit the page and the docs must say in these words.
7. The four patterns `**/.env`, `**/.env.*`, `**/*.pem` and `**/*.key` (as `Read` and as `Edit`) each blocked the root file and a file in a sub-folder (`sub/.env`, `keys/server.pem`), blocked the edit of `.env.local` (unchanged afterwards), and left `notes.txt` readable.

## Goals

1. Every suite carries **one data file, `suggested-permissions.json`**, that is valid settings JSON (`{"permissions": {...}}`) with three lists, made by **code** from the approved plan, deterministic, no model:
   - `allow`: `Edit(/<file>)` for each allowed file that is **not** sensitive (the work the plan already approved stops asking);
   - `ask`: `Edit(/<file>)` for each allowed file that **is** sensitive (Claude Code asks on every change even though the plan allows it, because `ask` beats `allow`);
   - `deny`: a **fixed general net** for secrets, not derived from the plan and labelled so: `Read` and `Edit` of `**/.env`, `**/.env.*`, `**/*.pem`, `**/*.key`.
2. **One list.** The files come from `allowed_files(plan)`, the same call that makes `rules.md` and the hook's policy, so the three cannot disagree, and a check of the build proves it.
3. A file the plan allows that the deny net would block is **left out of `allow` and `ask` and shown with its reason** (deny wins, so listing it would promise something that cannot happen).
4. The page's section 7 shows the suggestion before anything is downloaded: the three groups, the settings text with a **Copy** button, where to put it, and the limits in plain words.
5. Nothing is applied. **The product never writes a person's settings** (the rule since slice AQ).

## Non-goals and anti-goals

- **Not applied, not merged.** The person copies it. If they already have a settings file, merging is theirs (the page says so). We never read their settings.
- **Not a security boundary.** Fact 6 is the proof: a program can read what a Read rule denies. Saying "protected", "secured" or "safe" about anything here would be the failure. The page says what Claude Code applies the rules to, and what it does not.
- **No Bash rules.** Which test command a project uses is a guess; a command rule is a bigger permission than a file rule; the plan holds no fact to derive one from. (Not now; a later slice may offer the project's own detected test command, since "Check the change" already finds one.)
- **No change to what the hook enforces** and no change to the approval record.
- No new library, no model, no network, no migration, no new route.

## Decisions (mine, with reasons)

| Question | Call | Why |
|---|---|---|
| Where does the suggestion live? | In the suite, as a data file `skills/<task>/files/suggested-permissions.json`, always (the hook stays optional) | A data file changes no behaviour; the person has it with the zip and in the library copy; its SHA-256 is in `suite.json` like every other file |
| A new route? | **No.** `describe()` already sends every file with its text; it also gets a `permissions` object so the page does not parse a path | One source, nothing new to guard |
| Which files are sensitive? | The files the plan's own tier decision marked: the signals named "sensitive code" (this includes a pattern the person gave, which is not kept anywhere else), plus `sizing.sensitive_reason` on every listed file | One definition, the one that already raised the tier |
| Rule text | `Edit(/<plain name>)` only | A plain name has no `* ? [ ] ! # \` or space, so it cannot change what a rule means; the name is the same text the rules file lists |
| The deny net | Four patterns, each as `Read` and `Edit`, all tried in real Claude Code | Every pattern in the file was seen working (fact 7) |
| A file both allowed and denied | Dropped from `allow`/`ask`, listed with the reason | Deny wins in Claude Code: the other choice would be a suggestion that contradicts itself |
| How many files? | The same list as `rules.md`, no new cap | The person was shown the whole list already; a longer list is a longer file, not a different meaning |
| Where should the person save it? | `.claude/settings.local.json` (not shared by git), said on the page | `.claude/settings.json` is shared with everyone who clones: a plan's allowed files are one task's, not the team's |
| A check | A new check **"the permission suggestion lists exactly the files rules.md lists, once each, in rules of the one allowed shape"**, passed only if it ran | A bug in the rule text would otherwise show up on somebody's machine |
| Not run | "Claude Code applied these rules" is listed as **not run**, like the hook's | The code proves the file's shape, not Claude Code's behaviour; the real runs of this slice are in the doc |

## Tests, and how the slice is proved

- **Backend, test first:** the pure rules (plain names only, one rule per file, sensitive files go to `ask`, user-given patterns count, the deny net is fixed and complete, a denied file is dropped and reported, deterministic bytes, JSON that parses back), the suite (the file is there, its bytes, the hash in `suite.json`, the library save and the zip carry it, `rules.md` lists the same files), the check (and a **deliberately wrong** file fails it in each way), and the page's data (`describe()`).
- **Web:** the rules of the block (counts, wording that never claims protection, the copy text equals the file's text) and the component with only the server's answer replaced.
- **Browser:** one step in real Edge: a built suite shows the block, Copy puts exactly the file's text on the clipboard.
- **Real Claude Code:** the suggestion a real suite builds is saved as a scratch project's `.claude/settings.local.json` and a session tries a listed file, an unlisted file, a sensitive listed file and `.env`; the result goes in the doc, with what the session could not tell.
- **Deliberate breaks** of every rule, and the usual full runs (Windows, Linux git, web, browser).

## Slice BN (next): the approval marker

Slice AQ wrote that a hook cannot read the person's reply. **That was wrong for this Claude Code version**: a `UserPromptSubmit` hook receives the text the person typed (`prompt`), the session id, the transcript path and the working folder, and the model cannot raise that event. (Probe of this slice: a hook that only logs received `"prompt": "approve phase design. Reply with the single word ok..."` word for word, in `-p` mode.) A marker the **person** creates by typing a phrase, written by a hook the model cannot call, is a real approval record, not "friction without proof". Its design (the phrase, where the marker is kept, what the guard then requires, what a Bash write can still forge) is its own document.
