"""Slice BP, task 5: the Node copier leaves out packages that are for another system (`conductor/install_assets/copy_tree.js`, docs/yarn-pnpm.md).

A Yarn lockfile does not say which system a package is for, so the written npm lockfile cannot say it either, and `npm ci` installs the native binaries of EVERY system (26 copies of esbuild alone, 389 MB for
a small project). Each package's own `package.json` does say it (`os`, `cpu`, `libc`), so the copier, which runs once after the install and decides what the tests are given, drops what the system the
tests run on could never load. These tests run the real copier with the real `node` of this machine and ask it which system that is, so they hold on Windows and on Linux alike.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ASSETS = Path(__file__).parent.parent / "skillforge" / "conductor" / "install_assets"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed here")


def node_says(expression: str) -> str:
    return subprocess.run(["node", "-p", expression], capture_output=True, text=True, check=True).stdout.strip()


# Asked only when node exists: this line runs when the file is IMPORTED, before the skip marker above can take effect, so without the guard a machine with no node
# (the Linux test container) failed at collection instead of skipping.
PLATFORM, ARCH = (node_says("process.platform"), node_says("process.arch")) if shutil.which("node") else ("", "")


def package(root: Path, rel: str, manifest: dict | str | None = None, files: tuple[str, ...] = ("index.js",)) -> None:
    folder = root / rel
    folder.mkdir(parents=True, exist_ok=True)
    if manifest is not None:
        (folder / "package.json").write_text(manifest if isinstance(manifest, str) else json.dumps(manifest), encoding="utf-8")
    for name in files:
        (folder / name).write_text(f"// {rel}\n", encoding="utf-8")


def copy(tmp_path: Path) -> tuple[subprocess.CompletedProcess, Path]:
    done = subprocess.run(["node", str(ASSETS / "copy_tree.js"), str(tmp_path / "node_modules"), str(tmp_path / "out")], capture_output=True, text=True)
    return done, tmp_path / "out"


def kept(out: Path) -> set[str]:
    return {str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file()}


def test_a_package_for_another_os_is_left_out_with_all_its_files_and_the_count_is_said(tmp_path: Path):
    nm = tmp_path / "node_modules"
    package(nm, "good", {"name": "good"})
    package(nm, "foreign", {"name": "foreign", "os": ["plan9"]}, files=("index.js", "deep.js"))
    done, out = copy(tmp_path)
    assert done.returncode == 0, done.stderr
    assert kept(out) == {"good/index.js", "good/package.json"}
    lines = done.stdout.strip().splitlines()
    assert lines[-2:] == ["NOT FOR THIS SYSTEM 1", "COPIED 2 SKIPPED 0"]


def test_a_package_for_another_cpu_is_left_out(tmp_path: Path):
    nm = tmp_path / "node_modules"
    package(nm, "a", {"name": "a", "cpu": ["plan9-cpu"]})
    package(nm, "b", {"name": "b", "cpu": [ARCH]})
    done, out = copy(tmp_path)
    assert kept(out) == {"b/index.js", "b/package.json"} and "NOT FOR THIS SYSTEM 1" in done.stdout


@pytest.mark.parametrize(
    ("field", "value", "left_out"),
    [
        ("os", [PLATFORM], False),
        ("os", [PLATFORM, "plan9"], False),
        ("os", ["plan9"], True),
        ("os", [f"!{PLATFORM}"], True),
        ("os", ["!plan9"], False),
        ("os", ["!plan9", "!plan8"], False),
        ("os", [f"!plan9", f"!{PLATFORM}"], True),
        ("os", PLATFORM, False),
        ("os", "plan9", True),
        ("os", ["any"], False),
        ("cpu", [ARCH], False),
        ("cpu", [f"!{ARCH}"], True),
        ("os", [], False),
        ("os", ["!plan8", "plan9"], True),  # a list with a name that must match, and nothing matches: out, however many names it blocks
        ("os", ["!plan8", PLATFORM], False),
        ("cpu", ["!plan8", "plan9-cpu"], True),
    ],
)
def test_the_lists_mean_what_npm_says_they_mean(tmp_path: Path, field: str, value, left_out: bool):
    package(tmp_path / "node_modules", "p", {"name": "p", field: value})
    done, out = copy(tmp_path)
    assert (kept(out) == set()) is left_out, done.stdout


@pytest.mark.parametrize("manifest", ["not json", "[]", "null", '"text"', '{"os": 5}', '{"os": [1, 2]}', '{"os": {"a": 1}}', '{"cpu": null}', "", "{" * 1000])
def test_a_manifest_that_cannot_be_used_never_stops_a_package_from_being_copied(tmp_path: Path, manifest: str):
    package(tmp_path / "node_modules", "p", manifest)
    done, out = copy(tmp_path)
    assert done.returncode == 0 and "p/index.js" in kept(out) and "NOT FOR THIS SYSTEM" not in done.stdout


def test_a_package_without_a_manifest_and_a_manifest_that_is_too_big_are_copied(tmp_path: Path):
    nm = tmp_path / "node_modules"
    package(nm, "bare", None)
    package(nm, "big", '{"os": ["plan9"], "pad": "' + "x" * 3_000_000 + '"}')
    done, out = copy(tmp_path)
    assert {"bare/index.js", "big/index.js"} <= kept(out) and "NOT FOR THIS SYSTEM" not in done.stdout


def test_only_the_root_of_a_package_is_judged_not_a_folder_inside_it(tmp_path: Path):
    """Packages keep test fixtures, examples and templates that are packages themselves. Only `node_modules/<name>`, `node_modules/@scope/<name>` and the same under another package's own
    `node_modules` are judged."""
    nm = tmp_path / "node_modules"
    package(nm, "host", {"name": "host"})
    package(nm, "host/test/fixtures/thing", {"name": "thing", "os": ["plan9"]})
    package(nm, "host/dist", {"name": "dist", "os": ["plan9"]})
    package(nm, "@scope", None, files=())
    done, out = copy(tmp_path)
    assert {"host/test/fixtures/thing/index.js", "host/dist/index.js"} <= kept(out) and "NOT FOR THIS SYSTEM" not in done.stdout


def test_a_scoped_package_and_a_package_inside_another_ones_node_modules_are_judged_too(tmp_path: Path):
    nm = tmp_path / "node_modules"
    package(nm, "@s/foreign", {"name": "@s/foreign", "os": ["plan9"]})
    package(nm, "@s/local", {"name": "@s/local"})
    package(nm, "host", {"name": "host"})
    package(nm, "host/node_modules/foreign", {"name": "foreign", "os": ["plan9"]})
    package(nm, "host/node_modules/@t/foreign", {"name": "@t/foreign", "cpu": ["plan9-cpu"]})
    package(nm, "host/node_modules/local", {"name": "local"})
    done, out = copy(tmp_path)
    assert kept(out) == {"@s/local/index.js", "@s/local/package.json", "host/index.js", "host/package.json", "host/node_modules/local/index.js", "host/node_modules/local/package.json"}
    assert "NOT FOR THIS SYSTEM 3" in done.stdout


def test_the_binary_folder_and_files_beside_the_packages_are_copied_as_before(tmp_path: Path):
    nm = tmp_path / "node_modules"
    package(nm, ".bin", None, files=("tool",))
    (nm / ".package-lock.json").write_text("{}", encoding="utf-8")
    done, out = copy(tmp_path)
    assert {".bin/tool", ".package-lock.json"} <= kept(out) and done.stdout.strip() == "COPIED 2 SKIPPED 0"


@pytest.mark.skipif(sys.platform != "linux", reason="libc is judged only on Linux, as npm does")
def test_a_package_for_the_other_libc_is_left_out_on_linux(tmp_path: Path):
    nm = tmp_path / "node_modules"
    package(nm, "gnu", {"name": "gnu", "libc": ["glibc"]})
    package(nm, "musl", {"name": "musl", "libc": ["musl"]})
    package(nm, "any", {"name": "any"})
    done, out = copy(tmp_path)
    glibc = node_says("Boolean(process.report.getReport().header.glibcVersionRuntime)") == "true"
    assert ("gnu/index.js" in kept(out)) is glibc and ("musl/index.js" in kept(out)) is (not glibc) and "any/index.js" in kept(out)


def test_the_copier_still_only_opens_reads_writes_and_makes_folders():
    text = (ASSETS / "copy_tree.js").read_text(encoding="utf-8")
    for forbidden in ("chmod", "chown", "utime", "rename", "symlink", "linkSync", "child_process", "exec", "eval", "require('http", "require('net", "require('https", "fetch("):
        assert forbidden not in text, forbidden
