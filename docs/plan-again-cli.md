# Plan again from your answers, on the command line (slice BJ)

The Task Plan page can make a plan again from your answers ([plan-approval.md](plan-approval.md), slice AO). Until now the command `skillforge plan` could not: it printed the questions and that was the end. Now it can, with two options, **`--again`** and **`--answers`**. It uses the page's own code, so the two cannot disagree about what an answer is.

## In plain words

| Question | Answer |
|---|---|
| What is it? | `plan --again first.json --answers answers.json`: make the plan again from the same request **and** your answers to its questions. The plan comes out as a new plan; the old one is not touched. |
| Why is it needed? | A plan often ends with questions only you can answer ("Which file formats must it read?"). An answer can change what the plan measures (you may name a function the request never named) and which rules apply. On the page you type the answers; on the command line there was nowhere to put them. |
| How does it work inside? | You save the first plan as JSON (`--json --save`). You write a small file of answers. The command reads both, checks them, and calls the **same functions the page calls**: `read_answers` (cleans and limits each answer), `earlier_pairs` (lists the answers the plan is made from) and `make_plan` (reads the request together with the answers, measures again). |
| Where is this used? | ERP example: a plan for "change how the sales invoice is posted" asks "Does a credit note count?". A developer working in a terminal, or a script, answers "Yes, credit notes too, see `post_credit_note`" and gets a plan that measures `post_credit_note` as well. |
| A tiny example | See below. |

```text
python -m skillforge plan "Fix parse_config in src/util.py" --repo C:\work\shop --json --save first.json
```

The printed plan asks: `Which file formats must it read?`. Write the answer in a file, keyed by the **words of the question**:

```json
{"Which file formats must it read?": "CSV and JSON only. See the function `load_rows`."}
```

```text
python -m skillforge plan --again first.json --answers answers.json --repo C:\work\shop
```

## The files

- **The plan file** is what `plan ... --json --save FILE` wrote. The Markdown version (`--save` without `--json`) cannot be read again; the command says so. The request is taken from it, so you give **no task text** (and no `--file`): the request cannot drift between the first plan and the second. To change the request, make a new plan.
- **The answers file** is one JSON object: the question's words as the plan printed them, then your answer. Capitals and spacing do not matter, nothing fuzzier than that is matched ("the same words" is the rule slice AO uses to carry an answer over). The printed plan has no question numbers, which is why the words are the key. Two keys for one question, or a key for a question the plan does not ask, are refused with the place of the answer in the file ("Answer 2 in the file is to a question this plan does not ask").
- At least **one answer** is needed. A blank answer means "none". Each answer is cleaned and limited exactly like one typed on the page: at most 2,000 characters, at least one letter or digit, no control characters or direction marks. A name in backticks is looked up in the repository's graph, with or without a model.
- Either file may be saved in Notepad (a byte-order mark is read). Each may be 2,000,000 bytes at most: real plans of this repository measured 15 KB (a small feature) and 47 KB (a rename across the whole code base), so the limit is about forty times the widest one.

## What it does, and what it keeps

- Prints the new plan (or JSON with `--json`, or saves it with `--save`), then, for Markdown, a section **Answers this plan was made from**, the same section the page shows. The plan's note says "listed with it", so now it is.
- **It keeps nothing.** There is no approval, no record in a database and no carried-over decision on an assumption (an assumption's decision has nowhere to live without a record). The new plan can itself be saved as JSON and made again: the answers it was made from are kept inside it, listed first, and new answers are added after them, up to 20 in all (the page's limit).
- **No program, no change to your project.** A folder is only read. The earlier plan file is never written.

## The repository rule

A plan that was measured against a repository is made again only against **the same one**, so the answers are measured where the plan was:

- the plan was made for `shop` and you give `--repo shop-v2`: refused, and the message names the one it was made for;
- the plan was made for `shop` and you give no `--repo`: refused, with the reason;
- the plan had no repository and you give one: allowed.

This is checked **before a model is asked**. Options are not kept in the plan: give `--type`, `--tier`, `--budget`, `--sensitive` and `--no-ai` again if you want them.

## What is sent to a model

Before anything is sent, the command says it, as `plan` always did. With `--again` the sentence also names **your answers to its earlier questions**: they are your words, and the model reads them next to the request. `--no-ai` sends nothing and prints no notice.

## Refusals (in words, exit code 2)

Both files are read and judged **before a link is downloaded and before a model is asked**; each refusal says what is wrong and **never repeats what a file held** (a file can come from anybody). The one exception is a repository name, which is shown cleaned (no control character, no direction mark, 80 characters at most): a plan file from somebody else could otherwise forge a line on your screen.

| You did | It says |
|---|---|
| `--answers` without `--again`, or the other way round | the two go together |
| a task text or `--file` with `--again` | the request comes from the earlier plan |
| a missing file, a folder, or a file that is not text | the file cannot be read |
| a file over 2,000,000 bytes | too big |
| a plan file that is not JSON (the Markdown one), or JSON that is not a plan | what to save instead |
| an answers file that is not an object, or has no answer | what it must hold |
| an answer to a question the plan does not ask, two answers to one question | the place of the answer in the file |
| an answer that is not text, too long, or has no words | the same sentences the page uses |
| a repository that is not the plan's | the rule above |

## Limits (said plainly)

- **An answer is recorded, not checked.** The plan is made from it and measured again; nothing decides the answer is right.
- A plan file is read as it is. A question edited by hand in the file is treated as that question: the command trusts the file as much as the page trusts its own database, and it cannot know more.
- For a **GitHub link** the plan records the downloaded copy's folder name, which is a hash of its content. Making it again with the same link works while the copy is unchanged; if the repository changed, the names differ and the command refuses and says to make a new plan. A link is downloaded before the names can be compared (a bad file is refused before any download, a wrong repository after it).
- **Approving a plan stays on the page** ([plan-approval.md](plan-approval.md)): the command makes the plan and shows the answers it was made from, and keeps no record that a person accepted it.
- Not for the hosted version, which has no command line for a person.

## How it was tested

- **36 new tests** (`backend/tests/test_plan_again_cli.py`), written before the code and seen to fail for the right reason (`unrecognized arguments: --again --answers`). They run the real `cli.main` with a mock model and a stand-in GitHub, and cover: the saved request and answers reaching the model; the notice; words matched whatever the capitals and spaces; a file saved by Notepad; a dirty answer cleaned like the page's; no model asked and a name in an answer still measured with `--no-ai`; a plan made again twice keeping every answer in order; the repository rule in all three cases; the Markdown listing the answers; the earlier plan and the repository left byte for byte as they were; every refusal in the table above, each asserted **before any model is asked** (the test's stand-in model fails if it is called); no sentence repeating a marker the person wrote; a repository name from a file that cannot forge the message; a bad answers file that never starts a download; and a plan made from a link made again from the same link.
- **34 deliberate breaks** of the new code (the size limit, the byte-order mark, each refusal, the repository rule, the cleaning, the order of files and download, the notice, the printout, the option checks): **31 caught the first time.** One survived (removing the "not text" refusal): the test only looked for the words "cannot be read", which also appear in the *Markdown file* hint, so it passed on the wrong sentence; it now asserts the whole sentence. Two could not run at first because their anchors did not match `cli.py`'s Windows line endings (an invalid break is never counted as caught); the harness now matches a file's own line endings. After that **all 34 are caught**, and every changed file was restored byte for byte after each run.
- **One thing I had guessed and then measured:** I wrote that a plan file is "about 100 KB". Real plans of this repository are 15 KB and 47 KB, so the comment and this page now say that, and the 2,000,000-byte limit is about forty times the widest.
- **One real run with the configured model (Gemini), on a throwaway two-function sample project:** the first plan named `post_invoice` and asked two questions; the answer to the first named `post_credit_note`; the second plan (one model call, 4.7 s) measured **both**, kept the request, listed the answer, and the sample project's files were unchanged. The notice said the answers were sent. The model asked new questions of its own, as a plan made again may.
- **Backend, all tests:** **6,520 passed / 26 skipped / 0 failed** (9 min 23 s on 6 workers); the 6,484 before plus these 36. Linux git: **6,491 passed / 55 skipped / 0 failed**.
- **Not run:** the web and browser suites (no page, route or component changed; the Task Plan page is untouched). **No independent review** (a small change to a command; the Task Plan page's replan route, which this follows, had its own review in slice AO).
