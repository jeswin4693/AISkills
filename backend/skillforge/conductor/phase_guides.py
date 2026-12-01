"""What an agent does in each phase of a suite (slice AP): a fixed table, written once, kept short because every word of a skill is read on every use.

Nothing here comes from a plan, a person or a model: it is the same text for every plan, which is what makes it safe to put in a skill. The plan decides WHICH phases a task has
(`process.phases_for`); this says how each is done. Each guide is imperative, concrete, and ends in something a person can check.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Guide:
    do: tuple[str, ...]  # what to do, in order
    file: str  # the file the phase writes in the task folder; "" when its result is the change itself (the code, a test) and no file is written
    headings: tuple[str, ...] = ()  # the headings that file must have, so the next phase and the person find what they need


GUIDES: dict[str, Guide] = {
    "change": Guide(
        do=(
            "Make the one change the plan describes, in the files the rules allow.",
            "Change nothing else: no tidying, no renaming, no extra feature.",
            "Show the diff when you are done.",
        ),
        file="",
    ),
    "verify": Guide(
        do=(
            "Run the check that proves the change works: a test, a command, or opening the page. Do not say it works without running it.",
            "Write what you ran, what you expected and what happened.",
        ),
        file="verify.md",
        headings=("Check", "Expected", "Result"),
    ),
    "reproduce": Guide(
        do=(
            "Write one test that fails for the reason the plan describes.",
            "Run it. Confirm it fails for THAT reason, not for a typo or a missing import.",
            "Do not change the code yet.",
        ),
        file="",
    ),
    "fix": Guide(
        do=(
            "Make the smallest change that turns the failing test green.",
            "No cleanup and no extra feature. If the test was wrong, stop and ask.",
        ),
        file="",
    ),
    "test": Guide(
        do=(
            "Run the related tests, and the whole suite if it is quick.",
            "Never weaken, skip or delete a test to make it pass. If a test looks wrong, stop and ask.",
            "Write the command you ran and what it reported. List each test on its own line as `path/to/test_file.py::test_name: passed`, `failed` or `not run`. A test you did not run is `not run`, never passed.",
        ),
        file="test-results.md",
        headings=("Command", "Result", "Not run"),
    ),
    "review": Guide(
        do=(
            "Read the diff against `00-plan.md`: the scope, the files you may change, the assumptions you relied on. Read `test-results.md` too, and say what it lists as not run.",
            "For each rule in `rules.md`, say whether the diff keeps it, and name the line that shows it. A rule you cannot judge is marked for the person, never passed.",
            "List anything the diff does that the plan did not ask for.",
        ),
        file="review.md",
        headings=("Scope", "Rules", "Not asked for", "Verdict"),
    ),
    "report": Guide(
        do=(
            "Read every file the earlier phases wrote in the task folder (such as `01-requirements.md`, `02-design.md`, `02a-risk.md`, `02b-decision.md`, `03-tasks.md`, `test-results.md`, `review.md`, `05a-security.md`), so the report is true to them.",
            "Write what was done, what was not done, and what the person should check themselves.",
            "Say plainly what you could not run or verify.",
        ),
        file="report.md",
        headings=("Done", "Not done", "To check"),
    ),
    "requirements": Guide(
        do=(
            "Turn the plan into numbered requirements, one behaviour each. Write each as its own heading: `## R1: <short title>`, then `## R2: <short title>`, ...",
            "Under each heading give at least one acceptance criterion a test can check, one per line: `R1.1: <criterion>`, `R1.2: <criterion>`, ...",
            "Use only what the plan and the person's answers say. Anything else is a question for the person, not a requirement.",
        ),
        file="01-requirements.md",
        headings=("R1 (one heading per requirement, with its criteria)", "Open questions"),
    ),
    "design": Guide(
        do=(
            "Under the heading 'Changes per requirement' write one heading for each requirement, `### R1`, and under it each file that changes, in backticks, such as `src/util.py`, with what changes in it. Only files the rules allow.",
            "Prefer the smallest design that works. Give each option you rejected one line and the reason.",
        ),
        file="02-design.md",
        headings=("Approach", "Changes per requirement", "Rejected options", "Risks"),
    ),
    "risk": Guide(
        do=(
            "For each requirement, list what could go wrong, how you would notice, and how to undo the change.",
            "A risk with no way to notice it, or no way to undo it, is stated as such, not hidden.",
        ),
        file="02a-risk.md",
        headings=("Risk", "How to notice", "How to undo"),
    ),
    "decision": Guide(
        do=(
            "Write the options you considered, the one chosen, and why, in plain words.",
            "Say what would make you revisit the choice.",
        ),
        file="02b-decision.md",
        headings=("Options", "Choice", "Why", "Revisit if"),
    ),
    "tasks": Guide(
        do=(
            "Split the design into small tasks. Each ends in a test.",
            "Write each task as a heading `## T1: <title>` with three lines under it: `Requirement: R1`, `File: path/to/file`, `Test: path/to/test_file.py::test_name`. Separate several files or tests with commas.",
            "Order them so every step leaves the tests passing. If `02a-risk.md` or `02b-decision.md` exist, read them too: the risks and the decision shape the order.",
        ),
        file="03-tasks.md",
        headings=("T1 (one heading per task: requirement, file, test)",),
    ),
    "implement": Guide(
        do=(
            "Take the tasks one at a time. For each: write the test, watch it fail, make it pass.",
            "Touch only the files the rules allow. If you need another file, stop and ask.",
            "Do not commit unless the person asked you to. Leave the diff for review.",
        ),
        file="",
    ),
    "security": Guide(
        do=(
            "Look at the diff for secrets, permissions, untrusted input and new dependencies. One line for each, even if the line is 'none found'.",
            "Anything that touches a secret or opens network access stops the work until the person approves it.",
        ),
        file="05a-security.md",
        headings=("Secrets", "Permissions", "Inputs", "Dependencies"),
    ),
}
