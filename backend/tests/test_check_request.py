"""Slice AW, task 3: one place decides whether a check request is allowed (`builder/check_request.py`).

The rules (a test command the project offers, an install that is possible and confirmed) used to live inside `TaskChecks`. A run that checks its own change asks the same question when it starts, so
they were MOVED, not copied: these tests pin the moved functions directly, and the whole of `test_task_checks.py` (unchanged) pins that the manual check still behaves exactly as before.
"""

from __future__ import annotations

import pytest
from test_check_copy import put
from test_task_checks import SAVED, ScriptedInstaller, to_install

from skillforge.builder import check_request as cr
from skillforge.builder import task_checks as tc
from skillforge.builder.errors import BadRequest


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "proj"
    put(folder, "test_a.py", "def test_a():\n    pass\n")
    return folder


def plans(**over):
    return ScriptedInstaller({("python", ""): to_install(**over)})


def test_an_install_with_no_tests_is_refused_in_words(root):
    with pytest.raises(BadRequest, match="Installing packages is for running tests"):
        cr.request_for(plans(), root, "none", "", True, False)


def test_a_folder_with_no_tests_is_refused_in_words(root):
    with pytest.raises(BadRequest, match="A folder is for running tests"):
        cr.request_for(plans(), root, "none", "sub", False, False)


def test_a_test_command_the_project_does_not_offer_is_refused_in_words(root):
    with pytest.raises(BadRequest, match="has no Node tests"):
        cr.request_for(plans(), root, "node-test", "", False, False)


def test_no_tests_asked_for_is_the_plain_request(root):
    assert cr.request_for(plans(), root, "none", "", False, False) == {"folder": "", "install": False, "confirmed": False}


def test_a_list_that_cannot_be_installed_is_refused_with_its_reasons(root):
    with pytest.raises(BadRequest, match="cannot be installed: a URL on line 2"):
        cr.request_for(plans(refused=("a URL on line 2",)), root, "python-unittest", "", True, True)


def test_pytest_needs_the_install_and_pytest_among_the_packages(root):
    with pytest.raises(BadRequest, match="Install must be ticked"):
        cr.request_for(plans(pytest=True), root, "python-pytest", "", False, False)
    with pytest.raises(BadRequest, match="pytest is not among the project's packages"):
        cr.request_for(plans(pytest=False), root, "python-pytest", "", True, True)


def test_installing_unsaved_packages_needs_the_confirmation_and_saved_ones_do_not(root):
    with pytest.raises(BadRequest, match="sends their names and versions"):
        cr.request_for(plans(), root, "python-unittest", "", True, False)
    assert cr.request_for(plans(), root, "python-unittest", "", True, True) == {"folder": "", "install": True, "confirmed": True}
    assert cr.request_for(plans(cached=SAVED), root, "python-unittest", "", True, False) == {"folder": "", "install": True, "confirmed": False}


def test_a_plain_run_without_install_is_allowed_and_ignores_a_confirmation(root):
    assert cr.request_for(plans(), root, "python-unittest", "", False, True) == {"folder": "", "install": False, "confirmed": False}


def test_offers_lists_what_the_project_has_and_why_pytest_is_not_offered(root):
    offered, not_offered = cr.offers(plans(), root)
    assert [(o["id"], o["folder"]) for o in offered] == [("python-unittest", "")]
    assert offered[0]["install"]["packages"] == 1 and offered[0]["install"]["needs_network"] is True
    assert [(o["id"], o["reason"]) for o in not_offered] == [("python-pytest", "pytest is not among the project's packages.")]


def test_only_a_readable_list_with_no_saved_copy_would_use_the_network():
    refused = cr.install_view(to_install(refused=("There is no requirements*.txt file, pyproject.toml or Pipfile in the chosen folder.",)))
    assert refused["needs_network"] is False and refused["cached"] is None and refused["refused"]  # nothing can be installed from it, so nothing would be sent
    assert cr.install_view(to_install())["needs_network"] is True  # readable and not saved: package names would be sent
    assert cr.install_view(to_install(cached=SAVED))["needs_network"] is False  # saved: nothing is sent


def test_the_install_view_says_what_a_pyproject_did_not_read():
    assert cr.install_view(to_install(not_read=("docs", "and 2 more")))["not_read"] == ["docs", "and 2 more"]
    assert cr.install_view(to_install())["not_read"] == []
    assert cr.install_view(to_install(refused=("pyproject.toml: it has no [project] table, so there is no list of packages to read.",)))["not_read"] == []


def test_the_sandbox_state_says_ready_not_ready_none_and_a_sandbox_that_cannot_be_asked():
    class Sandbox:
        def __init__(self, out) -> None:
            self.out = out

        def status(self):
            if isinstance(self.out, Exception):
                raise self.out
            return self.out

    assert cr.sandbox_state(Sandbox((True, "fake"))) == {"available": True, "reason": "fake"}
    assert cr.sandbox_state(Sandbox((False, "Docker is off."))) == {"available": False, "reason": "Docker is off."}
    assert cr.sandbox_state(Sandbox(RuntimeError("/secret/path broke"))) == {"available": False, "reason": "The sandbox could not be asked."}  # the exception's text is never shown
    assert cr.sandbox_state(None) == {"available": False, "reason": "This server has no sandbox to check a change in."}


def test_the_manual_check_uses_the_moved_names_and_rules():
    assert tc.SENDS_PACKAGES is cr.SENDS_PACKAGES and tc.Bound is cr.Bound and tc.offers is cr.offers and tc.request_for is cr.request_for
    assert cr.Bound(ScriptedInstaller(), False)._allow_network is False


def test_the_preview_says_how_many_workspace_packages_the_project_has():
    """Slice BQ: an npm workspaces project is installed together and the box is given its own packages from the copy; the page says so before anything is sent. 0 for every other project."""
    assert cr.install_view(to_install(workspaces=3))["workspaces"] == 3
    assert cr.install_view(to_install())["workspaces"] == 0
    assert cr.install_view(to_install(refused=("The 'workspaces' of package.json cannot be used.",), workspaces=0))["workspaces"] == 0  # a refused list installs nothing
