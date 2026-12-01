"""The enforcement hook of a task suite (slice AQ, Task Conductor step C3): what a suite adds when the person asks for it.

Three files, all made by CODE from the approved plan and the catalogue, with no model:
  hooks/hooks.json                              one PreToolUse hook, written by the catalogue (`hook_group`), in exec form
  hooks/enforce-task-files.py                   the catalogue's guard, byte for byte (its SHA-256 is pinned in the catalogue)
  skills/<task>/files/task-policy.json          DATA the guard reads: the allowed files and the phase files in order

The one rule of the suite still holds: nothing a person or a model wrote goes into anything that runs or instructs. The allowed files are file names of the repository (only plain
names, as in `rules.md`); they are written to the policy as data, which the fixed script parses and never evaluates.

`prove` runs the GUARD'S OWN judging code on the policy just made, in a temporary folder, and says what it found. A bug in the path rules would otherwise show up as "every file change
is blocked" on somebody's machine. It does not prove what Claude Code does with the hook: that was tried by hand (docs/enforcement.md) and is listed as not run by the code that builds a suite.
It is a check, so it is passed only if it RAN: a proof that cannot run here (no usable temporary folder) is a failed check in words, never a crash and never a pass.
"""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Mapping, Sequence
from functools import lru_cache
from importlib import util as importlib_util
from pathlib import Path
from types import ModuleType

from ..hookcatalog.catalogue import HOOKS_FILE, SCRIPTS, accepts, get_entry, hook_group, script_bytes
from ..results import FAILED, PASSED, CheckResult

ENTRY = get_entry("enforce-task-files")
POLICY_FORMAT = 1
POLICY_NAME = "task-policy.json"
PROOF_CHECK = "the guard accepts the files the plan allows and refuses the other files it was tried on, on the policy just made"  # (two samples are tried for the refusals)
GUARD_NOT_RUN = "Claude Code ran the guard"
SETUP_FILES = ("00-plan.md", "rules.md", "token-plan.json")  # the files the entry skill copies into the task folder: the guard has the same list, and the proof compares them

_RULES_BULLET = re.compile(r"- `([^`\n]+)`")


def policy_path(name: str) -> str:
    return f"skills/{name}/files/{POLICY_NAME}"


@lru_cache(maxsize=1)
def _guard() -> ModuleType:
    """The catalogue's guard as a module, to ask what it would decide. It is the repository's own file (its hash is pinned), never a file from a suite."""
    spec = importlib_util.spec_from_file_location("skillforge_enforce_task_files", SCRIPTS / ENTRY.script)
    assert spec is not None and spec.loader is not None
    module = importlib_util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def max_files() -> int:
    """How many allowed files the guard accepts in a policy: its own limit, so there is one definition."""
    return int(_guard().MAX_ALLOWED)


def hooks_text(name: str) -> str:
    """`hooks/hooks.json`: the one group the catalogue writes for this task."""
    return json.dumps({"hooks": {ENTRY.event: [hook_group(ENTRY, {"task": [name]})]}}, indent=2) + "\n"


def policy_text(name: str, listed: Sequence[str], phase_files: Sequence[str]) -> str:
    return json.dumps({"format": POLICY_FORMAT, "task": name, "allowed": list(listed), "phase_files": list(phase_files)}, indent=2) + "\n"


def guard_files(name: str, listed: Sequence[str], phase_files: Sequence[str]) -> dict[str, bytes]:
    """The three files, by their path inside the plugin. The caller has already refused a list longer than the guard holds."""
    return {
        HOOKS_FILE: hooks_text(name).encode("utf-8"),
        ENTRY.shipped_path: script_bytes(ENTRY),
        policy_path(name): policy_text(name, listed, phase_files).encode("utf-8"),
    }


def _rules_allowed(files: Mapping[str, bytes], name: str) -> list[str] | None:
    """The files `rules.md` lists under "Allowed files" (the list the page shows before anything is downloaded), or None when the file cannot be read."""
    data = files.get(f"skills/{name}/files/rules.md")
    if data is None:
        return None
    found: list[str] = []
    inside = False
    for line in data.decode("utf-8", errors="replace").splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## Allowed files"
        elif inside and (match := _RULES_BULLET.fullmatch(line)):
            found.append(match.group(1))
    return found


def _fail(detail: str) -> CheckResult:
    return CheckResult(PROOF_CHECK, FAILED, detail)


def prove(files: Mapping[str, bytes], name: str, phase_files: Sequence[str]) -> CheckResult:
    """Run the guard's own code on the policy in `files`. `phase_files` are the files the suite's phases write, in order (from the suite's own phase table, never from the policy being
    proved). Passed only if it ran and every answer was the right one."""
    shipped = files.get(ENTRY.shipped_path)
    if shipped is None:
        return _fail(f"{ENTRY.shipped_path} is missing, so the guard was not run")
    if not accepts(ENTRY, shipped):
        return _fail(f"{ENTRY.shipped_path} is not the catalogue's script for '{ENTRY.id}', so it was not run: what it does is not what the catalogue vouches for")
    hooks = files.get(HOOKS_FILE)
    if hooks is None:
        return _fail(f"{HOOKS_FILE} is missing, so Claude Code would not start the guard")
    if hooks.decode("utf-8", errors="replace") != hooks_text(name):
        return _fail(f"{HOOKS_FILE} is not the file the catalogue writes for the task {name}")
    policy_bytes = files.get(policy_path(name))
    if policy_bytes is None:
        return _fail(f"the policy {policy_path(name)} is missing, so the guard would stop every file change")
    expected = _rules_allowed(files, name)
    if expected is None:
        return _fail("rules.md is missing, so the policy could not be compared with the list the person was shown")
    guard = _guard()
    if tuple(guard.SETUP_FILES) != SETUP_FILES:
        return _fail(f"the guard's set-up files ({', '.join(guard.SETUP_FILES)}) are not the ones the entry skill copies ({', '.join(SETUP_FILES)})")
    try:
        return _run_guard(guard, policy_bytes, expected, name, list(phase_files))
    except OSError as exc:  # no usable temporary folder, a full disk: the check did not run, and a check that did not run is not passed
        return _fail(f"the check could not be run here ({exc.strerror or type(exc).__name__}), so the guard was not verified and the suite with the hook is not handed over")


def _run_guard(guard: ModuleType, policy_bytes: bytes, expected: list[str], name: str, phase_files: list[str]) -> CheckResult:
    with tempfile.TemporaryDirectory(prefix="skillforge-guard-") as tmp:
        base = Path(tmp)
        plugin, project, outside = base / "plugin", base / "project", base / "outside"
        policy_file = plugin / "skills" / name / "files" / "task-policy.json"
        policy_file.parent.mkdir(parents=True)
        policy_file.write_bytes(policy_bytes)
        policy, why = guard.load_policy(str(plugin), name)  # once: the guard is asked about every file below with this policy, so it does not read and check it again each time
        if policy is None:
            return _fail(f"the guard would refuse the policy ({why}), so it would stop every file change")
        listed = policy["allowed"]
        if listed != expected:
            extra, missing = [n for n in listed if n not in expected][:3], [n for n in expected if n not in listed][:3]
            return _fail(f"the policy and rules.md do not list the same files (only in the policy: {', '.join(extra) or 'none'}; only in rules.md: {', '.join(missing) or 'none'})")
        phases = policy["phase_files"]
        if phases != phase_files:
            return _fail(f"the phase files in the policy ({', '.join(phases) or 'none'}) are not the ones the suite's phases write ({', '.join(phase_files) or 'none'})")

        task_dir = project / ".skillforge" / "tasks" / name
        task_dir.mkdir(parents=True)
        env = {"CLAUDE_PROJECT_DIR": str(project)}

        def judged(path: str, tool: str = "Write") -> str:
            return str(guard.judge({"tool_name": tool, "tool_input": {"file_path": path}}, env, str(plugin), name, policy=policy))

        refused = [n for n in listed if judged(str(project / n))][:3]
        if refused:
            return _fail("the guard refuses files the plan allows: " + ", ".join(refused))
        refused = [n for n in listed if judged(n)][:3]  # the relative spelling of every one
        if refused:
            return _fail("the guard refuses the relative name of files the plan allows: " + ", ".join(refused))
        unlisted = next(f"proof-not-listed-{i}.py" for i in range(1000) if f"proof-not-listed-{i}.py" not in listed)
        if not judged(str(project / unlisted)) or not judged(str(outside / unlisted)):
            return _fail("the guard lets through a file that is not on the list, or one outside the project")
        for setup in SETUP_FILES:
            if judged(str(task_dir / setup)):
                return _fail(f"the guard refuses the set-up file {setup}")
        for index, phase in enumerate(phases):
            if index and not judged(str(task_dir / phase)):
                return _fail(f"the guard lets {phase} be written before the earlier phase files exist")
        for phase in phases:
            if judged(str(task_dir / phase)):
                return _fail(f"the guard refuses the phase file {phase} when the earlier ones exist")
            (task_dir / phase).write_text("x", encoding="utf-8")
        if not judged(str(task_dir / "notes.md")):
            return _fail("the guard lets another file be written in the task folder")
        for path in task_dir.iterdir():
            path.unlink()
        task_dir.rmdir()
        if judged(str(project / unlisted)):
            return _fail("the guard acts in a project where no task is active")
    return CheckResult(
        PROOF_CHECK, PASSED,
        f"ran the guard's own code on the policy: {len(listed)} allowed {'file' if len(listed) == 1 else 'files'} accepted, each by its full and its relative name; a file not listed and a file "
        f"outside the project refused; {len(phases)} phase {'file' if len(phases) == 1 else 'files'} accepted in order and refused out of order; the set-up files accepted; nothing judged "
        "where no task is active",
    )
