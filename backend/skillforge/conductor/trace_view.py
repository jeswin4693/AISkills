"""The requirement-to-test chain of an APPROVED plan, for a project folder (slice BF, docs/trace-page.md).

Slice AR made a checker, `suite_assets/trace_chain.py`, that says whether the files an agent wrote in `.skillforge/tasks/<suite name>/` REFERENCE each other correctly. Until now it was a command and
a script. This module is what the page's section and `POST /api/plans/{id}/trace` call: for an approved plan and a project folder it finds the task folder, gives the checker the allowed files
the suite's own `rules.md` lists and the project as the repository the named tests are looked up in, and returns what the checker says, UNCHANGED, so the page and `skillforge trace` cannot
disagree.

Reads only. No model, no sandbox, no program is started, nothing is written or stored. The files are an agent's (untrusted); the checker prints only strict tokens (ids, plain file and test
names, counts, fixed sentences), and this module adds nothing that is not made of the suite's own name and the project folder's NAME (its path is never in an answer).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import process
from .models import TaskPlan
from .suite import SuiteError, build_suite
from .suite_assets import trace_chain

NO_CHAIN = "This plan's tier has no requirements phase, so its suite has no task files to trace."
NOT_A_FOLDER = "Not a directory on this computer: check the path."
NOT_ABSOLUTE = "Give the folder of your project as an absolute path on this computer, such as C:" + chr(92) + "code" + chr(92) + "myproject."
NETWORK = "Network paths are not read: use a folder on this computer (map the share to a drive letter first)."
LINK = "Give the folder of your own project on this computer: the task files are written in your own project folder, not in a GitHub copy."
LEADS_OUT = "The task folder of this plan is not inside the project folder (a link leads out of it), so nothing was read."

_NETWORK_PREFIXES = (chr(92) * 2, "//")  # a UNC path: opening it would reach out to another machine
_LINK_PREFIXES = ("http://", "https://", "github.com/", "www.github.com/")


class TraceRefused(Exception):
    """The trace cannot be made from what was given: said in words, never a traceback."""


def has_chain(tier: int) -> bool:
    """Whether a tier's suite has a requirements phase, which is what a chain of references is about (the suite ships the trace script on the same test)."""
    return any(phase.id == "requirements" for phase in process.phases_for(tier))


def _project(folder: object) -> Path:
    """The folder a person typed: absolute, on this computer, a directory. A GitHub link is refused in its own words, and nothing is downloaded: a link has no `.skillforge` folder."""
    text = folder.strip() if isinstance(folder, str) else ""
    if text.lower().startswith(_LINK_PREFIXES):
        raise TraceRefused(LINK)
    if text.startswith(_NETWORK_PREFIXES):
        raise TraceRefused(NETWORK)
    try:
        if not text or not Path(text).is_absolute():
            raise TraceRefused(NOT_ABSOLUTE)
        project = Path(text).resolve()  # resolved, so `project\..` is named by the folder it is
        if not project.is_dir():
            raise TraceRefused(NOT_A_FOLDER)
    except (OSError, ValueError) as exc:
        raise TraceRefused(NOT_A_FOLDER) from exc
    return project


def _inside(inner: str, outer: str) -> bool:
    inner, outer = os.path.normcase(inner), os.path.normcase(outer)
    try:
        return os.path.commonpath([inner, outer]) == outer
    except ValueError:  # another drive
        return False


def trace_project(plan: TaskPlan, markdown: str, approval: Mapping[str, Any], folder: object) -> dict[str, Any]:
    """What the checker says about the task files of an approved plan in `folder`, as the checker's own JSON plus `suite` (the task folder's name, made of the approval's fingerprint),
    `project` (the project folder's NAME) and `checked` (which inputs the checker was given: here always both, so the outcome is never `partial` for want of an input)."""
    if not has_chain(plan.tier.tier):
        raise TraceRefused(NO_CHAIN)
    try:
        suite = build_suite(plan, markdown, approval)
    except SuiteError as exc:
        raise TraceRefused(str(exc)) from exc
    project = _project(folder)
    task = project / ".skillforge" / "tasks" / suite.name
    if not _inside(os.path.realpath(task), os.path.realpath(project)):  # a link or junction in `.skillforge` or `tasks` that leads somewhere else: nothing there is read
        raise TraceRefused(LEADS_OUT)
    allowed = trace_chain.read_allowed(suite.files[f"skills/{suite.name}/files/rules.md"].decode("utf-8"))
    report = trace_chain.check(task, allowed, project)
    answer = trace_chain.as_json(report)
    answer.update({"suite": suite.name, "project": project.name or "project", "checked": {"allowed_files": True, "repository": True}})
    return answer
