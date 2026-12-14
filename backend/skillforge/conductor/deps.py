"""The strict readers of what a check may install (slice AV, docs/install-packages.md).

A check can install a project's packages so its tests can run. Everything these readers accept is sent to a public registry by a container that has a network, so they accept very little:
no setup code runs at install (Python wheels only, npm with `--ignore-scripts`; those two flags are the install container's, not decided here), only public registries, and none of the project's
own pip or npm settings. This module is the HOST side of that: it reads the project's files and either returns a small, canonical, checked form of them or refuses in words. What it returns is
what the install container is given. It never hands over the project's own bytes: a requirements file is written again from the parts that were understood, and an npm lockfile is written again
from the parsed JSON (so a duplicate key or an odd spelling that two parsers read differently cannot reach npm).

Refusals name a file and a line and use fixed words; the only project text they ever show is a token that already matched a strict pattern (a package name, an option's name), never a line, so a
hostile file cannot put terminal escapes or a lookalike sentence on the page.

Python: `read_python` reads every top-level `requirements*.txt` in the chosen folder (and the files they include with `-r`, inside the folder, at most three levels deep) and the standard
`[project]` table of its `pyproject.toml` (slice BC: `dependencies` and the test-like groups, every string through the SAME requirement parser; nothing of the project is ever built or run).
Node: `read_node` reads `package.json` and `package-lock.json` (lockfile version 2 or 3) and checks that every package is a registry package with an integrity hash. A project that has `yarn.lock`
(Yarn 1) or `pnpm-lock.yaml` (version 9) instead gets it read by `lock_yarn.py` or `lock_pnpm.py` and written again as an npm lockfile (`lock_convert.py`, slice BP); that file then goes through
the very same checks, so what the install container is given is always an npm lockfile that passed them. A project with workspaces (slice BQ for npm, BR for Yarn and pnpm) gets one install of every
package's packages together; the list of workspace folders is read from where the project's own package manager keeps it, and pnpm's `workspace:` requests are written as plain version ranges.
`edits_dependencies` names the files of a proposed change that would change what is installed.
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Mapping, Sequence
from urllib.parse import unquote, urlsplit

from .actions import Refused, check_inside, plain_relative
from .lock_convert import ALIAS as _ALIAS
from .lock_convert import EXACT_VERSION as _EXACT_VERSION
from .lock_convert import INTEGRITY as _INTEGRITY
from .lock_convert import PACKAGE as _PACKAGE
from .lock_convert import PACKAGE_NAME as _PACKAGE_NAME
from .lock_convert import PLAIN_RANGE as _PLAIN_RANGE
from .lock_convert import RANGE as _RANGE
from .lock_convert import ConvertError, Member, layout
from .lock_pnpm import read_pnpm
from .lock_yarn import read_yarn
from .pnpm_workspace import MAX_BYTES as PNPM_WORKSPACE_MAX
from .pnpm_workspace import read_packages
from .semver import workspace_range
from .workspaces import Workspace, WorkspaceRefused, expand, matches, name_ok, read_patterns, same_folder, usable_on_windows

REQ_FILE_MAX = 200_000  # bytes of one requirements file
PACKAGE_JSON_MAX = 1_000_000  # bytes of package.json
LOCK_MAX = 12_000_000  # bytes of package-lock.json
PNPM_WORKSPACE = "pnpm-workspace.yaml"  # where pnpm keeps the list of workspace folders (slice BR); pnpm ignores the `workspaces` of package.json
_PNPM_LIST = "'packages' in 'pnpm-workspace.yaml'"  # what a refusal calls that list
MAX_LINE = 1_000  # characters of one requirement, after continuation lines are joined
MAX_REQUIREMENTS = 2_000  # distinct requirements in all
MAX_REQ_FILES = 20  # requirements files read in all, counting a file once for every time it is included
MAX_INCLUDE_DEPTH = 3  # `-r` inside `-r` inside `-r` inside a top-level file
MAX_PACKAGES = 20_000  # packages in a lockfile
MAX_JSON_DEPTH = 64  # nesting of containers in package.json or package-lock.json (real files stay under about 10)
MAX_REASONS = 10  # reasons kept in a refusal; the rest are counted
MAX_PROBLEMS = 200  # problems gathered while reading: a refusal shows ten, so more only cost time and memory (a hostile manifest of 950 KB made 38,000 of them, 20 manifests 760,000: 8 s and 278 MB)
PIPFILE = "Pipfile"  # the exact name pipenv reads
PYPROJECT = "pyproject.toml"  # the exact name; pip reads no other spelling
WANTED_GROUPS = frozenset({"test", "tests", "testing", "dev"})  # the groups of a pyproject.toml that are installed besides `dependencies`, compared after the standard name normalisation
MAX_NOT_READ = 10  # group names shown as "not read"; the rest are counted
NOT_READ_TOOLS = ("hatch", "pdm", "uv")  # tools whose own tables can hold lists of packages; said as `[tool.<name>]` when present, never read
OWN_NAME = "the project itself (listed by its own name)"
LEFT_OUT_UNREADABLE = f"{PYPROJECT} (could not be read)"  # said when a pyproject beside readable requirements files cannot be understood
LEFT_OUT_NOT_MERGED = f"{PYPROJECT} (not merged with the requirements files)"  # ...or would make their list worse
LEFT_OUT_PIPFILE_UNREADABLE = f"{PIPFILE} (could not be read)"
LEFT_OUT_PIPFILE_NOT_MERGED = f"{PIPFILE} (not merged with the requirements files)"
LEFT_OUT_REDIRECTED = "packages their own tool sends to another place (git, path, workspace or index)"  # slice BV: never asked of the public registry by name
LEFT_OUT_OPTIONAL = "optional packages"  # a Poetry package or group marked `optional`: Poetry does not install it by default either
LEFT_OUT_SETTINGS = "packages whose table has settings that are not read"  # a package table with a key we do not read (a python or platform limit, a pre-release switch)
LEFT_OUT_INDEX = "an extra package index (not used)"  # declared by the project; the install only ever asks the public registry
LEFT_OUT_OTHER_INDEX = "packages from a tool whose only package index is not pypi.org"  # the tool would take EVERY package from there, the install only asks the public registry
LEFT_OUT_TOOL_ENTRIES = "entries of a tool's own package table that could not be read"  # beside a standard list that installs: said, never a refusal
LEFT_OUT_ALREADY_LISTED = "limits for a package that is already listed (the first list decides)"  # a second file names a package the first one lists too
NOTHING_TO_INSTALL = "The package files list no packages that can be installed: every package they list is optional, is sent to another place by its own tool (git, path, workspace or index) or has settings that are not read."

# ---- the refusal ------------------------------------------------------------------------------------------------------------------------------


class DepsRefused(Exception):
    """The files cannot be installed as they are. `reasons` is what to tell the person: at most ten, then a line counting the rest."""

    def __init__(self, reasons: Iterable[str]) -> None:
        items = [str(reason) for reason in reasons] or ["These files cannot be installed."]
        if len(items) > MAX_REASONS:
            items = items[:MAX_REASONS] + [f"and {len(items) - MAX_REASONS} more problems"]
        super().__init__("; ".join(items))
        self.reasons: tuple[str, ...] = tuple(items)


class _Bad(Exception):
    """One line (or entry) that is not allowed; the message is fixed words."""


# ---- reading a file from the person's own folder ----------------------------------------------------------------------------------------------


def _folder(root: Path, folder: str) -> str:
    """The chosen folder in one plain form ("" is the project folder itself). A path that leaves the folder, goes through a link or is not plain is refused."""
    try:
        clean = plain_relative(folder, folder=True)
        check_inside(root, clean)
    except Refused as exc:
        raise DepsRefused([str(exc)]) from None
    return clean


def _read(root: Path, rel: str, limit: int, hint: str = "") -> bytes:
    """The bytes of one file inside the folder: not a link, not a folder, not a second name for a file elsewhere (a hard link), and no larger than `limit` (checked before it is read)."""
    clean = plain_relative(rel)
    path = check_inside(root, clean)
    if not os.path.lexists(path):
        raise Refused(f"'{clean}' does not exist.{hint}", policy=False)
    try:
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode):
            raise Refused(f"'{clean}' is not a file.", policy=False)
        if info.st_nlink > 1:
            raise Refused(f"'{clean}' has more than one name on disk (a hard link), so it may be a file from outside the folder and is not read.")
        if info.st_size > limit:
            raise Refused(f"'{clean}' is too large ({info.st_size:,} bytes; the most is {limit:,}).", policy=False)
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError as exc:
        raise Refused(f"'{clean}' could not be read.", policy=False) from exc
    if len(data) > limit:  # it grew while it was being read
        raise Refused(f"'{clean}' is too large (the most is {limit:,} bytes).", policy=False)
    return data


# ---- Python: requirements files ---------------------------------------------------------------------------------------------------------------

_REQ_FILE = re.compile(r"(?i)^requirements[A-Za-z0-9_.-]{0,60}\.txt\Z")
_COMMENT = re.compile(r"(?:^|\s)#.*\Z")  # pip's own rule: a # that starts the line or follows a space
_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
_REQUIREMENT = re.compile(rf"^({_NAME})\s*(?:\[([^\]]*)\])?\s*(.*)\Z")
_NAME_ONLY = re.compile(rf"^{_NAME}\Z")
_CLAUSE = re.compile(r"^(==|!=|<=|>=|~=|<|>) ?([A-Za-z0-9][A-Za-z0-9._*+!-]{0,49})\Z")  # `===` (any string) is not here on purpose
_MARKER = re.compile(r"^[A-Za-z0-9 ._'\"()<>=!~,*+-]{1,200}\Z")
_HASH = re.compile(r"^--hash=sha256:([0-9A-Fa-f]{64})\Z")
_INCLUDE = re.compile(r"^(?:-r|--requirement)(?: |=)(\S.*)\Z")
_SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}"
_INCLUDE_PATH = re.compile(rf"^{_SEGMENT}(?:/{_SEGMENT}){{0,9}}\Z")
_OPTION = re.compile(r"-{1,2}[A-Za-z][A-Za-z0-9-]{0,30}")


@dataclass(frozen=True)
class PythonDeps:
    """What the requirements files ask for, in one spelling: `text` is one requirement per line, sorted, names in their canonical form and no comments; `packages` counts the lines;
    `floating` is true when any line is not fixed by an exact version or hashes (so what it installs changes over time); `has_pytest` when pytest is among the names; `files` the files read;
    `not_read` what a `pyproject.toml` lists that was NOT installed (the names of the groups it did not read, at most ten and then "and N more", and fixed labels for Poetry's tables and for groups
    that build code makes), so the page cannot claim more than was done."""

    text: str
    packages: int
    floating: bool
    has_pytest: bool
    files: tuple[str, ...]
    not_read: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Req:
    line: str
    name: str
    exact: str  # the version, when the requirement is `==` one version with no wildcard
    marker: bool
    hashed: bool


def _logical_lines(text: str) -> list[tuple[int, str]]:
    """The lines as pip reads them: any line ending, a trailing backslash joins the next line (except on a comment line). The number is the physical line the logical line starts on."""
    physical = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines: list[tuple[int, str]] = []
    i = 0
    while i < len(physical):
        start, line = i + 1, physical[i]
        while line.endswith("\\") and not line.lstrip().startswith("#") and i + 1 < len(physical):
            i += 1
            line = line[:-1] + " " + physical[i]
        if line.endswith("\\"):  # a continuation with nothing after it
            line = line[:-1]
        lines.append((start, line))
        i += 1
    return lines


def _canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _option_name(text: str) -> str:
    found = _OPTION.match(text)
    return found.group(0) if found else "given"


def _parse_requirement(text: str) -> _Req:
    """One requirement line (comments gone, white space collapsed) as `name[extras]limits ; marker --hash=...`, or a refusal in fixed words."""
    head, separator, tail = text.partition(" --")
    hashes: list[str] = []
    if separator:
        for token in ("--" + tail).split(" "):
            found = _HASH.match(token)
            if not found:
                raise _Bad(f"the option {_option_name(token)} after a requirement is not allowed (only --hash=sha256:<64 hex digits>)")
            hashes.append(found.group(1).lower())
    requirement, semicolon, marker = head.partition(";")
    marker = marker.strip()
    if semicolon and not _MARKER.match(marker):
        raise _Bad("the environment marker after ';' is empty or holds characters that are not allowed")
    if any(word.startswith("-") for word in marker.split()):  # pip's parser reads `-e .` or `-C x=y` after a marker as an option; a hyphen INSIDE a word (a version, `win-32`) is fine
        raise _Bad("the environment marker holds a word that starts with '-', which could be read as an option")
    found = _REQUIREMENT.match(requirement.strip())
    if not found:
        if "://" in text or "@" in text or text.startswith(("git+", "svn+", "hg+", "bzr+", "file:")):
            raise _Bad("a package from an address or a path is not allowed (public registries only)")
        raise _Bad("this is not a plain requirement (a package name, optional extras, version limits and an environment marker)")
    name, extras_text, rest = found.group(1), found.group(2), found.group(3).strip()
    extras = ""
    if extras_text is not None:
        names = [part.strip() for part in extras_text.split(",")]
        if not names or not all(_NAME_ONLY.match(part) for part in names):
            raise _Bad("the extras in [ ] must be package-style names separated by commas")
        extras = "[" + ",".join(sorted({_canonical_name(part) for part in names})) + "]"
    clauses: list[tuple[str, str]] = []
    if rest:
        for piece in rest.split(","):
            clause = _CLAUSE.match(piece.strip())
            if not clause:
                raise _Bad("the version limits must be comma-separated pieces like >=1.2 or ==2.0 (=== and other forms are not allowed)")
            clauses.append((clause.group(1), clause.group(2)))
    exact = clauses[0][1] if len(clauses) == 1 and clauses[0][0] == "==" and "*" not in clauses[0][1] else ""
    canonical = _canonical_name(name) + extras + ",".join(op + version for op, version in clauses)
    if marker:
        canonical += " ; " + " ".join(marker.split())
    for digest in sorted(set(hashes)):
        canonical += f" --hash=sha256:{digest}"
    return _Req(canonical, _canonical_name(name), exact, bool(marker), bool(hashes))


class _PythonReader:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.problems: list[str] = []
        self.entries: dict[str, _Req] = {}
        self.files: set[str] = set()
        self.reads = 0

    def load(self, rel: str, depth: int, stack: tuple[str, ...], where: str) -> None:
        prefix = f"{where}: " if where else ""
        self.reads += 1
        if self.reads > MAX_REQ_FILES:
            if self.reads == MAX_REQ_FILES + 1:
                self.problems.append(f"{prefix}more than {MAX_REQ_FILES} requirements files would be read (counting the files they include)")
            return
        try:
            text = _read(self.root, rel, REQ_FILE_MAX).decode("utf-8-sig")
        except Refused as exc:
            self.problems.append(prefix + str(exc))
            return
        except UnicodeDecodeError:
            self.problems.append(f"{prefix}'{rel}' is not UTF-8 text.")
            return
        self.files.add(rel)
        for number, raw in _logical_lines(text):
            try:
                self._line(rel, number, raw, depth, stack)
            except _Bad as exc:
                self.problems.append(f"{rel} line {number}: {exc}")

    def _line(self, rel: str, number: int, raw: str, depth: int, stack: tuple[str, ...]) -> None:
        if len(raw) > MAX_LINE:
            raise _Bad(f"the line is longer than {MAX_LINE} characters")
        text = _COMMENT.sub("", raw)
        if any(not (char.isprintable() or char == "\t") for char in text):
            raise _Bad("the line holds a control or invisible character")
        text = " ".join(text.split())
        if not text:
            return
        if text.startswith("-"):
            found = _INCLUDE.match(text)
            if not found:
                raise _Bad(f"the option {_option_name(text)} is not allowed (only -r, to include another file inside the folder)")
            self._include(rel, number, found.group(1), depth, stack)
            return
        requirement = _parse_requirement(text)
        self.entries[requirement.line] = requirement

    def _include(self, rel: str, number: int, given: str, depth: int, stack: tuple[str, ...]) -> None:
        path = given.replace("\\", "/")
        if not _INCLUDE_PATH.match(path):
            raise _Bad("an included file must be a plain relative path inside the folder (letters, digits, . _ - and /)")
        if not path.lower().endswith(".txt"):  # any other file could be notes, with a token in it, whose lines would be sent to the registry as package names
            raise _Bad("an included file must be a .txt file")
        target = (PurePosixPath(rel).parent / path).as_posix()
        if target.lower() in {item.lower() for item in stack}:
            raise _Bad("a file includes itself, directly or through other files")
        if depth + 1 > MAX_INCLUDE_DEPTH:
            raise _Bad(f"files are included more than {MAX_INCLUDE_DEPTH} levels deep")
        self.load(target, depth + 1, stack + (target,), f"{rel} line {number}")


def _pyproject_entry(entry: Any, *, includes: bool) -> _Req:
    """One string of a `pyproject.toml` list as a requirement, or a refusal in fixed words. It is a PEP 508 string, so unlike a line of a requirements file it has no options at all, and
    unlike a line it is never cut at a `#`: what the person wrote is what is judged, and it must be ONE line (a string with a line break could otherwise become a second requirement or an option)."""
    if includes and isinstance(entry, dict) and "include-group" in entry:
        raise _Bad("a group that includes another group is not followed (list the packages in this group)")
    if not isinstance(entry, str):
        raise _Bad("this entry is not a string")
    if len(entry) > MAX_LINE:
        raise _Bad(f"the entry is longer than {MAX_LINE} characters")
    if any(not (char.isprintable() or char == "\t") for char in entry):
        raise _Bad("the entry holds a control or invisible character")
    text = " ".join(entry.split())
    if text.startswith("-") or " --" in text:
        raise _Bad("an option is not allowed here (a requirement string has none)")
    return _parse_requirement(text)


def _load_toml(root: Path, rel: str) -> tuple[dict[str, Any] | None, list[str]]:
    """A TOML package file as a table, or why it cannot be used, in fixed words (the parser's own sentence can hold a key from the file, so only the line number is shown). Shared by the readers of
    `pyproject.toml` and `Pipfile`."""
    try:
        data = _read(root, rel, REQ_FILE_MAX)
    except Refused as exc:
        return None, [str(exc)]
    try:
        return tomllib.loads(data.decode("utf-8")), []  # not `utf-8-sig`: pip's own reader does not skip a byte-order mark, so neither do we
    except UnicodeDecodeError:
        return None, [f"{rel} is not UTF-8 text."]
    except tomllib.TOMLDecodeError as exc:
        found = re.search(r"\(at line (\d+)", str(exc))  # the only part of the parser's message used: digits it counted itself
        return None, [f"{rel}: this is not valid TOML" + (f" (line {found.group(1)})" if found else "") + "."]
    except RecursionError:  # a value nested thousands deep; the parser gives up and so do we
        return None, [f"{rel}: this is nested too deeply to be read."]
    except ValueError:  # last: the two above are ValueErrors too. Python's own limit on converting a huge integer is raised as a plain one, not as a TOML error
        return None, [f"{rel}: this holds a number too large to read."]


class _PyprojectReader:
    """One `pyproject.toml`: the requirements its `[project]` table and its wanted groups list, what it leaves out, and, if it cannot be used, why. It only REPORTS; `read_python` decides what to do
    with the result, because a pyproject that cannot be used is an error only when it is the only package file. Nothing in the file is ever built or run: `[build-system]` and every tool table
    are not looked at, and every string goes through the same parser as a line of a requirements file."""

    def __init__(self, root: Path, rel: str) -> None:
        self.root = root
        self.rel = rel
        self.entries: dict[str, _Req] = {}
        self.problems: list[str] = []  # why the file cannot be used, in fixed words
        self.not_read: set[str] = set()  # what it lists that is not installed: plain group names, or fixed labels of ours
        self.unnamed = 0  # groups left out whose name is not a plain name: counted, never shown
        self.no_list = ""  # why the file holds no list of packages at all (only tool settings); said only when it is the only package file
        self.own = ""  # the project's own name in its canonical form ("" when it has none we can use)
        self.redirected: set[str] = set()  # canonical names that the project's own tool sends elsewhere (`[tool.uv.sources]`, ...): never asked of the public registry
        self.dropped = False  # true when something that was listed was left out
        self.labels = (LEFT_OUT_UNREADABLE, LEFT_OUT_NOT_MERGED)  # what is said when this file lies beside requirements files and is not used
        self.tool_problems: list[str] = []  # what could not be read in a tool's OWN table: a problem for the file only when no standard list installs without it
        self._in_tool = False
        self.tool_lines: set[str] = set()  # the lines that only a tool's own table gave (not a standard table)

    @property
    def new_lines(self) -> set[str]:
        return self.tool_lines

    def _problem(self, text: str) -> None:
        """A tool's own tables were never read before this slice, so an entry in one that cannot be read must not turn a project that installed into a refusal: it is kept apart and judged at the end."""
        (self.tool_problems if self._in_tool else self.problems).append(text)

    def read(self) -> _PyprojectReader:
        document, problems = _load_toml(self.root, self.rel)
        self.problems.extend(problems)
        if document is not None:
            self._document(document)
        return self

    def _document(self, document: dict[str, Any]) -> None:
        rel = self.rel
        tool = document.get("tool")
        if isinstance(tool, dict):
            for name in NOT_READ_TOOLS:
                if isinstance(tool.get(name), dict):
                    self.not_read.add(f"[tool.{name}]")  # their own dependency tables are other formats: said, never read
        project = document.get("project")
        groups = document.get("dependency-groups")
        if not isinstance(project, dict):
            project = None
        if project is None and groups is None and not _tool_has_list(tool):
            self.no_list = f"{rel}: it has no [project] table, no [dependency-groups] table and no Poetry, PDM or uv dependency table, so there is no list of packages to read."
            return
        if project is not None:
            dynamic = project.get("dynamic", [])
            if not isinstance(dynamic, list) or not all(isinstance(item, str) for item in dynamic):
                self.problems.append(f'{rel}: the "dynamic" entry is not a list of names.')
                return
            made_by_code = {_canonical_name(item) for item in dynamic}
            if "dependencies" in made_by_code:
                self.problems.append(f'{rel}: its dependencies are worked out by the project\'s build code ("dynamic"), which is never run here.')
                return
            name = project.get("name")
            self.own = _canonical_name(name) if isinstance(name, str) else ""
            self._list(f"{rel} [project] dependencies", project.get("dependencies", []), includes=False)
            if "optional-dependencies" in made_by_code:
                self.not_read.add("optional-dependencies (made by build code)")
            else:
                self._groups("[project.optional-dependencies]", project.get("optional-dependencies", {}), includes=False)
        if groups is not None:
            self._groups("[dependency-groups]", groups, includes=True)
        if isinstance(tool, dict):
            standard = len(self.entries)
            self._in_tool = True
            self._tools(tool, project is not None and bool(project.get("dependencies")))
            self._in_tool = False
            if self.tool_problems and standard:  # the standard lists install without them: they are left out and said
                self.not_read.add(LEFT_OUT_TOOL_ENTRIES)
                self.dropped = True
            else:  # the tool's table is all there is (or the file is refused anyway): what is wrong with it is wrong with the install
                self.problems.extend(self.tool_problems)

    def _tools(self, tool: dict[str, Any], project_lists: bool) -> None:
        """The tools' OWN tables (slice BV): uv's `dev-dependencies` and `sources`, PDM's `dev-dependencies`, and any extra package index. Lists go through the same parser as every other string."""
        uv = tool.get("uv")
        if isinstance(uv, dict):
            sources = uv.get("sources")
            if isinstance(sources, dict):
                self.redirected |= {_canonical_name(key) for key in sources if isinstance(key, str)}
            if "dev-dependencies" in uv:
                self._list(f"{self.rel} [tool.uv] dev-dependencies", uv["dev-dependencies"], includes=False)
            pip = uv.get("pip")
            if _extra_index(uv) or (isinstance(pip, dict) and _extra_index(pip)):
                self.not_read.add(LEFT_OUT_INDEX)
        pdm = tool.get("pdm")
        if isinstance(pdm, dict):
            if "dev-dependencies" in pdm:
                self._groups("[tool.pdm.dev-dependencies]", pdm["dev-dependencies"], includes=False)
            if _other_index(pdm.get("source")):
                self.not_read.add(LEFT_OUT_INDEX)
        poetry = tool.get("poetry")
        if isinstance(poetry, dict):
            self._poetry(poetry, project_lists)

    def _accept(self, requirement: _Req) -> None:
        if self.own and requirement.name == self.own:
            # The project asking for itself (`my-pkg[test]` in a group). The registry would answer with a PUBLISHED package of that name, and the tests could import it instead of the code in the folder.
            self.not_read.add(OWN_NAME)
            return
        if self._in_tool and requirement.line not in self.entries:
            self.tool_lines.add(requirement.line)
        self.entries[requirement.line] = requirement

    def _poetry(self, poetry: dict[str, Any], project_lists: bool) -> None:
        """Poetry's own tables (slice BV). `[tool.poetry.dependencies]` is the main list only when `[project]` lists none (Poetry 2 keeps the packages in `[project]` and uses this table for extra
        details, which are not read: only its redirects count). The wanted groups and the old `dev-dependencies` are read as before; an optional group, as Poetry itself, is not installed."""
        if not self.own and isinstance(poetry.get("name"), str):
            self.own = _canonical_name(poetry["name"])
        sources = poetry.get("source")
        listed = sources if isinstance(sources, list) else ([] if sources is None else [sources])
        if any(not _poetry_public_source(item) for item in listed):
            self.not_read.add(LEFT_OUT_INDEX)
        replaced = _poetry_replaces_pypi(listed)  # Poetry would take EVERY package from another index: what its tables list is not asked of pypi.org
        if "dependencies" in poetry:
            self._poetry_list(f"{self.rel} [tool.poetry.dependencies]", poetry["dependencies"], adds=not project_lists, replaced=replaced)
        if "dev-dependencies" in poetry:
            self._poetry_list(f"{self.rel} [tool.poetry.dev-dependencies]", poetry["dev-dependencies"], adds=True, replaced=replaced)
        groups = poetry.get("group")
        if groups is not None:
            if not isinstance(groups, dict):
                self._problem(f"{self.rel} [tool.poetry.group]: this must be a table of groups.")
            else:
                for raw, group in groups.items():
                    canonical = _canonical_name(raw)
                    if isinstance(group, dict):  # a package a group sends elsewhere counts whether or not that group is read
                        self.redirected |= _poetry_redirects(group.get("dependencies"))
                    if canonical not in WANTED_GROUPS:
                        if _NAME_ONLY.match(raw):
                            self.not_read.add(canonical)
                        else:
                            self.unnamed += 1
                    elif not isinstance(group, dict):
                        self._problem(f"{self.rel} [tool.poetry.group.{canonical}]: this must be a table.")
                    elif group.get("optional") is True:
                        self.not_read.add(LEFT_OUT_OPTIONAL)
                        self.dropped = True
                    elif "dependencies" in group:
                        self._poetry_list(f"{self.rel} [tool.poetry.group.{canonical}.dependencies]", group["dependencies"], adds=True, replaced=replaced)

    def _poetry_list(self, where: str, table: Any, *, adds: bool, replaced: bool = False) -> None:
        """One table of Poetry packages. `adds` is false for the main table beside a `[project]` list: nothing is added then, but a package it sends elsewhere is still remembered. `replaced`: Poetry takes
        every package from an index that is not pypi.org, so what the table lists is left out and said."""
        if not isinstance(table, dict):
            self._problem(f"{where}: this must be a table of packages.")
            return
        for number, (name, spec) in enumerate(table.items(), 1):
            canonical = _canonical_name(name)
            if canonical == "python":  # the interpreter's own limit, never a package
                continue
            if _sends_elsewhere(spec):
                self.redirected.add(canonical)
            if not adds:
                continue
            if replaced:
                self.not_read.add(LEFT_OUT_OTHER_INDEX)
                self.dropped = True
                continue
            try:
                text, label = _poetry_entry(name, spec)
            except _Bad as exc:
                self._problem(f"{where} entry {number}: {exc}.")
                continue
            if label:
                self.not_read.add(label)
                self.dropped = True
                continue
            try:
                self._accept(_pyproject_entry(text, includes=False))
            except _Bad as exc:
                self._problem(f"{where} entry {number}: {exc}.")

    def _groups(self, table_name: str, table: Any, *, includes: bool) -> None:
        if not isinstance(table, dict):
            self._problem(f"{self.rel} {table_name}: this must be a table of groups.")
            return
        for raw, value in table.items():
            if _canonical_name(raw) in WANTED_GROUPS:
                self._list(f"{self.rel} {table_name} {_canonical_name(raw)}", value, includes=includes)  # the group's own name is shown only in its canonical form
            elif _NAME_ONLY.match(raw):
                self.not_read.add(_canonical_name(raw))  # left out and not looked at: nothing in it can reach the container
            else:
                self.unnamed += 1

    def _list(self, where: str, value: Any, *, includes: bool) -> None:
        if not isinstance(value, list):
            self._problem(f"{where}: this must be a list of requirement strings.")
            return
        for number, entry in enumerate(value, 1):
            try:
                requirement = _pyproject_entry(entry, includes=includes)
            except _Bad as exc:
                self._problem(f"{where} entry {number}: {exc}.")
                continue
            self._accept(requirement)


_TABLE_READ_KEYS = frozenset({"version", "extras", "markers"})


def _table_requirement(name: str, spec: dict[str, Any], limits: Callable[[str], str], bad: str) -> str:
    """The requirement text of a package table that holds a `version` (and maybe `extras` and `markers`): `name[extras]limits ; markers`, or a refusal in fixed words. The text still goes through the
    shared parser, which is what judges it."""
    version = spec["version"]
    if not isinstance(version, str):
        raise _Bad(bad)
    text = name
    extras = spec.get("extras")
    if extras is not None:
        if not isinstance(extras, list) or not all(isinstance(item, str) for item in extras):
            raise _Bad("the extras must be a list of names")
        if extras:
            text += "[" + ",".join(extras) + "]"
    text += limits(version)
    markers = spec.get("markers")
    if markers is not None:
        if not isinstance(markers, str):
            raise _Bad("the markers must be a string")
        text += " ; " + markers
    return text


def _poetry_public_source(item: Any) -> bool:
    """A `[[tool.poetry.source]]` that can answer for a package only with the public registry's own: its address is pypi.org, or it has no address and is called PyPI (Poetry's own name for it), or it is
    `explicit` (it answers only for packages that point at it, and those are left out)."""
    if not isinstance(item, dict):
        return False
    if item.get("priority") == "explicit" or _public_index(item.get("url")):
        return True
    return "url" not in item and isinstance(item.get("name"), str) and item["name"].lower() == "pypi"


_POETRY_BAD = "the version constraint is not one of the forms that are read (^1.2, ~1.2, *, 1.2.*, a version, or limits such as >=1,<2)"
_CARET_TILDE = re.compile(r"^([\^~])([0-9]{1,9})(?:\.([0-9]{1,9}))?(?:\.([0-9]{1,9}))?\Z")
_WILDCARD = re.compile(r"^[0-9]{1,9}(?:\.[0-9]{1,9})*\.\*\Z")
_BARE_VERSION = re.compile(r"^[0-9][A-Za-z0-9._+!-]{0,49}\Z")
_POETRY_REDIRECT_KEYS = frozenset({"git", "path", "url", "source", "file"})
_POETRY_READ_KEYS = frozenset({"version", "extras", "markers", "optional"})
_POETRY_ADDING = ("supplemental", "explicit", "secondary")  # priorities of a source that only ADDS to pypi.org (a tuple, not a set: a value from the file may not be hashable)


def _sends_elsewhere(spec: Any) -> bool:
    """Does a Poetry package value point at a git address, a path, an address, a source or a file? One table, or any table of a list of constraints."""
    if isinstance(spec, dict):
        return bool(_POETRY_REDIRECT_KEYS & set(spec))
    return isinstance(spec, list) and any(isinstance(item, dict) and bool(_POETRY_REDIRECT_KEYS & set(item)) for item in spec)


def _poetry_redirects(table: Any) -> set[str]:
    """The canonical names a table of Poetry packages sends elsewhere (nothing is parsed or judged here)."""
    return {_canonical_name(name) for name, spec in table.items() if _sends_elsewhere(spec)} if isinstance(table, dict) else set()


def _poetry_replaces_pypi(sources: list[Any]) -> bool:
    """Does Poetry take EVERY package from an index that is not pypi.org? Yes when a source answers for all packages (priority `primary`, none given, or the old `default`) and none of those is pypi.org
    itself. `supplemental`, `explicit` and the old `secondary` only add to it."""
    primary = [item for item in sources if isinstance(item, dict) and item.get("priority") not in _POETRY_ADDING and item.get("secondary") is not True]
    return bool(primary) and not any(_poetry_public_source(item) for item in primary)


def _poetry_limits(spec: str) -> str:
    """A Poetry version constraint as PEP 440 limits, in the meaning Poetry gives it (`^1.2.3` is `>=1.2.3,<2.0.0`, `^0.2.3` is `>=0.2.3,<0.3.0`, `~1.2` is `>=1.2.0,<1.3.0`), or a refusal in fixed
    words. Only the forms below are read; `||`, a pre-release part under `^` or `~`, and anything else is refused, never guessed."""
    text = spec.strip()
    if text == "*":
        return ""
    found = _CARET_TILDE.match(text)
    if found:
        given = [int(part) for part in found.groups()[1:] if part is not None]
        lower = given + [0] * (3 - len(given))
        if found.group(1) == "^":  # the first part that is not zero (or the last one) is raised
            at = next((index for index, part in enumerate(given) if part), len(given) - 1)
        else:  # `~`: the minor part is raised when there is one, else the major
            at = 0 if len(given) == 1 else 1
        upper = given[:at] + [given[at] + 1]
        upper += [0] * (3 - len(upper))
        return ">=" + ".".join(str(part) for part in lower) + ",<" + ".".join(str(part) for part in upper)
    if _WILDCARD.match(text) or _BARE_VERSION.match(text):
        return "==" + text
    pieces = [piece.strip() for piece in text.split(",")]
    if all(_CLAUSE.match(piece) for piece in pieces):
        return ",".join(pieces)
    raise _Bad(_POETRY_BAD)


def _poetry_entry(name: Any, spec: Any) -> tuple[str, str]:
    """One package of a Poetry table as (the requirement text for the shared parser, "") or ("", why it is left out), or a refusal in fixed words. The table form reads `version`, `extras` and
    `markers`; `optional = true` is left out (Poetry does not install it by default either); a package sent elsewhere (`git`, `path`, `url`, `source`, `file`) is left out; any other key
    (a `python` or platform limit, a pre-release switch) leaves the package out as one whose settings are not read."""
    if not isinstance(name, str) or not _NAME_ONLY.match(name):
        raise _Bad("the name of this package is not a plain package name")
    if isinstance(spec, str):
        return name + _poetry_limits(spec), ""
    if isinstance(spec, list):  # several constraints for different pythons or systems
        return "", (LEFT_OUT_REDIRECTED if _sends_elsewhere(spec) else LEFT_OUT_SETTINGS)
    if not isinstance(spec, dict):
        raise _Bad("this entry is not a string or a table")
    if _POETRY_REDIRECT_KEYS & set(spec):
        return "", LEFT_OUT_REDIRECTED
    if spec.get("optional") is True:
        return "", LEFT_OUT_OPTIONAL
    if "version" not in spec or set(spec) - _POETRY_READ_KEYS:
        return "", LEFT_OUT_SETTINGS
    return _table_requirement(name, spec, _poetry_limits, _POETRY_BAD), ""


_PIPFILE_BAD = "the version is not one of the forms that are read (* or limits such as ==1.2, >=1,<2)"
_PIPFILE_REDIRECT_KEYS = frozenset({"index", "git", "path", "file", "editable", "ref", "subdirectory", "hg", "svn", "bzr"})


def _pipfile_limits(spec: str) -> str:
    """A `Pipfile` version as PEP 440 limits: `*` (no limit) or comma-separated clauses such as `==1.2` or `>=1,<2`; anything else is refused in fixed words (a bare `1.2` is not a Pipfile version)."""
    text = spec.strip()
    if text == "*":
        return ""
    pieces = [piece.strip() for piece in text.split(",")]
    if all(_CLAUSE.match(piece) for piece in pieces):
        return ",".join(pieces)
    raise _Bad(_PIPFILE_BAD)


def _pipfile_entry(name: Any, spec: Any) -> tuple[str, str]:
    """One package of a `Pipfile` as (the requirement text for the shared parser, "") or ("", why it is left out), or a refusal in fixed words: the same shape as `_poetry_entry`."""
    if not isinstance(name, str) or not _NAME_ONLY.match(name):
        raise _Bad("the name of this package is not a plain package name")
    if isinstance(spec, str):
        return name + _pipfile_limits(spec), ""
    if not isinstance(spec, dict):
        raise _Bad("this entry is not a string or a table")
    if _PIPFILE_REDIRECT_KEYS & set(spec):
        return "", LEFT_OUT_REDIRECTED
    if "version" not in spec or set(spec) - _TABLE_READ_KEYS:
        return "", LEFT_OUT_SETTINGS
    return _table_requirement(name, spec, _pipfile_limits, _PIPFILE_BAD), ""


class _PipfileReader:
    """A `Pipfile` (Pipenv, slice BV): `[packages]` and `[dev-packages]`, every value through the same parser as every other list. It reports like `_PyprojectReader` and `read_python` judges it the same way.
    `[requires]`, `[pipenv]` and `Pipfile.lock` are not read. A package sent elsewhere (`index`, `git`, `path`, `file`, `editable`...) is left out and said; a `[[source]]` other than the public
    registry is said and never used."""

    def __init__(self, root: Path, rel: str) -> None:
        self.root = root
        self.rel = rel
        self.entries: dict[str, _Req] = {}
        self.problems: list[str] = []
        self.not_read: set[str] = set()
        self.unnamed = 0
        self.no_list = ""
        self.dropped = False  # true when something that was listed was left out
        self.redirected: set[str] = set()  # canonical names that this file sends elsewhere (`index`, `git`, `path`...): in either table
        self.labels = (LEFT_OUT_PIPFILE_UNREADABLE, LEFT_OUT_PIPFILE_NOT_MERGED)

    @property
    def new_lines(self) -> set[str]:
        return set(self.entries)  # every line of a Pipfile is new: it was never read before this slice

    def read(self) -> _PipfileReader:
        document, problems = _load_toml(self.root, self.rel)
        self.problems.extend(problems)
        if document is None:
            return self
        tables = [(name, document[name]) for name in ("packages", "dev-packages") if name in document]
        if not tables:
            self.no_list = f"{self.rel}: it has no [packages] or [dev-packages] table, so there is no list of packages to read."
            return self
        for name, table in tables:
            self._list(f"{self.rel} [{name}]", table)
        sources = document.get("source")
        if sources is not None:
            listed = sources if isinstance(sources, list) else [sources]
            public = [isinstance(item, dict) and _public_index(item.get("url")) for item in listed]
            if all(public):
                pass
            elif not any(public) and (self.entries or self.dropped):  # pipenv would take EVERY package from there, not from pypi.org
                self.entries.clear()
                self.dropped = True
                self.not_read.add(LEFT_OUT_OTHER_INDEX)
            else:
                self.not_read.add(LEFT_OUT_INDEX)
        return self

    def _list(self, where: str, table: Any) -> None:
        if not isinstance(table, dict):
            self.problems.append(f"{where}: this must be a table of packages.")
            return
        for number, (name, spec) in enumerate(table.items(), 1):
            try:
                text, label = _pipfile_entry(name, spec)
                if label == LEFT_OUT_REDIRECTED:
                    self.redirected.add(_canonical_name(name))
                if label:
                    self.not_read.add(label)
                    self.dropped = True
                    continue
                requirement = _pyproject_entry(text, includes=False)
            except _Bad as exc:
                self.problems.append(f"{where} entry {number}: {exc}.")
                continue
            self.entries[requirement.line] = requirement


def _public_index(url: Any) -> bool:
    """True only for the public registry's own address: https, the host exactly `pypi.org`, no user, password or port. Anything else (a look-alike host, plain http, no address) is another index."""
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url.strip())
        return parts.scheme == "https" and parts.hostname == "pypi.org" and parts.username is None and parts.password is None and parts.port is None
    except ValueError:
        return False


def _other_index(sources: Any) -> bool:
    """Does a list of index tables (`[[tool.pdm.source]]`) name anything but the public registry?"""
    if sources is None:
        return False
    return any(not (isinstance(item, dict) and _public_index(item.get("url"))) for item in (sources if isinstance(sources, list) else [sources]))


def _drop_redirected(source: _PyprojectReader | _PipfileReader, redirected: set[str]) -> None:
    """A package the project's own tool sends to a workspace folder, a path, a git address or another index is NOT asked of the public registry: the registry would answer with a published package
    of the same name (or none), never with what the project means. It is left out and said. What one file or table sends elsewhere is sent elsewhere in every one of them."""
    for line in [line for line, requirement in source.entries.items() if requirement.name in redirected]:
        del source.entries[line]
        source.dropped = True
        source.not_read.add(LEFT_OUT_REDIRECTED)


def _extra_index(uv: dict[str, Any]) -> bool:
    """Does a `[tool.uv]` table name an index other than the public one that could answer for a package? An index marked `explicit` answers only for the packages that point at it, and those are
    left out, so it does not count."""
    found = False
    index = uv.get("index")
    if index is not None:
        for item in index if isinstance(index, list) else [index]:
            if not (isinstance(item, dict) and (item.get("explicit") is True or _public_index(item.get("url")))):
                found = True
    if uv.get("index-url") is not None and not _public_index(uv["index-url"]):
        found = True
    extra = uv.get("extra-index-url")
    if extra is not None and not (isinstance(extra, list) and all(_public_index(item) for item in extra)):
        found = True
    return found


def _tool_has_list(tool: Any) -> bool:
    """Does a tool table hold a list of packages we read (so a pyproject with no [project] table is not "only tool settings")?"""
    if not isinstance(tool, dict):
        return False
    if any(isinstance(tool.get(name), dict) and "dev-dependencies" in tool[name] for name in ("uv", "pdm")):
        return True
    poetry = tool.get("poetry")
    return isinstance(poetry, dict) and any(key in poetry for key in ("dependencies", "dev-dependencies", "group"))


def _not_read_names(names: set[str], unnamed: int) -> tuple[str, ...]:
    ordered = sorted(names)
    more = max(len(ordered) - MAX_NOT_READ, 0) + unnamed
    return tuple(ordered[:MAX_NOT_READ]) + ((f"and {more} more",) if more else ())


def _pin_conflicts(entries: dict[str, _Req]) -> list[str]:
    pins: dict[str, set[str]] = {}
    for requirement in entries.values():
        if requirement.exact and not requirement.marker:
            pins.setdefault(requirement.name, set()).add(requirement.exact)
    return [f"two different versions of {name} are pinned ({' and '.join(sorted(pins[name]))})" for name in sorted(pins) if len(pins[name]) > 1]


def _left_out_beside(entries: dict[str, _Req], source: _PyprojectReader | _PipfileReader) -> str:
    """Why a `pyproject.toml` or `Pipfile` that lies beside readable requirements files is NOT used, or "" when it is. Beside them it used to be ignored, so an install that worked must keep working: it
    is used only when it can be understood and adding it cannot make the list worse (a pin that disagrees, more than the limit, a hash-pinned file that would get a package with no hash: pip checks
    every line of a file for hashes as soon as one line has one). The label says which file it was."""
    unreadable, not_merged = source.labels
    if source.problems or _pin_conflicts(source.entries):  # two different pins inside the file itself: it cannot be used even by itself
        return unreadable
    if not source.entries:
        return ""
    merged = {**entries, **source.entries}
    if len(merged) > MAX_REQUIREMENTS >= len(entries) or any(item.hashed for item in entries.values()) or set(_pin_conflicts(merged)) - set(_pin_conflicts(entries)):
        return not_merged
    return ""


def read_python(root: Path, folder: str = "") -> PythonDeps:
    """Every top-level `requirements*.txt` of `folder` (and what they include) and its `pyproject.toml`, merged into one canonical text; or a refusal that says what is wrong and where.

    The two sources are not equal. The requirements files decide, as they always did: whatever is wrong with one is a refusal. A pyproject.toml is added only when it is clean and fits; beside
    requirements files, one that cannot be used is left out and the page says so ("Left out of the install"), so a project that installed before this slice still does. Only when it is the
    ONLY package file is what is wrong with it a refusal."""
    root = Path(root)
    base = _folder(root, folder)
    names: list[str] = []
    has_pyproject = has_pipfile = False
    try:
        for entry in os.scandir(check_inside(root, base)):
            if entry.name == PYPROJECT:  # compared as stored: a file named `Pyproject.toml` is not the file pip reads
                has_pyproject = True
            elif entry.name == PIPFILE:
                has_pipfile = True
            elif _REQ_FILE.match(entry.name):
                names.append(entry.name)
                if len(names) > MAX_REQ_FILES:
                    break
    except OSError:
        names, has_pyproject, has_pipfile = [], False, False
    names.sort()
    if not names and not has_pyproject and not has_pipfile:
        raise DepsRefused([f"There is no requirements*.txt file, {PYPROJECT} or {PIPFILE} in the chosen folder."])
    if len(names) > MAX_REQ_FILES:
        raise DepsRefused([f"There are more than {MAX_REQ_FILES} requirements files in the chosen folder."])
    reader = _PythonReader(root)
    for name in names:
        rel = f"{base}/{name}" if base else name
        reader.load(rel, 0, (rel,), "")
    py = _PyprojectReader(root, f"{base}/{PYPROJECT}" if base else PYPROJECT).read() if has_pyproject else None
    pipfile = _PipfileReader(root, f"{base}/{PIPFILE}" if base else PIPFILE).read() if has_pipfile else None
    sources = [source for source in (py, pipfile) if source is not None]
    redirected: set[str] = set()
    for source in sources:
        redirected |= source.redirected
    for source in sources:
        _drop_redirected(source, redirected)
    left_out: set[str] = set()
    unnamed = 0
    dropped = False
    decided = bool(names)  # the requirements files decide; with none, the first of the other files that lists anything does, and the next ones lie beside it
    for source in sources:
        if not decided and (source.entries or source.problems or source.dropped):
            decided = True
            reader.problems.extend(source.problems)  # nothing else lists packages, so what is wrong with this file is wrong with the install
            kept = source.entries
        else:
            why_not = _left_out_beside(reader.entries, source)
            if why_not:
                left_out.add(why_not)
                continue
            listed = {item.name for item in reader.entries.values()}
            new = source.new_lines  # only what was never read before this slice gives way: a pyproject's standard lists have added their limits since slice BC and keep doing so
            kept = {line: item for line, item in source.entries.items() if item.name not in listed or line in reader.entries or line not in new}  # a package the first list names keeps the first list's limits
            if len(kept) < len(source.entries):
                left_out.add(LEFT_OUT_ALREADY_LISTED)
        reader.entries.update(kept)
        left_out |= source.not_read
        unnamed += source.unnamed
        if kept:
            reader.files.add(source.rel)  # listed as read only when it added something
        dropped = dropped or source.dropped
    if len(reader.entries) > MAX_REQUIREMENTS:
        reader.problems.append(f"The files list more than {MAX_REQUIREMENTS:,} requirements.")
    elif not reader.entries and not reader.problems and dropped:
        reader.problems.append(NOTHING_TO_INSTALL)
    elif not reader.entries and not reader.problems:
        if not sources:
            reader.problems.append("The requirements files list no packages.")
        else:
            only = sources[0].no_list if len(sources) == 1 and not names else ""  # tool settings only is an error only when it is all there is
            reader.problems.append(only or "The package files list no packages.")
    reader.problems.extend(_pin_conflicts(reader.entries))
    if reader.problems:
        raise DepsRefused(reader.problems)
    entries = [reader.entries[line] for line in sorted(reader.entries)]
    return PythonDeps(
        text="".join(item.line + "\n" for item in entries),
        packages=len(entries),
        floating=any(not item.hashed and not item.exact for item in entries),
        has_pytest=any(item.name == "pytest" for item in entries),
        files=tuple(sorted(reader.files)),
        not_read=_not_read_names(left_out, unnamed),
    )


# ---- Node: package.json and package-lock.json -------------------------------------------------------------------------------------------------

_LOCK_KEY = re.compile(rf"^node_modules/{_PACKAGE}(?:/node_modules/{_PACKAGE})*\Z")
_REGISTRY_URL = re.compile(r"(?i)^https://registry\.npmjs\.org/([A-Za-z0-9._~%@+/-]+)(?:#[0-9a-f]{40})?\Z")
_DEP_MAPS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
_PLAIN_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]{0,99}\Z")
RUNNERS = ("jest", "vitest")  # the test runners whose JSON report the check reads (slice BO, docs/js-test-runners.md)


@dataclass(frozen=True)
class NodeDeps:
    """The two files npm needs, each written again from the parsed JSON (compact, only what was checked); `packages` counts the lockfile's packages (not the project's own entry);
    `install_scripts` how many of them have an install script (which is NOT run: `npm ci --ignore-scripts`); `files` the files read."""

    package_json: bytes
    lock: bytes
    packages: int
    install_scripts: int
    files: tuple[str, ...]
    runners: tuple[tuple[str, str], ...] = ()  # (name, exact version) of each test runner in `RUNNERS` that the project lists AND the lockfile holds, sorted by name; changes nothing that is installed
    manager: str = "npm"  # which lockfile the project has: "npm", "yarn" or "pnpm" (the last two were turned into an npm lockfile by `lock_convert`)
    workspaces: tuple[Workspace, ...] = ()  # the project's workspace packages (slice BQ), each with its manifest written again; () for a project without workspaces
    base: str = ""  # the folder, relative to the project, that holds the package.json and the lockfile that were read: the chosen folder, or the workspace root that lists it


def _too_deep(value: Any, limit: int = MAX_JSON_DEPTH) -> bool:
    """Whether containers nest deeper than `limit`. Walks with a list, not by calling itself, so a deeply nested file cannot exhaust the stack."""
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > limit:
            return True
        children = node.values() if isinstance(node, dict) else node
        stack.extend((child, depth + 1) for child in children if isinstance(child, (dict, list)))
    return False


def _no_constant(name: str) -> Any:
    raise ValueError(name)  # NaN and Infinity are not JSON


def _finite(text: str) -> float:
    """A number with a fraction or an exponent. Python reads `1e999` as infinity WITHOUT asking `parse_constant`, and infinity cannot be written back out, so it is refused here like NaN."""
    number = float(text)
    if not math.isfinite(number):
        raise ValueError(text)
    return number


def _parse_json(data: bytes, rel: str) -> Any:
    try:
        value = json.loads(data.decode("utf-8-sig"), parse_constant=_no_constant, parse_float=_finite)
    except RecursionError:
        raise Refused(f"'{rel}' is nested too deeply to read.", policy=False) from None
    except ValueError:
        raise Refused(f"'{rel}' is not valid JSON text.", policy=False) from None
    if isinstance(value, (dict, list)) and _too_deep(value):
        raise Refused(f"'{rel}' is nested too deeply to read.", policy=False)
    return value


def _dump(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def _registry_url(value: Any) -> bool:
    """Exactly `https://registry.npmjs.org/<plain path>`: the host is matched as a whole (no port, no user, nothing after it but a slash) and the path may not climb or be empty."""
    if not isinstance(value, str) or len(value) > 2_000:
        return False
    found = _REGISTRY_URL.match(value)
    if not found:
        return False
    return all(segment and unquote(segment) not in (".", "..") for segment in found.group(1).split("/"))


def _plain_spec(spec: Any) -> bool:
    """Whether a dependency's version is a range, a tag or an alias of one (`^1.2.3`, `>=1 <2`, `latest`, `npm:name@^1`). `npm ci` builds its tree from package.json BEFORE it compares it with the
    lockfile, so a version that is an address (a URL, a git repository, `user/repo`, a folder) is fetched from there whatever `resolved` and `integrity` the lockfile says: it must be refused
    wherever a version is asked for, not only where the lockfile says where a package came from."""
    return isinstance(spec, str) and len(spec) <= 500 and bool(_PLAIN_RANGE.match(spec) or _ALIAS.match(spec))


def _plain_meta(meta: Any) -> bool:
    """`peerDependenciesMeta`: package names, each with nothing but `optional` as true or false."""
    return isinstance(meta, dict) and all(
        _PACKAGE_NAME.match(name) and isinstance(item, dict) and item.keys() <= {"optional"} and all(type(flag) is bool for flag in item.values()) for name, item in meta.items()
    )


def _check_requests(owner: str, entry: dict[str, Any], problems: list[str]) -> None:
    """What one manifest asks for (the project's package.json, the lockfile's own entry or one package's entry): plain package names with plain versions, no `overrides` (they can send a
    package anywhere) and a plain `peerDependenciesMeta`. The names shown are only names that already matched the strict pattern; a version is never shown."""
    if "overrides" in entry:
        problems.append(f"{owner} has 'overrides', which can send a package anywhere, so it is not installed.")
    for field in _DEP_MAPS:
        if field not in entry:
            continue
        asked = entry[field]
        if not isinstance(asked, dict):
            problems.append(f"{owner}: '{field}' is not an object.")
            continue
        for name, spec in asked.items():
            if len(problems) >= MAX_PROBLEMS:
                return  # enough to refuse with, and the rest of this manifest (and the next) is not worth the time
            if not _PACKAGE_NAME.match(name):
                problems.append(f"{owner} asks, in '{field}', for a package whose name is not a plain package name (only plain names with a plain version range are installed).")
            elif not _plain_spec(spec):
                problems.append(f"{owner} asks for '{name}' in '{field}' with a version that is not a plain version range (an address, a repository, a folder or a file cannot be installed).")
    if "peerDependenciesMeta" in entry and not _plain_meta(entry["peerDependenciesMeta"]):
        problems.append(f"{owner}: 'peerDependenciesMeta' is not a plain one (it may hold only package names, each with 'optional' as true or false).")


def _minimal(entry: dict[str, Any], workspaces: Sequence[str] = ()) -> dict[str, Any]:
    """The manifest npm is given: only what `_check_requests` accepted (a plain name and version when they are plain, the four lists of dependencies, `peerDependenciesMeta`). Not `scripts`,
    `bin`, `config`, `overrides` or anything else the project wrote that nothing here looked at. `workspaces` is the list `workspaces.read_patterns` made, for the root of a workspaces project."""
    found: dict[str, Any] = {}
    name, version = entry.get("name"), entry.get("version")
    if isinstance(name, str) and _PACKAGE_NAME.match(name):
        found["name"] = name
    if isinstance(version, str) and _PLAIN_VERSION.match(version):
        found["version"] = version
    if workspaces:
        found["workspaces"] = list(workspaces)
    for field in (*_DEP_MAPS, "peerDependenciesMeta"):
        if field in entry:
            found[field] = entry[field]
    return found


def _key_ok(key: str, folders: frozenset[str]) -> bool:
    """A lockfile key that names a place a package is installed: `node_modules/<name>` (and `/node_modules/<name>` again below it), or the same below a workspace folder (`packages/b/node_modules/ms`)."""
    if len(key) > 300:
        return False
    if _LOCK_KEY.match(key):
        return True
    head, found, tail = key.partition("/node_modules/")
    return bool(found) and head in folders and bool(_LOCK_KEY.match(f"node_modules/{tail}"))


def _same_patterns(listed: Any, patterns: Sequence[str]) -> bool:
    try:
        return read_patterns(listed) == tuple(patterns)
    except WorkspaceRefused:
        return False


def _check_workspace_entry(entry: Any, ws: Workspace, problems: list[str]) -> None:
    """The lockfile's entry for a workspace FOLDER (`packages/b`): a folder of the project, so it has no address, no hash and is no link; its requests are judged like any package's."""
    where = f"the workspace folder '{ws.path}'"
    if not isinstance(entry, dict):
        problems.append(f"The lockfile's entry for {where} is not an object.")
        return
    if any(key in entry for key in ("resolved", "integrity", "link", "inBundle")):
        problems.append(f"The lockfile's entry for {where} has an address, a hash or a link: a workspace is a folder of the project, not a package from anywhere.")
    if "name" in entry and entry["name"] != ws.name:
        problems.append(f"The lockfile's entry for {where} names a different package than the folder's own package.json.")
    _check_requests(f"The lockfile's entry for {where}", entry, problems)


def _check_workspace_link(entry: Any, ws: Workspace, problems: list[str]) -> None:
    """`node_modules/<name>` for a workspace: exactly `{"resolved": "<folder>", "link": true}`, the link npm writes, to that folder and nowhere else."""
    if not (isinstance(entry, dict) and set(entry) == {"resolved", "link"} and entry["link"] is True and entry["resolved"] == ws.path):
        problems.append(f"The lockfile's link for the workspace '{ws.path}' is not the one npm writes (it must be a link to the folder '{ws.path}' and nothing else).")


def _check_lock(lock: Any, problems: list[str], name: str = "package-lock.json", workspaces: Sequence[Workspace] = (), patterns: Sequence[str] = ()) -> tuple[int, int]:
    """Check the lockfile; add one problem per fault; return (packages, packages with an install script). `name` is what the problems call it (a lockfile made from a Yarn or pnpm one is checked by the same rules).
    With `workspaces` (slice BQ) the lockfile must say what the folders say: the same list, an entry and a link for every workspace folder and nothing else outside `node_modules`; those entries are not packages."""
    if not isinstance(lock, dict):
        problems.append(f"'{name}' is not a lockfile (it is not a JSON object).")
        return 0, 0
    version = lock.get("lockfileVersion")
    if type(version) is not int or version not in (2, 3):
        shown = f"lockfile version {version}" if type(version) is int else "an unknown lockfile version"
        problems.append(f"'{name}' is {shown}; only versions 2 and 3 can be installed (npm install with a recent npm writes one).")
    packages = lock.get("packages")
    if not isinstance(packages, dict):
        problems.append(f"'{name}' lists no packages (it needs a 'packages' object).")
        return 0, 0
    own = packages.get("")
    if "" in packages and not isinstance(own, dict):
        problems.append(f"'{name}' describes a project with workspaces (or a project entry that is not an object); that is not supported.")
    elif isinstance(own, dict):
        if workspaces:
            if not _same_patterns(own.get("workspaces"), patterns):
                problems.append(f"'{name}' does not list the same workspaces as 'package.json'; run npm install again so the two agree.")
        elif "workspaces" in own:
            problems.append(f"'{name}' describes a project with workspaces, but 'package.json' lists none; that is not supported.")
        _check_requests(f"'{name}' (the project's own entry)", own, problems)
    elif workspaces:  # no entry at all: the list in package.json would be compared with nothing
        problems.append(f"'{name}' has no entry for the project itself, so it cannot say which workspaces it was made for; run npm install again so it does.")
    folders = frozenset(ws.path for ws in workspaces)
    links = {f"node_modules/{ws.name}": ws for ws in workspaces}
    for ws in workspaces:
        if ws.path not in packages or f"node_modules/{ws.name}" not in packages:
            problems.append(f"'{name}' has no entry (or no link) for the workspace folder '{ws.path}'; run npm install again so it does.")
    count = len(packages) - (1 if "" in packages else 0) - sum(1 for key in packages if key in folders or key in links)
    if count > MAX_PACKAGES:
        problems.append(f"'{name}' lists {count:,} packages; the most is {MAX_PACKAGES:,}.")
        return count, 0
    scripts = 0
    for key, entry in packages.items():
        if key == "":
            continue
        if key in folders:
            _check_workspace_entry(entry, next(ws for ws in workspaces if ws.path == key), problems)
            continue
        if key in links:
            _check_workspace_link(entry, links[key], problems)
            continue
        ok = _key_ok(key, folders)
        label = key if ok else "a package with an unusual path"
        if not ok:
            problems.append(f"{label} is not a plain node_modules path.")
            continue
        if not isinstance(entry, dict):
            problems.append(f"{label} is not an object.")
            continue
        if entry.get("link"):
            problems.append(f"{label} is a link to a folder, which is not installed.")
        _check_requests(label, entry, problems)
        bundled = entry.get("inBundle") is True  # inside another package's tarball: npm needs no address or hash for it
        if "resolved" not in entry:
            if not bundled:
                problems.append(f"{label} has no address (resolved).")
        elif not _registry_url(entry["resolved"]):
            problems.append(f"{label} does not come from https://registry.npmjs.org (public registry only).")
        if "integrity" not in entry:
            if not bundled:
                problems.append(f"{label} has no integrity hash.")
        elif not (isinstance(entry["integrity"], str) and _INTEGRITY.match(entry["integrity"])):
            problems.append(f"{label} has an integrity value that is not a sha hash.")
        if entry.get("hasInstallScript") is True:
            scripts += 1
    return count, scripts


def _runners(packages: Sequence[dict[str, Any]], lock: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    """The test runners among the project's OWN packages (the check never adds a package the project did not list): a name in `RUNNERS` that is a top-level `dependencies` or `devDependencies`
    entry of one of `packages` (the project's `package.json`; for a workspace package also its own) AND that the lockfile holds as `node_modules/<name>` (the place `/node_modules/<name>/...` is
    run from), with an exact version, and that is that package (an entry that names another package is an alias, not the runner). Said by names and versions that already passed the strict
    patterns; never by anything else a file wrote."""
    listed = {name for package in packages for field in ("dependencies", "devDependencies") if isinstance(package.get(field), dict) for name in package[field] if name in RUNNERS}
    found: list[tuple[str, str]] = []
    for name in sorted(listed):
        entry = lock["packages"].get(f"node_modules/{name}")
        if not isinstance(entry, dict) or entry.get("name", name) != name:
            continue
        version = entry.get("version")
        if isinstance(version, str) and _EXACT_VERSION.match(version):
            found.append((name, version))
    return tuple(found)


LOCKFILES = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml")  # in the order they are preferred when a folder has more than one (npm's, because that is what a project did before Yarn and pnpm were read)
_CONVERTERS = {"yarn.lock": "yarn", "pnpm-lock.yaml": "pnpm"}  # lockfile name -> the package manager that wrote it
_LOCK_HINT = " A project can only be installed from its lockfile (package-lock.json, yarn.lock or pnpm-lock.yaml; npm, Yarn or pnpm install writes one)."


def _present(root: Path, rel: str) -> bool:
    """Whether a file of this name is there at all (a link or a folder counts: `_read` then refuses it in its own words)."""
    try:
        return os.path.lexists(check_inside(root, plain_relative(rel)))
    except Refused:
        return True


def _choose_lock(root: Path, prefix: str, problems: list[str]) -> str:
    """The lockfile to read: npm's when it is there (whatever else is beside it), else the only other one. Both Yarn's and pnpm's, with no npm one, is a refusal: nothing here may guess."""
    found = [name for name in LOCKFILES if _present(root, prefix + name)]
    if "package-lock.json" in found or not found:
        return "package-lock.json"
    if len(found) > 1:
        problems.append("Both 'yarn.lock' and 'pnpm-lock.yaml' are in this folder, so it is not clear which package manager the project uses. Keep the one it uses, or add a 'package-lock.json'.")
        return ""
    return found[0]


def _version_of(manifest: dict[str, Any]) -> str:
    """The exact version a workspace package has: "" when it has none that a request for it could be written with (`workspace:*` is this text, and a plain range is compared with it)."""
    version = manifest.get("version")
    return version if isinstance(version, str) and _EXACT_VERSION.match(version) else ""


def _translated(manifest: dict[str, Any], siblings: Mapping[str, str], owner: str, problems: list[str]) -> dict[str, Any]:
    """pnpm's `workspace:` requests (slice BR) written as the plain ranges npm can be told: `workspace:*` is the sibling's exact version, `workspace:^` and `workspace:~` the sign and the version,
    `workspace:<range>` the range (the sibling has to be in it). A request that no workspace package answers, or that cannot be written so (an alias, a path, a sibling with no usable version), is a
    problem; it is left out of the copy, which is only ever checked and written for npm, and a problem ends the read. Everything else is as it was."""
    found = dict(manifest)
    for field in _DEP_MAPS:
        asked = manifest.get(field)
        if not isinstance(asked, dict):
            continue
        plain: dict[str, Any] = {}
        for name, spec in asked.items():
            if len(problems) >= MAX_PROBLEMS:
                return found  # the project is refused anyway, and this copy is never used then
            if isinstance(spec, str) and spec.startswith("workspace:"):
                written = workspace_range(spec, siblings.get(name, ""))
                if written is None:
                    shown = f"'{name}'" if _PACKAGE_NAME.match(name) else "a package"
                    problems.append(f"{owner} asks for {shown} as a workspace package, but no workspace package of that name has a version that this request can be written for as a plain version range.")
                    continue
                plain[name] = written
            else:
                plain[name] = spec
        found[field] = plain
    return found


def _workspace_list(root: Path, prefix: str, package: dict[str, Any], lock_name: str) -> tuple[bool, tuple[str, ...], tuple[str, ...]]:
    """Where a project says which folders are its workspace packages depends on the package manager whose lockfile it has (slice BR). npm reads `workspaces` of package.json, a list. Yarn 1 reads the
    same, as a list or as an object with a `packages` list. pnpm reads `packages` of `pnpm-workspace.yaml` and IGNORES the `workspaces` of package.json. Returns (whether the project lists workspaces at
    all, the folders in one plain form each, the reasons the list cannot be used: fixed words, never a line of a file). Slice BS: `**` and `!` are read; a Yarn list is read with `yarn=True` and a pnpm list with `pnpm=True`, which handle what the real
    tools do differently (Yarn ignores `!`; npm and Yarn count the project's own folder for a bare `**`, pnpm does not)."""
    try:
        if lock_name == "pnpm-lock.yaml":
            rel = prefix + PNPM_WORKSPACE
            if not _present(root, rel):
                return False, (), ()
            return True, read_patterns(list(read_packages(_read(root, rel, PNPM_WORKSPACE_MAX))), label=_PNPM_LIST, pnpm=True), ()
        if "workspaces" not in package:
            return False, (), ()
        yarn = lock_name == "yarn.lock"
        return True, read_patterns(package["workspaces"], allow_object=yarn, yarn=yarn), ()
    except WorkspaceRefused as exc:
        return True, (), exc.reasons
    except Refused as exc:
        return True, (), (str(exc),)


def _converted(
    name: str,
    data: bytes,
    package: dict[str, Any],
    problems: list[str],
    *,
    top: dict[str, Any] | None = None,
    patterns: Sequence[str] = (),
    members: Sequence[Member] = (),
    entries: Mapping[str, dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """A Yarn or pnpm lockfile as the npm lockfile it stands for, or None with the reasons added to `problems`. The project's own entry is package.json's own (`top`, which is `package` unless pnpm's
    `workspace:` requests were written as plain ranges) with the workspace list `patterns`, so npm finds the two in step; a workspace folder's entry is the manifest written for npm, `entries[folder]`;
    every other entry is laid out from the strict reader's graph. The readers are given the manifests as the project wrote them (`package` and `members`) because that is what the lockfile's
    specifiers are compared with. The caller checks the result with `_check_lock`, the rules npm's own file gets."""
    reader = read_yarn if name == "yarn.lock" else read_pnpm  # looked up here, not kept in a table, so each is the module's current one
    written = entries or {}
    try:
        graph = reader(data, package, members)
        graph = replace(graph, importers=tuple(replace(each, entry=_minimal(written[each.path])) for each in graph.importers))
        tree = layout(graph, limit=MAX_PACKAGES)
    except ConvertError as exc:
        problems.append(str(exc))
        return None
    own = _minimal(package if top is None else top, patterns)
    lock: dict[str, Any] = {key: own[key] for key in ("name", "version") if key in own}
    lock.update({"lockfileVersion": 3, "requires": True, "packages": {"": own, **tree}})
    return lock


def _owner(root: Path, chosen: str) -> tuple[str, tuple[str, ...]]:
    """The folder whose package.json and lockfile decide what `chosen` installs (slice BQ), and the reasons it could not be told. The chosen folder itself, unless it has no lockfile of its own and the
    workspace list of an ancestor (nearest first, up to the project's root) names it: then that ancestor, the workspace root. The list is read the way that ancestor's own package manager reads it
    (`_workspace_list`, slice BR). A list that cannot be read names nothing, but it may have named this folder: when no readable list does, the reasons of the nearest unreadable one are returned too, so
    a folder with no lockfile of its own is not answered as if it were a project of its own (the review of slice BR found the answer was "no lockfile" and "not a plain version range": untrue)."""
    if not chosen or any(_present(root, f"{chosen}/{name}") for name in LOCKFILES):
        return chosen, ()
    unreadable: tuple[str, ...] = ()
    parts = chosen.split("/")
    for cut in range(len(parts) - 1, -1, -1):
        ancestor = "/".join(parts[:cut])
        prefix = f"{ancestor}/" if ancestor else ""
        try:
            package = _parse_json(_read(root, prefix + "package.json", PACKAGE_JSON_MAX), prefix + "package.json")
        except Refused:
            continue
        if isinstance(package, dict):
            _declared, patterns, reasons = _workspace_list(root, prefix, package, _choose_lock(root, prefix, []))
            if matches(patterns, "/".join(parts[cut:])):
                return ancestor, ()  # `_workspace_list` gives reasons only with NO patterns, so a list that names the folder has none to give
            unreadable = unreadable or tuple(reasons)
    return chosen, unreadable


def _nested(paths: Iterable[str]) -> bool:
    """Whether one of the workspace folders is below another (`packages/a` and `packages/a/sub`). Every pair is looked at: after sorting, `a-b` sits between `a` and `a/x`, so neighbours are not enough
    (there are at most 20 folders)."""
    found = list(paths)
    return any(other.startswith(each + "/") for each in found for other in found if each != other)


def _workspace_packages(
    root: Path, base: str, patterns: Sequence[str], problems: list[str], pnpm: bool = False
) -> tuple[tuple[Workspace, ...], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """The workspace packages the list names: each manifest read like the project's own (size, strict JSON, no link), judged like it (`_check_requests`), and written again from what was
    understood. Returns them with the parsed manifests by folder (as the project wrote them) and the manifests as npm is given them (they differ for pnpm, whose `workspace:` requests are written as
    plain ranges: every package's name and version is read first, because a request names another package's). Every fault is a problem (the folders shown are plain names that
    `workspaces.expand` listed; a name is shown only after it passed)."""
    try:
        paths = expand(root, base, patterns, _PNPM_LIST if pnpm else "'workspaces'")
    except WorkspaceRefused as exc:
        problems.extend(exc.reasons)
        return (), {}, {}
    prefix = f"{base}/" if base else ""
    read: list[tuple[str, str, str, dict[str, Any]]] = []  # (folder, the manifest's path, name, manifest) of each package that passed the checks on its own
    seen: dict[str, tuple[str, str]] = {}  # the one folder a name is, by `same_folder`: (the name, the workspace folder)
    for path in paths:
        rel = f"{prefix}{path}/package.json"
        try:
            manifest = _parse_json(_read(root, rel, PACKAGE_JSON_MAX), rel)
        except Refused as exc:
            problems.append(str(exc))
            continue
        if not isinstance(manifest, dict):
            problems.append(f"'{rel}' is not a JSON object.")
            continue
        name = manifest.get("name")
        if not name_ok(name):
            problems.append(f"The package in the workspace folder '{path}' has no name that can be used (a plain package name is needed, with an optional @scope/).")
            continue
        if not usable_on_windows(name):  # the host makes a folder with this name in the cache: `nul` cannot be made on Windows, and `a.` would be the folder `a`
            problems.append(f"The package in the workspace folder '{path}' has a name that Windows cannot make a folder of (a device name such as 'nul', or a name that ends in a dot), so the tests could not use it.")
            continue
        folder_of_name = same_folder(name)
        if folder_of_name in seen:
            earlier_name, earlier_path = seen[folder_of_name]
            if earlier_name == name:
                problems.append(f"Two workspace packages have the same name, so the folders '{earlier_path}' and '{path}' cannot both be installed.")
            else:
                problems.append(f"Two workspace packages have names that are the same folder on some systems (capital letters do not count), so the folders '{earlier_path}' and '{path}' cannot both be installed.")
            continue
        seen[folder_of_name] = (name, path)
        if "workspaces" in manifest:
            problems.append(f"The package in the workspace folder '{path}' has workspaces of its own, which are not read.")
            continue
        read.append((path, rel, name, manifest))
    siblings = {name: _version_of(manifest) for _path, _rel, name, manifest in read}
    found: list[Workspace] = []
    parsed: dict[str, dict[str, Any]] = {}
    written: dict[str, dict[str, Any]] = {}
    for path, rel, name, manifest in read:
        asked = _translated(manifest, siblings, f"'{rel}'", problems) if pnpm else manifest
        _check_requests(f"'{rel}'", asked, problems)
        found.append(Workspace(name, path, _dump(_minimal(asked))))
        parsed[path] = manifest
        written[path] = asked
    return tuple(found), parsed, written


def read_node(root: Path, folder: str = "") -> NodeDeps:
    """`package.json` and its lockfile (`package-lock.json`, or `yarn.lock` or `pnpm-lock.yaml`, which are written again as npm's) of `folder`, checked. A project with no lockfile, a lockfile of version 1,
    links, git or file or http packages, a package from any host but registry.npmjs.org, or a package without an integrity hash is refused with the reasons; so is a list of workspaces that cannot be
    read (slice BQ and BR: where it is kept depends on the package manager). A `.npmrc` or `.yarnrc` beside them is never read."""
    root = Path(root)
    chosen = _folder(root, folder)
    base, unreadable = _owner(root, chosen)  # the chosen folder, or the workspace root that lists it
    if unreadable:  # no lockfile here, and a list above that may have named this folder cannot be read: say why, and nothing that is untrue of the project
        raise DepsRefused(["A folder above this one lists workspace packages, the list cannot be read, and this folder has no lockfile of its own, so it cannot be told whether it is one of them.", *unreadable])
    prefix = f"{base}/" if base else ""
    inside = chosen[len(base) + 1:] if base else chosen  # the chosen folder as the workspace root names it ("" when it is the root itself)
    problems: list[str] = []
    parsed: dict[str, Any] = {}
    try:
        parsed["package.json"] = _parse_json(_read(root, prefix + "package.json", PACKAGE_JSON_MAX), prefix + "package.json")
    except Refused as exc:
        problems.append(str(exc))
    lock_name = _choose_lock(root, prefix, problems)
    raw = b""
    if lock_name:
        try:
            raw = _read(root, prefix + lock_name, LOCK_MAX, _LOCK_HINT)
            if lock_name == "package-lock.json":
                parsed[lock_name] = _parse_json(raw, prefix + lock_name)
        except Refused as exc:
            problems.append(str(exc))
            lock_name = ""
    package = parsed.get("package.json")
    pnpm = lock_name == "pnpm-lock.yaml"
    patterns: tuple[str, ...] = ()
    found: tuple[Workspace, ...] = ()
    manifests: dict[str, dict[str, Any]] = {}  # the workspace packages' manifests as the project wrote them, by folder
    written: dict[str, dict[str, Any]] = {}  # ...and as npm is given them
    top: Any = package  # the project's own manifest as npm is given it
    declared = False  # the project lists workspaces
    if "package.json" in parsed:
        if not isinstance(package, dict):
            problems.append("'package.json' is not a JSON object.")
        else:
            if not pnpm:
                _check_requests("'package.json'", package, problems)
            declared, patterns, reasons = _workspace_list(root, prefix, package, lock_name)
            problems.extend(reasons)
            if patterns:
                found, manifests, written = _workspace_packages(root, base, patterns, problems, pnpm)
                if lock_name in _CONVERTERS and _nested(ws.path for ws in found):
                    problems.append(
                        "A workspace package is inside the folder of another workspace package. Node finds the outer package's own packages first from there, and the lockfile written for it would not "
                        "say so, so a Yarn or pnpm project like that is not installed."
                    )
            if pnpm:  # a `workspace:` request names a workspace package, so it is written after every package was read
                top = _translated(package, {ws.name: _version_of(manifests[ws.path]) for ws in found}, "'package.json'", problems)
                _check_requests("'package.json'", top, problems)
            if base != chosen and inside not in manifests and not problems:
                problems.append(f"The folder '{chosen}' is not one of the project's workspace packages.")
    have_lock = "package-lock.json" in parsed and not (declared and not found)  # a lockfile that is the JSON `null` is still a lockfile, and not a good one; one whose workspaces were refused is not judged on top
    lock: Any = parsed.get("package-lock.json")
    if lock_name in _CONVERTERS and not problems:  # an empty file goes to the reader too: it refuses it in words
        assert isinstance(package, dict)  # no problem was found, so package.json was read and is an object (this only tells the type checker)
        members = [Member(ws.path, ws.name, _version_of(manifests[ws.path]), manifests[ws.path]) for ws in found]
        lock = _converted(lock_name, raw, package, problems, top=top, patterns=patterns, members=members, entries=written)
        have_lock = lock is not None
    packages = scripts = 0
    if have_lock:
        packages, scripts = _check_lock(lock, problems, lock_name or "package-lock.json", found, patterns)
    if problems:
        raise DepsRefused(problems)
    assert isinstance(package, dict) and lock_name  # no problem was found, so both files were read (this only tells the type checker)
    # Both files are written again from what was checked. package.json is rebuilt (npm reads it before the lockfile: see `_plain_spec`), and so is the lockfile's top and its own entry; a package's
    # entry is kept as it is, after the checks above. The legacy `dependencies` section of a v2 lockfile is not shipped: npm reads `packages`.
    shipped = {key: value for key, value in _minimal(lock).items() if key in ("name", "version")}
    shipped["lockfileVersion"] = lock["lockfileVersion"]
    if lock.get("requires") is True:
        shipped["requires"] = True
    shipped["packages"] = {key: _minimal(entry, patterns) if key == "" else entry for key, entry in lock["packages"].items()}
    manager = _CONVERTERS.get(lock_name, "npm")
    listed = (prefix + PNPM_WORKSPACE,) if pnpm and declared else ()  # the file that says which folders are workspaces is a file that was read: a change to it changes what is installed
    files = (prefix + "package.json", *(f"{prefix}{ws.path}/package.json" for ws in found), *listed, prefix + lock_name)
    runners = _runners([package, *([manifests[inside]] if inside in manifests else [])], lock)
    return NodeDeps(_dump(_minimal(top, patterns)), _dump(shipped), packages, scripts, files, runners, manager, found, base)


# ---- the files a proposed change must not touch -----------------------------------------------------------------------------------------------

_DEPENDENCY_FILES = frozenset(
    {"pyproject.toml", "setup.py", "setup.cfg", "pipfile", "pipfile.lock", "poetry.lock", "package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "pnpm-workspace.yaml", ".npmrc", "pip.conf"}
)
_DEPENDENCY_LISTS = re.compile(r"^(?:requirements|constraints)[a-z0-9_.-]*\.txt\Z")


def _same_place(path: str) -> str:
    """A path in the one spelling that every system treats as the same file: slashes forward, no empty or `.` part, no trailing dots or spaces (Windows ignores them), lower case."""
    parts = (part.rstrip(" .").lower() for part in re.split(r"[\\/]", path) if part not in ("", "."))
    return "/".join(parts)


def edits_dependencies(paths: Iterable[str], read: Iterable[str] = ()) -> list[str]:
    """The paths that name a file deciding what gets installed, in any folder and any letter case: a requirements or constraints list, a lockfile, a project file, an install setting, and every
    file in `read` (the files the install actually read, from the project's root: `-r base.txt` may include a file of any name). A change that edits one is tested with what was installed for
    the files as they are, so the check says its 'after' tests could not run."""
    known = {_same_place(path) for path in read if isinstance(path, str)}
    found: set[str] = set()
    for path in paths:
        if not isinstance(path, str):
            continue
        name = re.split(r"[\\/]", path)[-1].rstrip(" .").lower()
        if name in _DEPENDENCY_FILES or _DEPENDENCY_LISTS.match(name) or _same_place(path) in known:
            found.add(path)
    return sorted(found)
