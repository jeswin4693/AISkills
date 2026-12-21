"""Make a Task Plan: read the request, measure it against the repository, plan the process, the rules and the tokens.

READ-ONLY. Nothing is run, and nothing is changed or created in the repository. With a model, the scope is read by the
model and verified by code. Without one ("facts only"), only what code can measure is planned. Either way the size of
the task comes from the repository graph, and the numbers are computed by code.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from ..ai.answered import answering_label
from ..graph import query
from ..graph.build import build_graph
from ..providers.base import LLMProvider
from . import intake, named_files, process, rules, settle, sizing, tokens
from .mentions import find_mentions
from .models import EarlierAnswer, Mention, Reach, Reading, TaskPlan

MIN_WORDS = 10


class PlanError(Exception):
    """The plan could not be made for a reason the person can act on."""


def _no_model_reading(task_type: str) -> Reading:
    return Reading(
        task_type=task_type, summary="(no model was used, so the request was not read)", stated=[], constraints=[], out_of_scope=[],
        declared_risks=[], gaps=[], assumptions=[],
    )


def _reach(g, mentions: list[Mention]) -> list[Reach]:
    out: list[Reach] = []
    for m in mentions:
        if m.ambiguous or not m.target:
            continue
        try:
            imp = query.impact(g, m.target, depth=3)
        except query.QueryError:
            continue
        files = sorted({d["path"] for d in imp["dependents"] if not d["test"] and d["conf"] == "resolved"})
        out.append(Reach(
            target=m.text, files_reached=files, tests_tied=imp["tests_tied"], risk=imp["risk"]["level"],
            possible=imp["risk"]["factors"]["possible_dependents"],
        ))
    return out


def check_task(prompt: str) -> str:
    """The task as it will be planned (trimmed), or PlanError when it is too short to plan. Callers that do something costly first (a download, a
    model) ask this first, so a one-word task is refused before it is paid for."""
    words = prompt.strip()
    if len(words.split()) < 3 or len(words) < MIN_WORDS:
        raise PlanError("Describe the task in at least a sentence.")
    return words


def make_plan(
    prompt: str, *, provider: LLMProvider | None = None, repo: str | Path | None = None, task_type: str | None = None,
    tier: int | None = None, allow_lower: bool = False, budget: int | None = None, sensitive: tuple[str, ...] = (),
    now: datetime | None = None, earlier: Sequence[tuple[str, str]] = (),
) -> TaskPlan:
    """`earlier` is (question, answer) for each answer the person gave to an earlier plan's questions (slice AO). The plan is made from the request AND those answers: the
    answers are read, their backticked names are measured, and a quote may come from one. The request alone is what must be long enough and what the plan shows as the request."""
    words = check_task(prompt)
    if tier is not None and not 0 <= tier <= 3:
        raise PlanError("The tier must be 0, 1, 2 or 3.")
    notes: list[str] = []
    calls = 0
    pairs = list(earlier)
    if len(pairs) > intake.MAX_EARLIER:
        notes.append(f"{len(pairs)} answers were given; the plan was made from the first {intake.MAX_EARLIER}.")
        pairs = pairs[: intake.MAX_EARLIER]
    answers = [a for _, a in pairs]
    heard = "\n".join([words, *answers])  # everything the person wrote: the names the graph looks up come from all of it
    if pairs:
        notes.append(f"This plan was made again from {len(pairs)} {'answer' if len(pairs) == 1 else 'answers'} to an earlier plan, listed with it.")

    g = None
    root: Path | None = None
    if repo is not None:
        root = Path(repo).resolve()
        g = build_graph(root, use_cache=True, with_history=False)  # NotADirectoryError says what is wrong
    mentions = find_mentions(g, heard) if g else []
    test_files = settle.files_holding_tests(g) if g is not None else []  # what the model is told, and what a question about where a test goes is judged by

    raw = None
    if provider is not None:
        facts = None
        if g is not None:
            facts = intake.facts_for_model(mentions, dict(Counter(f.lang for f in g.files.values())), len(g.files), test_files)
        raw, used = intake.read_task(provider, words, facts, pairs)
        calls += used
        reading, vnotes, targets = intake.verify_reading(raw, words, answers)
        notes += vnotes
        if g is not None and targets:
            known = {m.text.lower() for m in mentions}
            mentions += [m for m in find_mentions(g, "", extra=targets, source="model") if m.text.lower() not in known]
    else:
        reading = _no_model_reading(task_type or "other")
    if task_type:
        reading = reading.model_copy(update={"task_type": task_type})

    reach = _reach(g, mentions) if g else []
    resolved = [m for m in mentions if not m.ambiguous and m.target]
    measured = bool(reach)
    code_gaps = intake.code_gaps(mentions, reading.task_type, g is not None, measured)
    kept, settled = settle.settle_gaps(reading.gaps, mentions, reach, test_files, {settle.tidy(q) for q, _ in pairs})  # a question the graph answers is shown with its fact, not asked (slice CE)
    gaps = sorted([*code_gaps, *kept], key=lambda x: not x.blocking)
    reading = reading.model_copy(update={"gaps": gaps, "settled": settled})

    decision = sizing.decide_tier(
        reading.task_type, reach, [m.file for m in resolved], reading.declared_risks, sensitive=sensitive, override=tier, allow_lower=allow_lower,
    )

    all_rules, rule_files, rule_notes = rules.load_rules_with_notes(root) if root else ([], [], [])
    notes += rule_notes
    applied: list = []
    if provider is not None and all_rules:
        chosen, rnotes, used = rules.select_rules(provider, heard, all_rules)  # the answers can make a rule apply that the request alone did not
        calls += used
        notes += rnotes
        applied += [rules.applied(r, why) for r, why in chosen]
    elif all_rules:
        applied += [rules.applied(r, "not filtered: no model was used to pick the ones that apply") for r in all_rules]
    applied += rules.from_prompt([*reading.constraints, *reading.out_of_scope])

    new_files: list[tuple[str, str, str]] = []
    if raw is not None:
        for nf in raw.files_to_create[: intake.MAX_NEW_FILES]:
            path = nf.path.strip().replace("\\", "/")
            if not intake.safe_new_path(path):
                notes.append(f'A file to create, "{nf.path[:60]}", was ignored: it is not a plain relative path inside the project.')
            elif g is not None and path in g.files:
                notes.append(f'"{path}" already exists, so the work would change it, not create it.')
            else:
                new_files.append((path, " ".join(nf.purpose.split()), nf.size))
    token_plan, tnotes = tokens.plan_tokens(g, root, mentions, reach, rule_files, new_files, decision.tier, budget, prompt=heard)
    notes += tnotes

    not_checked = [
        "Nothing was run, and nothing in the repository was changed or created. This is a plan.",
        "Token numbers are estimates (about 4 characters a token). They cover context to read and files to create, not the model's own reasoning or replies.",
        "No rule is checked by code: a person must review each one. What code does hold to is in the table of stop triggers in section 3.",
        "Names are matched exactly. A plain word such as build is not taken for a function unless it is written `build` or build().",
        "Only proven links count toward the size of a change. Dynamic calls and name-only matches are not counted.",
    ]
    if g is not None:
        not_checked.append("The size reflects only the code your request names. If the work turns out to touch other code, that was not measured.")
        not_checked += named_files.statements(root, g.files, heard, {c.path for c in token_plan.create})  # a file named that no run could be allowed to change (it is not source code SkillForge reads)
    if provider is not None:
        not_checked.append(
            "The model saw your words, the names and places of what you mentioned, file and language counts, the names of up to 10 files that hold tests, and the lines of your rule files. It saw no file contents."
        )
    else:
        not_checked.append("No model was used, so what the request contains and does not say was not read. Only the repository facts were planned.")
    if g is None:
        not_checked.append("No repository was given, so the size of the change, the rules and the reading plan could not be measured.")

    return TaskPlan(
        created_at=(now or datetime.now(timezone.utc)).isoformat(timespec="seconds"), prompt=words,
        mode="model" if provider is not None else "facts only", model=answering_label(provider) if provider is not None else "",
        repo=root.name if root else "", reading=reading, mentions=mentions, reach=reach, tier=decision,
        phases=process.phases_for(decision.tier), stop_triggers=process.stop_triggers_for(decision.tier), rules=applied,
        rules_found=len(all_rules), token_plan=token_plan, notes=notes, not_checked=not_checked, model_calls=calls,
        earlier=[EarlierAnswer(question=question, answer=answer) for question, answer in pairs],
    )


# ---- reading it ---------------------------------------------------------------------------------------


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _bullets(items, fmt) -> list[str]:
    return [fmt(i) for i in items] or ["- (none)"]


def render_markdown(p: TaskPlan, *, cover: bool = True) -> str:
    """The plan as Markdown. `cover=False` is what the in-app run shows its model (slice BZ): the stop triggers as the plain list they were, without the table about what a Claude Code suite does and without the
    note about the phases. The run cuts the plan it shows at `PLAN_CHARS`, a plan of this repository is already about that long, and its model has no use for a column about another place."""
    r, t, tp = p.reading, p.tier, p.token_plan
    out = ["# Task plan", "", "> **A plan only.** Nothing was run, and nothing was changed or created.", ""]
    out += [f"**Request:** {p.prompt}", "", f"**Read by:** {p.model if p.mode == 'model' else 'no model (facts only)'}" + (f" · repository `{p.repo}`" if p.repo else ""), ""]

    named = [m for m in p.mentions if not m.ambiguous]
    # The names are looked up in the request AND in the answers a plan made again was given (`heard` in make_plan): the heading must not say the request alone named them.
    named_title = "Code your request and answers name" if p.earlier else "Code your request names"
    named_lines = [f"**{named_title} (matched in the repository):**", *_bullets(named, lambda m: f"- `{m.text}` → {m.file}" + (f":{m.line}" if m.line else "")), ""]
    blocking = [g for g in r.gaps if g.blocking]
    question_lines = _bullets(r.gaps, lambda g: f"- {'**[BLOCKING]** ' if g.blocking else ''}{g.question} _{g.why}_ ({'found by the code graph' if g.source == 'code' else 'asked by the model'})")
    if p.mode == "model":
        out += ["## 1. What your request contains", "", f"**Kind of task:** {r.task_type}. {r.summary}", ""]
        out += ["**You asked for:**", *_bullets(r.stated, lambda i: f'- {i.text} — "{i.quote}"'), ""]
        out += ["**Rules you gave:**", *_bullets(r.constraints, lambda i: f'- {i.text} — "{i.quote}"'), ""]
        out += ["**You said NOT to:**", *_bullets(r.out_of_scope, lambda i: f'- {i.text} — "{i.quote}"'), ""]
        out += ["**Risks you named:**", *_bullets(r.declared_risks, lambda i: f'- {i.text} — "{i.quote}"'), ""]
        out += named_lines
        out += ["## 2. What it does NOT say", ""]
        out += [f"**Questions** ({len(blocking)} blocking, {len(r.gaps) - len(blocking)} other). Answer these before work starts:", "", *question_lines]
        if r.settled:
            out += ["", "**Answered by the code, not asked** (nothing to approve; if you meant something else, say so in the request and plan again):",
                    *[f"- {s.question} — {s.answer}" + (" (was a blocking question)" if s.blocking else "") for s in r.settled]]
        out += ["", "**Assumptions** (not facts: none is used until you approve it):", *_bullets(r.assumptions, lambda a: f"- {a.text} _{a.why}_"), ""]
    else:
        out += ["## 1. What your request contains, and what it does not say", "",
                f"**Not read.** No model was used, so what the request asks for, the rules and limits in it, and what it leaves out were not worked out. "
                f"Kind of task, as you gave it: **{r.task_type}**. Run again without `--no-ai` to get that part.", ""]
        out += named_lines
        out += ["**Questions the code graph found:**", "", *question_lines, ""]

    out += ["## 3. Size and process", "", f"**Tier {t.tier}: {process.TIER_NAMES[t.tier]}** (starting point for this kind of task: {t.baseline}). The highest signal wins:", ""]
    out += [f"- {s.name}: tier {s.floor}+ — {s.evidence}" for s in t.signals]
    if t.note:
        out += ["", f"_{t.note}_"]
    out += ["", f"Phases, each reading one file and writing one file under `{process.ARTIFACT_DIR}`:", "", "| # | Phase | Reads | Writes | Done when | A person approves |", "|---|---|---|---|---|---|"]
    out += [f"| {i} | {ph.title} | {ph.reads} | {ph.writes} | {ph.gate} | {'yes' if ph.approval else 'no'} |" for i, ph in enumerate(p.phases, start=1)]
    # What the plan PROMISES (the phases, the triggers) is said next to what CODE does about it (slice BZ, process.COVER): the in-app run does not walk the phases, and code acts on only some of the triggers.
    if cover:
        out += ["", process.PHASES_NOTE, "", "**It stops and asks when:**", "", "| # | It stops and asks when | In the in-app run | In a Claude Code suite |", "|---|---|---|---|"]
        out += [
            f"| {i} | {r['text'].replace('|', '/')} | **{r['run']}**: {r['run_how']} | **{r['suite']}**: {r['suite_how']} |"
            for i, r in enumerate(process.stop_cover(p.stop_triggers), start=1)
        ]
        out += [""]
    else:
        out += ["", "**It stops and asks when:**", *[f"- {s}" for s in p.stop_triggers], ""]

    out += [
        "## 4. Rules that apply", "",
        f"{len(p.rules)} listed, from {p.rules_found} found in the repository's rule files and your own words. **No rule is checked by code.** "
        "A person must review each one. What code does hold to is in the table of stop triggers in section 3.", "",
    ]
    out += ["| Id | Source | Rule | Why it applies |", "|---|---|---|---|"]
    out += [f"| {x.id} | {x.source}{':' + str(x.line) if x.line else ''} | {_cut(x.text.replace('|', '/'), 220)} | {x.why.replace('|', '/')} |" for x in p.rules] or ["| | | (none) | |"]
    out += [""]

    out += ["## 5. Token plan (estimates)", "", f"Budget to read: {tp.budget:,} tokens. Planned reading: **{tp.read_total:,}**" + (f" (the same files read whole would cost about {tp.whole_files_total:,})" if tp.whole_files_total > tp.read_total else "") + f". Method: {tp.method}.", ""]
    out += ["Read in this order, cheapest useful context first:", "", "| # | What | Tokens | Why |", "|---|---|---|---|"]
    out += [f"| {i} | `{x.path}`{(' ' + x.symbol + ' lines ' + x.lines) if x.kind == 'slice' else ' (whole file)'} | {x.tokens:,} | {x.why} |" for i, x in enumerate(tp.reads, start=1)] or ["| | (nothing to read) | | |"]
    if tp.dropped:
        out += ["", "**Not planned (over the budget, or beyond the most relevant tests):**", *[f"- `{x.path}` {x.symbol} ({x.tokens:,} tokens): {x.why}" for x in tp.dropped]]
    out += ["", "Files the work would create:", "", "| Path | For | Size | Tokens |", "|---|---|---|---|"]
    out += [f"| `{c.path}` | {c.purpose} | {c.size} | {c.tokens:,} |" for c in tp.create] or ["| (none) | | | |"]
    out += [""]

    if p.notes:
        out += ["## Notes", "", *[f"- {n}" for n in p.notes], ""]
    out += ["## What was NOT checked", "", *[f"- {n}" for n in p.not_checked], ""]
    return "\n".join(out)
