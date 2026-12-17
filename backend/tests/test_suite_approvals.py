"""Slice BN (Task Conductor step C3, third part): a suite whose plan has phases the person must approve carries a SECOND hook, `record-approval`, and a format 2 policy.

A task of tier 2 or 3 has phases that "the person approves" (the table in the entry skill). With the enforcement hook, the guard waits for a recorded approval of each, and the
recorder writes it when the person types exactly `approve <task> <phase>`. A task of tier 0 or 1 has no such phase, so its suite is the one slice AQ made (one hook, a format 1 policy).

The suite is still made by code, with no model, the same bytes every time; no word of the plan reaches anything that runs or instructs; and the builder RUNS the guard's and the recorder's own
code on the policy it just made (a proof, passed only if it ran) before it hands anything over."""

from __future__ import annotations

import importlib.util
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest
from test_suite import NAME, plan_for, root, text  # noqa: F401  (root is a pytest fixture)
from test_suite_enforce import HOOKS, POLICY, PROOF, SCRIPT, edited, failed_proof, hooked, plain, policy_of, with_faulty_guard

from skillforge.conductor import enforce
from skillforge.conductor.suite import allowed_files, check_suite, describe, suite_zip
from skillforge.hookcatalog.catalogue import SCRIPTS, get_entry, hook_group, script_bytes
from skillforge.results import FAILED, PASSED

GUARD = get_entry("enforce-task-files")
RECORDER = get_entry("record-approval")
RECORDER_SCRIPT = "hooks/record-approval.py"
WITH_APPROVALS = [2, 3]
WITHOUT_APPROVALS = [0, 1]


def recorder_module():
    spec = importlib.util.spec_from_file_location("recorder_under_test", SCRIPTS / RECORDER.script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def phase_table(suite):
    return [{"id": p["id"], "file": p["file"], "approval": p["approval"], "code": not p["file"]} for p in suite.phases]


# ---- what a suite carries ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", WITH_APPROVALS)
def test_a_suite_with_phases_to_approve_carries_the_recorder_and_a_format_2_policy(root, tier):
    plan = plan_for(root, tier)
    suite = hooked(plan)
    assert sorted(p for p in suite.files if p.startswith("hooks/")) == [SCRIPT, HOOKS, RECORDER_SCRIPT]  # sorted by name
    assert suite.files[SCRIPT] == script_bytes(GUARD) and suite.files[RECORDER_SCRIPT] == script_bytes(RECORDER)  # the catalogue's scripts, byte for byte
    assert json.loads(text(suite, HOOKS)) == {"hooks": {
        "PreToolUse": [hook_group(GUARD, {"task": [NAME]})],
        "UserPromptSubmit": [hook_group(RECORDER, {"task": [NAME]})],
    }}
    allowed, _ = allowed_files(plan)
    assert policy_of(suite) == {"format": 2, "task": NAME, "allowed": allowed, "phases": phase_table(suite)}
    meta = json.loads(text(suite, f"skills/{NAME}/files/suite.json"))
    assert meta["enforcement"] == {"hooks": ["enforce-task-files", "record-approval"]}
    assert {SCRIPT, HOOKS, RECORDER_SCRIPT, POLICY} <= set(meta["files"])


@pytest.mark.parametrize("tier", WITHOUT_APPROVALS)
def test_a_suite_with_no_phase_to_approve_has_no_recorder_and_keeps_the_format_1_policy_of_slice_aq(root, tier):
    suite = hooked(plan_for(root, tier))
    assert sorted(p for p in suite.files if p.startswith("hooks/")) == [SCRIPT, HOOKS]
    assert list(json.loads(text(suite, HOOKS))["hooks"]) == ["PreToolUse"]
    policy = policy_of(suite)
    assert policy["format"] == 1 and set(policy) == {"format", "task", "allowed", "phase_files"}
    assert json.loads(text(suite, f"skills/{NAME}/files/suite.json"))["enforcement"] == {"hooks": ["enforce-task-files"]}
    assert describe(suite, check_suite(suite))["recorder"] is None


def test_the_policy_says_which_phases_the_person_approves_and_which_write_code_not_a_file(root):
    tier2 = {p["id"]: p for p in policy_of(hooked(plan_for(root, 2)))["phases"]}
    assert [i for i, p in tier2.items() if p["approval"]] == ["design", "review"]
    assert [i for i, p in tier2.items() if p["code"]] == ["implement"] and tier2["implement"]["file"] == ""
    tier3 = {p["id"]: p for p in policy_of(hooked(plan_for(root, 3)))["phases"]}
    assert all(p["approval"] for p in tier3.values())  # a person approves every phase of a complex task
    assert [i for i, p in tier3.items() if p["code"]] == ["implement"]


@pytest.mark.parametrize("tier", WITH_APPROVALS)
def test_the_policy_is_exactly_what_the_recorder_itself_reads(root, tier, tmp_path):
    suite = hooked(plan_for(root, tier))
    folder = tmp_path / "plugin"
    (folder / "skills" / NAME / "files").mkdir(parents=True)
    (folder / "skills" / NAME / "files" / "task-policy.json").write_bytes(suite.files[POLICY])
    for reader in (recorder_module(), enforce._guard()):  # the two scripts read the same file the same way
        read, why = reader.load_policy(str(folder), NAME)
        assert why == "" and read["phases"] == phase_table(suite) and read["allowed"] == policy_of(suite)["allowed"]


@pytest.mark.parametrize("tier", WITH_APPROVALS)
def test_the_same_approved_plan_makes_the_same_bytes_with_both_hooks(root, tier):
    plan = plan_for(root, tier)
    assert hooked(plan).files == hooked(plan).files and suite_zip(hooked(plan)) == suite_zip(hooked(plan))


def test_a_suite_without_the_hook_has_no_recorder_and_says_nothing_about_approvals_phrases(root):
    suite = plain(plan_for(root, 2))
    assert not [p for p in suite.files if p.startswith("hooks/")] and RECORDER_SCRIPT not in suite.files
    assert all("approve task-" not in text(suite, p) for p in suite.files if p.endswith(".md") and not p.endswith("00-plan.md"))


# ---- the checks ----------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", [0, 1, 2, 3])
def test_every_tier_with_the_hook_passes_the_proof_and_names_what_it_ran(root, tier):
    checks = check_suite(hooked(plan_for(root, tier)))
    assert [c for c in checks if c.status == FAILED] == [], [(c.name, c.detail) for c in checks if c.status == FAILED]
    proof = next(c for c in checks if c.name == PROOF)
    assert proof.status == PASSED
    assert ("approval" in proof.detail) == (tier >= 2)  # a suite with approvals says that the recorder's own code ran too


@pytest.mark.parametrize("tier", WITH_APPROVALS)
def test_the_plugin_check_describes_both_hooks_as_the_catalogues_own(root, tier):
    row = next(c for c in check_suite(hooked(plan_for(root, tier))) if c.name.startswith("hooks/hooks.json"))
    assert row.status == PASSED and "enforce-task-files" in row.detail and "record-approval" in row.detail


def test_a_recorder_that_is_not_the_catalogues_is_not_run_and_fails_the_proof(root):
    detail = failed_proof(edited(hooked(plan_for(root, 2)), RECORDER_SCRIPT, b"import sys\nsys.exit(0)\n"))
    assert "record-approval" in detail and "not run" in detail and "not the catalogue's script" in detail  # said as a foreign script, not as an old revision


def test_a_suite_that_says_it_records_approvals_but_has_no_recorder_fails_the_proof(root):
    assert "record-approval" in failed_proof(edited(hooked(plan_for(root, 2)), RECORDER_SCRIPT, None))


def test_a_hooks_file_without_the_recorder_fails_the_proof_for_a_suite_that_needs_it(root):
    suite = hooked(plan_for(root, 2))
    data = json.loads(text(suite, HOOKS))
    del data["hooks"]["UserPromptSubmit"]
    assert "is not the file the catalogue writes" in failed_proof(edited(suite, HOOKS, json.dumps(data).encode()))


def test_a_format_1_policy_fails_the_proof_for_a_suite_with_phases_to_approve(root):
    suite = hooked(plan_for(root, 2))
    old = {"format": 1, "task": NAME, "allowed": policy_of(suite)["allowed"], "phase_files": [p["file"] for p in suite.phases if p["file"]]}
    assert "format" in failed_proof(edited(suite, POLICY, json.dumps(old).encode()))


@pytest.mark.parametrize("change", ["approval dropped", "approval added", "code flag", "other file", "reversed", "one phase left out"])
def test_a_policy_whose_phases_are_not_the_ones_the_suite_runs_fails_the_proof(root, change):
    """The proof takes the phases from the suite's own table, never from the policy it is proving: a policy that approves nothing would otherwise pass."""
    suite = hooked(plan_for(root, 2))
    policy = policy_of(suite)
    phases = policy["phases"]
    if change == "approval dropped":
        next(p for p in phases if p["approval"])["approval"] = False
    elif change == "approval added":
        next(p for p in phases if not p["approval"])["approval"] = True
    elif change == "code flag":
        next(p for p in phases if p["code"])["code"] = False
    elif change == "other file":
        next(p for p in phases if p["file"])["file"] = "zzz.md"
    elif change == "reversed":
        policy["phases"] = phases[::-1]
    else:
        policy["phases"] = phases[1:]
    assert "phases in the policy" in failed_proof(edited(suite, POLICY, json.dumps(policy).encode()))


# ---- the proof notices a guard or a recorder that answers wrongly ---------------------------------------------------------------------------


def test_the_proof_notices_a_guard_that_lets_the_next_phase_file_be_written_before_the_approval(root, monkeypatch):
    def lenient(event, env):  # it keeps the ORDER of the files (the design must exist) but does not wait for the person
        path = path_of_event(event)
        return "" if path.endswith("/03-tasks.md") and os.path.exists(path.replace("03-tasks.md", "02-design.md")) else None

    with_faulty_guard(monkeypatch, lenient)
    assert "before the person approved" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_guard_that_lets_the_code_be_changed_before_the_approval(root, monkeypatch):
    suite = hooked(plan_for(root, 2))
    listed = policy_of(suite)["allowed"]
    assert listed

    def lenient(event, env):
        approvals = os.path.join(env["CLAUDE_PROJECT_DIR"], ".skillforge", "tasks", NAME, "approvals")
        return "" if path_of_event(event).endswith("/" + listed[0]) and not os.path.isdir(approvals) else None

    with_faulty_guard(monkeypatch, lenient)
    assert "before the person approved" in failed_proof(suite)


def test_the_proof_notices_a_guard_that_keeps_refusing_after_the_approval_was_recorded(root, monkeypatch):
    def stubborn(event, env):  # it refuses the tasks file even when the design is approved
        approved = os.path.join(env["CLAUDE_PROJECT_DIR"], ".skillforge", "tasks", NAME, "approvals", "design.json")
        return "blocked" if path_of_event(event).endswith("/03-tasks.md") and os.path.isfile(approved) else None

    with_faulty_guard(monkeypatch, stubborn)
    assert "when the earlier ones exist and are approved" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_guard_that_still_refuses_the_code_after_the_approval(root, monkeypatch):
    suite = hooked(plan_for(root, 2))
    listed = policy_of(suite)["allowed"]

    def stubborn(event, env):
        approvals = os.path.join(env["CLAUDE_PROJECT_DIR"], ".skillforge", "tasks", NAME, "approvals", "design.json")
        return "blocked" if path_of_event(event).endswith("/" + listed[0]) and os.path.isfile(approvals) and not path_of_event(event).startswith("proof-") else None

    with_faulty_guard(monkeypatch, stubborn)
    assert "refuses files the plan allows" in failed_proof(suite)


def test_the_proof_notices_a_guard_that_keeps_an_approval_after_the_file_changed(root, monkeypatch):
    real = enforce._guard()
    original = real.marker_state
    monkeypatch.setattr(real, "marker_state", lambda task_dir, task, entry: "ok" if original(task_dir, task, entry) == "changed" else original(task_dir, task, entry))
    assert "keeps an approval after" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_guard_whose_refusal_does_not_tell_the_person_what_to_type(root, monkeypatch):
    real = enforce._guard()
    original = real.approval_reason
    # It still refuses exactly when it should, but says nothing the agent could tell the person.
    monkeypatch.setattr(real, "approval_reason", lambda project, task, entry: "the person has not approved it" if original(project, task, entry) else "")
    assert "words to type" in failed_proof(hooked(plan_for(root, 2)))


CHANGED = b"changed after the approval"  # what the proof appends to an approved file


def _read(task_dir, entry) -> bytes:
    try:
        return Path(task_dir, entry["file"]).read_bytes()
    except OSError:
        return b""


def test_the_proof_notices_a_guard_that_keeps_the_second_approval_after_its_file_changed(root, monkeypatch):
    """It used to change only the FIRST approved file, so a guard that forgot to void any later approval passed."""
    suite = hooked(plan_for(root, 3))
    second = [p for p in policy_of(suite)["phases"] if p["approval"] and p["file"]][1]
    real = enforce._guard()
    original = real.marker_state
    monkeypatch.setattr(real, "marker_state", lambda task_dir, task, entry: "ok" if entry["id"] == second["id"] and original(task_dir, task, entry) == "changed" else original(task_dir, task, entry))
    assert f"keeps an approval after {second['file']} changed" in failed_proof(suite)


def test_the_proof_notices_a_guard_that_does_not_accept_a_fresh_approval_of_a_changed_file(root, monkeypatch):
    real = enforce._guard()
    original = real.marker_state

    def stuck(task_dir, task, entry):  # it remembers that the file changed once, whatever the person approves afterwards
        return "changed" if entry["file"] and CHANGED in _read(task_dir, entry) else original(task_dir, task, entry)

    monkeypatch.setattr(real, "marker_state", stuck)
    assert "does not accept a new approval" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_guard_that_accepts_an_approval_made_for_another_version_of_the_file(root, monkeypatch):
    real = enforce._guard()
    original = real.marker_state
    seen: set[str] = set()

    def forgetful(task_dir, task, entry):  # a file that is any version it was ever approved as counts as approved
        marker = Path(task_dir, "approvals", entry["id"] + ".json")
        if entry["file"] and marker.is_file():
            seen.add(json.loads(marker.read_text("ascii"))["sha256"])
            if real.sha256_of(os.path.join(task_dir, entry["file"])) in seen:
                return "ok"
        return original(task_dir, task, entry)

    monkeypatch.setattr(real, "marker_state", forgetful)
    assert "another version" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_guard_that_lets_the_allowed_files_be_changed_after_an_approved_file_changed(root, monkeypatch):
    """The allowed files wait for the approvals before the code. After the approved file changed they must wait again, not only the next phase file."""
    suite = hooked(plan_for(root, 2))
    listed = policy_of(suite)["allowed"]
    first = next(p for p in policy_of(suite)["phases"] if p["approval"] and p["file"])

    def lenient(event, env):
        task_dir = os.path.join(env["CLAUDE_PROJECT_DIR"], ".skillforge", "tasks", NAME)
        return "" if CHANGED in _read(task_dir, first) and path_of_event(event).endswith("/" + listed[0]) else None

    with_faulty_guard(monkeypatch, lenient)
    assert f"lets the plan's allowed files be changed after {first['file']} changed" in failed_proof(suite)


def without_code(suite):
    """The suite's files and phases with the phase that writes code left out: no code phase, so the guard keeps the allowed files behind EVERY approval."""
    phases = [p for p in suite.phases if p["file"]]
    files = dict(suite.files)
    files[POLICY] = enforce.policy_text(NAME, policy_of(suite)["allowed"], phases).encode("utf-8")
    return files, phases


def test_the_proof_passes_a_plan_with_no_code_phase_and_says_so(root):
    files, phases = without_code(hooked(plan_for(root, 2)))
    assert enforce.prove(files, NAME, phases).status == PASSED


def test_the_proof_notices_a_guard_that_lets_the_allowed_files_be_changed_before_any_approval_when_there_is_no_code_phase(root, monkeypatch):
    files, phases = without_code(hooked(plan_for(root, 2)))
    listed = json.loads(files[POLICY].decode("utf-8"))["allowed"]

    def lenient(event, env):
        approvals = os.path.join(env["CLAUDE_PROJECT_DIR"], ".skillforge", "tasks", NAME, "approvals")
        return "" if path_of_event(event).endswith("/" + listed[0]) and not os.path.isdir(approvals) else None

    with_faulty_guard(monkeypatch, lenient)
    result = enforce.prove(files, NAME, phases)
    assert result.status == FAILED and "before the person approved" in result.detail


@pytest.mark.parametrize("entry_name", ["ENTRY", "RECORDER"])
def test_the_proof_does_not_run_an_earlier_revision_of_a_script_in_place_of_the_current_one(root, monkeypatch, entry_name):
    """A library keeps older suites, and the catalogue still accepts their scripts. A suite made NOW must carry the current script: the proof runs the current code, so an older script
    in the files would be proved by a different program."""
    suite = hooked(plan_for(root, 2))  # made with the current scripts
    current = getattr(enforce, entry_name)
    monkeypatch.setattr(enforce, entry_name, replace(current, sha256="f" * 64, earlier=frozenset({current.sha256})))  # ...which the catalogue now counts as an accepted EARLIER revision
    result = enforce.prove(suite.files, NAME, suite.phases)
    assert result.status == FAILED and "earlier revision" in result.detail and current.shipped_path in result.detail


def test_the_proof_notices_a_guard_that_lets_a_marker_be_written_where_no_task_is_active(root, monkeypatch):
    """The review's working forgery: with no task folder the guard did nothing, so a Write to approvals/<phase>.json made the folder and an approval nobody typed."""
    def lenient(event, env):
        task_dir = os.path.join(env["CLAUDE_PROJECT_DIR"], ".skillforge", "tasks", NAME)
        return "" if "/approvals/" in path_of_event(event) and not os.path.isdir(task_dir) else None

    with_faulty_guard(monkeypatch, lenient)
    assert "where no task is active" in failed_proof(hooked(plan_for(root, 2)))


@pytest.mark.parametrize("tier", [1, 2])
def test_the_proof_notices_a_guard_that_lets_a_marker_be_written_in_an_active_task(root, monkeypatch, tier):
    def lenient(event, env):
        task_dir = os.path.join(env["CLAUDE_PROJECT_DIR"], ".skillforge", "tasks", NAME)
        return "" if "/approvals/" in path_of_event(event) and os.path.isdir(task_dir) else None

    with_faulty_guard(monkeypatch, lenient)
    assert "approvals" in failed_proof(hooked(plan_for(root, tier)))


def test_the_proof_notices_a_guard_that_does_not_take_an_approval_back_when_the_file_goes_back(root, monkeypatch):
    real = enforce._guard()
    original = real.marker_state
    voided: set[str] = set()

    def sticky(task_dir, task, entry):  # once an approval was voided it stays void, whatever the file is again
        state = original(task_dir, task, entry)
        if state == "changed":
            voided.add(entry["id"])
        return "changed" if entry["id"] in voided else state

    monkeypatch.setattr(real, "marker_state", sticky)
    assert "again when the file is as it was approved" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_guard_that_keeps_refusing_the_allowed_files_after_the_approved_file_went_back(root, monkeypatch):
    suite = hooked(plan_for(root, 2))
    listed = policy_of(suite)["allowed"]
    first = next(p for p in policy_of(suite)["phases"] if p["approval"] and p["file"])
    seen: list[int] = []

    def stubborn(event, env):  # from the moment it saw the approved file changed, it refuses the first allowed file for good
        if CHANGED in _read(os.path.join(env["CLAUDE_PROJECT_DIR"], ".skillforge", "tasks", NAME), first):
            seen.append(1)
        return "blocked" if seen and path_of_event(event).endswith("/" + listed[0]) else None

    with_faulty_guard(monkeypatch, stubborn)
    assert f"refuses the plan's allowed files after {first['file']} went back" in failed_proof(suite)


def test_the_proof_notices_a_guard_that_stops_checking_an_approval_once_its_file_has_gone_back(root, monkeypatch):
    real = enforce._guard()
    original = real.marker_state
    changed_once: set[str] = set()
    healed: set[str] = set()

    def healed_once(task_dir, task, entry):  # after the file went back to what was approved, it trusts the approval whatever the file becomes
        state = original(task_dir, task, entry)
        if state == "changed":
            changed_once.add(entry["id"])
            return "ok" if entry["id"] in healed else "changed"
        if state == "ok" and entry["id"] in changed_once:
            healed.add(entry["id"])
        return state

    monkeypatch.setattr(real, "marker_state", healed_once)
    assert "changed again" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_guard_that_stops_accepting_new_approvals_of_a_file_after_two(root, monkeypatch):
    real = enforce._guard()
    original = real.marker_state
    last: dict[str, str] = {}
    changes: dict[str, int] = {}

    def gives_up(task_dir, task, entry):  # it counts how often the marker was replaced by one for other content, and from the second time on calls the file changed
        marker = Path(task_dir, "approvals", entry["id"] + ".json")
        if entry["file"] and marker.is_file():
            digest = json.loads(marker.read_text("ascii"))["sha256"]
            if entry["id"] in last and last[entry["id"]] != digest:
                changes[entry["id"]] = changes.get(entry["id"], 0) + 1
            last[entry["id"]] = digest
            if changes.get(entry["id"], 0) >= 2:
                return "changed"
        return original(task_dir, task, entry)

    monkeypatch.setattr(real, "marker_state", gives_up)
    assert "made after the file went back" in failed_proof(hooked(plan_for(root, 2)))


class FaultyRecorder:
    """The real recorder with one answer made wrong."""

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)


def with_faulty_recorder(monkeypatch, **replacements):
    real = enforce._recorder()
    faulty = FaultyRecorder(real)
    for name, value in replacements.items():
        setattr(faulty, name, value)
    monkeypatch.setattr(enforce, "_recorder", lambda: faulty)
    return real


def test_the_proof_notices_a_recorder_that_writes_nothing(root, monkeypatch):
    with_faulty_recorder(monkeypatch, record=lambda *args, **kwargs: "the person's approval of the design phase was recorded.")
    assert "did not write the approval" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_recorder_that_acts_on_a_prompt_that_is_not_the_phrase(root, monkeypatch):
    with_faulty_recorder(monkeypatch, phase_of=lambda event, task: "design")
    assert "not the phrase" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_recorder_that_records_a_phase_that_needs_no_approval(root, monkeypatch):
    real = enforce._recorder()

    def eager(event, env, root_, task, phase_id):
        project = env["CLAUDE_PROJECT_DIR"]
        folder = os.path.join(project, ".skillforge", "tasks", task, "approvals")
        os.makedirs(folder, exist_ok=True)
        if phase_id == "requirements":  # a phase the plan does not ask a person to approve
            with open(os.path.join(folder, phase_id + ".json"), "w", encoding="ascii") as handle:
                handle.write("{}")
            return "the person's approval of the requirements phase was recorded."
        return real.record(event, env, root_, task, phase_id)

    with_faulty_recorder(monkeypatch, record=eager)
    assert "needs none" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_notices_a_recorder_that_records_an_approval_while_an_earlier_one_is_missing(root, monkeypatch):
    """The order is the person's too: typing the words of a later phase before the earlier phase was approved must record nothing."""
    real = enforce._recorder()
    monkeypatch.setattr(real, "approvals_before", lambda project, task, entries: "")  # it no longer looks at the earlier approvals
    assert "while the earlier approval" in failed_proof(hooked(plan_for(root, 2)))


def test_the_proof_does_not_read_the_approval_markers_once_for_every_allowed_file(root, monkeypatch):
    """Every judgement of an allowed file reads the markers and hashes the approved file; asked for 2,000 files by two names each, the proof took five times as long as before approvals
    existed. The path rules are tried on every file with the approvals off, the approval rules on a few files."""
    from test_suite_enforce import many_files

    suite = hooked(many_files(root, 300))
    real = enforce._guard()
    reads: list[int] = []
    original = real.marker_state
    monkeypatch.setattr(real, "marker_state", lambda *args: reads.append(1) or original(*args))
    assert [c.status for c in check_suite(suite) if c.name == PROOF] == [PASSED]
    assert 0 < len(reads) < 100, len(reads)  # a few dozen for the approval rules; 600 and more when every file was judged with them


def test_the_proof_runs_in_a_folder_of_its_own_and_leaves_no_approval_behind(root, tmp_path, monkeypatch):
    import tempfile
    from pathlib import Path

    private = tmp_path / "private-temp"
    private.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(private))
    suite = hooked(plan_for(root, 3))
    assert [c.status for c in check_suite(suite) if c.name == PROOF] == [PASSED]
    assert not list(Path(tempfile.gettempdir()).glob("skillforge-guard-*"))
    assert not list(root.rglob("approvals")) and not (root / ".skillforge").exists()  # nothing was written in the repository the plan was made for


def path_of_event(event) -> str:
    return event["tool_input"]["file_path"].replace("\\", "/")


# ---- the words ------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", WITH_APPROVALS)
def test_each_phase_to_approve_tells_the_agent_the_exact_words_the_person_types_and_what_voids_them(root, tier):
    suite = hooked(plan_for(root, tier))
    for phase in suite.phases:
        body = text(suite, f"skills/{phase['skill']}/SKILL.md")
        if phase["approval"]:
            assert f"`approve {NAME} {phase['id']}`" in body, phase["id"]
            assert "record-approval:" in body and "never type" in body.lower() and "approvals" in body
            assert ("no longer counts" in body) == bool(phase["file"])  # a phase with no file is not tied to what changes afterwards
        else:
            assert "approve task-" not in body, phase["id"]
        assert len(body) < 2600


@pytest.mark.parametrize("tier", WITH_APPROVALS)
def test_every_phase_skill_says_the_guard_also_waits_for_the_approval_of_an_earlier_phase(root, tier):
    suite = hooked(plan_for(root, tier))
    for phase in suite.phases:
        assert "or before the person's approval of an earlier phase is recorded" in text(suite, f"skills/{phase['skill']}/SKILL.md"), phase["id"]
    for other in (hooked(plan_for(root, 1)), plain(plan_for(root, tier))):  # a task with nothing to approve, and a suite with no hook, say nothing about it
        assert all("approval of an earlier phase" not in text(other, f"skills/{p['skill']}/SKILL.md") for p in other.phases)


def test_a_phase_skill_never_names_the_phrase_of_another_phase(root):
    suite = hooked(plan_for(root, 3))
    for phase in suite.phases:
        body = text(suite, f"skills/{phase['skill']}/SKILL.md")
        others = [q["id"] for q in suite.phases if q["id"] != phase["id"] and f"approve {NAME} {q['id']}" in body]
        assert others == [], (phase["id"], others)


def test_the_entry_skill_with_the_recorder_says_how_a_phase_is_approved_and_without_it_does_not(root):
    entry = text(hooked(plan_for(root, 2)), f"skills/{NAME}/SKILL.md")
    assert "record-approval" in entry and f"approve {NAME}" in entry and "the person approves" in entry.lower()
    assert "record-approval" not in text(hooked(plan_for(root, 1)), f"skills/{NAME}/SKILL.md")
    assert "record-approval" not in text(plain(plan_for(root, 2)), f"skills/{NAME}/SKILL.md")


def test_the_readme_says_the_lines_an_editor_puts_in_front_of_the_message_do_not_count(root):
    # slice CH: the VS Code extension puts a note about the open file in front of what is typed; the recorder takes it off, and the person is told so instead of finding out when an approval does not work
    readme = text(hooked(plan_for(root, 2)), "README.md")
    assert "what you type is exactly" in readme and "puts in front of your message" in readme and "the open file" in readme
    assert "whole prompt is exactly" not in readme


def test_the_readme_with_the_recorder_says_what_it_keeps_and_what_it_is_not(root):
    readme = text(hooked(plan_for(root, 2)), "README.md")
    assert "## Approvals" in readme and "record-approval" in readme and "approve <task> <phase>" in readme
    assert "not a signature" in readme and "does not store" in readme and "shell" in readme
    assert "two hooks" in readme and "every prompt" in readme
    assert "the guard keeps waiting for your approval and the work stays stopped" in readme and "which fails closed" not in readme  # a recorder that cannot run leaves the guard waiting; that is not the guard failing
    assert "## Approvals" not in text(hooked(plan_for(root, 1)), "README.md") and "record-approval" not in text(plain(plan_for(root, 2)), "README.md")


def test_the_rules_file_says_the_hook_also_waits_for_the_approvals_and_still_enforces_no_rule(root):
    rules = text(hooked(plan_for(root, 2)), f"skills/{NAME}/files/rules.md")
    assert "enforces only" in rules and "None of the rules below" in rules and "the person's recorded approval" in rules
    small = text(hooked(plan_for(root, 1)), f"skills/{NAME}/files/rules.md")
    assert "recorded approval" not in small  # a task with nothing to approve says nothing about it
    assert "(for the file tools) and the order of the phase files. None of the rules below" in small  # and its sentence is the one slice AQ wrote, word for word


def test_the_preview_describes_the_recorder_next_to_the_guard(root):
    suite = hooked(plan_for(root, 2))
    shown = describe(suite, check_suite(suite))
    assert shown["recorder"] == {"title": RECORDER.title, "summary": RECORDER.summary} and shown["guard"]["title"] == GUARD.title
    assert "signature" in shown["recorder"]["summary"]  # what it is not is said where it is shown
    roles = {f["path"]: f["role"] for f in shown["files"]}
    assert roles[RECORDER_SCRIPT] == "hook" and roles[POLICY] == "data"


@pytest.mark.parametrize("tier", WITH_APPROVALS)
def test_the_preview_gives_the_exact_words_for_each_phase_the_person_approves_as_the_skills_say_them(root, tier):
    """The words come from the one place that makes them (`enforce.phrase`), so the page's table, the skills and the recorder cannot disagree."""
    suite = hooked(plan_for(root, tier))
    words = describe(suite, check_suite(suite))["approval_words"]
    assert words == {p["id"]: f"approve {NAME} {p['id']}" for p in suite.phases if p["approval"]}
    for phase in suite.phases:
        if phase["approval"]:
            assert f"`{words[phase['id']]}`" in text(suite, f"skills/{phase['skill']}/SKILL.md")


@pytest.mark.parametrize("tier", WITHOUT_APPROVALS)
def test_the_preview_gives_no_words_when_there_is_no_recorder(root, tier):
    for suite in (hooked(plan_for(root, tier)), plain(plan_for(root, tier))):
        assert describe(suite, check_suite(suite))["approval_words"] == {}
    assert describe(plain(plan_for(root, 2)), check_suite(plain(plan_for(root, 2))))["approval_words"] == {}


def test_the_risk_comparison_says_the_recorder_runs_on_every_prompt_you_send_and_never_on_every_tool(root):
    from skillforge.library import risk_diff

    report = risk_diff(plain(plan_for(root, 2)).files, hooked(plan_for(root, 2)).files, "0.1.0", "0.1.1", kind="plugin")
    added = {c.detail for c in report.changes if c.kind == "hook_added"}
    recorder = next(d for d in added if "record-approval" in d)
    assert "UserPromptSubmit" in recorder and "every prompt you send" in recorder and "every tool" not in recorder
    assert "PreToolUse for Write|Edit|NotebookEdit" in next(d for d in added if "enforce-task-files" in d)  # the guard keeps its own words
    assert report.level == "more_risk"


def test_the_plans_words_reach_none_of_the_new_files_that_run_or_instruct(repo):
    from test_suite import MARK, planted

    suite = hooked(planted(repo))
    data = {f"skills/{NAME}/files/00-plan.md", f"skills/{NAME}/files/rules.md", f"skills/{NAME}/files/token-plan.json", POLICY, f"skills/{NAME}/files/suggested-permissions.json"}
    for path, content in suite.files.items():
        if path not in data:
            assert MARK not in content.decode("utf-8"), path
