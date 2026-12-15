"""The person's side of a Task Plan (slice AN): their answers, their decisions on assumptions, what stops an approval, and the approved plan as text.

The plan itself never changes after it is made. A person answers its questions in their own words and approves or rejects each assumption, and CODE decides
whether that is enough to approve: every blocking question has an answer and every assumption has a decision. Code checks that an answer EXISTS, never that it is
right, and the text says so. Nothing here asks a model anything.

Answers and decisions are kept by POSITION in the plan's own lists (`reading.gaps`, `reading.assumptions`), which are fixed once the plan is made.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from . import process
from .models import TaskPlan
from .plan import render_markdown

CARRIED = "carried over from the earlier plan"  # how the record marks an answer or decision that nobody typed or decided on this plan (slice AO)
MAX_ANSWER = 2000  # characters of one answer
DECISIONS = ("approve", "reject")
ANSWER, DECIDE = "Answer: ", "Decide: "  # how an item that stops an approval begins: a blocking question, or an assumption

# Control characters (a NUL, a terminal escape) and the marks that reorder text (right-to-left override and isolates) can hide or forge what a reader sees. A tab and a
# line break are kept: an answer may have several lines.
_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f‪-‮⁦-⁩]")


class ApprovalError(Exception):
    """Something in the answers the person can fix. The message says what, never what the person wrote."""


def clean(text: str) -> str:
    """An answer as it is kept: line breaks plain, unsafe characters gone, trimmed."""
    return _UNSAFE.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


@dataclass(frozen=True)
class Answers:
    questions: dict[int, str]  # position in the plan's gaps -> the person's words
    assumptions: dict[int, str]  # position in the plan's assumptions -> "approve" or "reject"

    def as_json(self) -> dict[str, dict[str, str]]:
        """What is stored: positions as text (JSON keys), in order, so the same answers always make the same text."""
        return {
            "questions": {str(i): self.questions[i] for i in sorted(self.questions)},
            "assumptions": {str(i): self.assumptions[i] for i in sorted(self.assumptions)},
        }

    @classmethod
    def from_json(cls, stored: object) -> "Answers":
        """What was stored, read back. A damaged record reads as NO answers: never a crash, and never a guess at what was meant."""
        empty = cls({}, {})
        if not isinstance(stored, dict):
            return empty
        questions, assumptions = stored.get("questions", {}), stored.get("assumptions", {})
        if not isinstance(questions, dict) or not isinstance(assumptions, dict):
            return empty
        try:
            q = {int(k): v for k, v in questions.items()}
            a = {int(k): v for k, v in assumptions.items()}
        except (TypeError, ValueError):
            return empty
        if not all(isinstance(v, str) and v for v in q.values()) or not all(v in DECISIONS for v in a.values()):
            return empty
        return cls(q, a)


def read_answers(plan: TaskPlan, questions: Mapping[str, object], assumptions: Mapping[str, object]) -> Answers:
    """The answers and decisions a person sent, checked against THIS plan. A blank answer or decision means "none" (it removes one). Anything else wrong is refused by
    position, so the page can point at it."""
    gaps, owned = plan.reading.gaps, plan.reading.assumptions
    q: dict[int, str] = {}
    for key, value in questions.items():
        i = _position(key, len(gaps), "question")
        if not isinstance(value, str):
            raise ApprovalError(f"The answer to question {i + 1} must be text.")
        text = clean(value)
        if not text:
            continue
        if len(text) > MAX_ANSWER:
            raise ApprovalError(f"The answer to question {i + 1} is too long: {MAX_ANSWER:,} characters at most (it is {len(text):,}).")
        if not any(ch.isalnum() for ch in text):
            raise ApprovalError(f"The answer to question {i + 1} has no words in it. Write the answer in words.")
        q[i] = text
    a: dict[int, str] = {}
    for key, value in assumptions.items():
        i = _position(key, len(owned), "assumption")
        if value is None or value == "":
            continue
        if value not in DECISIONS:
            raise ApprovalError(f"The decision on assumption {i + 1} must be approve or reject.")
        a[i] = str(value)
    return Answers(q, a)


def _position(key: object, count: int, what: str) -> int:
    text = str(key)
    if not re.fullmatch(r"[0-9]{1,6}", text) or int(text) >= count:
        raise ApprovalError(f"There is no {what} number {text}.")
    return int(text)


# ---- making a plan again from the answers (slice AO) ---------------------------------------------------------


def answered_pairs(plan: TaskPlan, answers: Answers) -> list[tuple[str, str]]:
    """(question, answer) for each question of THIS plan that the person answered, in the plan's own order. A decision on an assumption is not an answer."""
    return [(g.question, answers.questions[i]) for i, g in enumerate(plan.reading.gaps) if i in answers.questions]


def earlier_pairs(plan: TaskPlan, answers: Answers) -> list[tuple[str, str]]:
    """What a plan made again from this one is read with: the answers this plan was itself made from (a plan made again does not ask what was already answered, so its own
    questions never hold them), then the answers to its own questions. A question asked again under the same words is listed once, with the newer answer."""
    own = answered_pairs(plan, answers)
    asked = {_tidy(question) for question, _ in own}
    inherited = [(e.question, e.answer) for e in plan.earlier if _tidy(e.question) not in asked]
    return [*inherited, *own]


def _tidy(text: str) -> str:
    """A question or an assumption as it is compared for carrying over: spaces tidied and capitals ignored. Nothing fuzzier: two that only look alike are two."""
    return " ".join(text.split()).casefold()


def read_answers_by_question(plan: TaskPlan, by_words: Mapping[str, object]) -> Answers:
    """The answers a person wrote on the command line (slice BJ): each is named by the WORDS of the question it answers, as the plan printed them, because a printed plan has no
    numbers. The words are matched the way `carry` matches (spaces tidied, capitals ignored, nothing fuzzier), then everything goes through `read_answers`, so a command-line
    answer is cleaned and limited exactly like one typed on the page. Refused by the answer's place in the file; the words the person wrote are never repeated."""
    asked: dict[str, int] = {}
    for i, g in enumerate(plan.reading.gaps):
        asked.setdefault(_tidy(g.question), i)  # two questions with the same words: the first one takes the answer
    by_position: dict[str, object] = {}
    first_seen: dict[int, int] = {}  # position in the plan -> the answer's place in the file
    for place, (words, value) in enumerate(by_words.items(), start=1):
        position = asked.get(_tidy(words))
        if position is None:
            raise ApprovalError(f"Answer {place} in the file is to a question this plan does not ask. Write the question's words as the plan printed them.")
        if position in first_seen:
            raise ApprovalError(f"Answers {first_seen[position]} and {place} in the file are to the same question.")
        first_seen[position] = place
        by_position[str(position)] = value
    return read_answers(plan, by_position, {})


def carry(old: TaskPlan, old_answers: Answers, new: TaskPlan) -> tuple[Answers, int, int]:
    """What a plan made again keeps from the earlier plan: the answer to each question it asks word for word again, and the decision on each assumption it makes word for
    word again (after tidying spaces and capitals). Positions are those of the NEW plan. Returns the answers and how many questions and assumptions were carried."""
    answered = {_tidy(g.question): old_answers.questions[i] for i, g in enumerate(old.reading.gaps) if i in old_answers.questions}
    decided = {_tidy(x.text): old_answers.assumptions[i] for i, x in enumerate(old.reading.assumptions) if i in old_answers.assumptions}
    questions = {i: answered[_tidy(g.question)] for i, g in enumerate(new.reading.gaps) if _tidy(g.question) in answered}
    assumptions = {i: decided[_tidy(x.text)] for i, x in enumerate(new.reading.assumptions) if _tidy(x.text) in decided}
    return Answers(questions, assumptions), len(questions), len(assumptions)


# ---- what stops an approval ----------------------------------------------------------------------------------


def missing(plan: TaskPlan, answers: Answers) -> list[str]:
    """What stops an approval, in the plan's own order: a blocking question with no answer, and an assumption with no decision."""
    out = [f"{ANSWER}{g.question}" for i, g in enumerate(plan.reading.gaps) if g.blocking and i not in answers.questions]
    out += [f"{DECIDE}{x.text}" for i, x in enumerate(plan.reading.assumptions) if i not in answers.assumptions]
    return out


def blocked_message(stops: list[str]) -> str:
    """Why an approval was refused, in a sentence: how many blocking questions have no answer and how many assumptions have no decision."""
    questions = sum(1 for s in stops if s.startswith(ANSWER))
    assumptions = sum(1 for s in stops if s.startswith(DECIDE))
    parts = []
    if questions:
        parts.append(f"{questions} blocking {'question has' if questions == 1 else 'questions have'} no answer")
    if assumptions:
        parts.append(f"{assumptions} {'assumption has' if assumptions == 1 else 'assumptions have'} no decision")
    return "Not ready to approve: " + ", and ".join(parts) + "."


def unanswered(plan: TaskPlan, answers: Answers) -> list[str]:
    """Questions that are not blocking and have no answer: they do not stop an approval, and the approved plan says they were left open."""
    return [g.question for i, g in enumerate(plan.reading.gaps) if not g.blocking and i not in answers.questions]


def fingerprint(stored_plan: Mapping[str, Any], answers: Answers) -> str:
    """SHA-256 of the plan as made together with the answers and decisions. It names one record in this app: it is not a signature, and it proves nothing about who
    approved it."""
    body = json.dumps({"plan": stored_plan, "answers": answers.as_json()}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# ---- the text -----------------------------------------------------------------------------------------------


def _quoted(text: str) -> list[str]:
    """A person's words, verbatim and unable to change the text around them: a single plain line is quoted, anything else sits in a fence one backtick longer than the
    longest run of backticks inside it."""
    if "\n" not in text and "`" not in text:
        return [f'  - Your answer: "{text}"']
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return ["  - Your answer:", "", f"    {fence}text", *[f"    {line}" for line in text.split("\n")], f"    {fence}", ""]


def answers_markdown(plan: TaskPlan, answers: Answers, approval: Mapping[str, Any] | None, carried: Answers | None = None) -> list[str]:
    """The section that follows a plan's own text: where it stands, the answers word for word, what was left open, and the decision on each assumption.
    `carried` is the answers and decisions that were carried over from the earlier plan and are still as they were carried (a plan made again, slice AO): they are marked, because
    nobody typed or decided them on THIS plan."""
    r = plan.reading
    carried = carried or Answers({}, {})
    mark = f" _({CARRIED})_"
    out = ["## 6. Your answers and approval", ""]
    if approval:
        tier = int(approval["tier"])
        out += [
            f"**APPROVED** on {approval['approved_at']}. Tier {tier}: {process.TIER_NAMES[tier]}. Fingerprint `{approval['fingerprint']}`.",
            "",
            "_The fingerprint names this record in the app that made it. It is not a signature, and it does not say who approved._",
        ]
    else:
        out += ["**NOT APPROVED yet.** This is a draft: a person has not approved it."]
    out += [
        "", "_Your answers are your own words, as you typed them" + ("; those marked as carried over were typed on the earlier plan" if carried.questions or carried.assumptions else "")
        + ". The code checks that an answer exists, not that it is right._", "",
        *([f"_Items marked \"{CARRIED}\" were carried because this plan asked or assumed the same thing word for word. They were not typed or decided on this plan._", ""] if carried.questions or carried.assumptions else []),
        "**Questions and your answers:**", "",
    ]
    answered = [(i, g) for i, g in enumerate(r.gaps) if i in answers.questions]
    for i, g in answered:
        out += [f"- {'**[blocking]** ' if g.blocking else ''}{g.question}{mark if i in carried.questions else ''}", *_quoted(answers.questions[i])]
    if not answered:
        out += ["- (none answered)"]
    left = unanswered(plan, answers)
    out += ["", "**Left unanswered (not blocking):**", "", *([f"- {q}" for q in left] or ["- (none)"]), ""]
    undecided = [x for i, x in enumerate(r.assumptions) if i not in answers.assumptions]

    def decided(decision: str) -> list[str]:
        """The assumptions with this decision, each marked when it was carried over from the earlier plan and not decided on this one."""
        return [f"- {x.text}{mark if i in carried.assumptions else ''}" for i, x in enumerate(r.assumptions) if answers.assumptions.get(i) == decision] or ["- (none)"]

    out += ["**Assumptions you approved (the work may rely on these):**", "", *decided("approve"), ""]
    out += ["**Assumptions you did NOT approve (the work must not assume these: it asks instead):**", "", *decided("reject"), ""]
    if undecided:
        out += ["**Assumptions not decided yet (none is used):**", "", *[f"- {x.text}" for x in undecided], ""]
    out += [
        "> The size of the change, the tier and the token plan above were measured **before** the answers on this page. They were not measured again, "
        "so an answer such as \"I mean `cli.py::build`\" has not changed them. **Plan again with my answers** makes a new plan from the request and these answers, "
        "and measures it.", "",
    ]
    return out


def earlier_markdown(plan: TaskPlan) -> list[str]:
    """The section for a plan that was made again: the answers it was made from, word for word, and what is and is not the person's own words in it."""
    out = [
        "## Answers this plan was made from", "",
        "_This plan was made again from the answers to an earlier plan. The answers are the person's own words, as typed. The questions were written by a program._", "",
    ]
    for e in plan.earlier:
        out += [f"- {e.question}", *_quoted(e.answer)]
    return out


def _plan_parts(plan: TaskPlan, cover: bool = True) -> list[str]:
    """The plan's own Markdown and, for a plan made again, the section of the answers it was made from: the two parts the page and the command both start from. `cover=False`: see `render_markdown`."""
    parts = [render_markdown(plan, cover=cover).rstrip("\n")]
    if plan.earlier:
        parts.append("\n".join(earlier_markdown(plan)))
    return parts


def render_made_again(plan: TaskPlan) -> str:
    """What `plan --again` prints (slice BJ): the plan, then the answers it was made from, so its note "listed with it" is true. The page shows the same two parts first."""
    return "\n\n".join(_plan_parts(plan)) + "\n"


def render_approved(plan: TaskPlan, answers: Answers, approval: Mapping[str, Any] | None, carried: Answers | None = None, *, cover: bool = True) -> str:
    """The plan's own Markdown, then (for a plan made again) the answers it was made from, then the answers given on this page and the approval."""
    return "\n\n".join([*_plan_parts(plan, cover), "\n".join(answers_markdown(plan, answers, approval, carried))])
