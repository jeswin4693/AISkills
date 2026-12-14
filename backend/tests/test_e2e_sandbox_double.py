"""The browser suite's scripted sandbox takes everything the product's check runner may pass it (second walk).

`frontend/e2e/mock_server.py` has its own sandbox, `ScriptedChecks`, so the browser suite starts no container. The backend tests never read it, so when slice BT began passing a `cancel`
event on every check the double did not take it, every check in the browser suite died with a `TypeError` in the server log, and 49 browser steps failed: nobody saw it, because the
browser suite was not part of that slice's gates. The product was right; the double was stale. This test reads the double's source (it does not run it) and holds it to the
`CheckRunner` protocol, so the next change to that protocol fails HERE, in the quick backend run, and not in a browser run that few people start.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from skillforge.conductor.checks import CheckRunner

MOCK = Path(__file__).resolve().parents[2] / "frontend" / "e2e" / "mock_server.py"


def scripted_methods() -> dict[str, ast.FunctionDef]:
    tree = ast.parse(MOCK.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ScriptedChecks")
    return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}


def taken_by(fn: ast.FunctionDef) -> tuple[set[str], bool]:
    """The argument names a function accepts (without `self`), and whether it takes any other keyword (`**kwargs`)."""
    a = fn.args
    return {x.arg for x in [*a.posonlyargs, *a.args, *a.kwonlyargs]} - {"self"}, a.kwarg is not None


def test_the_double_is_where_the_test_looks():
    assert MOCK.is_file(), f"{MOCK} moved: this guard must follow it"
    assert {"status", "__call__", "install"} <= set(scripted_methods())


@pytest.mark.parametrize("method", ["status", "__call__", "install"])
def test_the_scripted_sandbox_takes_every_argument_the_product_passes(method):
    wanted = set(inspect.signature(getattr(CheckRunner, method)).parameters) - {"self"}
    taken, takes_any = taken_by(scripted_methods()[method])
    assert takes_any or wanted <= taken, f"ScriptedChecks.{method} does not take {sorted(wanted - taken)}: the product passes them to a runner, so every browser step that runs a check would fail"
