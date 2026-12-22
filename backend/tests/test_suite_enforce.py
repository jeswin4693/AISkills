"""Slice AQ (Task Conductor step C3): a suite that carries the enforcement hook. Offline, no model: made by code from the approved plan and fixed tables, the same bytes every time.

The suite is still made WITHOUT the hook unless it is asked for (the person is asked first: nothing runs on their machine unless they choose it). With it, the suite adds a hooks file, the
catalogue's guard and a policy (data) holding the allowed files and the phase files; the builder RUNS the guard's own judging code on the policy it just made, and shows that as a check.

Plan text stays out of everything that runs or instructs: the allowed files are in the policy as DATA, never in the script, the hooks file or a skill."""

from __future__ import annotations

import importlib.util
import json
from dataclasses import replace

import pytest
from test_suite import KINDS, MARK, NAME, SKILLS, approval_of, plan_for, planted, root, text  # noqa: F401  (root is a pytest fixture)

from skillforge.conductor.approval import Answers, render_approved
from skillforge.conductor.models import Reach
from skillforge.conductor.suite import Suite, SuiteError, allowed_files, build_suite, check_suite, describe, suite_zip
from skillforge.hookcatalog.catalogue import SCRIPTS, get_entry, hook_group, script_bytes
from skillforge.results import FAILED, NOT_RUN, PASSED

ENTRY = get_entry("enforce-task-files")
POLICY = f"skills/{NAME}/files/task-policy.json"
HOOKS = "hooks/hooks.json"
SCRIPT = "hooks/enforce-task-files.py"
PROOF = "the guard accepts the files the plan allows and refuses the other files it was tried on, on the policy just made"  # (named for what it does: two samples are tried for the refusals)
GUARD_NOT_RUN = "Claude Code ran the guard"


def hooked(plan) -> Suite:
    approval = approval_of(plan)
    return build_suite(plan, render_approved(plan, Answers({}, {}), approval), approval, hooks=True)


def plain(plan) -> Suite:
    approval = approval_of(plan)
    return build_suite(plan, render_approved(plan, Answers({}, {}), approval), approval)


def policy_of(suite: Suite) -> dict:
    return json.loads(text(suite, POLICY))


def edited(suite: Suite, path: str, data: bytes | None) -> Suite:
    files = dict(suite.files)
    if data is None:
        files.pop(path)
    else:
        files[path] = data
    return replace(suite, files=files)


def guard_module():
    spec = importlib.util.spec_from_file_location("guard_under_test", SCRIPTS / ENTRY.script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---- without the option nothing changes for the person ---------------------------------------------------------------------------------


def test_without_the_option_there_is_no_hook_no_policy_and_the_suite_says_nothing_in_it_is_enforced(root):
    suite = plain(plan_for(root, 2))
    assert suite.hooks is False
    assert not [p for p in suite.files if p.startswith("hooks/")] and POLICY not in suite.files
    entry = text(suite, f"skills/{NAME}/SKILL.md")
    assert "nothing in this suite enforces a rule" in entry and "Nothing in it enforces anything" in text(suite, "README.md")
    assert json.loads(text(suite, f"skills/{NAME}/files/suite.json"))["enforcement"] == {"hooks": []}


# ---- with the option the suite carries the guard ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", [0, 1])  # a tier with phases to approve (2, 3) also carries the recorder and a format 2 policy: tests/test_suite_approvals.py
def test_with_the_option_the_suite_carries_the_guard_its_hooks_file_and_its_policy(root, tier):
    plan = plan_for(root, tier)
    suite = hooked(plan)
    assert suite.hooks is True
    assert sorted(p for p in suite.files if p.startswith("hooks/")) == [SCRIPT, HOOKS]  # sorted by name: "enforce-..." comes before "hooks.json"
    assert suite.files[SCRIPT] == script_bytes(ENTRY)  # the catalogue's script, byte for byte
    assert json.loads(text(suite, HOOKS)) == {"hooks": {"PreToolUse": [hook_group(ENTRY, {"task": [NAME]})]}}
    allowed, _ = allowed_files(plan)
    assert policy_of(suite) == {"format": 1, "task": NAME, "allowed": allowed, "phase_files": [p["file"] for p in suite.phases if p["file"]]}
    meta = json.loads(text(suite, f"skills/{NAME}/files/suite.json"))
    assert meta["enforcement"] == {"hooks": ["enforce-task-files"]} and meta["format"] == 2
    assert {SCRIPT, HOOKS, POLICY} <= set(meta["files"])  # a later step can tell this suite from the one it was made from


def phase_files_of(suite: Suite) -> list[str]:
    """The phase files a policy names, in order, whichever format it is (format 1 lists them; format 2 lists the phases and the files are the non-empty ones)."""
    policy = policy_of(suite)
    return policy["phase_files"] if policy["format"] == 1 else [p["file"] for p in policy["phases"] if p["file"]]


def test_the_phase_files_in_the_policy_are_those_each_phase_writes_in_the_order_they_run(root):
    assert phase_files_of(hooked(plan_for(root, 0))) == ["verify.md", "report.md"]
    assert phase_files_of(hooked(plan_for(root, 2))) == ["01-requirements.md", "02-design.md", "03-tasks.md", "test-results.md", "review.md", "report.md"]
    assert phase_files_of(hooked(plan_for(root, 3)))[:5] == ["01-requirements.md", "02-design.md", "02a-risk.md", "02b-decision.md", "03-tasks.md"]


def test_the_policy_is_exactly_what_the_guard_itself_reads(root, tmp_path):
    guard = guard_module()
    for tier in (0, 1, 2, 3):
        suite = hooked(plan_for(root, tier))
        folder = tmp_path / "plugin"
        (folder / "skills" / NAME / "files").mkdir(parents=True, exist_ok=True)
        (folder / "skills" / NAME / "files" / "task-policy.json").write_bytes(suite.files[POLICY])
        policy, why = guard.load_policy(str(folder), NAME)
        assert why == "" and policy["allowed"] == policy_of(suite)["allowed"]


def test_the_same_approved_plan_makes_the_same_bytes_with_the_hook_too(root):
    plan = plan_for(root, 2)
    assert hooked(plan).files == hooked(plan).files and suite_zip(hooked(plan)) == suite_zip(hooked(plan))
    assert hooked(plan).files != plain(plan).files


def test_the_hooks_do_not_change_what_the_phase_skills_are_about(root):
    plan = plan_for(root, 2)
    assert [p["id"] for p in hooked(plan).phases] == SKILLS[2] == [p["id"] for p in plain(plan).phases]


# ---- not one word of the plan reaches anything that runs or instructs ------------------------------------------------------------------------


def test_the_plans_words_and_file_names_are_in_the_data_files_only(repo):
    plan = planted(repo)
    suite = hooked(plan)
    data = {f"skills/{NAME}/files/00-plan.md", f"skills/{NAME}/files/rules.md", f"skills/{NAME}/files/token-plan.json", POLICY, f"skills/{NAME}/files/suggested-permissions.json"}
    assert MARK in text(suite, POLICY)  # a repository file with a plain name IS in the policy: it is data the guard reads
    for path, content in suite.files.items():
        if path not in data:
            assert MARK not in content.decode("utf-8"), f"{path} carries the person's, the model's or the repository's words"


def test_a_file_whose_name_is_not_plain_is_left_out_of_the_policy_and_counted(root):
    unsafe = ["a`b.py", "x\ny.py", "../etc/passwd", "/abs.py", "C:\\x.py", " lead.py", "trailing.py\n", "dir/trailing.py\n", "ok/file-1.py"]
    plan = plan_for(root, 2).model_copy(update={"reach": [Reach(target="t", files_reached=unsafe, tests_tied=[], risk="low", possible=0)], "mentions": []})
    suite = hooked(plan)
    assert policy_of(suite)["allowed"] == ["ok/file-1.py"] and suite.left_out == 8
    assert "left out" in text(suite, f"skills/{NAME}/files/rules.md")


def test_a_plan_that_names_no_file_makes_a_guard_that_lets_only_the_task_folder_change(root):
    plan = plan_for(root, 2).model_copy(update={"reach": [], "mentions": [], "token_plan": plan_for(root, 2).token_plan.model_copy(update={"create": []})})
    suite = hooked(plan)
    assert policy_of(suite)["allowed"] == []
    assert PASSED in [c.status for c in check_suite(suite) if c.name == PROOF]
    assert "ask the person which files may change" in text(suite, f"skills/{NAME}/files/rules.md")


def test_more_files_than_the_guard_can_hold_are_refused_in_words_never_cut_short(root):
    many = [f"src/f{i}.py" for i in range(5001)]
    plan = plan_for(root, 2).model_copy(update={"reach": [Reach(target="t", files_reached=many, tests_tied=[], risk="low", possible=0)]})
    with pytest.raises(SuiteError, match="5,000"):
        hooked(plan)
    assert plain(plan).hooks is False  # without the hook the same plan still makes a suite


# ---- what the suite says about itself ------------------------------------------------------------------------------------------------------


def test_with_the_hook_the_words_say_what_is_enforced_and_what_is_not(root):
    suite = hooked(plan_for(root, 2))
    entry, readme, rules = text(suite, f"skills/{NAME}/SKILL.md"), text(suite, "README.md"), text(suite, f"skills/{NAME}/files/rules.md")
    assert "Nothing in it enforces anything" not in readme and "nothing in this suite enforces a rule" not in entry
    for words in (entry, readme):
        assert "file tools" in words and "shell" in words  # what it covers, and what it does not see
    assert "python" in readme and "PATH" in readme and "every project" in readme and "claude plugin disable" in readme
    assert "ask the person" in entry.lower() and "not look for another way" in entry
    assert "enforces only" in rules and "None of the rules below" in rules
    for path in (p for p in suite.files if p.endswith("/SKILL.md")):
        body = text(suite, path)
        assert "safe" not in body.lower().replace("be safe", "").replace("unsafe", "")
        assert "guidance" in body or "hook" in body


def test_the_entry_skill_says_that_making_the_task_folder_switches_the_hook_on(root):
    entry = text(hooked(plan_for(root, 2)), f"skills/{NAME}/SKILL.md")
    assert f".skillforge/tasks/{NAME}/" in entry and "switches the hook on" in entry


def test_each_phase_skill_is_still_a_short_fixed_text_with_the_hook(root):
    suite = hooked(plan_for(root, 2))
    for phase in suite.phases:
        body = text(suite, f"skills/{phase['skill']}/SKILL.md")
        assert len(body) < 2600 and "the hook in this suite" in body and "keep the rules yourself" in body


# ---- the checks ---------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", [0, 1, 2, 3])
def test_the_suite_with_the_hook_passes_every_check_that_ran_and_lists_what_did_not(root, tier):
    checks = check_suite(hooked(plan_for(root, tier)))
    assert [c for c in checks if c.status == FAILED] == [], [(c.name, c.detail) for c in checks if c.status == FAILED]
    by_name = {c.name: c for c in checks}
    assert by_name[PROOF].status == PASSED
    hooks_row = next(c for c in checks if c.name.startswith("hooks/hooks.json"))
    assert hooks_row.status == PASSED and "enforce-task-files" in hooks_row.detail  # the plugin check describes it as the catalogue's hook, unchanged
    assert by_name[GUARD_NOT_RUN].status == NOT_RUN and by_name["Claude Code loaded the plugin"].status == NOT_RUN


def test_without_the_hook_there_is_no_proof_row_and_no_guard_row(root):
    names = [c.name for c in check_suite(plain(plan_for(root, 2)))]
    assert PROOF not in names and GUARD_NOT_RUN not in names and not any(n.startswith("hooks/hooks.json") for n in names)


def failed_proof(suite: Suite) -> str:
    rows = [c for c in check_suite(suite) if c.name == PROOF]
    assert len(rows) == 1 and rows[0].status == FAILED, [(c.name, c.status) for c in check_suite(suite)]
    return rows[0].detail


def test_a_policy_that_lists_fewer_files_than_the_rules_show_fails_the_proof(root):
    suite = hooked(plan_for(root, 2))
    policy = policy_of(suite)
    policy["allowed"] = policy["allowed"][1:]
    assert "rules.md" in failed_proof(edited(suite, POLICY, json.dumps(policy).encode()))


def test_a_policy_that_lists_more_files_than_the_rules_show_fails_the_proof(root):
    suite = hooked(plan_for(root, 2))
    policy = policy_of(suite)
    policy["allowed"] = [*policy["allowed"], "src/sneaky.py"]
    assert "src/sneaky.py" in failed_proof(edited(suite, POLICY, json.dumps(policy).encode()))


@pytest.mark.parametrize("data", [b"not json", b"[]", b'{"format": 1}', b""])
def test_a_policy_the_guard_would_refuse_fails_the_proof(root, data):
    assert "policy" in failed_proof(edited(hooked(plan_for(root, 2)), POLICY, data))


def test_a_policy_for_another_task_fails_the_proof(root):
    suite = hooked(plan_for(root, 2))
    assert failed_proof(edited(suite, POLICY, json.dumps({**policy_of(suite), "task": "task-ef56ab78"}).encode()))


def test_a_script_that_is_not_the_catalogues_is_not_run_and_fails_the_proof(root):
    suite = hooked(plan_for(root, 2))
    detail = failed_proof(edited(suite, SCRIPT, b"import sys\nsys.exit(0)\n"))
    assert "catalogue" in detail and "not run" in detail


def test_a_suite_with_a_policy_but_no_hooks_file_fails_the_proof(root):
    assert "hooks.json" in failed_proof(edited(hooked(plan_for(root, 2)), HOOKS, None))


@pytest.mark.parametrize("change", ["another matcher", "another task", "no onFailure", "another command"])
def test_a_hooks_file_that_is_not_exactly_what_the_catalogue_writes_fails_the_proof(root, change):
    """The plugin check only WARNS about a changed hooks file; the proof is what stops the zip. (A deliberate break that removed the comparison survived the missing-file test above.)"""
    suite = hooked(plan_for(root, 2))
    data = json.loads(text(suite, HOOKS))
    group = data["hooks"]["PreToolUse"][0]
    if change == "another matcher":
        group["matcher"] = "Write"
    elif change == "another task":
        group["hooks"][0]["args"][-1] = "task-ef56ab78"
    elif change == "no onFailure":
        del group["hooks"][0]["onFailure"]
    else:
        group["hooks"][0]["command"] = "python3"
    assert "is not the file the catalogue writes" in failed_proof(edited(suite, HOOKS, json.dumps(data).encode()))


def test_a_suite_that_says_it_has_the_hook_but_has_no_policy_fails_the_proof(root):
    assert "policy" in failed_proof(edited(hooked(plan_for(root, 2)), POLICY, None))


class FaultyGuard:
    """The real guard with ONE answer made wrong, standing in for a bug in its path rules: the proof must notice, or it proves nothing."""

    def __init__(self, real, judge):
        self._real, self.judge = real, judge

    def __getattr__(self, name):
        return getattr(self._real, name)


def with_faulty_guard(monkeypatch, wrong):
    """`wrong(real_judge, event, env, root, task)` returns the faulty answer, or None to give the real one."""
    from skillforge.conductor import enforce

    real = enforce._guard()

    def judge(event, env, root, task, policy=None):
        answer = wrong(event, env)
        return real.judge(event, env, root, task, policy=policy) if answer is None else answer

    faulty = FaultyGuard(real, judge)
    monkeypatch.setattr(enforce, "_guard", lambda: faulty)
    return faulty


def path_of(event) -> str:
    return event["tool_input"]["file_path"].replace("\\", "/")


@pytest.mark.parametrize("fault,expected", [
    (lambda e, env: "", "not on the list"),  # a guard that lets everything through
    (lambda e, env: "blocked", "refuses files the plan allows"),  # a guard that blocks everything, so the person could change nothing
    (lambda e, env: "" if path_of(e).endswith("/02-design.md") else None, "before the earlier phase files exist"),  # no order
    (lambda e, env: "blocked" if path_of(e).endswith("/rules.md") else None, "set-up file"),
    (lambda e, env: "" if path_of(e).endswith("/notes.md") else None, "another file be written in the task folder"),
    (lambda e, env: "blocked" if not __import__("os").path.isdir(__import__("os").path.join(env["CLAUDE_PROJECT_DIR"], ".skillforge", "tasks", NAME)) else None, "no task is active"),  # acts where it should not
])
def test_the_proof_notices_a_guard_that_answers_wrongly(root, monkeypatch, fault, expected):
    suite = hooked(plan_for(root, 2))
    with_faulty_guard(monkeypatch, fault)
    detail = failed_proof(suite)
    assert expected in detail


def test_the_proof_runs_in_a_folder_of_its_own_and_leaves_nothing_behind(root, tmp_path, monkeypatch):
    import tempfile
    from pathlib import Path

    # The machine's temp folder is shared with every other test worker running the guard's proof at the same moment (a `-n 6` run): look only at a temp folder of this test's own.
    private = tmp_path / "private-temp"
    private.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(private))
    before = {p.name for p in Path(tempfile.gettempdir()).glob("skillforge-guard-*")}
    suite = hooked(plan_for(root, 2))
    assert [c.status for c in check_suite(suite) if c.name == PROOF] == [PASSED]
    assert {p.name for p in Path(tempfile.gettempdir()).glob("skillforge-guard-*")} == before
    assert not list(root.rglob("task-policy.json")) and not (root / ".skillforge").exists()  # nothing was written in the repository the plan was made for


# ---- what the independent review found (each failed before its fix) -----------------------------------------------------------------------------


def many_files(root, count: int):
    return plan_for(root, 2).model_copy(update={"reach": [Reach(target="t", files_reached=[f"src/f{i}.py" for i in range(count)], tests_tied=[], risk="low", possible=0)]})


def test_the_proof_reads_and_checks_the_policy_once_however_many_files_it_lists(root, monkeypatch):
    """It asked the guard about every file, and the guard re-read and re-checked the whole policy each time: n x n, 52 seconds for 4,900 files, on every preview and every download."""
    from skillforge.conductor import enforce

    suite = hooked(many_files(root, 300))
    real = enforce._guard()
    loads = []
    original = real.load_policy
    monkeypatch.setattr(real, "load_policy", lambda *args, **kwargs: loads.append(1) or original(*args, **kwargs))
    assert [c.status for c in check_suite(suite) if c.name == PROOF] == [PASSED]
    assert len(loads) == 1


def test_the_proof_reads_the_approval_records_the_same_number_of_times_however_many_files_it_lists(root, monkeypatch):
    """It asked the approval rules about EVERY listed file, and they read each marker and hashed the approved file every time: 11 seconds for 2,000 files, ten for 5,000. This used to be a stopwatch
    ("under 8 seconds"), which failed on a busy computer (8.2 s and 10.8 s where the same proof takes 1.2 s alone) although nothing was wrong with the code. It counts the reads instead: the number
    does not depend on how fast the computer is, and a proof that goes back to one read per file changes it from a few dozen to thousands."""
    from skillforge.conductor import enforce

    guard = enforce._guard()

    def reads_for(count: int) -> int:
        seen = []
        real_marker, real_hash = guard.marker_state, guard.sha256_of
        monkeypatch.setattr(guard, "marker_state", lambda *args, **kwargs: seen.append("marker") or real_marker(*args, **kwargs))
        monkeypatch.setattr(guard, "sha256_of", lambda *args, **kwargs: seen.append("hash") or real_hash(*args, **kwargs))
        assert [c.status for c in check_suite(hooked(many_files(root, count))) if c.name == PROOF] == [PASSED]
        monkeypatch.setattr(guard, "marker_state", real_marker)
        monkeypatch.setattr(guard, "sha256_of", real_hash)
        return len(seen)

    few, many = reads_for(20), reads_for(300)
    assert few > 0  # the counter sees the work at all: a rename of either function would otherwise make this test count nothing
    assert many == few  # a policy of 300 files costs the approval rules no more than a policy of 20


@pytest.mark.parametrize("change", ["none", "other name", "reversed", "first only"])
def test_the_proof_fails_when_the_policys_phase_files_are_not_the_ones_the_suite_runs(root, change):
    """The proof took the phase list from the policy it was proving, so a policy that blocked every phase file passed. (A format 1 policy, tier 1: the same for a format 2 policy is in test_suite_approvals.py.)"""
    suite = hooked(plan_for(root, 1))
    policy = policy_of(suite)
    real = policy["phase_files"]
    policy["phase_files"] = {"none": [], "other name": ["zzz.md"], "reversed": real[::-1], "first only": real[:1]}[change]
    assert "phase files" in failed_proof(edited(suite, POLICY, json.dumps(policy).encode()))


def test_the_proof_fails_when_the_guards_set_up_files_are_not_the_ones_the_entry_skill_copies(root, monkeypatch):
    suite = hooked(plan_for(root, 2))
    faulty = with_faulty_guard(monkeypatch, lambda e, env: None)
    faulty.SETUP_FILES = ("00-plan.md", "rules.md")  # one short: the entry skill copies three
    assert "set-up files" in failed_proof(suite)


def test_the_proof_tries_every_allowed_file_by_its_relative_name_too(root, monkeypatch):
    """The docs said every allowed file was accepted "absolute and relative"; only the first was tried relative."""
    suite = hooked(many_files(root, 5))
    first = policy_of(suite)["allowed"][0]
    assert len(policy_of(suite)["allowed"]) >= 3
    with_faulty_guard(monkeypatch, lambda e, env: "blocked" if not __import__("os").path.isabs(e["tool_input"]["file_path"]) and e["tool_input"]["file_path"] != first else None)
    assert "relative name" in failed_proof(suite)


def test_a_proof_that_cannot_run_is_a_failed_check_in_words_never_a_crash(root, monkeypatch):
    """With no usable temporary folder `check_suite` raised and both routes answered 500; a check that did not run is never passed, and here the suite is not handed over."""
    from skillforge.conductor import enforce

    suite = hooked(plan_for(root, 2))

    def no_room(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(enforce.tempfile, "TemporaryDirectory", no_room)
    detail = failed_proof(suite)
    assert "could not be run" in detail and "not handed over" in detail


def test_a_name_that_ends_in_a_dot_is_not_plain_so_the_suite_with_the_hook_still_downloads(root):
    """`docs/v1.` was a plain name, Windows drops its dot, so the guard refused the very file the policy listed and the proof failed: the hooked zip was refused with a 400."""
    plan = plan_for(root, 2).model_copy(update={"reach": [Reach(target="t", files_reached=["docs/v1.", "src/a./b.py", "...", "ok.py"], tests_tied=[], risk="low", possible=0)], "mentions": []})
    allowed, left_out = allowed_files(plan)
    assert allowed == ["ok.py"] and left_out == 3
    assert [c for c in check_suite(hooked(plan)) if c.status == FAILED] == []


def test_the_guard_and_the_script_that_prints_names_agree_on_what_a_plain_name_is():
    from skillforge.conductor.suite_assets import token_plan

    guard = guard_module()
    corpus = [
        "a.py", "src/util.py", ".gitignore", "a-b/c_d/e@f+g.py", "docs/v1.", "src/a./b.py", "...", "..", ".", "a/./b", "a/../b", "x.", "a/", "/a", "a//b", "a b", "a\nb", "a\n", "é.py",
        "C:\\x", "a:b", "a*b", "-x", "x-", "a.b.c", ".hidden/.x", "dir./x", "a./", "", "x" * 150,
    ]
    for name in corpus:
        assert (guard.PLAIN_PATH.fullmatch(name) is not None) == token_plan.plain_name(name), repr(name)


# ---- the words, after the review -------------------------------------------------------------------------------------------------------------


def test_the_readme_with_the_hook_says_the_list_is_longer_than_the_approved_plan_shows_and_to_read_it_first(root):
    """"What the person read at approval is what is enforced" was false: the approved plan's text names the code and the files it creates, not the files it reaches by a proven link."""
    readme = text(hooked(plan_for(root, 2)), "README.md")
    assert "reaches by a proven link" in readme and "rules.md" in readme and "before you load" in readme


def test_the_readme_with_the_hook_names_the_claude_code_version_its_fail_closed_needs(root):
    """Before Claude Code 2.1.295 a hook that cannot start lets the change through without a word."""
    readme = text(hooked(plan_for(root, 2)), "README.md")
    assert "2.1.295" in readme and "lets the change through" in readme


def test_the_readme_with_the_hook_does_not_offer_to_copy_only_the_skills_and_without_it_still_does(root):
    """Copied alone, the skills would speak of a hook that is not there."""
    hooked_readme, plain_readme = text(hooked(plan_for(root, 2)), "README.md"), text(plain(plan_for(root, 2)), "README.md")
    assert "copy the folders under" not in hooked_readme and "Do not copy only the skills" in hooked_readme
    assert "copy the folders under" in plain_readme


def test_the_hook_text_says_to_open_claude_code_in_the_folder_the_plan_was_made_for_and_to_delete_the_task_folder_when_done(root):
    suite = hooked(plan_for(root, 2))
    readme, entry = text(suite, "README.md"), text(suite, f"skills/{NAME}/SKILL.md")
    assert "folder the plan was made for" in readme and "folder Claude Code was opened in" in entry
    assert "task is finished" in readme and "delete" in readme.lower()


def test_a_hooks_file_whose_task_policy_the_plugin_does_not_carry_is_not_described(root):
    """An imported suite could name a task whose policy is not in it: without the policy the guard stops every file change while that task folder exists."""
    from skillforge.validate.static import validate_files

    suite = hooked(plan_for(root, 2))
    row = lambda files: next(c for c in validate_files(files, folder=suite.name, kind="plugin") if c.name.startswith("hooks/hooks.json"))  # noqa: E731
    assert row(suite.files).status == PASSED
    without = {p: d for p, d in suite.files.items() if p != POLICY}
    assert row(without).status == "warning" and "policy" in row(without).detail
    other = json.loads(text(suite, HOOKS))
    other["hooks"]["PreToolUse"][0]["hooks"][0]["args"][-1] = "task-ef56ab78"
    assert row({**suite.files, HOOKS: json.dumps(other).encode()}).status == "warning"


# ---- what the page is shown ----------------------------------------------------------------------------------------------------------------


def test_the_preview_shows_the_hook_files_as_hook_files_and_the_policy_as_data(root):
    suite = hooked(plan_for(root, 2))
    shown = describe(suite, check_suite(suite))
    roles = {f["path"]: f["role"] for f in shown["files"]}
    assert roles[HOOKS] == roles[SCRIPT] == "hook" and roles[POLICY] == "data"
    assert shown["hooks"] is True and shown["guard"]["title"] == ENTRY.title and shown["guard"]["summary"] == ENTRY.summary
    assert "shell" in shown["guard"]["summary"]  # what it does not see is said where it is shown


def test_the_preview_of_a_suite_without_the_hook_says_so(root):
    suite = plain(plan_for(root, 2))
    shown = describe(suite, check_suite(suite))
    assert shown["hooks"] is False and shown["guard"] is None and all(f["role"] != "hook" for f in shown["files"])


def test_the_machine_path_check_does_not_read_the_policy_but_does_read_the_hooks_file(root):
    suite = hooked(plan_for(root, 2))
    policy = {**policy_of(suite), "allowed": ["x-/home/y.py", "x-/Users/me/z.py"]}  # plain names the machine-path pattern WOULD match if it read the policy: file names of the repository are data
    assert "/home/" in json.dumps(policy)
    assert not [c for c in check_suite(edited(suite, POLICY, json.dumps(policy).encode())) if "machine-specific" in c.name and c.status == FAILED]
    assert any("machine-specific" in c.name and c.status == FAILED for c in check_suite(edited(suite, "README.md", b"See /home/me/project.\n")))  # the same pattern does read what we generate
    doctored = edited(suite, HOOKS, text(suite, HOOKS).replace("python", "C:\\Python\\python").encode())
    assert any("machine-specific" in c.name and c.status == FAILED for c in check_suite(doctored))


def test_a_proof_that_could_not_run_says_so_in_plain_words_and_the_log_keeps_the_type(root, monkeypatch, caplog):
    """The check could not run (a full disk, no temporary folder): it is FAILED, never passed, and the reason is the system's own short one; the class name is in the log (slice CQ review I3)."""
    from skillforge.conductor import enforce

    def no_room(*args, **kwargs):
        raise OSError(28, "No space left on device", "C:/secret/folder")

    monkeypatch.setattr(enforce, "_run_guard", no_room)
    suite = hooked(plan_for(root, 2))
    with caplog.at_level("WARNING"):
        detail = failed_proof(suite)
    assert "the check could not be run here (No space left on device)" in detail and "secret" not in detail
    assert "OSError" in caplog.text and "secret" not in caplog.text
