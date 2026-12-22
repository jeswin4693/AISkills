"""The gates and the command line of "run every gate" (slice CC, docs/run-every-gate.md): which command each gate runs, when a gate cannot run, and how the pieces are put together.

No real tool is started here: a fake runner stands in for `run_process` and writes what each tool would have written (a JUnit file, a vitest report, a log). The real runs are in the
slice's record (docs/superpowers/plans/2026-12-16-run-every-gate-slice-cc.md), once for every kind of gate.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import gateskit
import pytest

core = gateskit.load("gates_core")
runmod = gateskit.load("gates_run")
gates = gateskit.load("gates")

COMMIT = "65a9a39"
Outcome = runmod.Outcome


# ---- the fake runner ---------------------------------------------------------------------------------------------------------------------------------


def arg_after(argv, prefix):
    return next(a.split("=", 1)[1] for a in argv if a.startswith(prefix))


def plain(code=0, text=""):
    def effect(argv, log):
        log.write_text(text, encoding="utf-8")
        return Outcome(code, False, 1.0)

    return effect


def with_report(prefix, body, code=0, log_text=""):
    def effect(argv, log):
        Path(arg_after(argv, prefix)).write_text(body, encoding="utf-8")
        log.write_text(log_text, encoding="utf-8")
        return Outcome(code, False, 2.0)

    return effect


def good_effects():
    return {
        "typecheck-typecheck.log": plain(),
        "web-tests.log": with_report("--outputFile.json=", gateskit.VITEST_OK),
        "backend-tests.log": with_report("--junitxml=", gateskit.JUNIT_OK),
        "browser-build.log": plain(),
        "browser-e2e.log": plain(text="steps\n\n216 passed, 0 failed\n"),
        "linux-tests.log": plain(text=gateskit.LINUX_LOG_OK),
        "live-tests.log": with_report("--junitxml=", gateskit.JUNIT_OK),
    }


class FakeRunner:
    def __init__(self, **changes):
        self.effects = good_effects() | {name.replace("__", "-").replace("_log", ".log"): effect for name, effect in changes.items()}
        self.calls = []

    def __call__(self, argv, *, cwd, env, log, timeout):
        self.calls.append({"argv": list(argv), "cwd": cwd, "env": dict(env), "log": log, "timeout": timeout})
        log.parent.mkdir(parents=True, exist_ok=True)
        return self.effects[log.name](argv, log)

    @property
    def logs(self):
        return [call["log"].name for call in self.calls]


def kw(tmp_path, **over):
    """The things `plan_for` and `run_gates` take, with everything the machine decides (npm, ports, Edge) answering yes."""
    base = dict(python="PY", repo=tmp_path / "repo", run_dir=tmp_path / "run", quick=False, which=lambda name: f"/bin/{name}", port_free=lambda port: True, changed=0,
                edge_present=lambda: True, environ={"BASE": "1"})
    return base | over


def make_live_file(tmp_path):
    tests = tmp_path / "repo" / "backend" / "tests"
    tests.mkdir(parents=True, exist_ok=True)
    (tests / "test_x_live.py").write_text("", encoding="utf-8")


def run_all(tmp_path, runner=None, selected=None, left_out=None, fail_fast=False, **over):
    make_live_file(tmp_path)
    said = []
    runner = runner or FakeRunner()
    chosen, why = gates.choose_set(quick=over.get("quick", False), live=True, only=None)
    selected = chosen if selected is None else selected
    left = why if left_out is None else left_out
    results = gates.run_gates(selected, left_out=left, fail_fast=fail_fast, commit=COMMIT, runner=runner, say=said.append, **kw(tmp_path, **over))
    return results, runner, said


# ---- which gates run -----------------------------------------------------------------------------------------------------------------------------


def test_the_default_set_is_the_five_gates_and_live_needs_the_flag():
    selected, left_out = gates.choose_set(quick=False, live=False, only=None)
    assert selected == ("typecheck", "web", "backend", "browser", "linux") and left_out == {"live": "you did not ask for --live"}
    selected, left_out = gates.choose_set(quick=False, live=True, only=None)
    assert selected == gates.GATE_IDS and left_out == {}


def test_quick_is_three_gates_and_names_why_the_rest_were_left_out():
    selected, left_out = gates.choose_set(quick=True, live=False, only=None)
    assert selected == ("typecheck", "web", "backend")
    assert left_out == {"browser": "left out by --quick", "linux": "left out by --quick", "live": "you did not ask for --live"}
    assert gates.choose_set(quick=True, live=True, only=None)[0] == ("typecheck", "web", "backend", "live")


def test_only_runs_exactly_those_gates_in_the_usual_order():
    selected, left_out = gates.choose_set(quick=False, live=False, only=("backend", "web"))
    assert selected == ("web", "backend") and set(left_out) == {"typecheck", "browser", "linux", "live"} and set(left_out.values()) == {"not in --only"}
    assert gates.choose_set(quick=False, live=True, only=("web",))[0] == ("web", "live")


def test_an_unknown_gate_in_only_is_a_usage_error_naming_the_ids(capsys):
    with pytest.raises(SystemExit) as stop:
        gates.parse_args(["--only", "web,nope"])
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "nope" in err and "typecheck, web, backend, browser, linux, live" in err


def test_the_flags_are_read():
    args = gates.parse_args(["--quick", "--live", "--fail-fast", "--only", "web,backend"])
    assert (args.quick, args.live, args.fail_fast, args.only) == (True, True, True, ("web", "backend"))
    args = gates.parse_args([])
    assert (args.quick, args.live, args.fail_fast, args.only) == (False, False, False, None)


# ---- the command each gate runs -----------------------------------------------------------------------------------------------------------------


def all_steps(tmp_path, **over):
    steps = []
    for gate in gates.GATE_IDS:
        repo = tmp_path / "repo"
        (repo / "backend" / "tests").mkdir(parents=True, exist_ok=True)
        (repo / "backend" / "tests" / "test_x_live.py").write_text("", encoding="utf-8")
        plan = gates.plan_for(gate, **kw(tmp_path, **over))
        assert not isinstance(plan, str), f"{gate}: {plan}"
        steps += [(gate, step) for step in plan.steps]
    return steps


def test_no_gate_ever_adds_a_q_to_pytest(tmp_path):
    for _gate, step in all_steps(tmp_path) + all_steps(tmp_path, quick=True):
        assert "-q" not in step.argv and "-qq" not in step.argv


def test_the_backend_command_has_the_junit_file_n_6_and_real_git_only_left_out_in_quick(tmp_path):
    full = gates.plan_for("backend", **kw(tmp_path))
    (step,) = full.steps
    assert step.argv[:5] == ("PY", "-m", "pytest", "-n", "6") and step.cwd == tmp_path / "repo" / "backend" and step.timeout == 7200
    assert arg_after(step.argv, "--junitxml=") == str(tmp_path / "run" / "backend.xml") and "-m" not in step.argv[3:] and full.partial == ""
    quick = gates.plan_for("backend", **kw(tmp_path, quick=True))
    assert quick.steps[0].argv[-2:] == ("-m", "not real_git") and quick.partial == "real-git tests left out"


def test_the_web_gates_run_through_npm_in_the_frontend_folder(tmp_path):
    check = gates.plan_for("typecheck", **kw(tmp_path))
    assert check.steps[0].argv == ("/bin/npm", "run", "typecheck") and check.expects_counts is False and check.steps[0].cwd == tmp_path / "repo" / "frontend"
    assert check.steps[0].env["NEXT_TELEMETRY_DISABLED"] == "1"
    web = gates.plan_for("web", **kw(tmp_path))
    argv = web.steps[0].argv
    assert argv[:3] == ("/bin/npm", "test", "--") and "--reporter=default" in argv and "--reporter=json" in argv
    assert arg_after(argv, "--outputFile.json=") == str(tmp_path / "run" / "web.json")


def test_the_browser_gate_uses_the_side_ports_builds_for_the_api_address_and_passes_the_python(tmp_path):
    plan = gates.plan_for("browser", **kw(tmp_path))
    build, e2e = plan.steps
    assert (build.name, e2e.name) == ("build", "e2e")
    assert build.argv == ("/bin/npm", "run", "build") and build.env["NEXT_PUBLIC_API_URL"] == "http://127.0.0.1:8100"
    assert e2e.argv == ("/bin/node", "e2e/run.mjs")
    assert (e2e.env["E2E_UI_PORT"], e2e.env["E2E_API_PORT"], e2e.env["SKILLFORGE_PYTHON"]) == ("3100", "8100", "PY")
    assert build.cwd == e2e.cwd == tmp_path / "repo" / "frontend" and (build.timeout, e2e.timeout) == (900, 3600)


def test_the_browser_gate_is_not_run_when_a_side_port_is_in_use(tmp_path):
    for busy in (3100, 8100):
        reason = gates.plan_for("browser", **kw(tmp_path, port_free=lambda port, busy=busy: port != busy))
        assert isinstance(reason, str) and str(busy) in reason and "never run" in reason


def test_the_browser_gate_is_not_run_without_edge_unless_a_channel_is_set(tmp_path):
    reason = gates.plan_for("browser", **kw(tmp_path, edge_present=lambda: False))
    assert isinstance(reason, str) and "Edge" in reason and "E2E_BROWSER_CHANNEL" in reason
    assert not isinstance(gates.plan_for("browser", **kw(tmp_path, edge_present=lambda: False, environ={"E2E_BROWSER_CHANNEL": "chrome"})), str)


@pytest.mark.parametrize("gate, missing", [("typecheck", "npm"), ("web", "npm"), ("browser", "npm"), ("browser", "node"), ("linux", "wsl"), ("linux", "powershell")])
def test_a_gate_whose_program_is_missing_is_not_run_and_says_which(tmp_path, gate, missing):
    reason = gates.plan_for(gate, **kw(tmp_path, which=lambda name: None if name == missing else f"/bin/{name}"))
    assert isinstance(reason, str) and missing in reason


def test_the_linux_gate_is_not_run_on_a_dirty_tree_and_names_the_command_to_use_after_committing(tmp_path):
    reason = gates.plan_for("linux", **kw(tmp_path, changed=3))
    assert isinstance(reason, str) and "uncommitted" in reason and "gates.py --only linux" in reason
    plan = gates.plan_for("linux", **kw(tmp_path))
    argv = plan.steps[0].argv
    assert argv[:4] == ("/bin/powershell", "-NoProfile", "-File", str(tmp_path / "repo" / "scripts" / "linux-tests.ps1")) and argv[4:] == ("-PytestArgs", "-n 6")


def test_the_live_gate_lists_every_live_test_file_and_sets_the_switch(tmp_path):
    tests = tmp_path / "repo" / "backend" / "tests"
    tests.mkdir(parents=True)
    for name in ("test_b_live.py", "test_a_live.py", "test_plain.py"):
        (tests / name).write_text("", encoding="utf-8")
    plan = gates.plan_for("live", **kw(tmp_path))
    step = plan.steps[0]
    assert step.argv[:3] == ("PY", "-m", "pytest") and step.argv[3:5] == ("tests/test_a_live.py", "tests/test_b_live.py") and "test_plain.py" not in " ".join(step.argv)
    assert step.env["SKILLFORGE_LIVE_NETWORK"] == "1" and plan.live is True and "-n" not in step.argv
    (tests / "test_a_live.py").unlink()
    (tests / "test_b_live.py").unlink()
    assert "no live test" in gates.plan_for("live", **kw(tmp_path))


# ---- running the gates -----------------------------------------------------------------------------------------------------------------------------


def test_every_gate_passes_with_good_reports_and_each_has_a_start_and_an_end_line(tmp_path):
    results, runner, said = run_all(tmp_path)
    assert [r.state for r in results] == [core.PASSED] * 6 and [r.id for r in results] == list(gates.GATE_IDS)
    for gate in gates.GATE_IDS:
        title = gates.GATES[gate]
        assert len([s for s in said if re.fullmatch(rf"\[\d\d:\d\d:\d\d\] START {re.escape(title)}: .+", s)]) == 1
        assert len([s for s in said if re.fullmatch(rf"\[\d\d:\d\d:\d\d\] END   {re.escape(title)}: passed .*", s)]) == 1
    assert runner.calls[0]["env"]["BASE"] == "1" and runner.calls[0]["env"]["NEXT_TELEMETRY_DISABLED"] == "1"  # the step's own variables are added to the whole environment given


def test_quick_runs_three_gates_marks_backend_partial_and_leaves_out_the_rest_with_the_reason(tmp_path):
    selected, left_out = gates.choose_set(quick=True, live=False, only=None)
    results, runner, _ = run_all(tmp_path, selected=selected, left_out=left_out, quick=True)
    by_id = {r.id: r for r in results}
    assert [by_id[g].state for g in ("typecheck", "web", "backend")] == [core.PASSED] * 3 and by_id["backend"].partial == "real-git tests left out"
    for gate in ("browser", "linux"):
        assert (by_id[gate].state, by_id[gate].selected, by_id[gate].detail) == (core.NOT_RUN, False, "left out by --quick")
    assert by_id["live"].detail == "you did not ask for --live" and len(runner.calls) == 3


def test_a_gate_that_exits_zero_but_wrote_no_report_is_unclear(tmp_path):
    # Review focus 3: the tool says 0 and wrote nothing (or something that is not a report): never green.
    results, _, _ = run_all(tmp_path, FakeRunner(backend__tests_log=plain(0)))
    backend = next(r for r in results if r.id == "backend")
    assert backend.state == core.UNCLEAR and "no readable report" in backend.detail
    results, _, _ = run_all(tmp_path, FakeRunner(web__tests_log=with_report("--outputFile.json=", "this is not json")))
    assert next(r for r in results if r.id == "web").state == core.UNCLEAR


def test_skip_reasons_of_a_passed_gate_are_kept_as_notes(tmp_path):
    sample = gateskit.JUNIT_SKIPS.replace('errors="1" failures="1"', 'errors="0" failures="0"').replace("no docker here", "Windows has no execute bit")  # both reasons are on the list of known ones
    runner = FakeRunner(backend__tests_log=with_report("--junitxml=", sample))
    results, _, _ = run_all(tmp_path, runner)
    backend = next(r for r in results if r.id == "backend")
    assert backend.state == core.PASSED and backend.skip_notes[0] == "2 x needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it"


def test_a_failed_test_run_is_failed_with_its_numbers_and_the_log_path(tmp_path):
    runner = FakeRunner(backend__tests_log=with_report("--junitxml=", gateskit.JUNIT_SKIPS, code=1))
    results, _, _ = run_all(tmp_path, runner)
    backend = next(r for r in results if r.id == "backend")
    assert backend.state == core.FAILED and backend.detail.startswith("2 failed") and backend.log.endswith("backend-tests.log")


def test_a_failing_build_step_stops_the_browser_gate_and_names_the_step(tmp_path):
    runner = FakeRunner(browser__build_log=plain(1))
    results, _, _ = run_all(tmp_path, runner)
    browser = next(r for r in results if r.id == "browser")
    assert browser.state == core.FAILED and "build" in browser.detail and "exit code 1" in browser.detail
    assert "browser-e2e.log" not in runner.logs


def test_the_linux_gate_is_unclear_when_it_tested_a_different_commit(tmp_path):
    runner = FakeRunner(linux__tests_log=plain(text=gateskit.LINUX_LOG_OK.replace("65a9a39", "deadbee")))
    results, _, _ = run_all(tmp_path, runner)
    linux = next(r for r in results if r.id == "linux")
    assert linux.state == core.UNCLEAR and "deadbee" in linux.detail and COMMIT in linux.detail


def test_the_linux_gate_is_unclear_when_its_log_does_not_say_which_commit(tmp_path):
    runner = FakeRunner(linux__tests_log=plain(text="25 passed in 2.08s\n"))
    results, _, _ = run_all(tmp_path, runner)
    assert next(r for r in results if r.id == "linux").state == core.UNCLEAR


def linux_log_with_skips(reason, count=2):
    return gateskit.LINUX_LOG_OK.replace("25 passed in 2.08s\n", f"=== short test summary info ===\nSKIPPED [{count}] tests/a.py:3: {reason}\n{count} skipped, 23 passed in 2.08s\n")


def test_the_linux_gate_judges_the_skip_reasons_of_its_log(tmp_path):
    strange = FakeRunner(linux__tests_log=plain(text=linux_log_with_skips("a reason nobody listed")))
    results, _, _ = run_all(tmp_path, strange)
    linux = next(r for r in results if r.id == "linux")
    assert linux.state == core.UNCLEAR and "a reason nobody listed" in linux.detail
    known = FakeRunner(linux__tests_log=plain(text=linux_log_with_skips("Windows has no execute bit")))
    results, _, _ = run_all(tmp_path / "again", known)
    linux = next(r for r in results if r.id == "linux")
    assert linux.state == core.PASSED and linux.skip_notes == ("2 x Windows has no execute bit",)


def test_the_linux_script_asks_pytest_for_the_skip_reasons():
    script = (gateskit.SCRIPTS / "linux-tests.ps1").read_text(encoding="utf-8")
    assert "-rfEs" in script
    assert not re.search(r"-rfE(?!s)", script), "the script still ends its pytest arguments with -rfE: the last -r wins, so the skip reasons would not be printed"


def test_a_dirty_tree_makes_the_linux_gate_not_run_even_though_it_was_chosen(tmp_path):
    results, runner, _ = run_all(tmp_path, changed=2)
    linux = next(r for r in results if r.id == "linux")
    assert (linux.state, linux.selected) == (core.NOT_RUN, True) and "uncommitted" in linux.detail and "linux-tests.log" not in runner.logs
    assert core.exit_code_for(results) == 2


def test_fail_fast_stops_after_the_first_failed_gate(tmp_path):
    runner = FakeRunner(web__tests_log=with_report("--outputFile.json=", gateskit.vitest_json(failed=1), code=1))
    results, _, _ = run_all(tmp_path, runner, fail_fast=True)
    states = {r.id: r for r in results}
    assert states["typecheck"].state == core.PASSED and states["web"].state == core.FAILED
    for gate in ("backend", "browser", "linux"):
        assert (states[gate].state, states[gate].detail) == (core.NOT_RUN, "stopped after a failure")
    assert not any(name.startswith(("backend", "browser", "linux")) for name in runner.logs)


def test_without_fail_fast_a_failed_gate_does_not_stop_the_others(tmp_path):
    runner = FakeRunner(web__tests_log=with_report("--outputFile.json=", gateskit.vitest_json(failed=1), code=1))
    results, _, _ = run_all(tmp_path, runner)
    assert [r.state for r in results] == [core.PASSED, core.FAILED, core.PASSED, core.PASSED, core.PASSED, core.PASSED]


def test_an_interrupt_marks_the_running_gate_and_the_rest_not_run_and_still_returns_the_list(tmp_path):
    def interrupted(argv, log):
        raise KeyboardInterrupt

    results, _, _ = run_all(tmp_path, FakeRunner(web__tests_log=interrupted))
    states = {r.id: (r.state, r.detail) for r in results}
    assert states["typecheck"][0] == core.PASSED and len(results) == 6
    for gate in ("web", "backend", "browser", "linux", "live"):
        assert states[gate] == (core.NOT_RUN, "interrupted")


def test_a_timeout_is_failed(tmp_path):
    def timed_out(argv, log):
        log.write_text("", encoding="utf-8")
        return Outcome(None, True, 7200.0)

    results, _, _ = run_all(tmp_path, FakeRunner(backend__tests_log=timed_out))
    backend = next(r for r in results if r.id == "backend")
    assert backend.state == core.FAILED and backend.detail == "timed out"


def test_the_live_gate_is_unclear_when_a_live_test_skipped_for_the_switch(tmp_path):
    runner = FakeRunner(live__tests_log=with_report("--junitxml=", gateskit.JUNIT_SKIPS.replace('errors="1" failures="1"', 'errors="0" failures="0"')))
    results, _, _ = run_all(tmp_path, runner)
    assert next(r for r in results if r.id == "live").state == core.UNCLEAR


# ---- the command --------------------------------------------------------------------------------------------------------------------------------


def main_with(tmp_path, argv, runner=None, git=lambda repo: (COMMIT, 0), **over):
    said = []
    code = gates.main(argv, runner=runner or FakeRunner(), git=git, base=tmp_path / "temp", say=said.append, repo=tmp_path / "repo", python="PY", which=lambda n: f"/bin/{n}",
                      port_free=lambda p: True, edge_present=lambda: True, environ={"BASE": "1"}, **over)
    return code, said


def test_main_writes_summary_json_and_returns_the_exit_code(tmp_path):
    make_live_file(tmp_path)
    code, said = main_with(tmp_path, ["--live"])
    assert code == 0
    folder = next((tmp_path / "temp" / "skillforge-gates").iterdir())
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["exit_code"] == 0 and summary["commit"] == COMMIT and [g["id"] for g in summary["gates"]] == list(gates.GATE_IDS)
    assert summary["final_line"].startswith("ALL GATES passed on commit 65a9a39.") and summary["final_line"] in said
    assert said[0] == "Gates on commit 65a9a39 (tree clean)" and str(folder) in said[1]
    for line in said:
        line.encode("ascii")


def test_main_returns_1_for_a_failed_gate_and_prints_the_end_of_its_log(tmp_path):
    runner = FakeRunner(typecheck__typecheck_log=plain(1, text="line one\n" + "\n".join(f"error {n}" for n in range(30))))
    code, said = main_with(tmp_path, ["--only", "typecheck"], runner=runner)
    assert code == 1
    text = "\n".join(said)
    assert "FAILED: web typecheck" in text and "error 29" in text and "error 5\n" not in text + "\n"  # the last 15 lines, not the whole log


def test_main_returns_2_and_says_why_when_git_cannot_be_read(tmp_path):
    def broken(repo):
        raise RuntimeError("no git here")

    code, said = main_with(tmp_path, ["--quick"], git=broken)
    assert code == 2 and "no git here" in "\n".join(said)


def test_a_quick_run_exits_0_but_says_it_is_not_all_gates(tmp_path):
    code, said = main_with(tmp_path, ["--quick"])
    assert code == 0 and "NOT ALL GATES" in said[-1] and "backend tests is partial (real-git tests left out)" in said[-1]


def test_the_default_output_is_flushed_line_by_line_so_a_redirected_run_can_be_followed(monkeypatch):
    # Python holds output back when it goes to a file or a pipe: a Monitor on a 20-minute run would see nothing until the end.
    class Out:
        def __init__(self):
            self.chunks, self.flushes = [], 0

        def write(self, text):
            self.chunks.append(text)
            return len(text)

        def flush(self):
            self.flushes += 1

    out = Out()
    monkeypatch.setattr("sys.stdout", out)
    gates.say_now("[12:00:00] START web typecheck")
    assert "".join(out.chunks) == "[12:00:00] START web typecheck\n" and out.flushes >= 1


def test_the_run_folder_is_new_every_run(tmp_path):
    first = gates.make_run_dir(tmp_path, COMMIT)
    second = gates.make_run_dir(tmp_path, COMMIT)
    assert first != second and first.is_dir() and second.is_dir() and first.parent == second.parent == tmp_path / "skillforge-gates"
    assert COMMIT in first.name


def test_the_linux_script_fetches_every_grammar_before_pytest_and_tries_again_when_one_failed():
    """The grammar pack downloads a grammar the first time a test needs it; a network that failed at that moment skipped tests with a reason nobody listed. `languages --download-all`
    exits 0 even when a grammar failed (it prints a FAIL line), so the retry reads the FAIL lines, not the exit code."""
    script = (gateskit.SCRIPTS / "linux-tests.ps1").read_text(encoding="utf-8")
    assert "for i in 1 2 3; do python -m skillforge languages --download-all" in script
    assert "grep -q '^FAIL'" in script and "|| break" in script
    assert script.index("languages --download-all") < script.index("python -m pytest $PytestArgs")
    assert not re.search(r"\$i\b", script.split("docker run")[1]), "PowerShell would fill in $i before the shell sees it"
    doc = (gateskit.SCRIPTS.parent / "docs" / "linux-tests.md").read_text(encoding="utf-8")
    assert "languages --download-all" in doc and "up to three tries" in doc
