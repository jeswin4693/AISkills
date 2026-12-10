"""Making a Task Plan again from the person's answers, on the command line (slice BJ, docs/plan-again-cli.md).

The Task Plan page does this from a plan it keeps (`POST /api/plans/{id}/replan`, slice AO). The command keeps nothing, so the two things the page reads from its database
come from files the person names: the earlier plan (`plan ... --json --save FILE`) and a small file of answers. Everything else is the page's own code: the answers are read
by `approval.read_answers`, listed by `approval.earlier_pairs` and made into a plan by `make_plan`, so the two cannot disagree.

What is checked here is what a command adds: a file is bounded and read as text, a plan file is a plan, an answers file is an object of answers, and a plan made against one
repository is not moved to another. A refusal says what is wrong and never repeats what the person (or a file) wrote, except a repository name, shown cleaned."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from .approval import ApprovalError, earlier_pairs, read_answers_by_question
from .models import TaskPlan

MAX_FILE = 2_000_000  # bytes of either file: plans measured on this repository were 15 and 47 KB, so this is about forty times the widest, and a file named by a typing mistake is never read whole into memory


class AgainError(ValueError):
    """Something the person can fix. The message says what, and `main` prints it as an error with exit code 2."""


@dataclass(frozen=True)
class AgainSource:
    """What a plan made again starts from: the earlier plan's own request, the name of the repository it was measured against ("" if it had none), and the (question, answer)
    pairs it is read with (the answers the earlier plan was itself made from, then the new ones)."""

    task: str
    repo_name: str
    pairs: list[tuple[str, str]]


def read_source(plan_file: str, answers_file: str) -> AgainSource:
    plan = _read_plan(plan_file)
    data = _read_json(answers_file, "The answers file", "")
    if not isinstance(data, dict):
        raise AgainError('The answers file must hold a JSON object: {"<the question\'s words, as the plan printed them>": "<your answer>"}.')
    try:
        answers = read_answers_by_question(plan, data)
    except ApprovalError as exc:
        raise AgainError(str(exc)) from None
    if not answers.questions:
        raise AgainError("The answers file has no answer in it. Write each answer next to the words of the question it answers.")
    return AgainSource(task=plan.prompt, repo_name=plan.repo, pairs=earlier_pairs(plan, answers))


def check_repo(expected: str, folder: str | None) -> None:
    """A plan made again is never silently moved to another repository (the page refuses the same way). `expected` is the name the earlier plan recorded: "" means it had none,
    and then any repository, or none, is allowed. `folder` is the repository the command was given (a copy's folder for a link)."""
    if not expected:
        return
    if folder is None:
        raise AgainError(
            f'This plan was measured against "{_shown(expected)}". Give its folder or link with --repo, so the plan made again is measured against it too, or make a new plan.'
        )
    given = Path(folder).resolve().name
    if given != expected:
        raise AgainError(f'This plan was made for "{_shown(expected)}", not "{_shown(given)}". Give the same repository, or make a new plan.')


def _shown(name: str) -> str:
    """A repository name as it is printed: a saved plan can come from anybody, so no control character or direction mark (a terminal escape, a right-to-left override) gets
    through, and it is short."""
    return "".join(ch for ch in name if ch.isprintable())[:80]


def _read_plan(path: str) -> TaskPlan:
    data = _read_json(path, "The plan file", " Save the plan with `plan ... --json --save FILE`: the Markdown version cannot be read again.")
    try:
        return TaskPlan.model_validate(data)
    except ValidationError:
        raise AgainError("The plan file is not a plan that `plan ... --json --save FILE` wrote.") from None


def _read_json(path: str, what: str, hint: str) -> object:
    """A bounded file read as JSON (a byte-order mark, which Notepad writes, is allowed). Every failure is one of three sentences, never the system's own message, which
    holds a path."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_FILE + 1)
    except OSError:
        raise AgainError(f"{what} cannot be read.") from None
    if len(raw) > MAX_FILE:
        raise AgainError(f"{what} is too big: {MAX_FILE:,} bytes at most.")
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:  # before ValueError, which it is a kind of
        raise AgainError(f"{what} cannot be read: it is not text.") from None
    except (ValueError, RecursionError):  # a parser gives up on text nested thousands deep
        raise AgainError(f"{what} is not JSON.{hint}") from None
