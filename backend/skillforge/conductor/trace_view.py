"""The requirement-to-test chain of an APPROVED plan, for a project folder (slice BF, docs/trace-page.md), and a small fix's test results (slice BL, docs/trace-page.md).

Slice AR made a checker, `suite_assets/trace_chain.py`, that says whether the files an agent wrote in `.skillforge/tasks/<suite name>/` REFERENCE each other correctly. Until now it was a command and
a script. This module is what the page's section and `POST /api/plans/{id}/trace` call: for an approved plan and a project folder it finds the task folder, gives the checker the allowed files
the suite's own `rules.md` lists and the project as the repository the named tests are looked up in, and returns what the checker says, UNCHANGED, so the page and `skillforge trace` cannot
disagree.

Which check is made is decided by the plan's TIER, never by what the folder holds: `process.trace_mode(tier)` says "chain" (a tier with a requirements phase: the four files), "results" (a tier
with only a test phase, a small fix: `test-results.md`, slice BK's `check_results`) or None (nothing to check). A feature folder that holds only its results is "nothing to trace", not a pass.

Reads only. No model, no sandbox, no program is started, nothing is written or stored. The files are an agent's (untrusted); the checker prints only strict tokens (ids, plain file and test
names, counts, fixed sentences), and this module adds nothing that is not made of the suite's own name and the project folder's NAME (its path is never in an answer).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import process, typed_paths
from .models import TaskPlan
from .suite import SuiteError, build_suite
from .suite_assets import trace_chain

NOTHING_TO_TRACE = "This plan's tier has no requirements phase and no test phase, so its suite has nothing to trace."
NOT_A_FOLDER = "Not a directory on this computer: check the path."
NOT_ABSOLUTE = "Give the folder of your project as an absolute path on this computer, such as C:" + chr(92) + "code" + chr(92) + "myproject."
NETWORK = "Network paths are not read: use a folder on this computer (map the share to a drive letter first)."
EXTENDED = (
    "Write the folder the usual way, such as C:" + chr(92) + "code" + chr(92) + "myproject: a path that starts with two backslashes and a question mark or a dot is not read."
)
CANNOT_EXAMINE = "The task folder of this plan could not be examined, so nothing was read."
LINK = "Give the folder of your own project on this computer: the task files are written in your own project folder, not in a GitHub copy."
LEADS_OUT = "The task folder of this plan is not inside the project folder (a link leads out of it), so nothing was read."

_LINK_PREFIXES = ("http://", "https://", "github.com/", "www.github.com/")


class TraceRefused(Exception):
    """The trace cannot be made from what was given: said in words, never a traceback."""


def _project(folder: object) -> Path:
    """The folder a person typed: absolute, on this computer, a directory. A GitHub link is refused in its own words, and nothing is downloaded: a link has no `.skillforge` folder."""
    text = typed_paths.unquoted(folder) if isinstance(folder, str) else ""  # one pair of quotes off, as Windows' "Copy as path" puts them
    if text.lower().startswith(_LINK_PREFIXES):
        raise TraceRefused(LINK)
    if typed_paths.is_network_path(text):  # judged as TEXT, in any mix of slashes, before the system is asked about it: asking contacts the other machine
        raise TraceRefused(NETWORK)
    if typed_paths.is_device_path(text):
        raise TraceRefused(EXTENDED)
    try:
        if not text or not Path(text).is_absolute():
            raise TraceRefused(NOT_ABSOLUTE)
        project = Path(text).resolve()  # resolved, so `project\..` is named by the folder it is
        if not os.path.isdir(trace_chain.long_path(str(project))):  # the long form: a folder under a path of 260 characters or more is a folder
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
    """What the checker says about the task files of an approved plan in `folder`, as the checker's own JSON (its `mode` says which check was made) plus `suite` (the task folder's name, made of
    the approval's fingerprint), `project` (the project folder's NAME) and `checked` (which inputs the checker was given: always every input the check takes, so the outcome is never `partial`
    for want of one). The results check takes no allowed-files list, so its `checked` has no such key rather than a false one: a "did not run" line for it would be untrue."""
    mode = process.trace_mode(plan.tier.tier)
    if mode is None:
        raise TraceRefused(NOTHING_TO_TRACE)
    try:
        suite = build_suite(plan, markdown, approval)
    except SuiteError as exc:
        raise TraceRefused(str(exc)) from exc
    project = _project(folder)
    task = project / ".skillforge" / "tasks" / suite.name
    try:
        inside = _inside(os.path.realpath(task), os.path.realpath(project))
    except (OSError, ValueError) as exc:  # a placeholder file that is not downloaded, a reparse point of another kind: said in words, and what the system said is not repeated (it can hold a path)
        raise TraceRefused(CANNOT_EXAMINE) from exc
    if not inside:  # a link or junction in `.skillforge` or `tasks` that leads somewhere else: nothing there is read
        raise TraceRefused(LEADS_OUT)
    if mode == "results":
        answer = trace_chain.as_json(trace_chain.check_results(task, project))
        checked = {"repository": True}
    else:
        allowed = trace_chain.read_allowed(suite.files[f"skills/{suite.name}/files/rules.md"].decode("utf-8"))
        answer = trace_chain.as_json(trace_chain.check(task, allowed, project))
        checked = {"allowed_files": True, "repository": True}
    answer.update({"suite": suite.name, "project": project.name or "project", "checked": checked})
    return answer
