"""A run that checks its own change, where it meets the database and the sandbox (slice AW, docs/check-loop.md).

The loop (`conductor/runner.py`) knows nothing of either: it is handed a `Checker`, a plain function from the proposals and a number to a report. This module makes that function for ONE run from
what the run's row holds, and reads what the person chose back out of the row. Three things are decided here and nowhere else:

- `read_plan`: the check settings a row holds, read strictly. A row that has none is a run with checks off. A row that has something that is not a usable plan is DAMAGED, never "off" (a run that
  quietly did something other than what was asked) and never consent nobody gave: the run fails in words.
- `make_checker`: slice AU's `run_checks` on a throwaway copy named by the run and the check's number, with a problem that is about the project (a folder that moved, too large to copy) turned
  into a `CheckNotRun` the model is told in words. Anything else is left to the loop, which says one fixed sentence and logs the rest, because an exception's own text could hold a path.
- the two sentences about what leaves the computer and what runs unseen (`SENDS_OUTPUT`, `CONFIRM_OUTPUT`).

Nothing here asks a model, and nothing changes the person's folder: a check reads it and works on a copy.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..conductor.actions import Proposal
from ..conductor.check_copy import CheckRefused
from ..conductor.checks import TEST_CHOICES, TEST_LABELS, CheckReport, CheckRunner, FolderRefused, plain_test_folder, run_checks
from ..conductor.install import PackageInstaller
from ..conductor.loop_check import ANSWER_MAX, OUTPUT_TO_MODEL, CheckNotRun, Checker
from .check_request import Bound
from .errors import BuilderError

log = logging.getLogger(__name__)

SENDS_OUTPUT = (
    "What the project's checks print leaves this computer. When the model asks for a check, the names of the tests that newly fail and the end of the failing output (up to "
    f"{OUTPUT_TO_MODEL:,} characters, {ANSWER_MAX:,} in all) are sent to your model provider with the rest of the run. That text is written by the project: a secret that a test prints would be sent. "
    "The code the model proposes is put into a copy of the project and run, with the project's own tests, in a locked sandbox with no network, and nobody reads it before it runs there. "
    "Nothing is applied to your folder."
)
CONFIRM_OUTPUT = (
    "Confirm that what the project's checks print will be sent to your model provider, and that the code the model proposes will run in the sandbox without being read first. "
    "Nothing is run until you do."
)
DAMAGED = "The saved check settings of this run are damaged, so it cannot go on. Delete it and start a new run."


def read_plan(raw: Any) -> dict[str, Any] | None:
    """The check settings a row holds: `{"tests", "folder", "install", "confirmed"}`, or `None` for a run that has none. A record that is not a usable plan (the wrong kind of value, a test
    command that is not known, a folder that is not a plain one, tests chosen as "none" with a folder or an install, or the output consent missing) raises `ValueError`: the caller fails the run.
    A package confirmation never outlives its install."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(DAMAGED)
    tests, folder, install, confirmed = raw.get("tests"), raw.get("folder"), raw.get("install"), raw.get("confirmed")
    if not (isinstance(tests, str) and tests in TEST_CHOICES and isinstance(folder, str) and isinstance(install, bool) and isinstance(confirmed, bool) and raw.get("output_confirmed") is True):
        raise ValueError(DAMAGED)
    try:
        clean = plain_test_folder(folder)
    except FolderRefused as exc:
        raise ValueError(DAMAGED) from exc
    if tests == "none" and (install or clean):
        raise ValueError(DAMAGED)
    return {"tests": tests, "folder": clean, "install": install, "confirmed": install and confirmed}


def plan_view(plan: dict[str, Any]) -> dict[str, Any]:
    """The plan as a page reads it: what the model's checks run, and where. No path."""
    return {"tests": plan["tests"], "label": TEST_LABELS[plan["tests"]], "folder": plan["folder"], "install": plan["install"]}


def make_checker(root: Path, request: dict[str, Any], tests: str, runner: CheckRunner, installer: PackageInstaller, work_root: Path, run_id: str) -> Checker:
    """The function a run calls when its model asks for `check_change`. Check number `n` is made in `work_root / "<run id>-<n>"`, which `run_checks` removes whatever happens. The installer is
    bound to `allow_network=request["confirmed"]`: when the person did not confirm that package names are sent, a saved copy that has gone by now is "could not install", never a download."""
    bound = Bound(installer, request["confirmed"]) if request["install"] else None

    def check(proposals: Sequence[Proposal], n: int) -> CheckReport:
        try:
            return run_checks(root, list(proposals), tests, runner, Path(work_root) / f"{run_id}-{n}", folder=request["folder"], installer=bound)
        except (CheckRefused, FolderRefused, BuilderError) as exc:  # all said in words about the project: too large to copy, a folder that is no longer in it (`FolderRefused` is a ValueError, so it is named first)
            raise CheckNotRun(str(exc)) from exc
        except ValueError as exc:  # slice BB task 3: anything else a ValueError says is not in words made for the model (it can hold a name or a path): a fixed sentence, the reason kept in the log
            log.warning("a check of run %s could not be made: %s", run_id, exc)
            raise CheckNotRun("The check could not be made with the settings this run has.") from exc

    return check
