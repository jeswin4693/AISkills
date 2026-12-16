"""What a check may be asked for, decided in one place (slice AU for the manual check, moved here in slice AW).

A check of a run's change is asked for in two ways: a person presses **Check the change** after the run (`task_checks.py`), or turns on **checks** on the start form so that the run's model can ask
for them itself (`task_runs.py`, slice AW). Both must answer the same question the same way: is this test command one the project offers, can its packages be installed, and has the person
confirmed what is sent? That is `request_for`. It lives here, and not in either of them, because `task_checks.py` already imports `task_runs.py` and a rule held by both must be held by neither.

Nothing here uses the network, a container or a model: it reads names and the project's own package lists.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ..conductor.check_copy import SCOPED_COMMANDS, offered_tests
from ..conductor.checks import RUNNER_PACKAGE, SCOPES, SUITES, TEST_LABELS, CheckRunner, FolderRefused, plain_test_folder, runner_problem
from ..conductor.install import InstallPlan, InstallResult, PackageInstaller
from .errors import BadRequest

log = logging.getLogger(__name__)

SENDS_PACKAGES = (
    "Installing sends the names and versions of the packages the project lists to the public registry (pypi.org for Python, registry.npmjs.org for Node). No file contents leave, and no "
    "package's setup code is run: only prebuilt Python wheels, and npm with its install scripts switched off. The packages are saved on this computer, so the same list is not sent again. "
    "The tests then run with no network."
)
CONFIRM_PACKAGES = (
    "Installing these packages sends their names and versions to the public package registry. Nothing has been sent: tick the box that confirms it, then start the check again."
)
NOUN = {"python-unittest": "Python unittest", "python-pytest": "Python pytest", "node-test": "Node", "node-jest": "jest", "node-vitest": "vitest"}  # what to call the tests of a command that the project does not have
PACKAGE_NEEDED = {"python-pytest": "pytest", **RUNNER_PACKAGE}  # the commands that run a package the PROJECT must list itself, and the package: `Install` must be ticked for each of them


class Bound:
    """The installer as `run_checks` uses it (`install(kind, root, folder)`), with the one thing the person decided fixed in it: whether the network may be used. A check asked for without the
    confirmation that package names are sent (the packages were saved then) gets `allow_network=False`, so if they are gone by the time it runs nothing is sent."""

    def __init__(self, installer: PackageInstaller, allow_network: bool) -> None:
        self._installer = installer
        self._allow_network = allow_network

    def install(self, kind: str, root: Path, folder: str = "", **more: Any) -> InstallResult:
        """`more` is the installer's own extras (slice BT: `stop`), handed on only when `run_checks` gave them."""
        return self._installer.install(kind, root, folder, allow_network=self._allow_network, **more)


def sandbox_state(runner: CheckRunner | None) -> dict[str, Any]:
    """Whether the sandbox can be used right now, as a page reads it: `{"available", "reason"}`. It never raises: a sandbox that cannot be asked is "not available" with a sentence, and a server
    that was given none (`None`) says so. The reason is the sandbox's own sentence (no path)."""
    if runner is None:
        return {"available": False, "reason": "This server has no sandbox to check a change in."}
    try:
        available, reason = runner.status()
    except Exception:  # noqa: BLE001 - a preview that cannot ask the sandbox says so, it does not fail
        log.warning("the sandbox could not be asked", exc_info=True)
        available, reason = False, "The sandbox could not be asked."
    return {"available": bool(available), "reason": str(reason)}


def install_view(plan: InstallPlan) -> dict[str, Any]:
    """What an install of this list would do, as the page reads it: what was read, how many packages, the reasons a list is refused (fixed words, line numbers and strict tokens only), the
    date of the saved copy (never where it is kept), whether starting would use the network, what a pyproject.toml lists that is not installed (`not_read`: names the reader checked, or fixed labels)
    and how many workspace packages the project has (`workspaces`, slices BQ and BR: npm, Yarn or pnpm; 0 for every other project)."""
    return {
        "kind": plan.kind, "files": list(plan.files), "packages": plan.packages, "install_scripts": plan.install_scripts, "floating": plan.floating, "refused": list(plan.refused),
        "not_read": list(plan.not_read),
        "workspaces": plan.workspaces,
        "cached": {"installed_at": plan.cached.installed_at, "floating": plan.cached.floating} if plan.cached is not None else None,
        "needs_network": not plan.refused and plan.cached is None,
    }


def package_problem(command: str, plan: InstallPlan) -> str:
    """Why this command cannot be offered for the packages this plan read, in a sentence, or `""` when it can. The commands in `PACKAGE_NEEDED` (pytest, jest, vitest) run a package, and the check
    never adds one the project did not list: it must be among the project's OWN packages (`has_pytest`, `node_runners`), a list that cannot be read says so instead of "not among", and a vitest
    whose locked version cannot start in the box is `runner_problem`'s. Every other command needs no package and has no problem. One rule for the page's list (`offers`) and for the server's refusal
    (`request_for`), so they cannot disagree."""
    name = PACKAGE_NEEDED.get(command)
    if name is None:
        return ""
    listed = plan.has_pytest if command == "python-pytest" else name in dict(plan.node_runners)
    if not listed:
        return f"The project's packages cannot be read, so it is not known whether {name} is among them." if plan.refused else f"{name} is not among the project's packages."
    return runner_problem(command, plan.node_runners)


def offers(installer: PackageInstaller, root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every (folder, test command) the project offers, each with what an install of its packages would do, and the ones that are NOT offered with the reason. The packages are read once for
    each (kind, folder). `python-pytest`, `node-jest` and `node-vitest` are offered only where the runner is among the project's own packages (`package_problem`): the check never adds a package
    the project did not list. Nothing here uses the network or a container."""
    plans: dict[tuple[str, str], InstallPlan] = {}
    offered: list[dict[str, Any]] = []
    not_offered: list[dict[str, Any]] = []
    for offer in offered_tests(root):
        kind = SUITES[offer.command].kind
        key = (kind, offer.folder)
        if key not in plans:  # not `setdefault(key, installer.plan(...))`: that argument is worked out every time, so the package files were read again for every command
            plans[key] = installer.plan(kind, root, offer.folder)
        plan = plans[key]
        item = {"id": offer.command, "folder": offer.folder, "label": TEST_LABELS[offer.command]}
        problem = package_problem(offer.command, plan)
        if problem:
            not_offered.append({**item, "reason": problem})
        else:
            offered.append({**item, "install": install_view(plan)})
    return offered, not_offered


def request_for(installer: PackageInstaller, root: Path, tests: str, folder: str, install: bool, confirm_packages_sent: bool, scope: str = "all") -> dict[str, Any]:
    """What this request asks for, or a `BadRequest` in words (nothing is made for a refusal). The test command must be one the project offers in that folder; an install must be possible
    (the readers accept the list, pytest is among the packages for the pytest command) and, unless the packages are already saved, the person must have confirmed that their names are sent.

    `scope` (slice CB): "changed" runs only the test files named for the changed files, and only for a command that takes file names. It is kept in the record only when it is "changed": a record
    without it is "all", the way every record was made before this slice."""
    try:
        where = plain_test_folder(folder)
    except FolderRefused as exc:
        raise BadRequest(str(exc)) from exc
    if not isinstance(scope, str) or scope not in SCOPES:
        raise BadRequest(f"The scope of the tests must be one of: {', '.join(SCOPES)}.")
    chosen = {"scope": "changed"} if scope == "changed" else {}
    if tests == "none":
        if install:
            raise BadRequest("Installing packages is for running tests. Choose a test command, or leave Install unticked.")
        if where:
            raise BadRequest("A folder is for running tests. Choose a test command, or leave the folder empty.")
        if chosen:
            raise BadRequest("Choosing only some of the tests is for running tests. Choose a test command, or leave the choice at all the tests.")
        return {"folder": "", "install": False, "confirmed": False}
    if chosen and tests not in SCOPED_COMMANDS:
        raise BadRequest(f"{NOUN[tests]} is not given file names by this check, so the check cannot run only some of its tests. Choose all the tests.")
    if not any(o.command == tests and o.folder == where for o in offered_tests(root)):
        place = f' in "{where}"' if where else ""
        raise BadRequest(f'The project has no {NOUN[tests]} tests{place} that the check could find, so it cannot run them. Choose "{TEST_LABELS["none"]}" or another command.')
    if not install:  # the confirmation belongs to an install: without one it is ignored, not stored
        if tests in PACKAGE_NEEDED:
            raise BadRequest(f"{PACKAGE_NEEDED[tests]} has to be among the project's packages, so Install must be ticked for it.")
        return {"folder": where, "install": False, "confirmed": False, **chosen}
    plan = installer.plan(SUITES[tests].kind, root, where)
    if plan.refused:
        raise BadRequest(f"These packages cannot be installed: {'; '.join(plan.refused)}")
    problem = package_problem(tests, plan)
    if problem:
        raise BadRequest(problem)
    if plan.cached is None and not confirm_packages_sent:
        raise BadRequest(CONFIRM_PACKAGES)
    return {"folder": where, "install": True, "confirmed": bool(confirm_packages_sent), **chosen}
