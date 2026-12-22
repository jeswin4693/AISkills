"""The enforcement hooks of a task suite (slice AQ, Task Conductor step C3; slice BN added the recorder): what a suite adds when the person asks for it.

Files, all made by CODE from the approved plan and the catalogue, with no model:
  hooks/hooks.json                              the groups the catalogue writes (`hook_group`), in exec form: a PreToolUse guard, and, when the plan has phases a person must approve, a
                                                UserPromptSubmit recorder
  hooks/enforce-task-files.py                   the catalogue's guard, byte for byte (its SHA-256 is pinned in the catalogue)
  hooks/record-approval.py                      the catalogue's recorder (only with phases to approve), byte for byte
  skills/<task>/files/task-policy.json          DATA both scripts read: the allowed files and the phases in order. Format 1 (tiers 0 and 1: no phase to approve) lists the phase files;
                                                format 2 lists each phase with whether a person approves it and whether it writes code instead of a file

The one rule of the suite still holds: nothing a person or a model wrote goes into anything that runs or instructs. The allowed files are file names of the repository (only plain
names, as in `rules.md`); they are written to the policy as data, which the fixed scripts parse and never evaluate.

`prove` runs the scripts' OWN code on the policy just made, in temporary folders, and says what it found: the guard's judging code, and, with a recorder, the whole path of an approval (the
recorder reads the phrase and writes the marker, the guard waits for it, accepts after it, and refuses again when the approved file changes). A bug in the path rules would otherwise show up as
"every file change is blocked" on somebody's machine. It does not prove what Claude Code does with the hooks: that was tried by hand (docs/enforcement.md, docs/approval-marker.md) and is listed as
not run by the code that builds a suite. It is a check, so it is passed only if it RAN: a proof that cannot run here (no usable temporary folder) is a failed check in words, never a crash and never a pass.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from importlib import util as importlib_util
from pathlib import Path
from types import ModuleType
from typing import Any

from ..hookcatalog.catalogue import HOOKS_FILE, SCRIPTS, HookEntry, accepts, get_entry, hook_group, script_bytes, script_hash
from ..results import FAILED, PASSED, CheckResult
from ..plain import what_failed

log = logging.getLogger(__name__)

ENTRY = get_entry("enforce-task-files")  # the guard
RECORDER = get_entry("record-approval")
POLICY_FORMAT = 1  # no phase to approve: the phase files, in order
POLICY2_FORMAT = 2  # phases to approve: each phase with `approval` and `code`
POLICY_NAME = "task-policy.json"
PROOF_CHECK = "the guard accepts the files the plan allows and refuses the other files it was tried on, on the policy just made"  # (two samples are tried for the refusals)
GUARD_NOT_RUN = "Claude Code ran the guard"
SETUP_FILES = ("00-plan.md", "rules.md", "token-plan.json")  # the files the entry skill copies into the task folder: the guard has the same list, and the proof compares them

_RULES_BULLET = re.compile(r"- `([^`\n]+)`")


def policy_path(name: str) -> str:
    return f"skills/{name}/files/{POLICY_NAME}"


def phrase(name: str, phase_id: str) -> str:
    """The exact words a person types to approve a phase: the one definition, which the recorder, the guard's refusals and the skills all say."""
    return f"approve {name} {phase_id}"


def needs_recorder(phases: Sequence[Mapping[str, Any]]) -> bool:
    """Whether the suite carries the recorder: only when a phase asks a person's approval (tiers 2 and 3). A suite with none keeps the slice AQ files, byte for byte."""
    return any(bool(p["approval"]) for p in phases)


def policy_phases(phases: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The phases as a format 2 policy holds them. A phase that writes no file writes code, which the guard keeps behind the earlier approvals."""
    return [{"id": p["id"], "file": p["file"], "approval": bool(p["approval"]), "code": not p["file"]} for p in phases]


def phase_files(phases: Sequence[Mapping[str, Any]]) -> list[str]:
    return [p["file"] for p in phases if p["file"]]


@lru_cache(maxsize=1)
def _guard() -> ModuleType:
    """The catalogue's guard as a module, to ask what it would decide. It is the repository's own file (its hash is pinned), never a file from a suite."""
    return _load("skillforge_enforce_task_files", ENTRY.script)


@lru_cache(maxsize=1)
def _recorder() -> ModuleType:
    """The catalogue's recorder as a module, to run what it would do. Again the repository's own file, never a file from a suite."""
    return _load("skillforge_record_approval", RECORDER.script)


def _load(module_name: str, script: str) -> ModuleType:
    spec = importlib_util.spec_from_file_location(module_name, SCRIPTS / script)
    assert spec is not None and spec.loader is not None
    module = importlib_util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def max_files() -> int:
    """How many allowed files the guard accepts in a policy: its own limit, so there is one definition."""
    return int(_guard().MAX_ALLOWED)


def hooks_text(name: str, recorder: bool = False) -> str:
    """`hooks/hooks.json`: the groups the catalogue writes for this task (the guard, and with `recorder` the recorder too)."""
    hooks: dict[str, Any] = {ENTRY.event: [hook_group(ENTRY, {"task": [name]})]}
    if recorder:
        hooks[RECORDER.event] = [hook_group(RECORDER, {"task": [name]})]
    return json.dumps({"hooks": hooks}, indent=2) + "\n"


def policy_text(name: str, listed: Sequence[str], phases: Sequence[Mapping[str, Any]]) -> str:
    if needs_recorder(phases):
        body: dict[str, Any] = {"format": POLICY2_FORMAT, "task": name, "allowed": list(listed), "phases": policy_phases(phases)}
    else:
        body = {"format": POLICY_FORMAT, "task": name, "allowed": list(listed), "phase_files": phase_files(phases)}
    return json.dumps(body, indent=2) + "\n"


def guard_files(name: str, listed: Sequence[str], phases: Sequence[Mapping[str, Any]]) -> dict[str, bytes]:
    """The files, by their path inside the plugin. The caller has already refused a list longer than the guard holds."""
    recorder = needs_recorder(phases)
    files = {
        HOOKS_FILE: hooks_text(name, recorder).encode("utf-8"),
        ENTRY.shipped_path: script_bytes(ENTRY),
        policy_path(name): policy_text(name, listed, phases).encode("utf-8"),
    }
    if recorder:
        files[RECORDER.shipped_path] = script_bytes(RECORDER)
    return files


def rules_allowed(files: Mapping[str, bytes], name: str) -> list[str] | None:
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


def prove(files: Mapping[str, bytes], name: str, phases: Sequence[Mapping[str, Any]]) -> CheckResult:
    """Run the scripts' own code on the policy in `files`. `phases` are the suite's own phase rows (id, file, approval), in order: they come from the suite's phase table, never from the
    policy being proved. Passed only if it ran and every answer was the right one."""
    recorder_on = needs_recorder(phases)
    shipped = files.get(ENTRY.shipped_path)
    if shipped is None:
        return _fail(f"{ENTRY.shipped_path} is missing, so the guard was not run")
    problem = _script_problem(ENTRY, shipped)
    if problem:
        return _fail(problem)
    if recorder_on:
        recorded = files.get(RECORDER.shipped_path)
        if recorded is None:
            return _fail(f"{RECORDER.shipped_path} is missing, so the person's approvals would not be recorded and the guard would wait for them forever")
        problem = _script_problem(RECORDER, recorded)
        if problem:
            return _fail(problem)
    hooks = files.get(HOOKS_FILE)
    if hooks is None:
        return _fail(f"{HOOKS_FILE} is missing, so Claude Code would not start the guard")
    if hooks.decode("utf-8", errors="replace") != hooks_text(name, recorder_on):
        return _fail(f"{HOOKS_FILE} is not the file the catalogue writes for the task {name}")
    policy_bytes = files.get(policy_path(name))
    if policy_bytes is None:
        return _fail(f"the policy {policy_path(name)} is missing, so the guard would stop every file change")
    expected = rules_allowed(files, name)
    if expected is None:
        return _fail("rules.md is missing, so the policy could not be compared with the list the person was shown")
    guard = _guard()
    if tuple(guard.SETUP_FILES) != SETUP_FILES:
        return _fail(f"the guard's set-up files ({', '.join(guard.SETUP_FILES)}) are not the ones the entry skill copies ({', '.join(SETUP_FILES)})")
    try:
        return _run_guard(guard, _recorder() if recorder_on else None, policy_bytes, expected, name, phases)
    except OSError as exc:  # no usable temporary folder, a full disk: the check did not run, and a check that did not run is not passed
        log.warning("the guard's proof could not be run (%s)", type(exc).__name__)
        return _fail(f"the check could not be run here ({exc.strerror or what_failed(exc)}), so the guard was not verified and the suite with the hook is not handed over")


def _script_problem(entry: HookEntry, data: bytes) -> str:
    """"" when `data` is the CURRENT script of `entry`. The catalogue still accepts the scripts of earlier revisions (a library keeps older suites), but the proof runs the current code, so a
    suite made now that carries an older script would be proved by a different program than the one it ships."""
    if not accepts(entry, data):
        return f"{entry.shipped_path} is not the catalogue's script for '{entry.id}', so it was not run: what it does is not what the catalogue vouches for"
    if script_hash(data) != entry.sha256:
        return f"{entry.shipped_path} is an earlier revision of the catalogue's script for '{entry.id}', not the current one this policy is made for, so it was not run"
    return ""


def _first_code(rows: Sequence[Mapping[str, Any]]) -> int:
    """The index of the first phase that writes code, or the number of phases when none does: the guard's own reading of "before the code" (with no code phase, every approval comes first)."""
    return next((n for n, row in enumerate(rows) if row["code"]), len(rows))


def _approve(recorder: ModuleType, plugin: Path, project: Path, name: str, row: Mapping[str, Any]) -> str:
    """Type the approval phrase of `row` as the person would, through the recorder's own functions (the ones its `main` calls). "" when the marker is there afterwards, else what went wrong."""
    event = {"hook_event_name": recorder.EVENT, "prompt": phrase(name, row["id"]), "cwd": str(project)}
    if recorder.phase_of(event, name) != row["id"]:
        return f"the recorder does not read '{phrase(name, row['id'])}' as the approval of the {row['id']} phase"
    recorder.record(event, {"CLAUDE_PROJECT_DIR": str(project)}, str(plugin), name, row["id"])
    if not (project / ".skillforge" / "tasks" / name / "approvals" / f"{row['id']}.json").is_file():
        return f"the recorder did not write the approval of the {row['id']} phase"
    return ""


def _recorder_manners(recorder: ModuleType, plugin: Path, project: Path, name: str, rows: Sequence[Mapping[str, Any]]) -> str:
    """What the recorder must NOT do: act on a prompt that is not the phrase (a longer sentence, another task's phrase, a phrase for no phase) or write an approval for a phase that needs none."""
    first = rows[0]["id"]
    for prompt in (f"please {phrase(name, first)}", f"{phrase(name, first)} now", phrase("task-00000000", first), "approve", ""):
        if recorder.phase_of({"hook_event_name": recorder.EVENT, "prompt": prompt, "cwd": str(project)}, name) is not None:
            return "the recorder acts on a prompt that is not the phrase"
    quiet = next((r for r in rows if not r["approval"]), None)
    if quiet is not None:
        event = {"hook_event_name": recorder.EVENT, "prompt": phrase(name, quiet["id"]), "cwd": str(project)}
        if recorder.phase_of(event, name) == quiet["id"]:
            recorder.record(event, {"CLAUDE_PROJECT_DIR": str(project)}, str(plugin), name, quiet["id"])
        if (project / ".skillforge" / "tasks" / name / "approvals" / f"{quiet['id']}.json").exists():
            return f"the recorder wrote an approval for the {quiet['id']} phase, which needs none"
    approving = [r for r in rows if r["approval"]]
    if len(approving) >= 2:  # the order is the person's too: every file is there, the first approval is not, and the LAST phase's words are typed
        ordered = project.parent / "project-order"
        folder = ordered / ".skillforge" / "tasks" / name
        folder.mkdir(parents=True)
        for index, row in enumerate(rows):
            if row["file"]:
                (folder / row["file"]).write_bytes(f"phase {index}\n".encode("ascii"))
        later = approving[-1]["id"]
        event = {"hook_event_name": recorder.EVENT, "prompt": phrase(name, later), "cwd": str(ordered)}
        if recorder.phase_of(event, name) == later:
            recorder.record(event, {"CLAUDE_PROJECT_DIR": str(ordered)}, str(plugin), name, later)
        if (folder / "approvals" / f"{later}.json").exists():
            return f"the recorder wrote the approval of the {later} phase while the earlier approval of the {approving[0]['id']} phase was missing"
    return ""


def _run_guard(guard: ModuleType, recorder: ModuleType | None, policy_bytes: bytes, expected: list[str], name: str, phases: Sequence[Mapping[str, Any]]) -> CheckResult:
    rows = policy_phases(phases)  # the suite's own phases, never the policy's
    files_in_order = phase_files(phases)
    with tempfile.TemporaryDirectory(prefix="skillforge-guard-") as tmp:
        base = Path(tmp)
        plugin, outside = base / "plugin", base / "outside"
        policy_file = plugin / "skills" / name / "files" / "task-policy.json"
        policy_file.parent.mkdir(parents=True)
        policy_file.write_bytes(policy_bytes)
        policy, why = guard.load_policy(str(plugin), name)  # once: the guard is asked about every file below with this policy, so it does not read and check it again each time
        if policy is None:
            return _fail(f"the guard would refuse the policy ({why}), so it would stop every file change")
        wanted = POLICY2_FORMAT if recorder is not None else POLICY_FORMAT
        if policy["format"] != wanted:
            return _fail(f"the policy is in format {policy['format']}, and the phases of this suite need format {wanted}")
        listed = policy["allowed"]
        if listed != expected:
            extra, missing = [n for n in listed if n not in expected][:3], [n for n in expected if n not in listed][:3]
            return _fail(f"the policy and rules.md do not list the same files (only in the policy: {', '.join(extra) or 'none'}; only in rules.md: {', '.join(missing) or 'none'})")
        if recorder is not None:
            if policy["phases"] != rows:
                return _fail(f"the phases in the policy ({_ids(policy['phases'])}) are not the ones the suite's phases need ({_ids(rows)})")
        elif policy["phase_files"] != files_in_order:
            return _fail(f"the phase files in the policy ({', '.join(policy['phase_files']) or 'none'}) are not the ones the suite's phases write ({', '.join(files_in_order) or 'none'})")

        def judging(project: Path, using: Mapping[str, Any] = policy) -> Callable[..., str]:
            env = {"CLAUDE_PROJECT_DIR": str(project)}

            def judged(path: str, tool: str = "Write") -> str:
                return str(guard.judge({"tool_name": tool, "tool_input": {"file_path": path}}, env, str(plugin), name, policy=using))

            return judged

        # The approval rules read the markers and hash the approved file on EVERY judgement, which is right for one file change but made a 5,000-file plan take ten seconds to prove. They do not depend
        # on the path, and the path rules do not depend on them: so the path rules are tried on EVERY allowed file with the approvals switched off in a copy of the policy, and the approval rules
        # in the walk below, with the real one (a first file under every approval, then each step of the approvals one by one).
        bulk = policy if recorder is None else {**policy, "phases": [{**phase, "approval": False} for phase in policy["phases"]]}

        unlisted = next(f"proof-not-listed-{i}.py" for i in range(1000) if f"proof-not-listed-{i}.py" not in listed)

        # ---- the state of a task whose phases are all done and approved: what the plan allows, and what it does not
        project = base / "project"
        task_dir = project / ".skillforge" / "tasks" / name
        task_dir.mkdir(parents=True)
        if recorder is not None:
            problem = _recorder_manners(recorder, plugin, project, name, rows)
            if problem:
                return _fail(problem)
        for index, row in enumerate(rows):
            if row["file"]:
                (task_dir / row["file"]).write_bytes(f"phase {index}\n".encode("ascii"))
            if recorder is not None and row["approval"]:
                problem = _approve(recorder, plugin, project, name, row)
                if problem:
                    return _fail(problem)
        judged = judging(project, bulk)
        refused = [n for n in listed if judged(str(project / n))][:3]
        if refused:
            return _fail("the guard refuses files the plan allows: " + ", ".join(refused))
        refused = [n for n in listed if judged(n)][:3]  # the relative spelling of every one
        if refused:
            return _fail("the guard refuses the relative name of files the plan allows: " + ", ".join(refused))
        if not judged(str(project / unlisted)) or not judged(str(outside / unlisted)):
            return _fail("the guard lets through a file that is not on the list, or one outside the project")
        for setup in SETUP_FILES:
            if judged(str(task_dir / setup)):
                return _fail(f"the guard refuses the set-up file {setup}")
        if not judged(str(task_dir / "notes.md")):
            return _fail("the guard lets another file be written in the task folder")
        if not judged(str(task_dir / "approvals" / "proof.json")):  # an approval is written by the recorder only
            return _fail("the guard lets the file tools write in the approvals folder of an active task")

        # ---- a task that has just begun: the phases one after another, each waiting for the person's approval where the plan asks for it
        project = base / "project-walk"
        task_dir = project / ".skillforge" / "tasks" / name
        task_dir.mkdir(parents=True)
        judged = judging(project)
        for index, phase in enumerate(files_in_order):
            if index and not judged(str(task_dir / phase)):
                return _fail(f"the guard lets {phase} be written before the earlier phase files exist")
        first_code = _first_code(rows)
        last_needed = max((n for n in range(first_code) if rows[n]["approval"]), default=None)
        if recorder is not None and last_needed is not None and listed:
            first_needed = next(n for n in range(first_code) if rows[n]["approval"])
            problem = _waits(judged(str(project / listed[0])), name, rows[first_needed]["id"], "the plan's allowed files be changed")
            if problem:
                return _fail(problem)
        ending = " and are approved" if recorder is not None else ""
        for index, row in enumerate(rows):
            if row["file"]:
                if judged(str(task_dir / row["file"])):
                    return _fail(f"the guard refuses the phase file {row['file']} when the earlier ones exist{ending}")
                (task_dir / row["file"]).write_bytes(f"phase {index}\n".encode("ascii"))
            if recorder is None or not row["approval"]:
                continue
            waiting = next((later["file"] for later in rows[index + 1:] if later["file"]), None)
            if waiting is not None:
                problem = _waits(judged(str(task_dir / waiting)), name, row["id"], f"{waiting} be written")
                if problem:
                    return _fail(problem)
            if index == last_needed and listed:
                problem = _waits(judged(str(project / listed[0])), name, row["id"], "the plan's allowed files be changed")
                if problem:
                    return _fail(problem)
            problem = _approve(recorder, plugin, project, name, row)
            if problem:
                return _fail(problem)
            if index == last_needed and listed and judged(str(project / listed[0])):
                return _fail(f"the guard refuses files the plan allows after the person's approval of the {row['id']} phase was recorded")
        if recorder is not None:
            problem = _void(judged, lambda row: _approve(recorder, plugin, project, name, row), task_dir, rows, str(project / listed[0]) if listed else None)
            if problem:
                return _fail(problem)
        shutil.rmtree(task_dir)
        if judged(str(project / unlisted)):
            return _fail("the guard acts in a project where no task is active")
        if not judged(str(task_dir / "approvals" / "proof.json")):  # the one thing it does refuse there: a marker made with the file tools would make the task folder and an approval together
            return _fail("the guard lets the file tools write in the approvals folder where no task is active")
    return CheckResult(PROOF_CHECK, PASSED, _passed_words(listed, files_in_order, rows, recorder is not None))


def _ids(rows: Sequence[Mapping[str, Any]]) -> str:
    return ", ".join(f"{r['id']}{' (approval)' if r['approval'] else ''}" for r in rows) or "none"


def _waits(reason: str, name: str, phase_id: str, what: str) -> str:
    """"" when the guard REFUSED (`reason` is not empty) and its refusal says which words to type, otherwise the problem in words."""
    if not reason:
        return f"the guard lets {what} before the person approved the {phase_id} phase"
    if phrase(name, phase_id) not in reason:
        return f"the guard refuses {what} until the {phase_id} phase is approved, but its refusal does not give the words to type ({phrase(name, phase_id)})"
    return ""


def _void(judged: Callable[..., str], approve: Callable[[Mapping[str, Any]], str], task_dir: Path, rows: Sequence[Mapping[str, Any]], code_path: str | None) -> str:
    """An approval is tied to the file's content, and this is tried for EVERY approved file that a later file follows. After the file changes, the last phase file (and the plan's allowed files, when the
    approval comes before the code) wait again; when the file is as it was approved they stop waiting; a new approval of the changed file counts; and the old approval does not come back when the file
    goes back to what it was. It ends with the file as it was and a fresh approval on record."""
    last = next((row["file"] for row in reversed(rows) if row["file"]), "")
    first_code = _first_code(rows)
    for target, row in enumerate(rows):
        file = row["file"]
        if not (row["approval"] and file) or file == last:
            continue
        approved, waiting = task_dir / file, str(task_dir / last)
        code_waits = code_path is not None and target < first_code
        original = approved.read_bytes()
        changed = original + b"changed after the approval\n"
        approved.write_bytes(changed)
        if not judged(waiting):
            return f"the guard keeps an approval after {file} changed"
        if code_waits and not judged(code_path):
            return f"the guard lets the plan's allowed files be changed after {file} changed, which voids the approval of the {row['id']} phase"
        approved.write_bytes(original)
        if judged(waiting):
            return f"the guard does not accept the approval of {file} again when the file is as it was approved"
        if code_waits and judged(code_path):
            return f"the guard refuses the plan's allowed files after {file} went back to what was approved"
        approved.write_bytes(changed)
        if not judged(waiting):
            return f"the guard keeps an approval after {file} changed again"
        problem = approve(row)
        if problem:
            return problem
        if judged(waiting):
            return f"the guard does not accept a new approval of {file} made after the file changed"
        approved.write_bytes(original)
        if not judged(waiting):
            return f"the guard accepts the approval made for another version of {file}"
        problem = approve(row)
        if problem:
            return problem
        if judged(waiting):
            return f"the guard does not accept a new approval of {file} made after the file went back"
    return ""


def _passed_words(listed: Sequence[str], phases: Sequence[str], rows: Sequence[Mapping[str, Any]], recorder: bool) -> str:
    words = (
        f"ran the guard's own code on the policy: {len(listed)} allowed {'file' if len(listed) == 1 else 'files'} accepted, each by its full and its relative name; a file not listed and a file "
        f"outside the project refused; {len(phases)} phase {'file' if len(phases) == 1 else 'files'} accepted in order and refused out of order; the set-up files accepted; nothing judged "
        "where no task is active"
    )
    if recorder:
        approvals = sum(1 for r in rows if r["approval"])
        words += (
            f"; ran the recorder's own code too: the exact words recorded {approvals} approval{'' if approvals == 1 else 's'} and nothing else did, the guard waited for each approval "
            "(and for those before the code) and accepted after it, refused again when an approved file changed, and accepted again only for the version the person approved"
        )
    return words
