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
    assert all(not o.required for e in CATALOGUE.values() if e is not ENTRY for o in e.options)
    assert render_args(get_entry("block-force-push")) == ["-I", get_entry("block-force-push").command_path]
    assert [e.id for e in CATALOGUE.values() if not e.task_only] == ["block-secret-files", "block-force-push", "log-tool-calls"]
    assert [e.id for e in CATALOGUE.values() if e.task_only] == ["enforce-task-files"]


def test_a_hooks_file_that_runs_it_is_recognised_as_the_catalogues_guard():
    assert entry_for_args(["-I", ENTRY.command_path, "--task", TASK]) is ENTRY


def test_the_plugin_composer_cannot_be_given_it_because_a_guard_without_its_policy_would_stop_every_file_change(tmp_path):
    from test_plugin_hooks_validate import composed  # the way the composer's own tests build a plugin

    with pytest.raises(PluginError, match="task suite"):
        composed(tmp_path, [ComponentRef("hook", "enforce-task-files", options={"task": [TASK]})])


def test_the_catalogue_page_does_not_list_it_and_the_plugin_routes_refuse_it(tmp_path):
    from test_plugin_hooks_http import client_for

    client, _ = client_for(tmp_path)
    assert [h["id"] for h in client.get("/api/hooks").json()] == ["block-secret-files", "block-force-push", "log-tool-calls"]
    body = {"name": "my-plugin", "description": "x", "author": "me", "components": [{"kind": "hook", "name": "enforce-task-files", "options": {"task": [TASK]}}]}
    refused = client.post("/api/plugins/preview", json=body)
    assert refused.status_code == 400 and "task suite" in refused.text
