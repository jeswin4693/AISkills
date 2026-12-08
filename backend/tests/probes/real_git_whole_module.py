"""Not a test file (see real_git_forms.py). A module that declares, once, that all of its tests start a real git (`pytestmark`), the way `test_task_commits.py` does."""

import pytest

pytestmark = pytest.mark.skipif(False, reason="git is not on this machine")


def test_first():
    pass


def test_second():
    pass
