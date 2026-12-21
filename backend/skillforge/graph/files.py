"""Find the source files of a repository."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from .gitenv import GIT_FAILURES, run_git
from .languages import language_of_path
from .tsconfig import CONFIG_NAMES

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build", "out", ".next",
    ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "target", "coverage", ".ria", "workspace-data",
    "site-packages", "vendor", "obj", ".gradle", ".idea", "Pods", ".dart_tool", ".build",
}
# Usually build output, but a Python package with one of these names is source code (this project's own
# `skillforge/build/` is one). Real output never has an `__init__.py` directly inside: setuptools puts it under `build/lib/`.
PACKAGE_NAMED = {"build", "dist", "out"}
MAX_BYTES = 1_000_000


def language_of(path: str) -> str | None:
    """Grammar name of a source file (python, java, go, ...), or None when it is not a programming language we know."""
    return language_of_path(path)


def is_test_path(path: str) -> bool:
    p = PurePosixPath(path.lower())
    name = p.name
    if any(part in {"tests", "test", "__tests__", "spec", "specs"} for part in p.parts[:-1]):
        return True
    return (
        name == "conftest.py"
        or name.startswith("test_")
        or name.endswith((
            "_test.py", "_test.go", "_test.rs", "_spec.rb", "test.java", "tests.java", "test.kt", "tests.kt",
            "tests.cs", "test.cs", "test.php", "_test.c", "_test.cpp", "_test.cc",
        ))
        or ".test." in name
        or ".spec." in name
    )


# Folders of tests and of test scaffolding: end-to-end suites, fixtures, mocks. `is_test_path` is left as it is (test counts, risk and coverage all
# depend on it); this wider rule is only for deciding that an import written in such a folder says nothing about how the project works.
TEST_SUPPORT_DIRS = frozenset({"e2e", "test", "tests", "__tests__", "spec", "specs", "fixtures", "mocks", "__mocks__", "testing"})


def is_test_support_path(path: str) -> bool:
    """Whether a file sits inside a folder of tests or test scaffolding (an end-to-end suite, fixtures, mocks, a test server). Only a whole folder
    name counts: `e2e-tools/` does not, and neither does a file that is itself called `e2e.py`. Case does not matter."""
    return any(part.lower() in TEST_SUPPORT_DIRS for part in path.split("/")[:-1])


def _git_files(root: Path) -> list[str] | None:
    # `run_git` keeps a folder inside the data folder from seeing a repository above it, and a repository's own settings cannot start a program here (docs/guarded-git-reads.md)
    try:
        inside = run_git(root, "rev-parse", "--is-inside-work-tree", timeout=30)
        if inside.returncode != 0 or inside.stdout.decode("utf-8", "replace").strip() != "true":
            return None
        out = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", timeout=120)
    except GIT_FAILURES:
        return None
    if out.returncode != 0:
        return None
    return [p for p in out.stdout.decode("utf-8", errors="replace").split("\0") if p]


def _is_package(folder: Path) -> bool:
    return (folder / "__init__.py").is_file()


def _skipped(root: Path, folders: tuple[str, ...]) -> bool:
    """True when a file sits under a folder that is skipped (dependencies, caches, build output)."""
    for i, part in enumerate(folders):
        if part in SKIP_DIRS and not (part in PACKAGE_NAMED and _is_package(root.joinpath(*folders[: i + 1]))):
            return True
    return False


def _walk_files(root: Path) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS or (d in PACKAGE_NAMED and _is_package(Path(dirpath, d)))]
        for name in filenames:
            rel = Path(dirpath, name).relative_to(root).as_posix()
            found.append(rel)
    return found


def discover(root: Path, focus: str | None = None) -> list[str]:
    """Relative POSIX paths of the parseable source files under `root`, sorted."""
    return discover_with_configs(root, focus)[0]


class Discovery(NamedTuple):
    sources: list[str]  # the source files that will be read
    configs: list[str]  # the tsconfig.json and jsconfig.json files of the whole repository
    too_big: list[str]  # source files that would have been read but are over MAX_BYTES: said in the graph's notes, never skipped silently


def discover_with_configs(root: Path, focus: str | None = None) -> tuple[list[str], list[str]]:
    """The source files (as `discover`) and, from the same pass, the `tsconfig.json` and `jsconfig.json` files of the whole repository.
    The configs are never narrowed by `focus`: the one that tells how `@/` is spelled sits above the folder a person focuses on."""
    found = discover_all(root, focus)
    return found.sources, found.configs


def focus_prefix_of(focus: str | None) -> str:
    """The folder (or file) a focus names, as a path relative to the repository with `/` (`pkg\\a\\`, `/pkg/a` and ` pkg/a ` are all `pkg/a`).
    One reading for `discover_all` and for the gap filter in `build_graph`, so what is read and what is judged can never differ. "" means no focus."""
    return (focus or "").strip().replace("\\", "/").strip("/")


def discover_all(root: Path, focus: str | None = None) -> Discovery:
    """One pass over the repository: the source files, the config files (see `discover_with_configs`), and the source files left out for their size.
    A file is counted as too big only when it would otherwise have been read: in the focus, outside a skipped folder, and in a language we know."""
    candidates = _git_files(root)
    if candidates is None:
        candidates = _walk_files(root)
    focus_prefix = focus_prefix_of(focus)
    kept: list[str] = []
    configs: list[str] = []
    too_big: list[str] = []
    for rel in candidates:
        rel = rel.replace("\\", "/")
        if PurePosixPath(rel).name in CONFIG_NAMES and not _skipped(root, PurePosixPath(rel).parts[:-1]):
            configs.append(rel)
        if language_of(rel) is None:
            continue
        if _skipped(root, PurePosixPath(rel).parts[:-1]):
            continue
        if focus_prefix and not (rel == focus_prefix or rel.startswith(focus_prefix + "/")):
            continue
        full = root / rel
        try:
            if not full.is_file():
                continue
            if full.stat().st_size > MAX_BYTES:
                too_big.append(rel)
                continue
        except OSError:
            continue
        kept.append(rel)
    return Discovery(sorted(set(kept)), sorted(set(configs)), sorted(set(too_big)))
