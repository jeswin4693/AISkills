"""Slice CQ, task 5: the packages are fully locked.

`requirements.txt` pins the 16 packages the code uses directly; the packages THOSE need used to float, so a fresh install could pull newer ones than the machine the tests ran on.
`backend/constraints.txt` pins every package of the tested environment (`uv pip freeze` of the venv), and the install commands in the README use it with `-c` (a constraint pins a package only if
something installs it, so a Windows-only package in the file does not break a Linux install). Offline: this reads files and the installed package list.
"""

from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
CONSTRAINTS = BACKEND / "constraints.txt"
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\s;#]+)\s*(?:#.*)?$")


def normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-r ", "-c ")):
            continue
        match = PIN.match(line)
        assert match, f"{path.name}: not an exact pin (name==version): {line!r}"
        found[normal(match[1])] = match[2]
    return found


def test_the_file_exists_and_every_line_is_an_exact_pin():
    assert CONSTRAINTS.is_file(), "backend/constraints.txt is missing: make it with `uv pip freeze --python C:\\dev\\venvs\\aiskills\\Scripts\\python.exe`"
    assert len(pins(CONSTRAINTS)) > 40  # the 16 direct packages and everything under them


def test_every_package_of_the_requirements_files_is_pinned_the_same_in_the_constraints():
    locked = pins(CONSTRAINTS)
    for name in ("requirements.txt", "requirements-dev.txt"):
        for package, version in pins(BACKEND / name).items():
            assert locked.get(package) == version, f"{name} pins {package}=={version} but constraints.txt says {locked.get(package)!r}"


def test_the_constraints_are_the_versions_that_the_tests_ran_on():
    """Where the environment is the one the file was made from (Windows, the venv), EVERY pin that is installed must be the installed version; elsewhere (the Linux image installs without the
    file) only the exactly pinned direct packages are compared, because a package underneath may be a different version there."""
    locked = pins(CONSTRAINTS)
    direct = {**pins(BACKEND / "requirements.txt"), **pins(BACKEND / "requirements-dev.txt")}
    wrong = []
    for package, version in locked.items():
        if sys.platform != "win32" and package not in direct:
            continue
        try:
            installed = metadata.version(package)
        except metadata.PackageNotFoundError:
            continue  # a package this machine does not have (a Windows-only one on Linux): a constraint pins a package only if something installs it
        if installed != version:
            wrong.append(f"{package}: constraints.txt says {version}, installed {installed}")
    assert wrong == [], f"the constraints file is not the tested set (make it again with uv pip freeze): {wrong}"


def test_the_readme_install_commands_use_the_constraints_file_and_the_notes_no_longer_say_not_locked():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    installs = [line for line in readme.splitlines() if "uv pip install" in line and "requirements-dev.txt" in line]
    assert len(installs) >= 2, "the README has an install command and an update step that install the packages"
    for line in installs:
        assert "-c backend\\constraints.txt" in line, f"this install command does not use the constraints file: {line.strip()}"
    notes = " ".join((ROOT / "docs" / "environment-notes.md").read_text(encoding="utf-8").split())
    assert "not** locked" not in notes and "there is no lock file for Python" not in notes
    assert "backend/constraints.txt" in notes


def test_the_linux_test_image_installs_with_the_constraints_and_is_rebuilt_when_they_change():
    """The Linux gate must run on the same packages as the Windows gates: the image installs with `-c`, copies the file in, and its tag changes when the file does."""
    dockerfile = (ROOT / "scripts" / "linux-tests" / "Dockerfile").read_text(encoding="utf-8")
    script = (ROOT / "scripts" / "linux-tests.ps1").read_text(encoding="utf-8")
    assert "COPY requirements.txt requirements-dev.txt constraints.txt /tmp/req/" in dockerfile
    assert "-r /tmp/req/requirements-dev.txt -c /tmp/req/constraints.txt" in dockerfile
    assert '(Join-Path $backend "constraints.txt")' in script.split("$tag = ")[1].split("\n")[0], "the image tag must hash constraints.txt, or a changed file would reuse the old image"
    assert 'Join-Path $backend "constraints.txt"' in script.split("Copy-Item (Join-Path $backend")[1].split("\n")[0], "constraints.txt must be copied next to the Dockerfile"
    notes = " ".join((ROOT / "docs" / "linux-tests.md").read_text(encoding="utf-8").split())
    assert "backend/constraints.txt" in notes
