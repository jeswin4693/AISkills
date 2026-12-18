"""Slice CK, task 6: no job swallows a stop (docs/stop-a-job.md).

A stop is `Cancelled`, a BaseException. The job runner is a thread pool and a pool swallows what a job does not catch: a job that is given a stop and does not catch it BY NAME would leave its row
`working` for ever while the page says "Stopping...". This test reads the code (with `ast`, never by searching for a word) and fails when a job that can receive a stop does not catch it, and when a
new job is added without anybody saying which of the two kinds it is.
"""

from __future__ import annotations

import ast
from pathlib import Path

BUILDER = Path(__file__).resolve().parent.parent / "skillforge" / "builder"

# Every function handed to `runner.submit` is one of these two kinds. A new job must be put in one of them on purpose.
CAN_RECEIVE_A_STOP = {"Builder._execute", "SuggestRuns._execute", "ScanRuns._execute", "TaskChecks._execute"}
NEVER_GIVEN_A_STOP = {
    "EvalRuns._execute": "Testing Lab runs have no stop in slice CK (the mechanism is built so a later slice can add one)",
    "TaskRuns._execute": "a task run has its own stop, saved in the database (`stop_requested`), and is not given a signal",
}


def submitted_targets(source: str) -> dict[str, ast.ClassDef]:
    """`Class.method` of every `self.runner.submit(self.method, ...)` in `source`, with the class it is in."""
    found: dict[str, ast.ClassDef] = {}
    for cls in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ClassDef)):
        for call in (n for n in ast.walk(cls) if isinstance(n, ast.Call)):
            f = call.func
            if not (isinstance(f, ast.Attribute) and f.attr == "submit" and isinstance(f.value, ast.Attribute) and f.value.attr == "runner" and call.args):
                continue
            first = call.args[0]
            if isinstance(first, ast.Attribute) and isinstance(first.value, ast.Name) and first.value.id == "self":
                found[f"{cls.name}.{first.attr}"] = cls
    return found


def method_of(cls: ast.ClassDef, name: str) -> ast.FunctionDef | None:
    return next((n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name), None)


def catches_by_name(func: ast.FunctionDef) -> bool:
    """Whether the function has an `except` clause that names `Cancelled` (alone or in a tuple). `except Exception` does not count (a stop is not one), and neither does `BaseException`."""
    for handler in (n for n in ast.walk(func) if isinstance(n, ast.ExceptHandler)):
        kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        if any(isinstance(k, ast.Name) and k.id == "Cancelled" for k in kinds):
            return True
    return False


def gives_a_stop(cls: ast.ClassDef) -> bool:
    """Whether the class makes a model copy that looks at a stop (`stoppable(...)` or `.with_stop(...)`)."""
    for call in (n for n in ast.walk(cls) if isinstance(n, ast.Call)):
        f = call.func
        if (isinstance(f, ast.Name) and f.id == "stoppable") or (isinstance(f, ast.Attribute) and f.attr in ("with_stop", "stoppable")):
            return True
    return False


def problems(targets: dict[str, ast.ClassDef]) -> list[str]:
    out: list[str] = []
    for name, cls in sorted(targets.items()):
        method = method_of(cls, name.split(".", 1)[1])
        if name in CAN_RECEIVE_A_STOP:
            if method is None or not catches_by_name(method):
                out.append(f"{name} can receive a stop but does not catch `Cancelled` by name: a thread pool would swallow it and its row would stay `working` for ever")
        elif name in NEVER_GIVEN_A_STOP:
            if gives_a_stop(cls):
                out.append(f"{name} is listed as never given a stop, but its class makes a stoppable model: move it to CAN_RECEIVE_A_STOP and make it catch `Cancelled`")
        else:
            out.append(f"{name} is handed to the job runner and is in neither list of this test: decide whether it can receive a stop (then it must catch `Cancelled` by name) or never gets one")
    for name in sorted((CAN_RECEIVE_A_STOP | NEVER_GIVEN_A_STOP.keys()) - targets.keys()):
        out.append(f"{name} is listed here but nothing hands it to the job runner any more: take it off the list")
    return out


def real_targets() -> dict[str, ast.ClassDef]:
    found: dict[str, ast.ClassDef] = {}
    for path in sorted(BUILDER.glob("*.py")):
        found.update(submitted_targets(path.read_text(encoding="utf-8")))
    return found


# ---- the finder and the checks, on small pieces of source --------------------------------------------------------------------------------------------


JOB = '''
class A:
    def go(self):
        self.runner.submit(self._execute, 1)
    def _execute(self, x):
        try:
            pass
        {handler}
'''


def check(handler: str) -> bool:
    cls = next(iter(submitted_targets(JOB.format(handler=handler)).values()))
    return catches_by_name(method_of(cls, "_execute"))


def test_the_finder_reports_the_method_a_class_submits_to_the_runner_and_nothing_else():
    assert set(submitted_targets(JOB.format(handler="except Cancelled:\n            pass"))) == {"A._execute"}
    assert submitted_targets("class B:\n    def go(self):\n        self.other.submit(self._x, 1)\n        self.runner.submit(print, 1)\n") == {}


def test_a_job_that_catches_the_stop_by_name_passes_and_one_that_does_not_fails():
    assert check("except Cancelled:\n            pass") is True
    assert check("except (Cancelled, KeyError):\n            pass") is True
    assert check("except Exception:\n            pass") is False, "a stop is not an Exception: this would never see it"
    assert check("except BaseException:\n            raise") is False, "not by name"
    assert check("except:\n            pass") is False


def test_a_job_in_neither_list_is_reported_and_so_is_a_list_entry_nothing_uses_any_more():
    new_job = submitted_targets(JOB.format(handler="except Cancelled:\n            pass"))
    reasons = problems(new_job)
    assert any("A._execute" in r and "neither list" in r for r in reasons)
    assert any("Builder._execute" in r and "nothing hands it" in r for r in reasons)


def test_a_job_listed_as_never_given_a_stop_must_not_make_a_stoppable_model():
    source = "class EvalRuns:\n    def go(self):\n        self.runner.submit(self._execute, 1)\n    def _execute(self, r):\n        p = stoppable(self.provider_for(r), None)\n"
    assert any("EvalRuns._execute" in r and "never given a stop" in r for r in problems(submitted_targets(source)))


# ---- the real code ---------------------------------------------------------------------------------------------------------------------------------


def test_every_job_handed_to_the_runner_is_listed_and_every_one_that_can_receive_a_stop_catches_it_by_name():
    targets = real_targets()
    assert {"Builder._execute", "SuggestRuns._execute", "ScanRuns._execute", "TaskChecks._execute", "EvalRuns._execute", "TaskRuns._execute"} <= targets.keys(), "the finder sees the real jobs"
    assert problems(targets) == []
