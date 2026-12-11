"""npm workspaces for "Check the change" (slice BQ, docs/npm-workspaces.md).

A root `package.json` can list folders that hold the project's other packages (`"workspaces": ["packages/*"]`). npm then keeps ONE lockfile at the root, installs every package's
third-party packages together, and joins the packages to each other with symbolic links (`node_modules/b` -> `../packages/b`). This file holds the strict, pure parts of reading that:

* `read_patterns`: the `workspaces` list. The file is the project's, so only plain relative folder names are accepted, with at most one `*`, and only as the last name. Anything npm's glob
  would read as something else (`**`, `!`, `{a,b}`, `..`) is refused.
* `matches`: whether a folder is covered by the list (without touching the disk).
* `expand`: the folders the list names that really hold a `package.json`, listed with links never followed.
* `name_ok`: whether a workspace package's NAME can be the name of a folder in the test box (a mount target).
* `usable_on_windows` and `same_folder`: whether that folder can be made on Windows at all, and which names are ONE folder on a system that ignores capitals.

Every refusal is made of fixed words, with at most a folder name or a pattern that already passed the strict reader here (letters, digits, `_`, `.` and `-`, each name at most 100 characters: a string
with no markup and no line break in it). Nothing else that the project wrote is repeated: the rest is a string a hostile project chose.
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ..sandbox import Mount
from ..sandbox.docker import MODULES_DEPTH
from .actions import _RESERVED, _is_link

MAX_WORKSPACES = 20  # packages that may be workspaces: each is a mount in the test box, and the box's command line has a size limit on Windows (measured, docs/npm-workspaces.md)
MAX_PATTERNS = 50  # entries in the `workspaces` list
MAX_DEPTH = 4  # names in one entry (`a/b/c/*`)
MAX_LISTED = 2_000  # entries of one folder looked at before it is called too large
MOUNT_TEXT_MAX = 28_000  # characters of every workspace mount (its host path, its target and `MOUNT_OVERHEAD`) added together: Windows ends a command line at 32,767 and the rest of the box's command needs about 3,000
MOUNT_OVERHEAD = 12  # `-v`, the two colons, `ro`, the spaces, and the four more characters a host path has in WSL's form (a drive letter, `C:`, becomes `/mnt/c`)
MAX_LISTED_TOTAL = 5_000  # entries looked at for the whole list: 50 patterns times a big folder each was a hundred thousand entries (about ten seconds, measured) for one preview

_SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\Z")  # one folder name: the sandbox's own rule for a name in a path given to the box
_NAME_PART = r"[A-Za-z0-9_][A-Za-z0-9._~-]{0,99}"  # one part of a package name, as the box accepts it in a mount target (a package name allows up to 214 characters; this is narrower on purpose)
_NAME = re.compile(rf"^(?:@{_NAME_PART}/)?{_NAME_PART}\Z")


class WorkspaceRefused(Exception):
    """The `workspaces` of this project cannot be used. `reasons` is what to tell the person: fixed words, never a name from the project."""

    def __init__(self, reasons: Sequence[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons: tuple[str, ...] = tuple(reasons)


@dataclass(frozen=True)
class Workspace:
    """One workspace package: its NAME (plain, usable as a folder name in the box), its folder `path` relative to the folder that holds the list, and its `manifest`, the package.json written
    again from what was checked (what npm is given for it)."""

    name: str
    path: str
    manifest: bytes


@dataclass(frozen=True)
class Placed:
    """A workspace package as the test box needs it: its NAME (the box's `/node_modules/<name>` is the package's own folder), its `path` relative to the PROJECT (the folder of the copy that is
    mounted there) and `nested`, the host folder that holds the packages npm installed below it (None when it has none of its own)."""

    name: str
    path: str
    nested: Path | None


def name_ok(name: object) -> bool:
    """Whether a package name can be a folder name in the test box: a plain name, with or without a scope, each part at most 100 characters, and never `node_modules`."""
    return isinstance(name, str) and bool(_NAME.match(name)) and "node_modules" not in name.replace("@", "/").split("/")


def usable_on_windows(name: str) -> bool:
    """Whether every folder of a package name (`@scope/name` is two) can be made on Windows: no device name (`nul`, `con`, `com1`, also with an extension, `nul.txt`) and no final dot (Windows drops
    it, so `a.` would be the folder `a`). The host makes an empty folder with the name in the cache, so this is judged on every system, to give the same answer everywhere."""
    for part in name.split("/"):
        if part.endswith(".") or part.split(".")[0].upper() in _RESERVED:
            return False
    return True


def same_folder(name: str) -> str:
    """The one spelling of a package name under which systems that ignore capitals (Windows, macOS by default) see ONE folder: `Foo` and `foo` are the same folder, so two packages of those names would
    share one mount point and the later mount would hide the earlier. (A final dot is the other way a name is changed there, and `usable_on_windows` has already refused it.) Names are ASCII here."""
    return name.lower()


# ---- the list ---------------------------------------------------------------------------------------------------------------------------------


def _plain(entry: object) -> str | None:
    """One entry of the list in its one plain form (a leading `./` and a trailing `/` are dropped), or None when it is not one this reader accepts."""
    if not isinstance(entry, str):
        return None
    text = entry[2:] if entry.startswith("./") else entry
    text = text[:-1] if text.endswith("/") else text
    parts = text.split("/")
    if not 1 <= len(parts) <= MAX_DEPTH:
        return None
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        if part == "*" and last:
            continue
        if not _SEGMENT.match(part) or part == "node_modules":
            return None
    return "/".join(parts)


def _object_list(value: dict, label: str) -> object:
    """Yarn's `{"packages": [...], "nohoist": [...]}` (slice BR): the list, when nothing else is in it. `nohoist` changes where Yarn puts packages, which cannot be copied, so only an empty one passes."""
    if "packages" not in value or not set(value) <= {"packages", "nohoist"}:
        raise WorkspaceRefused([f"{label} is an object with something other than a 'packages' list (and Yarn's 'nohoist'); that is not read."])
    if "nohoist" in value and value["nohoist"] != []:
        raise WorkspaceRefused([f"{label} has 'nohoist', which changes where Yarn puts packages; that cannot be reproduced here, so the project is not installed."])
    return value["packages"]


def read_patterns(value: object, *, allow_object: bool = False, label: str = "'workspaces'") -> tuple[str, ...]:
    """The folders a `workspaces` value names, in one plain form each, in the order written and without repeats; or `WorkspaceRefused`. `allow_object` reads Yarn's object form (slice BR) and
    `label` is how the refusals call the list (pnpm's is a list of another file)."""
    if isinstance(value, dict):
        if not allow_object:
            raise WorkspaceRefused([f"{label} is written as an object (with a 'packages' list); only a plain list of folders is read."])
        value = _object_list(value, label)
    if not isinstance(value, list):
        raise WorkspaceRefused([f"{label} is not a list of folders."])
    if not value:
        raise WorkspaceRefused([f"{label} lists no folder."])
    if len(value) > MAX_PATTERNS:
        raise WorkspaceRefused([f"{label} lists {len(value):,} entries; the most that is read is {MAX_PATTERNS}."])
    found: list[str] = []
    problems: list[str] = []
    for number, entry in enumerate(value, 1):
        plain = _plain(entry)
        if plain is None:
            problems.append(
                f"Entry {number} of {label} is not a plain folder: only names of letters, digits, '_', '.' and '-' (not starting with a dot) are read, at most {MAX_DEPTH} deep, "
                "with a single '*' allowed as the last name; '**', '!', '{}', '..' and absolute paths are not."
            )
        elif plain not in found:
            found.append(plain)
    if problems:
        raise WorkspaceRefused(problems)
    return tuple(found)


def matches(patterns: Sequence[str], rel: str) -> bool:
    """Whether the folder `rel` (relative to the folder that holds the list, `/` between names) is one the list names. `x/*` covers the folders directly below `x`, nothing deeper."""
    if not rel:
        return False
    head, _, last = rel.rpartition("/")
    for pattern in patterns:
        if pattern == "*":
            if not head:
                return True
        elif pattern.endswith("/*"):
            if head == pattern[:-2] and last:
                return True
        elif rel == pattern:
            return True
    return False


# ---- the folders on disk ----------------------------------------------------------------------------------------------------------------------


def _real_dir(path: Path) -> bool:
    """A folder that is not a link (nor a junction)."""
    try:
        return path.is_dir() and not _is_link(str(path))
    except OSError:
        return False


def _has_package_json(folder: Path) -> bool:
    manifest = folder / "package.json"
    try:
        return manifest.is_file() and not _is_link(str(manifest))
    except OSError:
        return False


def _spelled_as_on_disk(top: Path, path: Path, parent: str) -> bool:
    """Whether `path` (`top/parent`) is a folder that is called that on disk. Windows finds `Packages/a` when the folder is `packages/a`; the box would be given a target and the lockfile checked with the
    wrong spelling. Both sides are made real by the system (capitals, short names), and then compared exactly: on a system that tells capitals apart nothing can differ, and a failure is no."""
    try:
        return os.path.realpath(path) == os.path.join(os.path.realpath(top), *[p for p in parent.split("/") if p])
    except (OSError, ValueError):
        return False


def _below(top: Path, parent: str) -> Path | None:
    """`top/parent` if every name on the way is a real folder spelled as it is on disk, else None (a link on the way means the folder is not really inside the project)."""
    path = top
    for part in [p for p in parent.split("/") if p]:
        path = path / part
        if not _real_dir(path):
            return None
    return path if _spelled_as_on_disk(top, path, parent) else None


def expand(project: Path, base: str, patterns: Sequence[str], label: str = "'workspaces'") -> tuple[str, ...]:
    """The workspace folders, relative to `base` (the folder that holds the list, itself relative to `project`), sorted. A `*` lists a folder and keeps the real sub-folders that hold a `package.json`
    (a hidden folder and `node_modules` are never matched, a link is never followed); a literal name must be such a folder. At most `MAX_WORKSPACES`; none at all is a refusal too. `label` is how the
    refusals call the list (pnpm's is a list of another file)."""
    top = Path(project) / base if base else Path(project)
    found: set[str] = set()
    unusable = 0
    listed = 0  # entries looked at for the whole list
    for pattern in patterns:
        if pattern == "*" or pattern.endswith("/*"):
            parent = "" if pattern == "*" else pattern[:-2]
            folder = _below(top, parent)
            if folder is None:
                continue
            try:
                with os.scandir(folder) as listing:
                    for number, entry in enumerate(listing, 1):
                        if number > MAX_LISTED:
                            raise WorkspaceRefused([f"A folder that {label} lists holds more than {MAX_LISTED:,} entries, which is too many to look through."])
                        listed += 1
                        if listed > MAX_LISTED_TOTAL:
                            raise WorkspaceRefused([f"The folders that {label} lists hold more than {MAX_LISTED_TOTAL:,} entries in all, which is too many to look through."])
                        if entry.name.startswith(".") or entry.name == "node_modules":
                            continue
                        child = folder / entry.name
                        if not _real_dir(child) or not _has_package_json(child):
                            continue
                        if not _SEGMENT.match(entry.name):
                            unusable += 1
                            continue
                        found.add(f"{parent}/{entry.name}" if parent else entry.name)
            except OSError:
                raise WorkspaceRefused([f"A folder that {label} lists could not be read."]) from None
        else:
            folder = _below(top, pattern)
            if folder is None or not _has_package_json(folder):
                raise WorkspaceRefused([f"The folder '{pattern}' is in {label} but is not a folder that holds a package.json."])  # a pattern that passed `read_patterns` is plain, so it is safe to show
            found.add(pattern)
        if len(found) > MAX_WORKSPACES:
            raise WorkspaceRefused([f"The project has more than {MAX_WORKSPACES} workspace packages; at most {MAX_WORKSPACES} are read (each one is a folder in the test box)."])
    if unusable:
        raise WorkspaceRefused([f"A folder that {label} matches has a name that is not plain (letters, digits, '_', '.' and '-'), so the tests could not use it."])
    if not found:
        raise WorkspaceRefused([f"{label} matches no folder that holds a package.json."])
    return tuple(sorted(found))


# ---- the test box ----------------------------------------------------------------------------------------------------------------------------


def mounts_for(copy_root: Path, placed: Sequence[Placed]) -> tuple[Mount, ...]:
    """What the test box is given for the project's workspace packages, besides the one cached `/node_modules` (all read-only; slice BQ, docs/npm-workspaces.md).

    npm joins workspace packages with links (`node_modules/b` -> `../packages/b`) and the cache holds no links, so each package is mounted from the COPY at `/node_modules/<name>`: a sibling's
    own files are what is tested, and a change the run proposed to it is seen by the package that imports it. The packages npm installed BELOW a workspace package (a version that differs from
    the hoisted one) are the cache's `nested` folder, mounted at both places the package can be reached from, because Node looks for a package's own `node_modules` beside the path it ran the
    package from: `/skill/<folder>/node_modules` when the tests start there, `/node_modules/<name>/node_modules` when a sibling imports it. Each such folder must exist in the copy to be mounted
    over, so an empty one is made there (the copy is thrown away, and an empty folder is nothing to git or to a test).

    A folder that is missing from the copy (a project folder the copy leaves out, such as one named `build`), nested deeper than the box takes, not preparable, or so many and so long that the box's command
    would pass the command line's limit is an `OSError` in fixed words: the real error holds the copy's
    path, which holds names the project chose."""
    mounts: list[Mount] = []
    for item in sorted(placed, key=lambda p: (p.path, p.name)):
        parts = item.path.split("/")
        folder = _below(copy_root, item.path) if all(_SEGMENT.match(part) for part in parts) else None
        if folder is None:
            raise OSError("A workspace package's folder is not in the copy of the project, so the test box cannot be given it.")
        mounts.append(Mount(folder, f"/node_modules/{item.name}"))
        if item.nested is None:
            continue
        if len(parts) > MODULES_DEPTH:  # the box takes no deeper `/skill/...` mount; its own refusal is a ValueError that no caller expects
            raise OSError("A workspace package's folder is nested too deeply for the test box.")
        try:
            point = folder / "node_modules"
            point.mkdir(exist_ok=True)
            ready = _real_dir(point)
        except OSError:
            ready = False
        if not ready:
            raise OSError("A workspace package's folder could not be prepared for the test box.")
        mounts += [Mount(item.nested, f"/skill/{item.path}/node_modules"), Mount(item.nested, f"/node_modules/{item.name}/node_modules")]
    if sum(len(str(m.host)) + len(m.target) + MOUNT_OVERHEAD for m in mounts) > MOUNT_TEXT_MAX:  # a path the disk can hold is up to 259 characters (more where long paths are on), names up to 203
        raise OSError("The folders of the workspace packages make a command for the test box that is too long for this computer.")
    return tuple(mounts)
