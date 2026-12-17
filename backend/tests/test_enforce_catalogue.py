"""Slice AQ (Task Conductor step C3): the guard `enforce-task-files` as an entry of the hook catalogue.

It reuses what the catalogue gives every hook (a pinned script, the plugin check "runs only catalogue hooks, unchanged", the risk diff), with two differences that need their own
tests: it needs a task (a required option), and it must NEVER be offered by the plugin composer, because a guard with no policy beside it would stop every file change."""

from __future__ import annotations

import pytest

from skillforge.hookcatalog.catalogue import CATALOGUE, SCRIPTS, CatalogueError, entry_for_args, get_entry, hook_group, parse_args, render_args, script_bytes, script_hash
from skillforge.library.plugin import ComponentRef, PluginError

ENTRY = get_entry("enforce-task-files")
TASK = "task-ab12cd34"


def test_the_entry_is_a_blocking_guard_of_the_file_tools_that_fails_closed():
    assert (ENTRY.event, ENTRY.matcher, ENTRY.effect, ENTRY.timeout) == ("PreToolUse", "Write|Edit|NotebookEdit", "blocks", 10)
    assert ENTRY.on_failure == "block" and ENTRY.powers == frozenset() and ENTRY.script == "enforce_task_files.py"
    assert ENTRY.shipped_path == "hooks/enforce-task-files.py" and ENTRY.command_path == "${CLAUDE_PLUGIN_ROOT}/hooks/enforce-task-files.py"


def test_its_script_is_pinned_by_a_hash_that_is_a_constant():
    assert script_hash((SCRIPTS / ENTRY.script).read_bytes()) == ENTRY.sha256 == script_hash(script_bytes(ENTRY))


def test_it_has_one_required_option_the_task_and_nothing_else_can_be_written():
    assert [(o.key, o.flag, o.max_items, o.required) for o in ENTRY.options] == [("task", "--task", 1, True)]
    assert render_args(ENTRY, {"task": [TASK]}) == ["-I", ENTRY.command_path, "--task", TASK]
    assert parse_args(ENTRY, ["-I", ENTRY.command_path, "--task", TASK]) == {"task": [TASK]}
    assert hook_group(ENTRY, {"task": [TASK]})["hooks"][0] == {"type": "command", "command": "python", "args": ["-I", ENTRY.command_path, "--task", TASK], "timeout": 10, "onFailure": "block"}


@pytest.mark.parametrize("task", ["task-ab12cd3", "task-ab12cd345", "TASK-ab12cd34", "task-AB12CD34", "task-ab12cd3g", "../task-ab12cd34", "task-ab12cd34 ", "task-ab12cd34\n", "", "x", "task-ab12cd34;rm"])
def test_a_task_that_is_not_the_one_shape_a_suite_makes_is_refused(task):
    with pytest.raises(CatalogueError, match="not allowed"):
        render_args(ENTRY, {"task": [task]})


def test_without_a_task_or_with_two_it_is_refused_and_not_recognised():
    with pytest.raises(CatalogueError, match="needs"):
        render_args(ENTRY, None)
    with pytest.raises(CatalogueError, match="needs"):
        render_args(ENTRY, {"task": []})
    with pytest.raises(CatalogueError, match="at most 1"):
        render_args(ENTRY, {"task": [TASK, "task-ef56ab78"]})
    assert parse_args(ENTRY, ["-I", ENTRY.command_path]) is None  # a hooks file that names the guard without its task is not "described"
    assert parse_args(ENTRY, ["-I", ENTRY.command_path, "--task", TASK, "--task", "task-ef56ab78"]) is None
    assert parse_args(ENTRY, ["-I", ENTRY.command_path, "--task", "x"]) is None


def test_the_other_entries_do_not_need_an_option_and_are_unchanged():
    assert all(not o.required for e in CATALOGUE.values() if not e.task_only for o in e.options)
    assert render_args(get_entry("block-force-push")) == ["-I", get_entry("block-force-push").command_path]
    assert [e.id for e in CATALOGUE.values() if not e.task_only] == ["block-secret-files", "block-force-push", "log-tool-calls"]
    assert [e.id for e in CATALOGUE.values() if e.task_only] == ["enforce-task-files", "record-approval"]


def test_a_hooks_file_that_runs_it_is_recognised_as_the_catalogues_guard():
    assert entry_for_args(["-I", ENTRY.command_path, "--task", TASK]) is ENTRY


@pytest.mark.parametrize("hook", ["enforce-task-files", "record-approval"])
def test_the_plugin_composer_cannot_be_given_a_task_hook_because_without_its_policy_it_would_stop_every_file_change_or_record_nothing(tmp_path, hook):
    from test_plugin_hooks_validate import composed  # the way the composer's own tests build a plugin

    with pytest.raises(PluginError, match="task suite"):
        composed(tmp_path, [ComponentRef("hook", hook, options={"task": [TASK]})])


# ---- slice BN: the guard is revision 2 (it reads the person's approvals) and a second hook records them --------------------

RECORDER = get_entry("record-approval")
FIRST_GUARD = "735b1779aa28dbe4f8b50adb1458fe190633fd12d198a333fc126d4a5d59ae3d"  # the guard of slice AQ: it reads a format 1 policy and knows no approvals
FIRST_RECORDER = "795f76f9699d2c517f4cfe7e191c0291908c64cd8f5c5098fdff5bc8897d13c9"  # the recorder of slice BN: it needs the whole prompt to be the phrase, so it records nothing in the VS Code extension


def test_the_guard_is_a_new_revision_and_the_first_one_is_still_described_because_it_is_safe_and_only_older():
    assert ENTRY.revision == 2 and ENTRY.earlier == frozenset({FIRST_GUARD}) and ENTRY.sha256 != FIRST_GUARD
    assert ENTRY.powers == frozenset()  # it reads the markers and the files they name and never writes anything


def test_the_recorder_observes_the_prompt_the_person_sends_and_never_blocks():
    assert (RECORDER.event, RECORDER.matcher, RECORDER.effect, RECORDER.timeout) == ("UserPromptSubmit", "", "observes", 10)
    assert RECORDER.on_failure is None  # a hook that cannot run must not stop the person from typing: the guard is what fails closed
    assert RECORDER.script == "record_approval.py" and RECORDER.revision == 2
    assert RECORDER.shipped_path == "hooks/record-approval.py" and RECORDER.command_path == "${CLAUDE_PLUGIN_ROOT}/hooks/record-approval.py"
    assert RECORDER.powers == frozenset({"write_files"})  # the one thing it does: write the marker file, and the test of the entries proves it writes nothing else
    assert RECORDER.task_only and RECORDER.needs == ENTRY.needs


def test_the_recorder_is_a_new_revision_and_the_first_one_is_still_described_because_it_is_safe_and_only_older():
    # slice CH: the extension puts `<ide_...>` blocks in front of what the person types and the first recorder refused every such prompt. It never wrote a wrong marker, so a suite that carries it is still described.
    assert RECORDER.earlier == frozenset({FIRST_RECORDER}) and RECORDER.sha256 != FIRST_RECORDER


def test_the_recorders_script_is_pinned_by_a_hash_that_is_a_constant_and_is_not_the_guards():
    assert script_hash((SCRIPTS / RECORDER.script).read_bytes()) == RECORDER.sha256 == script_hash(script_bytes(RECORDER)) != ENTRY.sha256


def test_the_recorder_takes_the_same_one_required_task_and_is_written_without_a_matcher():
    assert [(o.key, o.flag, o.max_items, o.required) for o in RECORDER.options] == [("task", "--task", 1, True)]
    group = hook_group(RECORDER, {"task": [TASK]})
    assert group == {"hooks": [{"type": "command", "command": "python", "args": ["-I", RECORDER.command_path, "--task", TASK], "timeout": 10}]}  # every prompt; no onFailure
    assert parse_args(RECORDER, ["-I", RECORDER.command_path, "--task", TASK]) == {"task": [TASK]}
    assert parse_args(RECORDER, ["-I", RECORDER.command_path]) is None
    assert entry_for_args(["-I", RECORDER.command_path, "--task", TASK]) is RECORDER
    with pytest.raises(CatalogueError, match="not allowed"):
        render_args(RECORDER, {"task": ["task-AB12CD34"]})


def test_the_catalogue_page_does_not_list_it_and_the_plugin_routes_refuse_it(tmp_path):
    from test_plugin_hooks_http import client_for

    client, _ = client_for(tmp_path)
    assert [h["id"] for h in client.get("/api/hooks").json()] == ["block-secret-files", "block-force-push", "log-tool-calls"]
    for hook in ("enforce-task-files", "record-approval"):
        body = {"name": "my-plugin", "description": "x", "author": "me", "components": [{"kind": "hook", "name": hook, "options": {"task": [TASK]}}]}
        refused = client.post("/api/plugins/preview", json=body)
        assert refused.status_code == 400 and "task suite" in refused.text
