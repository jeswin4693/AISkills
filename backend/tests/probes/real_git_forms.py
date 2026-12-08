"""Not a test file (its name does not start with `test_`, so a normal run never collects it). `tests/test_real_git_marker.py` collects it by name, with `--collect-only`, to see which of its tests the
`real_git` marker lands on. Each function below is one way a test says "I start a real git": nothing in it ever runs.
"""

import pytest

GIT = pytest.mark.skipif(False, reason="git is not on this machine")


@GIT
def test_declared_with_a_decorator():
    pass


@pytest.mark.skipif(False, reason="git is not installed")
def test_declared_with_the_other_wording():
    pass


@pytest.mark.skipif(True, reason="git is not on this machine")
def test_declared_and_git_is_missing():
    pass


@pytest.mark.parametrize("x", [1, 2])
@GIT
def test_declared_and_parametrized(x):
    pass


class TestOneGroup:
    pytestmark = GIT

    def test_marked_by_its_class(self):
        pass


def test_needs_no_git():
    pass


@pytest.mark.skipif(False, reason="node is not installed here")
def test_needs_another_tool():
    pass
