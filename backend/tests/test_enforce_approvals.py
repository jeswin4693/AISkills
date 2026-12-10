"""Slice BN (Task Conductor step C3, third part): the guard `enforce-task-files`, revision 2, and the approvals a person gives.

A policy of FORMAT 2 lists the task's phases in order, each with its file, whether a person must approve it and whether its result is code. The guard then refuses a phase's file until every
earlier phase that needs approval has a valid MARKER, and refuses a change to an allowed (code) file until every approval before the first code phase has one. A marker is valid only for the
content of the file it was given for. Format 1 (no approvals) is tested in test_enforce_task_files.py and must go on working exactly as before.

Every "blocked" assertion also checks the guard's OWN message (Python exits with 2 for a missing script, so an exit code alone would pass for the wrong reason)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from test_enforce_task_files import ALLOWED, TASK, World, allowed, blocked, err, event, link_folder, lp, make_world, run

APPROVED_AT = "2026-12-10T10:00:00Z"


def phase(id_: str, file: str, approval: bool = False, code: bool = False) -> dict:
    return {"id": id_, "file": file, "approval": approval, "code": code}


# Tier 2, as the suite makes it: the design and the review need a person.
TIER2 = [
    phase("requirements", "01-requirements.md"),
    phase("design", "02-design.md", approval=True),
    phase("tasks", "03-tasks.md"),
    phase("implement", "", code=True),
    phase("test", "test-results.md"),
    phase("review", "review.md", approval=True),
    phase("report", "report.md"),
]
# Tier 3 in miniature: a person approves every phase, one of them a phase with no file.
CHAIN = [
    phase("requirements", "01-requirements.md", approval=True),
    phase("design", "02-design.md", approval=True),
    phase("tasks", "03-tasks.md", approval=True),
    phase("implement", "", approval=True, code=True),
    phase("test", "test-results.md", approval=True),
    phase("report", "report.md", approval=True),
]


def policy2(phases=TIER2, allowed_files=ALLOWED, task=TASK, **more) -> str:
    return json.dumps({"format": 2, "task": task, "allowed": list(allowed_files), "phases": list(phases), **more})


def world_of(tmp_path: Path, phases=TIER2, **kwargs) -> World:
    return make_world(tmp_path, policy=policy2(phases), **kwargs)


def put(world: World, name: str, text: str = "written\n") -> bytes:
    data = text.encode("utf-8")
    with open(lp(world.task_dir / name), "wb") as handle:
        handle.write(data)
    return data


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def marker_path(world: World, phase_id: str) -> Path:
    return world.task_dir / "approvals" / f"{phase_id}.json"


def marker_body(phase_id: str, file: str, data: bytes | None, **override) -> dict:
    body = {"format": 1, "task": TASK, "phase": phase_id, "file": file, "sha256": sha(data) if file and data is not None else None, "approved_at": APPROVED_AT}
    body.update(override)
    return body


def write_marker(world: World, phase_id: str, body: object) -> Path:
    path = marker_path(world, phase_id)
    os.makedirs(lp(path.parent), exist_ok=True)
    raw = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
    with open(lp(path), "wb") as handle:
        handle.write(raw)
    return path


def approve(world: World, phase_id: str, file: str, text: str = "written\n") -> bytes:
    """What the recorder leaves behind: the phase's file and a marker for exactly its content (a phase with no file: a marker with no hash)."""
    data = put(world, file, text) if file else None
    write_marker(world, phase_id, marker_body(phase_id, file, data))
    return data or b""


def write(world: World, rel: str):
    return run(world, event("Write", file_path=str(world.project / rel)))


def write_task_file(world: World, name: str):
    return write(world, f".skillforge/tasks/{TASK}/{name}")


PHRASE = f"approve {TASK} design"


# ---- format 2 is read -------------------------------------------------------------------------------------------------------------------------


def test_a_format_2_policy_with_nothing_to_approve_judges_like_format_1(tmp_path):
    plain = [phase("change", "", code=True), phase("verify", "verify.md"), phase("report", "report.md")]
    world = world_of(tmp_path, plain)
    allowed(write(world, "src/util.py"))
    allowed(write_task_file(world, "verify.md"))
    blocked(write_task_file(world, "report.md"))  # the earlier phase file does not exist yet: the old rule
    assert "cannot be written before" in err(write_task_file(world, "report.md"))


def test_the_old_rules_still_hold_with_a_format_2_policy(tmp_path):
    world = world_of(tmp_path)
    blocked(write(world, "src/not_listed.py"))
    assert "is not one of the files the approved plan" in err(write(world, "src/not_listed.py"))
    blocked(run(world, event("Write", file_path=str(world.outside / "x.py"))))
    allowed(write_task_file(world, "00-plan.md"))
    allowed(write_task_file(world, "01-requirements.md"))


# ---- a phase file needs the earlier approvals -------------------------------------------------------------------------------------------------


def test_a_phase_file_is_refused_until_the_person_approved_the_earlier_phase(tmp_path):
    world = world_of(tmp_path)
    put(world, "01-requirements.md")
    put(world, "02-design.md")
    done = write_task_file(world, "03-tasks.md")
    blocked(done)
    text = err(done)
    assert "has not approved the design phase" in text and f"approve {TASK} design" in text and "02-design.md" in text


def test_the_phase_file_is_allowed_once_the_person_approved(tmp_path):
    world = world_of(tmp_path)
    put(world, "01-requirements.md")
    approve(world, "design", "02-design.md")
    allowed(write_task_file(world, "03-tasks.md"))


def test_the_approval_needs_no_other_phase_to_be_approved_when_no_earlier_phase_asks_for_one(tmp_path):
    world = world_of(tmp_path)
    put(world, "01-requirements.md")
    allowed(write_task_file(world, "02-design.md"))  # nothing before the design needs a person


def test_every_earlier_approval_is_needed_and_the_first_missing_one_is_named(tmp_path):
    world = world_of(tmp_path, CHAIN)
    put(world, "01-requirements.md")
    put(world, "02-design.md")
    put(world, "03-tasks.md")
    approve(world, "design", "02-design.md")  # the design is approved, the requirements are not
    done = write_task_file(world, "test-results.md")
    blocked(done)
    assert "has not approved the requirements phase" in err(done) and f"approve {TASK} requirements" in err(done)
    approve(world, "requirements", "01-requirements.md")
    done = write_task_file(world, "test-results.md")
    blocked(done)  # now the tasks are the first one missing
    assert "has not approved the tasks phase" in err(done)


def test_a_phase_without_a_file_is_approved_by_a_marker_with_no_hash(tmp_path):
    world = world_of(tmp_path, CHAIN)
    for pid, name in (("requirements", "01-requirements.md"), ("design", "02-design.md"), ("tasks", "03-tasks.md")):
        approve(world, pid, name)
    done = write_task_file(world, "test-results.md")
    blocked(done)
    assert "has not approved the implement phase" in err(done) and f"approve {TASK} implement" in err(done)
    approve(world, "implement", "")
    allowed(write_task_file(world, "test-results.md"))


def test_a_phase_with_no_file_needs_a_marker_whose_hash_is_null(tmp_path):
    world = world_of(tmp_path, CHAIN)
    for pid, name in (("requirements", "01-requirements.md"), ("design", "02-design.md"), ("tasks", "03-tasks.md")):
        approve(world, pid, name)
    write_marker(world, "implement", marker_body("implement", "", None, sha256="a" * 64))
    done = write_task_file(world, "test-results.md")
    blocked(done)
    assert "approval record of the implement phase cannot be used" in err(done)


# ---- the code files wait for the approvals before the first code phase ----------------------------------------------------------------------------


def test_a_code_file_is_refused_until_the_design_is_approved(tmp_path):
    world = world_of(tmp_path)
    put(world, "02-design.md")
    done = write(world, "src/util.py")
    blocked(done)
    assert "has not approved the design phase" in err(done) and PHRASE in err(done)


def test_a_code_file_is_refused_when_the_design_file_does_not_exist_yet(tmp_path):
    world = world_of(tmp_path)
    blocked(write(world, "src/util.py"))
    assert PHRASE in err(write(world, "src/util.py"))


def test_a_code_file_is_allowed_once_the_design_is_approved(tmp_path):
    world = world_of(tmp_path)
    approve(world, "design", "02-design.md")
    allowed(write(world, "src/util.py"))
    allowed(write(world, "tests/test_util.py"))
    allowed(run(world, event("Edit", file_path="src/util.py")))  # the relative spelling too


def test_an_approval_after_the_code_phase_does_not_hold_the_code_back(tmp_path):
    world = world_of(tmp_path)
    approve(world, "design", "02-design.md")  # the review comes after the code: it is not asked for yet
    allowed(write(world, "src/util.py"))


def test_every_approval_before_the_code_phase_is_needed_for_a_code_file(tmp_path):
    world = world_of(tmp_path, CHAIN)
    approve(world, "requirements", "01-requirements.md")
    approve(world, "design", "02-design.md")
    done = write(world, "src/util.py")
    blocked(done)
    assert "tasks phase is not done yet" in err(done)  # its file is not written, so there is nothing to approve yet
    put(world, "03-tasks.md")
    done = write(world, "src/util.py")
    blocked(done)
    assert "has not approved the tasks phase" in err(done)
    approve(world, "tasks", "03-tasks.md")
    allowed(write(world, "src/util.py"))  # the implement approval comes AFTER the code: it is not needed to write it


def test_a_file_that_is_not_on_the_list_is_still_refused_for_the_old_reason_first(tmp_path):
    world = world_of(tmp_path)
    blocked(write(world, "src/elsewhere.py"))
    assert "is not one of the files the approved plan" in err(write(world, "src/elsewhere.py"))


def test_the_task_folder_is_not_held_back_by_the_code_rule(tmp_path):
    world = world_of(tmp_path)
    allowed(write_task_file(world, "rules.md"))
    allowed(write_task_file(world, "01-requirements.md"))


# ---- a marker is for the content it was given for ---------------------------------------------------------------------------------------------


def test_a_changed_file_voids_its_approval(tmp_path):
    world = world_of(tmp_path)
    approve(world, "design", "02-design.md", "the design the person read\n")
    allowed(write(world, "src/util.py"))
    put(world, "02-design.md", "the design after the model changed it\n")
    done = write(world, "src/util.py")
    blocked(done)
    assert "02-design.md changed after the person approved it" in err(done) and PHRASE in err(done)


def test_a_phase_file_that_vanished_voids_its_approval(tmp_path):
    world = world_of(tmp_path)
    approve(world, "design", "02-design.md")
    os.remove(lp(world.task_dir / "02-design.md"))
    blocked(write(world, "src/util.py"))


def test_the_same_bytes_written_again_keep_the_approval(tmp_path):
    world = world_of(tmp_path)
    approve(world, "design", "02-design.md", "same\n")
    put(world, "02-design.md", "same\n")
    allowed(write(world, "src/util.py"))


def test_a_phase_file_that_is_a_folder_is_not_an_approved_file(tmp_path):
    world = world_of(tmp_path)
    approve(world, "design", "02-design.md")
    os.remove(lp(world.task_dir / "02-design.md"))
    os.makedirs(lp(world.task_dir / "02-design.md"))
    blocked(write(world, "src/util.py"))


def test_a_phase_file_too_big_to_hash_is_not_approved(tmp_path):
    world = world_of(tmp_path)
    approve(world, "design", "02-design.md")
    with open(lp(world.task_dir / "02-design.md"), "wb") as handle:
        handle.write(b"x" * 1_000_001)
    write_marker(world, "design", marker_body("design", "02-design.md", b"x" * 1_000_001))
    blocked(write(world, "src/util.py"))


# ---- a damaged marker never counts ------------------------------------------------------------------------------------------------------------


def damaged_cases() -> list[tuple[str, object]]:
    good = marker_body("design", "02-design.md", b"written\n")
    cases: list[tuple[str, object]] = [
        ("not json", b"{not json"),
        ("not utf-8", b"\xff\xfe\x00"),
        ("empty", b""),
        ("a list", "[]"),
        ("a string", '"approved"'),
        ("null", "null"),
        ("a huge nesting", "[" * 5000 + "]" * 5000),
        ("bigger than 4096 bytes", json.dumps(good) + " " * 5000),  # a valid marker with spaces after it: only the size rule can refuse it (spaces inside a string cut off a JSON that is invalid anyway)
        ("bigger than 4096 bytes, spaces in a string", json.dumps({**good, "approved_at": "2026-12-10T10:00:00Z" + " " * 5000})),
    ]
    for key in good:
        cases.append((f"{key} missing", {k: v for k, v in good.items() if k != key}))
    cases += [
        ("an extra key", {**good, "note": "x"}),
        ("another task", {**good, "task": "task-00000000"}),
        ("another phase", {**good, "phase": "review"}),
        ("another file", {**good, "file": "03-tasks.md"}),
        ("format 2", {**good, "format": 2}),
        ("format true", {**good, "format": True}),
        ("format as text", {**good, "format": "1"}),
        ("sha too short", {**good, "sha256": good["sha256"][:63]}),
        ("sha upper case", {**good, "sha256": good["sha256"].upper()}),
        ("sha with a space", {**good, "sha256": good["sha256"][:63] + " "}),
        ("sha not text", {**good, "sha256": 12345}),
        ("sha null for a phase with a file", {**good, "sha256": None}),
        ("approved_at not a time", {**good, "approved_at": "yesterday"}),
        ("approved_at with a zone", {**good, "approved_at": "2026-12-10T10:00:00+00:00"}),
        ("approved_at with a trailing line break", {**good, "approved_at": APPROVED_AT + "\n"}),
        ("approved_at not text", {**good, "approved_at": 20261210}),
        ("task not text", {**good, "task": ["task-ab12cd34"]}),
    ]
    return cases


@pytest.mark.parametrize("label,body", damaged_cases(), ids=[c[0] for c in damaged_cases()])
def test_a_damaged_marker_counts_for_nothing(tmp_path, label, body):
    world = world_of(tmp_path)
    put(world, "02-design.md", "written\n")
    write_marker(world, "design", body)
    done = write(world, "src/util.py")
    blocked(done)
    assert "approval record of the design phase cannot be used" in err(done) and PHRASE in err(done), err(done)


def test_a_marker_that_is_a_folder_counts_for_nothing(tmp_path):
    world = world_of(tmp_path)
    put(world, "02-design.md")
    os.makedirs(lp(marker_path(world, "design")))
    done = write(world, "src/util.py")
    blocked(done)
    assert "approval record of the design phase cannot be used" in err(done), err(done)  # damaged, not "has not approved yet"


def test_a_marker_that_is_a_link_counts_for_nothing(tmp_path):
    world = world_of(tmp_path)
    data = put(world, "02-design.md")
    real = world.outside / "design.json"
    real.write_text(json.dumps(marker_body("design", "02-design.md", data)), encoding="utf-8")
    os.makedirs(lp(marker_path(world, "design").parent), exist_ok=True)
    try:
        os.symlink(real, marker_path(world, "design"))
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make a symbolic link")
    done = write(world, "src/util.py")
    blocked(done)
    assert "approval record of the design phase cannot be used" in err(done), err(done)


def test_an_approvals_folder_that_is_a_link_counts_for_nothing(tmp_path):
    world = world_of(tmp_path)
    data = put(world, "02-design.md")
    elsewhere = world.outside / "approvals"
    elsewhere.mkdir()
    (elsewhere / "design.json").write_text(json.dumps(marker_body("design", "02-design.md", data)), encoding="utf-8")
    link_folder(world.task_dir / "approvals", elsewhere)  # a symbolic link, or on Windows a junction
    done = write(world, "src/util.py")
    blocked(done)
    assert "approval record of the design phase cannot be used" in err(done), err(done)


# ---- the person's words are the only way in ---------------------------------------------------------------------------------------------------


def test_claude_cannot_write_a_marker_with_its_file_tools(tmp_path):
    world = world_of(tmp_path)
    put(world, "02-design.md")
    for tool, key in (("Write", "file_path"), ("Edit", "file_path"), ("NotebookEdit", "notebook_path")):
        done = run(world, event(tool, **{key: str(marker_path(world, "design"))}))
        blocked(done)
        assert "is not a file the task folder" in err(done), (tool, err(done))
    assert not marker_path(world, "design").exists()  # the guard only judges; it never writes


def test_the_refusal_for_a_marker_uses_only_plain_words(tmp_path):
    world = world_of(tmp_path)
    done = run(world, event("Write", file_path=str(world.task_dir / "approvals" / "design.json")))
    blocked(done)
    assert err(done).isascii() and err(done).count("\n") == 1


# ---- messages ----------------------------------------------------------------------------------------------------------------------------------


def test_the_refusal_is_one_line_of_plain_ascii(tmp_path):
    world = world_of(tmp_path)
    put(world, "02-design.md")
    done = write(world, "src/util.py")
    blocked(done)
    assert err(done).isascii() and err(done).count("\n") == 1 and len(err(done)) < 400, err(done)


def test_where_no_task_is_active_nothing_is_asked(tmp_path):
    world = world_of(tmp_path, engaged=False)
    allowed(write(world, "src/util.py"))
    allowed(write(world, "src/not_listed.py"))


# ---- format 2 is read strictly ----------------------------------------------------------------------------------------------------------------


def blocked_by_policy(world: World, why: str | None = None) -> None:
    done = write(world, "src/util.py")
    blocked(done)
    assert "cannot be used" in err(done), err(done)
    if why:
        assert why in err(done), err(done)


BAD_POLICIES = [
    ("no phases key", lambda: json.dumps({"format": 2, "task": TASK, "allowed": ALLOWED}), "does not have the keys"),
    ("phase_files kept next to phases", lambda: policy2(phase_files=["01-requirements.md"]), "does not have the keys"),
    ("an extra key", lambda: policy2(note="x"), "does not have the keys"),
    ("phases not a list", lambda: json.dumps({"format": 2, "task": TASK, "allowed": ALLOWED, "phases": {"id": "design"}}), "list of phases"),
    ("phases too many", lambda: policy2(phases=[phase(f"p{chr(97 + i % 26)}{chr(97 + i // 26)}", "") for i in range(21)]), "too long"),
    ("a phase that is not an object", lambda: policy2(phases=["design"]), "phase"),
    ("a phase with a missing key", lambda: policy2(phases=[{"id": "design", "file": "02-design.md", "approval": True}]), "phase"),
    ("a phase with an extra key", lambda: policy2(phases=[{**phase("design", "02-design.md"), "x": 1}]), "phase"),
    ("an id with capitals", lambda: policy2(phases=[phase("Design", "02-design.md")]), "phase"),
    ("an id with a dash", lambda: policy2(phases=[phase("de-sign", "02-design.md")]), "phase"),
    ("an id too long", lambda: policy2(phases=[phase("d" * 21, "02-design.md")]), "phase"),
    ("an empty id", lambda: policy2(phases=[phase("", "02-design.md")]), "phase"),
    ("an id with a trailing line break", lambda: policy2(phases=[phase("design\n", "02-design.md")]), "phase"),
    ("a duplicate id", lambda: policy2(phases=[phase("design", "02-design.md"), phase("design", "03-tasks.md")]), "phase"),
    ("a duplicate file", lambda: policy2(phases=[phase("design", "02-design.md"), phase("tasks", "02-design.md")]), "phase"),
    ("a file that is not a .md name", lambda: policy2(phases=[phase("design", "02-design.txt")]), "phase"),
    ("a file with a path in it", lambda: policy2(phases=[phase("design", "sub/02-design.md")]), "phase"),
    ("a file that is a set-up file", lambda: policy2(phases=[phase("design", "rules.md")]), "phase"),
    ("a file that is the plan", lambda: policy2(phases=[phase("design", "00-plan.md")]), "phase"),
    ("a file with a trailing line break", lambda: policy2(phases=[phase("design", "02-design.md\n")]), "phase"),
    ("a file that is not text", lambda: policy2(phases=[{**phase("design", "02-design.md"), "file": 5}]), "phase"),
    ("approval as text", lambda: policy2(phases=[{**phase("design", "02-design.md"), "approval": "yes"}]), "phase"),
    ("approval as a number", lambda: policy2(phases=[{**phase("design", "02-design.md"), "approval": 1}]), "phase"),
    ("code as a number", lambda: policy2(phases=[{**phase("implement", ""), "code": 1}]), "phase"),
    ("format 3", lambda: json.dumps({"format": 3, "task": TASK, "allowed": ALLOWED, "phases": TIER2}), "format"),
    ("format as text", lambda: json.dumps({"format": "2", "task": TASK, "allowed": ALLOWED, "phases": TIER2}), "format"),
    ("another task", lambda: policy2(task="task-00000000"), "another task"),
]


@pytest.mark.parametrize("label,make_policy,why", BAD_POLICIES, ids=[c[0] for c in BAD_POLICIES])
def test_a_format_2_policy_that_is_not_exactly_right_stops_every_file_change(tmp_path, label, make_policy, why):
    world = make_world(tmp_path, policy=make_policy())
    blocked_by_policy(world, why)


def test_a_phase_with_a_file_that_does_not_need_approval_may_carry_code_false_and_approval_false(tmp_path):
    world = world_of(tmp_path, [phase("requirements", "01-requirements.md")])
    allowed(write(world, "src/util.py"))


def test_the_first_code_phase_decides_which_approvals_come_before_code(tmp_path):
    phases = [
        phase("design", "02-design.md", approval=True),
        phase("fix", "", code=True),
        phase("implement", "", code=True),
        phase("review", "review.md", approval=True),
    ]
    world = world_of(tmp_path, phases)
    blocked(write(world, "src/util.py"))
    approve(world, "design", "02-design.md")
    allowed(write(world, "src/util.py"))  # the review comes after both code phases


def test_a_policy_with_no_code_phase_waits_for_every_approval_before_an_allowed_file_changes(tmp_path):
    """The suite builder always makes a code phase, so this is a policy somebody edited or a future one: a guard that cannot tell where the code starts must not wave the changes through."""
    world = world_of(tmp_path, [phase("design", "02-design.md", approval=True), phase("report", "report.md", approval=True)])
    blocked(write(world, "src/util.py"))
    approve(world, "design", "02-design.md")
    done = write(world, "src/util.py")
    blocked(done)
    assert f"approve {TASK} report" in err(done)  # the one approval still missing
    approve(world, "report", "report.md")
    allowed(write(world, "src/util.py"))


def test_a_policy_with_no_code_phase_and_no_approval_still_changes_nothing_about_allowed_files(tmp_path):
    world = world_of(tmp_path, [phase("design", "02-design.md"), phase("report", "report.md")])
    allowed(write(world, "src/util.py"))


# ---- a marker cannot be made with the file tools, not even before the task folder exists --------------------------------------------------------
# An independent review found that the guard does nothing while `.skillforge/tasks/<task>/` is missing, so Write of `approvals/design.json` (with the SHA-256 of "abc", a published test
# value, for a design file holding "abc") created the folder AND a marker that the person never typed; every later step then went through.

SPELLINGS = [
    ".skillforge/tasks/{t}/approvals/design.json",
    ".SKILLFORGE/TASKS/{t}/APPROVALS/design.json",  # a Windows folder does not care about case
    ".skillforge/tasks/{t}/Approvals/design.json",
    ".skillforge/tasks/{t}/approvals/anything-at-all",
    ".skillforge/tasks/{t}/approvals/.design.tmp",  # the recorder's own temporary name
    ".skillforge/tasks/{t}/approvals/sub/deep.json",
    ".skillforge/tasks/{t}/approvals",
    ".skillforge/./tasks/{t}/approvals/design.json",
    ".skillforge/tasks/{t}/x/../approvals/design.json",
    "src/../.skillforge/tasks/{t}/approvals/design.json",
]


@pytest.mark.parametrize("tool", ["Write", "Edit"])
@pytest.mark.parametrize("spelling", SPELLINGS, ids=[f"{n:02d}" for n in range(len(SPELLINGS))])
def test_a_marker_cannot_be_made_with_the_file_tools_before_the_task_folder_exists(tmp_path, spelling, tool):
    world = make_world(tmp_path, engaged=False, policy=policy2())
    done = run(world, event(tool, file_path=str(world.project / spelling.format(t=TASK))))
    blocked(done)
    text = err(done)
    assert "approvals" in text and "recorder" in text and "person" in text, text
    assert not (world.project / ".skillforge").exists(), "nothing was created"


def test_a_relative_path_to_the_approvals_folder_is_refused_before_the_task_folder_exists_too(tmp_path):
    world = make_world(tmp_path, engaged=False, policy=policy2())
    blocked(run(world, event("Write", cwd=str(world.project), file_path=f".skillforge/tasks/{TASK}/approvals/design.json")))
    sub = world.project / "src"
    sub.mkdir(exist_ok=True)
    blocked(run(world, event("Write", cwd=str(sub), file_path=f"../.skillforge/tasks/{TASK}/approvals/design.json")))


def test_where_no_task_is_active_everything_else_is_still_let_through_and_so_is_another_tasks_folder(tmp_path):
    """Only the one thing that would forge an approval is refused; the guard does not start acting everywhere."""
    world = make_world(tmp_path, engaged=False, policy=policy2())
    allowed(write(world, "src/util.py"))
    allowed(write(world, f".skillforge/tasks/{TASK}/01-requirements.md"))
    allowed(write(world, f".skillforge/tasks/{TASK}/notes.md"))
    allowed(write(world, ".skillforge/tasks/task-00000000/approvals/design.json"))  # another task's: another suite's guard decides
    allowed(write(world, f".skillforge/approvals/{TASK}.json"))


def test_a_link_that_leads_to_the_approvals_folder_does_not_hide_it_where_no_task_is_active(tmp_path):
    world = make_world(tmp_path, engaged=False, policy=policy2())
    tasks = world.project / ".skillforge" / "tasks"
    tasks.mkdir(parents=True)
    link_folder(world.project / "t", tasks)  # a symbolic link, or on Windows a junction: the same folder under another name
    blocked(write(world, f"t/{TASK}/approvals/design.json"))


def test_the_whole_forgery_of_the_review_stops_at_its_first_step(tmp_path):
    """The marker first (made with a hash anybody can compute), then the design with the text it fingerprints, then the work: the first step is now refused, so no later step has a marker."""
    world = make_world(tmp_path, engaged=False, policy=policy2())
    forged = marker_body("design", "02-design.md", b"abc")
    assert forged["sha256"] == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    blocked(run(world, event("Write", file_path=str(world.project / f".skillforge/tasks/{TASK}/approvals/design.json"), content=json.dumps(forged))))
    allowed(write(world, f".skillforge/tasks/{TASK}/02-design.md"))  # no task is active yet: nothing is guarded, as before
    os.makedirs(lp(world.task_dir), exist_ok=True)  # the design file made the folder, so the task is active now
    put(world, "02-design.md", "abc")
    blocked(write(world, "src/util.py"))  # and without a marker the code still waits for the person


# ---- the refusal does not send the agent to read a file that is not there ---------------------------------------------------------------------------


def test_a_refusal_for_an_approved_file_that_is_not_written_yet_says_to_write_it_first(tmp_path):
    world = world_of(tmp_path)
    done = write(world, "src/util.py")
    blocked(done)
    text = err(done)
    assert "02-design.md does not exist" in text and "Write it first" in text and PHRASE in text and "read 02-design.md" not in text, text
    put(world, "02-design.md")
    done = write(world, "src/util.py")
    blocked(done)
    assert "read 02-design.md" in err(done) and PHRASE in err(done) and "does not exist" not in err(done)


def test_a_refusal_for_a_phase_with_no_file_still_just_asks_for_the_words(tmp_path):
    world = world_of(tmp_path, CHAIN)
    for done in CHAIN[:3]:
        approve(world, done["id"], done["file"])
    done = write_task_file(world, "test-results.md")
    blocked(done)
    text = err(done)
    assert f"approve {TASK} implement" in text and "does not exist" not in text and "Write it first" not in text, text


def test_a_guard_that_cannot_find_the_project_says_it_blocked_the_call(tmp_path):
    """The words that explain it are shared with the recorder (which blocks nothing), so the guard adds the sentence about blocking itself."""
    world = world_of(tmp_path)
    done = run(world, event("Write", file_path=str(world.project / "src/util.py")), project_env=False)
    blocked(done)
    assert "cannot tell which project folder" in err(done) and err(done).rstrip().endswith("It blocked this to be safe."), err(done)
