"""Run every gate of this repository with one command and get one honest answer (slice CC, docs/run-every-gate.md).

    C:\\dev\\venvs\\aiskills\\Scripts\\python.exe scripts\\gates.py            # typecheck, web tests, backend, browser, Linux git: about 25 minutes
    ... scripts\\gates.py --quick                                              # typecheck, web tests, backend without the real-git tests: about 8 minutes
    ... scripts\\gates.py --live                                               # the full set plus the opt-in live tests: about 25 minutes more
    ... scripts\\gates.py --only web,backend --fail-fast

A gate is "passed" only if it ran and its result was read (gates_core.py). The exit code is 0 only when every chosen gate passed, 1 when one failed, 2 when one did not run or was unclear.
It runs the gates one after another, starts nothing but the gates' own commands, never commits or pushes, and never touches a port the owner's own servers use.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import gates_core as core
import gates_run as runmod

REPO = Path(__file__).resolve().parents[1]
GATE_IDS = ("typecheck", "web", "backend", "browser", "linux", "live")
GATES = {"typecheck": "web typecheck", "web": "web unit tests", "backend": "backend tests", "browser": "browser (Edge)", "linux": "Linux git", "live": "live tests"}
DEFAULT_SET = ("typecheck", "web", "backend", "browser", "linux")
QUICK_SET = ("typecheck", "web", "backend")
UI_PORT, API_PORT = 3100, 8100  # side ports: the owner's own servers use 3000 and 8000 and are never touched
TAIL_LINES = 15


def _no_counts() -> core.Counts | None:
    return None


@dataclass(frozen=True)
class Step:
    name: str
    argv: tuple[str, ...]
    cwd: Path
    env: Mapping[str, str]  # added to the whole environment the command was given
    timeout: float


@dataclass(frozen=True)
class Plan:
    steps: tuple[Step, ...]  # run in order; the gate stops at the first that fails, and the LAST one is the one judged
    read: Callable[[], core.Counts | None] = _no_counts  # what the last step reported (the paths it reads are fixed when the plan is made)
    expects_counts: bool = True  # False: only the exit code counts (the type check)
    live: bool = False
    partial: str = ""
    check: Callable[[str], str | None] | None = None  # given the commit HEAD is on; a reason to call a passed run unclear


def log_path(run_dir: Path, gate_id: str, step_name: str) -> Path:
    return run_dir / f"{gate_id}-{step_name}.log"


def _read_file(path: Path, reader: Callable[[str], core.Counts | None]) -> core.Counts | None:
    text = core.read_capped(path)
    return reader(text) if text is not None else None


def _edge_installed() -> bool:
    for key, fallback in (("ProgramFiles(x86)", r"C:\Program Files (x86)"), ("ProgramFiles", r"C:\Program Files")):
        if (Path(os.environ.get(key, fallback)) / "Microsoft" / "Edge" / "Application" / "msedge.exe").is_file():
            return True
    return False


def plan_for(gate_id: str, *, python: str, repo: Path, run_dir: Path, quick: bool, which: Callable[[str], str | None], port_free: Callable[[int], bool], changed: int,
             edge_present: Callable[[], bool], environ: Mapping[str, str]) -> Plan | str:
    """What to run for one gate, or (a string) why it cannot run now. Every command is an argument list: a path with spaces needs no quoting."""
    frontend, backend = repo / "frontend", repo / "backend"
    telemetry = {"NEXT_TELEMETRY_DISABLED": "1"}
    npm = which("npm") or ""
    if gate_id in ("typecheck", "web", "browser") and not npm:
        return "npm was not found on the PATH"
    if gate_id == "typecheck":
        return Plan((Step("typecheck", (npm, "run", "typecheck"), frontend, telemetry, 900),), expects_counts=False)
    if gate_id == "web":
        report = run_dir / "web.json"
        argv = (npm, "test", "--", "--reporter=default", "--reporter=json", f"--outputFile.json={report}")
        return Plan((Step("tests", argv, frontend, telemetry, 1800),), read=lambda: _read_file(report, core.read_vitest_json))
    if gate_id == "backend":
        report = run_dir / "backend.xml"
        argv = (python, "-m", "pytest", "-n", "6", f"--junitxml={report}") + (("-m", "not real_git") if quick else ())
        return Plan((Step("tests", argv, backend, {}, 7200),), read=lambda: _read_file(report, core.read_junit), partial="real-git tests left out" if quick else "")
    if gate_id == "browser":
        node = which("node")
        if not node:
            return "node was not found on the PATH"
        for port in (UI_PORT, API_PORT):
            if not port_free(port):
                return f"port {port} is in use: the browser suite is never run on a port something else owns"
        if not edge_present() and not environ.get("E2E_BROWSER_CHANNEL"):
            return "Microsoft Edge was not found (set E2E_BROWSER_CHANNEL=chrome to use Chrome)"
        build = Step("build", (npm, "run", "build"), frontend, telemetry | {"NEXT_PUBLIC_API_URL": f"http://127.0.0.1:{API_PORT}"}, 900)  # the UI is built for the side API address
        e2e = Step("e2e", (node, "e2e/run.mjs"), frontend, telemetry | {"E2E_UI_PORT": str(UI_PORT), "E2E_API_PORT": str(API_PORT), "SKILLFORGE_PYTHON": python}, 3600)
        e2e_log = log_path(run_dir, "browser", "e2e")
        return Plan((build, e2e), read=lambda: core.read_e2e_final_line(core.read_tail(e2e_log)))
    if gate_id == "linux":
        if changed:
            return f"{changed} uncommitted change(s): this gate tests the last commit, not the files on disk. Commit, then run: python scripts\\gates.py --only linux"
        powershell = which("powershell")
        if not which("wsl") or not powershell:
            return "wsl and powershell are needed to run the tests on Linux (Docker in WSL, docs/linux-tests.md) and one was not found on the PATH"
        log = log_path(run_dir, "linux", "tests")
        script = repo / "scripts" / "linux-tests.ps1"

        def tested_head(commit: str) -> str | None:
            tested = core.read_linux_commit(core.read_capped(log) or "")
            if tested is None:
                return "the log does not say which commit was tested"
            return None if tested == commit else f"it tested commit {tested}, but HEAD is {commit}"

        step = Step("tests", (powershell, "-NoProfile", "-File", str(script), "-PytestArgs", "-n 6"), repo, {}, 3600)
        return Plan((step,), read=lambda: core.read_linux_counts(core.read_capped(log) or ""), check=tested_head)
    if gate_id == "live":
        files = sorted(path.name for path in (backend / "tests").glob("test_*_live.py"))
        if not files:
            return "no live test files were found (backend/tests/test_*_live.py)"
        report = run_dir / "live.xml"
        argv = (python, "-m", "pytest", *(f"tests/{name}" for name in files), f"--junitxml={report}")
        return Plan((Step("tests", argv, backend, {"SKILLFORGE_LIVE_NETWORK": "1"}, 3600),), read=lambda: _read_file(report, core.read_junit), live=True)
    raise ValueError(f"unknown gate {gate_id!r}")


def choose_set(*, quick: bool, live: bool, only: Sequence[str] | None) -> tuple[tuple[str, ...], dict[str, str]]:
    """(the gates to run, in the usual order; the reason for every gate that is not in the set)."""
    base: list[str] = list(only) if only is not None else list(QUICK_SET if quick else DEFAULT_SET)
    if live:
        base.append("live")
    selected = tuple(gate for gate in GATE_IDS if gate in base)
    left_out = {}
    for gate in GATE_IDS:
        if gate in selected:
            continue
        if only is not None:
            left_out[gate] = "not in --only"
        elif gate == "live":
            left_out[gate] = "you did not ask for --live"
        else:
            left_out[gate] = "left out by --quick"
    return selected, left_out


def say_now(line: str) -> None:
    """Print one line and flush it. Python holds output back when it goes to a file or a pipe, and a 20-minute run that a Monitor cannot see until it ends is no use."""
    print(line, flush=True)


def _now() -> str:
    return time.strftime("%H:%M:%S")


def _not_run(gate_id: str, reason: str, *, selected: bool) -> core.GateResult:
    return core.GateResult(id=gate_id, title=GATES[gate_id], state=core.NOT_RUN, detail=reason, seconds=0.0, selected=selected)


def _command_text(plan: Plan) -> str:
    text = " && ".join(" ".join(step.argv) for step in plan.steps)
    return text if len(text) <= 140 else text[:137] + "..."


def _run_plan(gate_id: str, plan: Plan, *, commit: str, run_dir: Path, environ: Mapping[str, str], runner, say: Callable[[str], None]) -> core.GateResult:
    title = GATES[gate_id]
    say(f"[{_now()}] START {title}: {_command_text(plan)}")
    seconds, log = 0.0, run_dir
    verdict = core.Verdict(core.UNCLEAR, "no step was run")  # never shown: a plan has at least one step, and this is not green either
    counts = None
    for index, step in enumerate(plan.steps):
        log = log_path(run_dir, gate_id, step.name)
        outcome = runner(step.argv, cwd=step.cwd, env={**environ, **step.env}, log=log, timeout=step.timeout)
        seconds += outcome.seconds
        if index < len(plan.steps) - 1:  # a step before the last (the browser build) must succeed for the next one to mean anything
            if outcome.timed_out or outcome.exit_code != 0:
                why = "timed out" if outcome.timed_out else f"failed (exit code {outcome.exit_code})"
                verdict = core.Verdict(core.FAILED, f"the {step.name} step {why}")
                break
            continue
        counts = plan.read() if plan.expects_counts else None
        verdict = core.judge(outcome.exit_code, counts, timed_out=outcome.timed_out, expects_counts=plan.expects_counts, live=plan.live, gate=gate_id)
        if verdict.state == core.PASSED and plan.check:
            reason = plan.check(commit)
            if reason:
                verdict = core.Verdict(core.UNCLEAR, reason)
    notes = tuple(f"{number:,} x {reason}" for reason, number in counts.skip_reasons) if counts else ()
    say(f"[{_now()}] END   {title}: {verdict.state} ({verdict.detail}) in {core.clock(seconds)}")
    return core.GateResult(id=gate_id, title=title, state=verdict.state, detail=verdict.detail, seconds=seconds, selected=True, partial=plan.partial, skip_notes=notes, log=str(log))


def run_gates(selected: Sequence[str], *, left_out: Mapping[str, str], fail_fast: bool, commit: str, python: str, repo: Path, run_dir: Path, quick: bool, changed: int,
              environ: Mapping[str, str], which=shutil.which, port_free=runmod.port_is_free, edge_present=_edge_installed, runner=runmod.run_process,
              say: Callable[[str], None] = say_now) -> list[core.GateResult]:
    """Every gate, in the usual order, one after another. A gate outside the set is "not run" with its reason; a chosen gate that cannot start is "not run" with its reason; a Ctrl-C ends the
    gate that was running and marks it and every later chosen gate "not run: interrupted"; with `fail_fast` the first failed gate does the same with "stopped after a failure"."""

    def emit(line: str) -> None:
        say(core.ascii_only(line))

    results: list[core.GateResult] = []
    halted = ""
    for gate_id in GATE_IDS:
        if gate_id not in selected:
            results.append(_not_run(gate_id, left_out.get(gate_id, "not in this set"), selected=False))
            continue
        if halted:
            results.append(_not_run(gate_id, halted, selected=True))
            continue
        plan = plan_for(gate_id, python=python, repo=repo, run_dir=run_dir, quick=quick, which=which, port_free=port_free, changed=changed, edge_present=edge_present, environ=environ)
        if isinstance(plan, str):
            emit(f"[{_now()}] SKIP  {GATES[gate_id]}: {plan}")
            results.append(_not_run(gate_id, plan, selected=True))
            continue
        try:
            result = _run_plan(gate_id, plan, commit=commit, run_dir=run_dir, environ=environ, runner=runner, say=emit)
        except KeyboardInterrupt:
            emit(f"[{_now()}] END   {GATES[gate_id]}: interrupted")
            halted = "interrupted"
            results.append(_not_run(gate_id, halted, selected=True))
            continue
        results.append(result)
        if fail_fast and result.state == core.FAILED:
            halted = "stopped after a failure"
    return results


def _ids(text: str) -> tuple[str, ...]:
    ids = tuple(part.strip() for part in text.split(",") if part.strip())
    unknown = [gate for gate in ids if gate not in GATE_IDS]
    if unknown or not ids:
        raise argparse.ArgumentTypeError(f"unknown gate(s): {', '.join(unknown) or '(none given)'}. The gates are: {', '.join(GATE_IDS)}")
    return ids


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="gates.py", description="Run every gate and say honestly what passed, what failed and what did not run.")
    parser.add_argument("--quick", action="store_true", help="typecheck, web tests and the backend without the real-git tests (about 8 minutes); NOT the full check before a commit")
    parser.add_argument("--live", action="store_true", help="also run the opt-in live tests (real Docker sandbox, real network)")
    parser.add_argument("--only", type=_ids, default=None, metavar="a,b", help=f"only these gates ({', '.join(GATE_IDS)})")
    parser.add_argument("--fail-fast", action="store_true", help="stop after the first failed gate (the rest are listed as not run)")
    return parser.parse_args(argv)


def make_run_dir(base: Path, commit: str) -> Path:
    """A new folder for this run's logs and summary.json, under the system temp folder (never inside the repository). `mkdtemp` makes the name unique, so a report from an earlier run can never be read."""
    root = base / "skillforge-gates"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{datetime.now():%Y%m%d-%H%M%S}-{commit}-", dir=root))


def main(argv: Sequence[str] | None = None, *, runner=runmod.run_process, git=runmod.git_state, base: Path | None = None, which=shutil.which, port_free=runmod.port_is_free,
         edge_present=_edge_installed, environ: Mapping[str, str] | None = None, say: Callable[[str], None] = say_now, repo: Path = REPO, python: str = sys.executable) -> int:
    args = parse_args(argv)
    environ = dict(os.environ) if environ is None else environ

    def emit(line: str) -> None:
        say(core.ascii_only(line))

    try:
        commit, changed = git(repo)
    except RuntimeError as problem:
        emit(f"Cannot start: {problem}")
        return 2
    selected, left_out = choose_set(quick=args.quick, live=args.live, only=args.only)
    run_dir = make_run_dir(base or Path(tempfile.gettempdir()), commit)
    emit(core.header_line(commit, changed))
    emit(f"Logs and summary.json: {run_dir}")
    with runmod.keep_awake():
        results = run_gates(selected, left_out=left_out, fail_fast=args.fail_fast, commit=commit, python=python, repo=repo, run_dir=run_dir, quick=args.quick, changed=changed,
                            environ=environ, which=which, port_free=port_free, edge_present=edge_present, runner=runner, say=say)
    code = core.exit_code_for(results)
    final = core.final_line(results, commit)
    for item in results:
        if item.selected and item.state in (core.FAILED, core.UNCLEAR) and item.log:
            tail = [line for line in core.read_tail(Path(item.log), 8192).splitlines() if line.strip()][-TAIL_LINES:]
            emit("")
            emit(f"The end of the log of {item.title} ({item.log}):")
            for line in tail:
                emit("    " + line.rstrip())
    emit("")
    emit(core.render_table(results))
    emit("")
    emit(final)
    (run_dir / "summary.json").write_text(json.dumps(core.summary_dict(results, commit, changed, code, final), indent=2), encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
