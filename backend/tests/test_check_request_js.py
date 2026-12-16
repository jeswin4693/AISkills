"""Slice BO, task 5: jest and vitest in the one place that decides what a check may be asked for (`builder/check_request.py`, `conductor/checks.py::runner_problem`, docs/js-test-runners.md).

`node-jest` and `node-vitest` are offered only where the project itself lists the runner (the check never adds a package the project did not list) and, for vitest, only in the versions that can
start in the read-only test box (3.1 up to 5.x: 3.2.4, 4.1.12 and 5.1.1 were measured, see the doc). The page's list (`offers`) and the server's refusal (`request_for`) share one rule, so they cannot disagree.
"""

from __future__ import annotations

import pytest
from test_check_copy import put
from test_task_checks import SAVED, ScriptedInstaller

from skillforge.builder import check_request as cr
from skillforge.builder.errors import BadRequest
from skillforge.conductor.checks import SUITES, runner_problem
from skillforge.conductor.install import InstallPlan

JEST, VITEST, NODE = "node-jest", "node-vitest", "node-test"
NOT_READ = "The project's packages cannot be read, so it is not known whether {} is among them."
NOT_AMONG = "{} is not among the project's packages."


def node_plan(*runners: tuple[str, str], refused: tuple[str, ...] = (), cached=None) -> InstallPlan:
    return InstallPlan("node", () if refused else ("package.json", "package-lock.json"), 0 if refused else 40, 0, False, refused, cached, node_runners=runners)


def installer(*runners: tuple[str, str], folder: str = "", **plan_over) -> ScriptedInstaller:
    return ScriptedInstaller({("node", folder): node_plan(*runners, **plan_over)})


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "proj"
    put(folder, "package.json", "{}")
    put(folder, "src/a.test.js", "test('a', () => {})\n")
    return folder


# ---- the rule itself --------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["3.1.0", "3.1.9", "3.2.4", "3.9.9", "4.0.0", "4.1.12", "4.99.0", "5.0.0", "5.1.1", "5.99.0", "3.1.0-beta.1", "4.0.0-rc.2", "5.0.0-beta.1"])
def test_vitest_from_3_1_up_to_5_x_can_run_here(version):
    assert runner_problem(VITEST, (("vitest", version),)) == ""


@pytest.mark.parametrize("version", ["3.0.9", "3.0.0", "2.1.9", "1.6.1", "0.34.6"])
def test_a_vitest_older_than_3_1_is_refused_with_the_reason(version):
    assert runner_problem(VITEST, (("vitest", version),)) == (
        f"vitest {version} is older than 3.1, the first version that can start in the read-only test box (it needs the option --configLoader=runner)."
    )


@pytest.mark.parametrize("version", ["6.0.0", "6.1.2", "12.3.4", "6.0.0-beta.1"])
def test_a_vitest_from_version_6_is_refused_as_untried_with_the_reason(version):
    assert runner_problem(VITEST, (("vitest", version),)) == f"vitest {version} is newer than 5.x, the newest version this check was tried with, so it is not run here."


@pytest.mark.parametrize("version", ["26.6.3", "27.5.1", "29.7.0", "30.5.2", "31.0.0"])
def test_jest_is_not_held_to_a_version_a_report_that_cannot_be_read_is_could_not_run(version):
    assert runner_problem(JEST, (("jest", version),)) == ""


def test_a_runner_that_is_not_in_the_list_has_no_version_problem_here_the_caller_says_it_is_missing():
    assert runner_problem(VITEST, ()) == "" and runner_problem(JEST, ()) == ""


def test_a_version_that_is_not_one_the_reader_would_have_made_is_refused_not_guessed():
    assert runner_problem(VITEST, (("vitest", "latest"),)) == "The version of vitest could not be read."
    assert runner_problem(VITEST, (("vitest", ""),)) == "The version of vitest could not be read."


def test_other_commands_have_no_runner_problem():
    for command in ("python-unittest", "python-pytest", NODE, "none"):
        assert runner_problem(command, (("vitest", "2.0.0"),)) == ""


def test_the_two_new_suites_are_known_and_need_node_and_the_install():
    assert SUITES[JEST].kind == "node" and SUITES[VITEST].kind == "node"


# ---- what a page is shown ---------------------------------------------------------------------------------------------------------------------


def test_a_project_that_lists_jest_is_offered_jest_and_not_vitest(root):
    offered, not_offered = cr.offers(installer(("jest", "29.7.0")), root)
    assert [(o["id"], o["folder"]) for o in offered] == [(JEST, ""), (NODE, "")]
    assert [(o["id"], o["reason"]) for o in not_offered] == [(VITEST, NOT_AMONG.format("vitest"))]


def test_a_project_that_lists_vitest_is_offered_vitest_and_not_jest(root):
    offered, not_offered = cr.offers(installer(("vitest", "3.2.4")), root)
    assert [o["id"] for o in offered] == [NODE, VITEST]
    assert [(o["id"], o["reason"]) for o in not_offered] == [(JEST, NOT_AMONG.format("jest"))]


def test_a_project_that_lists_both_is_offered_both(root):
    offered, not_offered = cr.offers(installer(("jest", "30.5.2"), ("vitest", "4.1.12")), root)
    assert [o["id"] for o in offered] == [JEST, NODE, VITEST] and not_offered == []


def test_a_project_that_lists_neither_is_offered_only_the_built_in_runner_and_told_why(root):
    offered, not_offered = cr.offers(installer(), root)
    assert [o["id"] for o in offered] == [NODE]
    assert {o["id"]: o["reason"] for o in not_offered} == {JEST: NOT_AMONG.format("jest"), VITEST: NOT_AMONG.format("vitest")}


def test_packages_that_cannot_be_read_say_so_for_each_runner_and_the_built_in_runner_stays(root):
    offered, not_offered = cr.offers(installer(refused=("There is no package-lock.json in the chosen folder.",)), root)
    assert [o["id"] for o in offered] == [NODE]
    assert {o["id"]: o["reason"] for o in not_offered} == {JEST: NOT_READ.format("jest"), VITEST: NOT_READ.format("vitest")}


def test_a_vitest_the_box_cannot_start_is_listed_as_not_offered_with_the_version_reason(root):
    offered, not_offered = cr.offers(installer(("vitest", "6.0.0")), root)
    assert VITEST not in [o["id"] for o in offered]
    assert [(o["id"], o["reason"]) for o in not_offered if o["id"] == VITEST] == [(VITEST, runner_problem(VITEST, (("vitest", "6.0.0"),)))]


def test_an_offered_runner_carries_the_install_view_and_a_label(root):
    offered, _ = cr.offers(installer(("jest", "29.7.0")), root)
    jest = next(o for o in offered if o["id"] == JEST)
    assert jest["label"] == "jest (jest --ci --json)"
    assert jest["install"]["kind"] == "node" and jest["install"]["packages"] == 40 and jest["install"]["needs_network"] is True


def test_the_packages_are_read_once_for_each_folder_however_many_commands_there_are(root):
    node = installer(("jest", "29.7.0"), ("vitest", "3.2.4"))
    cr.offers(node, root)
    assert node.planned == [("node", "")]


def test_a_sub_folder_project_is_read_in_its_own_folder(tmp_path):
    folder = tmp_path / "proj"
    put(folder, "web/package.json", "{}")
    put(folder, "web/src/a.spec.ts", "")
    node = ScriptedInstaller({("node", ""): node_plan(), ("node", "web"): node_plan(("vitest", "3.2.4"))})
    offered, _ = cr.offers(node, folder)
    assert [(o["id"], o["folder"]) for o in offered] == [(VITEST, "web")]


# ---- what the server accepts ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("command, name", [(JEST, "jest"), (VITEST, "vitest")])
def test_a_runner_needs_the_install_ticked(root, command, name):
    with pytest.raises(BadRequest, match=f"{name} has to be among the project's packages, so Install must be ticked for it"):
        cr.request_for(installer(("jest", "29.7.0"), ("vitest", "3.2.4")), root, command, "", False, False)


@pytest.mark.parametrize("command, name", [(JEST, "jest"), (VITEST, "vitest")])
def test_a_runner_the_project_does_not_list_is_refused_in_words(root, command, name):
    with pytest.raises(BadRequest) as caught:
        cr.request_for(installer(), root, command, "", True, True)
    assert str(caught.value) == NOT_AMONG.format(name)


def test_a_vitest_the_box_cannot_start_is_refused_with_the_reason(root):
    with pytest.raises(BadRequest) as caught:
        cr.request_for(installer(("vitest", "6.0.0")), root, VITEST, "", True, True)
    assert str(caught.value) == runner_problem(VITEST, (("vitest", "6.0.0"),))


def test_a_list_that_cannot_be_read_is_refused_with_its_own_reasons(root):
    with pytest.raises(BadRequest, match="cannot be installed: There is no package-lock.json"):
        cr.request_for(installer(refused=("There is no package-lock.json in the chosen folder.",)), root, JEST, "", True, True)


def test_unsaved_packages_need_the_confirmation_and_saved_ones_do_not(root):
    with pytest.raises(BadRequest, match="sends their names and versions"):
        cr.request_for(installer(("jest", "29.7.0")), root, JEST, "", True, False)
    assert cr.request_for(installer(("jest", "29.7.0")), root, JEST, "", True, True) == {"folder": "", "install": True, "confirmed": True}
    assert cr.request_for(installer(("jest", "29.7.0"), cached=SAVED), root, JEST, "", True, False) == {"folder": "", "install": True, "confirmed": False}


def test_a_runner_for_names_the_project_does_not_have_is_refused_in_the_runners_own_name(tmp_path):
    folder = tmp_path / "plain"
    put(folder, "package.json", "{}")
    put(folder, "a.js", "")
    with pytest.raises(BadRequest) as jest:
        cr.request_for(installer(("jest", "29.7.0")), folder, JEST, "", True, True)
    assert str(jest.value) == 'The project has no jest tests that the check could find, so it cannot run them. Choose "Do not run tests" or another command.'
    with pytest.raises(BadRequest) as vitest:
        cr.request_for(installer(("vitest", "3.2.4")), folder, VITEST, "", True, True)
    assert str(vitest.value) == 'The project has no vitest tests that the check could find, so it cannot run them. Choose "Do not run tests" or another command.'


def test_the_built_in_node_runner_is_unchanged_it_needs_no_packages(root):
    assert cr.request_for(installer(), root, NODE, "", False, False) == {"folder": "", "install": False, "confirmed": False}


# ---- one rule for both ------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("jest", [None, "26.6.3", "29.7.0", "30.5.2"])
@pytest.mark.parametrize("vitest", [None, "2.1.9", "3.0.9", "3.1.0", "3.2.4", "4.1.12", "5.1.2", "6.0.0"])
def test_the_list_and_the_refusal_always_agree(root, jest, vitest):
    runners = tuple(pair for pair in (("jest", jest), ("vitest", vitest)) if pair[1])
    offered, not_offered = cr.offers(installer(*runners), root)
    for command in (JEST, VITEST):
        refusal = ""
        try:
            cr.request_for(installer(*runners), root, command, "", True, True)
            allowed = True
        except BadRequest as exc:
            allowed = False
            refusal = str(exc)
        listed = command in [o["id"] for o in offered]
        assert allowed == listed, f"{command} with {runners}"
        if not allowed:
            assert [o["reason"] for o in not_offered if o["id"] == command] == [refusal]  # the same sentence, word for word
