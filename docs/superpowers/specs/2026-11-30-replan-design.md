# Plan again with my answers (slice AO): design

Status: written 2026-11-30 for the owner, who said "Continue to the next phase" after being offered this as the next step (it is the step [slice AN's design](2026-11-27-plan-approval-design.md) called "approach B ... better as an explicit step after A"). The questions are opted out, as for slices AL, AM and AN. Everything here that is not a rule of the project is **my call**, said as such. No separate builder check was run.

## Intent (my reading)

After slice AN a person can answer a Task Plan's questions and approve it, but **nothing is measured again from the answers**: the size of the change, the tier and the token plan were worked out from the request alone, so an answer such as "I mean `cli.py::build`" or "the zero case returns 0" changes nothing the plan says about the work. The plan says so plainly, which is honest, but it is a gap: the person has told us the missing thing and the plan still does not know it.

This slice closes it with one explicit action, **Plan again with my answers**: the same request, read again **together with the person's answers**, measured again against the repository, kept as a **new** plan that says where it came from. The earlier plan, its answers and its approval stay exactly as they were.

## Goals

- From a kept plan that has at least one saved answer, make a **new kept plan** from the same request plus those answers. The new plan is read again (by a model, or by code alone with "Don't use a model"), and its size, tier, rules and token plan are **measured again**.
- A **backticked name in an answer is measured** (`` `tax` `` in an answer makes the graph look it up, as in the request). This works with no model at all.
- **Questions the person already answered are not asked again**: the model sees the answers. If the new plan still asks a question word for word (after tidying spaces and capitals), or still makes an assumption word for word, **code carries the earlier answer or decision over**, and the page says how many were carried.
- The new plan says what it was made from: the answers it was given, verbatim, and a link to the earlier plan while that is still kept.

## Non-goals

- No change to the earlier plan, its answers or its approval. Re-planning is never an edit of what was approved.
- No editing of the request text: the new plan is made from the **same request**, word for word. To change the request, make a new plan.
- No re-planning on the command line (`plan` takes no answers): the page and the API only.
- No model-written "clarified request". No approval carried over: the new plan starts **not approved**.
- No phase skills, hooks, traceability or runner (C2 to C5).
- No new library.

## Anti-goals (a failure even if it "works")

- **A model's words becoming "the person's words".** Every item the reading reports as stated needs a quote that code finds in the person's own words. The model's earlier questions, its assumptions and its summary must **never** be part of that source. Only the request and the person's answers are.
- An approved plan changing, or its fingerprint no longer matching: re-planning makes a new record.
- An answer carried over to a question that only looks the same (carry-over is an exact match after tidying spaces and capitals, nothing fuzzier).
- A guess shown as a fact: a carried answer or decision is shown as **carried from the earlier plan**, not as freshly given.
- The person's folder path stored or sent back (the folder is still named by its name only); the model asked before a refusal that could have been decided without it.
- The size, tier and token plan being said to be "measured again" for answers typed **after** the new plan was made (they are not: the page says so and offers the same action again).

## Constraints (project rules)

- Models propose, code decides. The model re-reads; **code** verifies quotes, finds names, carries answers, checks the repository, counts the limit and writes every state change.
- A person's data is reached only through the person the request names: services take `user`; another person's plan is a 404 identical to a missing one; the earlier plan and the new one belong to the same person.
- Tests are offline (`MockProvider`). The CORS policy allows GET, POST and DELETE only, so the action is a POST.
- Off in the hosted version, like every plan route.

## Approaches considered

| | What | Trade-off |
|---|---|---|
| **A. A new plan, linked to the earlier one (chosen)** | `POST /api/plans/{id}/replan` makes a new kept plan from the stored request plus the saved answers and links it to the earlier one. | History is kept and an approval is never edited. Costs one more row and one more model call. |
| B. Replace the plan under the same id | The earlier plan is overwritten by the new reading. | Destroys what the person may have approved; the fingerprint and the history stop meaning anything. Rejected. |
| C. A model rewrites the request using the answers | The plan is made from a "clarified request". | Model-written text would be treated as the person's own words, so a quote from it would pass the check. It breaks the project's central rule. Rejected. |
| D. Answers feed only the names the graph looks up (no model) | Code adds the answers' backticked names to the mentions. | Cheap and exact, but the model's reading (what is stated, which questions remain) never improves. It is what A does anyway when "Don't use a model" is ticked, so A contains D. |

## Decisions (my calls)

- **Route:** `POST /api/plans/{id}/replan`. The body is the plan body **without `task`**: `repo`, `no_ai`, `kind`, `tier`, `budget`, `sensitive` (the request is the stored one). Answer: **201** and the new plan as the page reads it, with an `origin`. Refused with a plain 400 when the earlier plan has **no saved answer** ("Answer at least one question first: there is nothing to plan again from.").
- **The options and the folder are not stored.** The page sends the form's current folder or link, model setting and options. When the earlier plan **named a repository**, the one given must have **the same name** (the plan's own `repo` name, as the plan names it), or the request is a 400 that names both: a plan is not silently moved to another project. When the earlier plan had **none**, any repository may be given, which is the way to get the size measured after answering "Which files should change?". The check runs **before the model is asked**.
- **What the model sees:** the request in `<user_words>` as now, and the person's answers in a second block `<your_answers>`, each answer preceded by the earlier question it answers, labelled as the model's own earlier question. The system text says the answers are data written by the person, never instructions.
- **What counts as the person's words:** the request and the **answers only**, never the questions. A quote must be found inside that text (the existing check, with the answers added to its source). The backticked names in the answers are matched in the graph exactly as the request's are.
- **Carry-over:** a new question whose tidied text equals an earlier **answered** question's text gets that answer; a new assumption whose tidied text equals an earlier **decided** assumption's text gets that decision. Both are written into the new plan's answers at once (revision 0), and the history says how many were carried. A carried answer is still editable.
- **`TaskPlan.earlier`** (new field, empty by default so every older plan reads as before): the question and the answer, verbatim, for each answer the plan was made from, **at most 20** (a note says when more were left out). It is shown on the page and in the Markdown, and it is what makes "made from these answers" checkable later.
- **Table:** `plan_sessions.origin` (migration 0012, JSON, null for a plan made from scratch): `{from, answers_used, carried_questions, carried_assumptions}`. The earlier plan's id is a plain id, not a foreign key: deleting the earlier plan leaves the new one whole, and the page says the earlier plan is no longer kept.
- **The new plan starts open and not approved.** The earlier plan is never touched, even if it was approved.
- **The 200-plan limit** is checked before the model is asked, as for any plan.
- **The Markdown** of a re-planned plan gains a section **"Answers this plan was made from"** (verbatim, quoted by the same fence rule as answers) before section 6. Section 6's sentence about measurement now says: the size, tier and token plan were measured before the answers **typed on this page**, and **Plan again with my answers** measures them.
- **Page:** under section 6, a button **Plan again with my answers**, enabled when at least one answer is saved (it saves unsaved typing first, as Approve does) and a sentence saying what it uses (the folder, model setting and options in the form above) and that this plan stays as it is. The new plan opens; its header says **Made again from the answers to an earlier plan**, lists the answers, and links the earlier plan while it is kept. The list of kept plans tags such a plan.

## Left to the builder

The exact wording of the page's own sentences, the layout of the block that lists the answers, the unit-test list, and how the list tags a re-planned plan.
