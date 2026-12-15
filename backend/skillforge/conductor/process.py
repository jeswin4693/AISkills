"""The process for each tier: phases, the file each one reads and writes, how we know it is done, and when to stop.

These are fixed tables, not model output. A later step turns each phase into a skill; this step only plans.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .models import Phase

TIER_NAMES = {0: "Trivial", 1: "Small fix", 2: "Feature or refactor", 3: "Complex or risky"}
ARTIFACT_DIR = ".skillforge/tasks/<task>/"


def _p(id_: str, title: str, reads: str, writes: str, gate: str, approval: bool = False) -> Phase:
    return Phase(id=id_, title=title, reads=reads, writes=writes, gate=gate, approval=approval)


_INTAKE = _p("intake", "Plan", "your request", "00-plan.md", "the scope, the allowed files, the rules and the budget are written down and you approved them", True)
_REPORT = _p("report", "Report", "the previous phase's file", "report.md", "what was done, what was not, and what to check is written")


def phases_for(tier: int) -> list[Phase]:
    if tier <= 0:
        return [
            _INTAKE,
            _p("change", "Change", "00-plan.md", "the change itself", "only files named in the plan were touched"),
            _p("verify", "Verify", "the change", "verify.md", "the check that proves it ran, and its result is written"),
            _REPORT,
        ]
    if tier == 1:
        return [
            _INTAKE,
            _p("reproduce", "Reproduce", "00-plan.md", "a failing test", "a test fails for the reason you described"),
            _p("fix", "Fix", "the failing test", "the fix", "the smallest change that makes that test pass"),
            _p("test", "Test", "the fix", "test results", "the whole related test set passes, and none was weakened"),
            _p("review", "Quick review", "the diff", "review.md", "the diff matches the plan and breaks no listed rule"),
            _REPORT,
        ]
    core = [
        _INTAKE,
        _p("requirements", "Requirements", "00-plan.md", "01-requirements.md", "every requirement has an id and at least one acceptance criterion"),
        _p("design", "Design", "01-requirements.md", "02-design.md", "every requirement is addressed by the design", tier >= 2),
        _p("tasks", "Task list", "02-design.md", "03-tasks.md", "every task points to a requirement, and every requirement to a task"),
        _p("implement", "Implement, tests first", "03-tasks.md", "the code and its tests", "each task has a test that failed before and passes now"),
        _p("test", "Test", "the code", "test results", "every acceptance criterion has a passing test"),
        _p("review", "Review", "the diff", "review.md", "the diff matches the plan, and each applicable rule is addressed with evidence", True),
        _REPORT,
    ]
    if tier == 2:
        return core
    extra = [
        _p("risk", "Risk and rollback", "02-design.md", "02a-risk.md", "each risk has a way to detect it and a way to undo the change", True),
        _p("decision", "Decision record", "02-design.md", "02b-decision.md", "the options considered and the reason for the choice are written", True),
        _p("security", "Security review", "the diff", "05a-security.md", "secrets, permissions, inputs and dependencies were each looked at", True),
    ]
    out = core[:3] + extra[:2] + core[3:7] + [extra[2]] + core[7:]
    return [Phase(**{**p.model_dump(), "approval": True}) for p in out]  # tier 3: a person approves every phase


def trace_mode(tier: int) -> str | None:
    """Which check of the task files a tier's suite ships, chosen from the PHASES the tier has and not from its number (slice BK, docs/trace-results.md):
    `"chain"` when there is a requirements phase (requirements, design, tasks and test results can be lined up), `"results"` when there is only a test phase (the test results are all
    there is to look at), `None` when neither file is ever written (tier 0: its verify.md names no test)."""
    ids = {phase.id for phase in phases_for(tier)}
    if "requirements" in ids:
        return "chain"
    return "results" if "test" in ids else None


# (condition in plain words, lowest tier it applies to)
STOP_TRIGGERS = [
    ("A question marked blocking is still unanswered.", 0),
    ("An action would touch a file the plan does not allow.", 0),
    ("A rule from the plan would be broken. This is a hard stop, not a question.", 0),
    ("A destructive action is about to happen (delete, overwrite, force).", 0),
    ("A new dependency, a secret, or network access appears.", 1),
    ("The change grows much larger than the plan said.", 1),
    ("The same test fails twice.", 1),
    ("The reading budget is 80% used or exceeded.", 1),
    ("Any phase of a tier 3 task ends.", 3),
]


def stop_triggers_for(tier: int) -> list[str]:
    return [text for text, lowest in STOP_TRIGGERS if tier >= lowest]


# ---- what CODE does about each trigger (slice BZ, docs/superpowers/specs/2026-12-15-plan-says-what-code-does-design.md) ----------------------------------------------------------------------------------
# The list above is what the plan PROMISES. A plan is carried out in two places, and code acts on only some of the nine in each: this table says which, in four words, so the plan never says more than the code does.
# It is looked up by the trigger's own text when a plan is READ (the text of a trigger is stored in saved plans and never changes), and it is never stored, so no approval's fingerprint depends on it.
# Every claim that code acts names the test that shows it, and `tests/test_stop_cover.py` fails when that test is gone: a claim here is only worth what its test is worth.

STOPS, PARTLY, NOT_CHECKED, CANNOT = "stops", "partly", "not checked", "cannot happen"  # code refuses or ends/pauses the run for it / only in some cases / no code looks at it / the run cannot do the thing at all


@dataclass(frozen=True)
class Cover:
    """What code does about one stop trigger: in the in-app run (`runner.py`) and in a Claude Code suite (`suite.py`, `enforce.py`). `*_tests` are `tests/<file>.py::<test name>`, one or more for each side that acts."""

    run: str
    run_how: str
    suite: str
    suite_how: str
    run_tests: tuple[str, ...] = ()
    suite_tests: tuple[str, ...] = ()


_UNKNOWN = "Nothing in the code is known to act on this one."


def _t(file: str, name: str) -> str:
    return f"tests/{file}::{name}"


_APPROVAL_REFUSED = _t("test_plan_sessions.py", "test_an_approval_with_blocking_questions_unanswered_is_refused_and_lists_each_one")

COVER: dict[str, Cover] = {
    "A question marked blocking is still unanswered.": Cover(
        STOPS, "The plan cannot be approved while one has no answer, and a run starts only from an approved plan.",
        STOPS, "The same: a suite is made only from an approved plan.",
        run_tests=(_APPROVAL_REFUSED, _t("test_task_runs.py", "test_a_run_starts_only_from_an_approved_plan_whose_record_is_intact")),
        suite_tests=(_APPROVAL_REFUSED, _t("test_suite_api.py", "test_a_plan_that_is_not_approved_makes_no_suite")),
    ),
    "An action would touch a file the plan does not allow.": Cover(
        STOPS, "The edit is refused and the model is told why. Three refusals end the run.",
        PARTLY, "Only with the hook turned on, once the agent has made the task folder (its first step), and only for Write, Edit and NotebookEdit. A shell command is not seen.",
        run_tests=(_t("test_runner_actions.py", "test_an_edit_is_allowed_only_on_an_exact_listed_path"), _t("test_runner_loop.py", "test_three_refusals_of_the_rules_stop_the_run")),
        suite_tests=(_t("test_enforce_task_files.py", "test_a_file_that_is_not_on_the_list_is_blocked_and_says_so_in_words"),),
    ),
    "A rule from the plan would be broken. This is a hard stop, not a question.": Cover(
        NOT_CHECKED, "No rule is checked by code. Only the list of allowed files is.",
        NOT_CHECKED, "No rule is checked by code. The skill asks the agent to follow them, and a person reviews each one.",
    ),
    "A destructive action is about to happen (delete, overwrite, force).": Cover(
        CANNOT, "The run applies nothing and has no action that deletes a file. It can propose a new text for a file it may change; nothing happens until a person applies the diff.",
        NOT_CHECKED, "The hook does not see shell commands such as rm or git.",
    ),
    "A new dependency, a secret, or network access appears.": Cover(
        PARTLY, "File names that look like a key or a secret are refused. An edit to a dependency list is not stopped; with checks on, a check says it could not test it.",
        NOT_CHECKED, "Nothing looks for a new dependency, a secret or network use.",
        run_tests=(_t("test_runner_actions.py", "test_secret_names_and_dependency_folders_are_refused"), _t("test_checks.py", "test_change_that_edits_a_dependency_file")),
    ),
    "The change grows much larger than the plan said.": Cover(
        STOPS, "The plan names no size, so a limit on changed lines by tier stands in. A bigger proposal is refused, and the run pauses at 80%.",
        NOT_CHECKED, "Nothing measures how much the change grows.",
        run_tests=(
            _t("test_runner_loop.py", "test_a_change_that_would_pass_the_limit_is_refused_in_words_and_a_smaller_one_still_works"),
            _t("test_runner_loop.py", "test_the_size_of_the_change_pauses_at_80_percent_once_and_not_again_after_continue"),
        ),
    ),
    "The same test fails twice.": Cover(
        PARTLY, "Only when checks are on and a test command is chosen: then two checks that newly fail the same test end the run. Otherwise no test is run.",
        NOT_CHECKED, "Nothing counts test failures.",
        run_tests=(_t("test_runner_checks.py", "test_the_same_test_twice_stops_the_run_and_keeps_the_proposals"),),
    ),
    "The reading budget is 80% used or exceeded.": Cover(
        STOPS, "The run pauses at 80% and asks you to continue or stop. A read that would pass 100% is refused.",
        NOT_CHECKED, "A script exits 2 at 80% of the budget if the agent runs it and tells it what it used. Nothing runs it for you and nothing stops the agent.",
        run_tests=(_t("test_runner_loop.py", "test_the_reading_budget_pauses_at_80_percent_once_and_never_shows_a_read_that_would_pass_100"),),
    ),
    "Any phase of a tier 3 task ends.": Cover(
        NOT_CHECKED, "The run has no phases. It asks for one approval, the plan's, before it starts.",
        PARTLY, "Only with the hook turned on and the task folder made: the next phase's file is refused until you have typed your approval. The last phase has no next file, and a shell command can still write the marker.",
        suite_tests=(_t("test_enforce_approvals.py", "test_a_phase_file_is_refused_until_the_person_approved_the_earlier_phase"),),
    ),
}

_NO_CLAIM = Cover(NOT_CHECKED, _UNKNOWN, NOT_CHECKED, _UNKNOWN)  # a trigger the table has no row for: no claim without evidence

PHASES_NOTE = (
    "These phases are walked by the Claude Code suite made from this plan, and only there. The in-app run does not walk them and does not ask these approvals: "
    "it asks for one approval, the plan's, before it starts."
)


def cover_of(text: str) -> Cover:
    return COVER.get(text, _NO_CLAIM)


def stop_cover(texts: Sequence[str]) -> list[dict[str, str]]:
    """One row for each trigger text, in the order given: what code does about it in the in-app run and in a Claude Code suite. A text the table does not know reads `not checked`."""
    out: list[dict[str, str]] = []
    for text in texts:
        c = cover_of(text)
        out.append({"text": text, "run": c.run, "run_how": c.run_how, "suite": c.suite, "suite_how": c.suite_how})
    return out
