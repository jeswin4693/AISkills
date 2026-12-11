"""npm workspaces for "Check the change" (slice BQ, docs/npm-workspaces.md).

A root `package.json` can list folders that hold the project's other packages (`"workspaces": ["packages/*"]`). npm then keeps ONE lockfile at the root, installs every package's
third-party packages together, and joins the packages to each other with symbolic links (`node_modules/b` -> `../packages/b`). This file holds the strict, pure parts of reading that:

* `read_patterns`: the `workspaces` list. The file is the project's, so only plain relative folder names are accepted, and as a name `*` (one folder) and `**` (any number of folders, none included),
  and a `!` in front of an entry to leave folders out (slice BS: what each of these means was asked of real npm, Yarn 1 and pnpm, docs/workspace-globs.md). Anything else a glob could mean
  (`{a,b}`, `?`, `[ab]`, `a*`, `..`) is refused, and so is a list that npm and pnpm read differently or that Yarn 1 does not read as it is written.
* `matches`: whether a folder is covered by the list (without touching the disk).
* `expand`: the folders the list names that really hold a `package.json`, listed with links never followed, a hidden folder, `node_modules` and `bower_components` never entered.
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
MAX_LISTED_TOTAL_GLOBSTAR = 20_000  # the same for a list with a `**` in an inclusion, which looks through every folder below (a folder is read once however many entries look in it)
MAX_WALK_DEPTH = 20  # folders below the first star that a walk goes down; deeper is refused in words, never cut short

_NEVER = ("node_modules", "bower_components")  # never matched by a star and never a name in a list: pnpm leaves `bower_components` out, npm and Yarn do not, so it is left out for all three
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
    """One entry of the list in its one plain form (a leading `./` and a trailing `/` are dropped), or None when it is not one this reader accepts. A name is a plain one, `*` (exactly one folder)
    or `**` (any number of folders, none at all included; never two side by side). A `!` in front makes it an entry that leaves out the folders the rest matches (slice BS)."""
    if not isinstance(entry, str):
        return None
    negated = entry.startswith("!")
    text = entry[1:] if negated else entry
    if not negated and text.startswith("./"):  # (asked of the real tools for a plain entry only)
        text = text[2:]
    text = text[:-1] if text.endswith("/") else text
    parts = text.split("/")
    if not 1 <= len(parts) <= MAX_DEPTH:
        return None
    for index, part in enumerate(parts):
        if part == "*":
            continue
        if part == "**":
            if index and parts[index - 1] == "**":
                return None
            continue
        if not _SEGMENT.match(part) or (part in _NEVER and not negated):  # an entry that leaves folders out may name them: it takes out nothing a star could have brought in
            return None
    return ("!" if negated else "") + "/".join(parts)


def _object_list(value: dict, label: str) -> object:
    """Yarn's `{"packages": [...], "nohoist": [...]}` (slice BR): the list, when nothing else is in it. `nohoist` changes where Yarn puts packages, which cannot be copied, so only an empty one passes."""
    if "packages" not in value or not set(value) <= {"packages", "nohoist"}:
        raise WorkspaceRefused([f"{label} is an object with something other than a 'packages' list (and Yarn's 'nohoist'); that is not read."])
    if "nohoist" in value and value["nohoist"] != []:
        raise WorkspaceRefused([f"{label} has 'nohoist', which changes where Yarn puts packages; that cannot be reproduced here, so the project is not installed."])
    return value["packages"]


def read_patterns(value: object, *, allow_object: bool = False, label: str = "'workspaces'", yarn: bool = False, pnpm: bool = False) -> tuple[str, ...]:
    """The folders a `workspaces` value names, in one plain form each, in the order written and without repeats; or `WorkspaceRefused`. `allow_object` reads Yarn's object form (slice BR) and
    `label` is how the refusals call the list (pnpm's is a list of another file). Slice BS asked the real tools about every shape (docs/workspace-globs.md) and three things they do differently are
    handled here. `yarn` is a list that Yarn 1 reads: it ignores an entry that starts with `!`, so such an entry is refused. A `**` alone also names the project's own folder for npm and Yarn but never for
    pnpm, so it is refused for them; `pnpm` is a list pnpm reads, where it is written as `*/**` (the same folders without the project's own), the form npm is then given. And npm drops an entry
    altogether when the pattern of a `!` entry, read as a glob, matches that entry's own text, where pnpm only leaves out the folders: such a list is refused, for everybody."""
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
    numbers: list[int] = []  # the number each kept entry had in the list as it was written
    problems: list[str] = []
    excluding = False  # an entry that starts with `!` has been seen
    for number, entry in enumerate(value, 1):
        plain = _plain(entry)
        if plain is None:
            problems.append(
                f"Entry {number} of {label} is not a plain folder: only names of letters, digits, '_', '.' and '-' (not starting with a dot) are read, at most {MAX_DEPTH} deep, "
                "with '*' (one folder) or '**' (any number of folders) as a name, and '!' in front of an entry to leave folders out; '{}', '?', '[]', a star inside a name, '..' and absolute paths are not."
            )
            continue
        if plain.startswith("!"):
            excluding = True
            if yarn:
                problems.append(
                    f"Entry {number} of {label} starts with '!'. Yarn 1 does not apply such an entry (it ignores it), so the folders it names would still be workspace packages and the list would not "
                    "mean what it says; the project is not read."
                )
        else:
            if excluding:
                problems.append(f"Entry {number} of {label} comes after an entry that starts with '!'. npm and pnpm do not agree on what that means, so every '!' entry has to be the last ones.")
            if plain == "**":
                if pnpm:
                    plain = "*/**"  # pnpm never counts the project's own folder, which is what `*/**` names too (every folder below it, at any depth)
                else:
                    problems.append(
                        f"Entry {number} of {label} is '**' alone. {'Yarn 1' if yarn else 'npm'} counts the project's own folder as a workspace package for it, which is not read here."
                        + ("" if yarn else " (pnpm does not; write '*/**' for every folder below the project's own.)")
                    )
        if plain not in found:
            found.append(plain)
            numbers.append(number)
    if not problems and all(each.startswith("!") for each in found):
        problems.append(f"{label} has only entries that start with '!'; it needs at least one entry that names folders to include.")
    if not problems:
        problems.extend(_dropped_by_npm(found, numbers, label)[:1])
    if problems:
        raise WorkspaceRefused(problems)
    return tuple(found)


def _text_glob(pattern: Sequence[str], text: Sequence[str]) -> bool:
    """`minimatch`'s reading of a pattern against the TEXT of an entry, as npm asks it: like `_glob`, except that a `**` at the end has to stand for at least one name (npm's own minimatch says the
    pattern `a/b/**` does not match the text `a/b`, though the folders `a/b` and below are all that a `!a/b/**` entry names). Checked against npm's minimatch for 14,400 pairs (docs/workspace-globs.md)."""
    return _glob([*pattern[:-1], "*", "**"] if pattern[-1] == "**" else pattern, text)


def _dropped_by_npm(found: Sequence[str], numbers: Sequence[int], label: str) -> list[str]:
    """npm's own library (`@npmcli/map-workspaces`) takes every `!` entry and removes each entry whose TEXT it matches as a glob (`minimatch.match(patterns, negated)`), before it looks at a single folder:
    `['packages/**', '!packages/*']` is no entry at all for npm, and for pnpm it is every folder below the first level. The real tools gave different folders for such lists (docs/workspace-globs.md), so they
    are refused, as a list that is not the same thing everywhere."""
    included = [(each, number) for each, number in zip(found, numbers) if not each.startswith("!")]
    for each, number in zip(found, numbers):
        if each.startswith("!"):
            for text, taken in included:
                if _text_glob(each[1:].split("/"), text.split("/")):
                    return [
                        f"Entry {number} of {label} starts with '!' and, read as a pattern, matches the text of entry {taken}. npm then drops entry {taken} altogether, while pnpm only leaves out "
                        f"the folders entry {number} names, so the two do not agree and the list is not read."
                    ]
    return []


def _wild_ok(name: str) -> bool:
    """Whether a star may stand for this folder name: not one that starts with a dot, and never `node_modules` or `bower_components`."""
    return not name.startswith(".") and name not in _NEVER


def _glob(parts: Sequence[str], names: Sequence[str]) -> bool:
    """Whether the folder `names` (one name per level) is one the entry `parts` names: a name for the same name, `*` for exactly one folder, `**` for any number of folders (none too). Worked out as a
    table over the names, so a long path is no recursion and a hostile one costs only its length."""
    reach = [False] * (len(names) + 1)  # reach[j]: the parts so far can stand for the first j names
    reach[0] = True
    for part in parts:
        step = [False] * (len(names) + 1)
        if part == "**":
            for j in range(len(names) + 1):
                step[j] = reach[j] or (j > 0 and step[j - 1] and _wild_ok(names[j - 1]))
        elif part == "*":
            for j in range(1, len(names) + 1):
                step[j] = reach[j - 1] and _wild_ok(names[j - 1])
        else:
            for j in range(1, len(names) + 1):
                step[j] = reach[j - 1] and names[j - 1] == part
        reach = step
    return reach[len(names)]


def _is_covered(patterns: Sequence[str], names: Sequence[str]) -> bool:
    included = any(_glob(each.split("/"), names) for each in patterns if not each.startswith("!"))
    return included and not any(_glob(each[1:].split("/"), names) for each in patterns if each.startswith("!"))


def matches(patterns: Sequence[str], rel: str) -> bool:
    """Whether the folder `rel` (relative to the folder that holds the list, `/` between names) is one the list names: one an inclusion matches and no `!` entry does. `x/*` covers the folders directly
    below `x`, `x/**` every folder below it and `x` itself (what the real tools do, docs/workspace-globs.md)."""
    if not rel:
        return False
    return _is_covered(patterns, rel.split("/"))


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


class _Listing:
    """The folders below a folder, read once and kept (a folder that two entries look through is counted once), with every entry counted toward the bound of one folder and of the whole list."""

    def __init__(self, label: str, limit: int) -> None:
        self.label = label
        self.limit = limit
        self.total = 0
        self._kept: dict[str, tuple[str, ...]] = {}

    def children(self, folder: Path) -> tuple[str, ...]:
        """The names of the real sub-folders of `folder` that a star may stand for: not a link, not hidden, not `node_modules` or `bower_components`."""
        key = str(folder)
        if key in self._kept:
            return self._kept[key]
        names: list[str] = []
        try:
            with os.scandir(folder) as listing:
                for number, entry in enumerate(listing, 1):
                    if number > MAX_LISTED:
                        raise WorkspaceRefused([f"A folder that {self.label} lists holds more than {MAX_LISTED:,} entries, which is too many to look through."])
                    self.total += 1
                    if self.total > self.limit:
                        raise WorkspaceRefused([f"The folders that {self.label} lists hold more than {self.limit:,} entries in all, which is too many to look through."])
                    if not _wild_ok(entry.name) or not entry.is_dir(follow_symlinks=False):
                        continue
                    if _real_dir(folder / entry.name):
                        names.append(entry.name)
        except OSError:
            raise WorkspaceRefused([f"A folder that {self.label} lists could not be read."]) from None
        self._kept[key] = tuple(sorted(names))
        return self._kept[key]


def _walk(folder: Path, rel: str, parts: Sequence[str], listing: _Listing, found: set[str], tried: set[tuple[str, int]], depth: int, label: str) -> None:
    """Every folder below `folder` (called `rel` from the workspace root) that the rest of an entry, `parts`, names and that holds a `package.json`, added to `found`. A `**` is tried with no folder and then with
    each sub-folder; what was tried for a folder and a place in the entry is not tried again."""
    if (rel, len(parts)) in tried:
        return
    tried.add((rel, len(parts)))
    if depth > MAX_WALK_DEPTH:
        raise WorkspaceRefused([f"A folder that {label} lists is nested deeper than {MAX_WALK_DEPTH} levels, which is too deep to look through."])
    if not parts:
        if rel and _has_package_json(folder):
            found.add(rel)
        return
    head = parts[0]
    if head == "**":
        _walk(folder, rel, parts[1:], listing, found, tried, depth, label)
        for name in listing.children(folder):
            _walk(folder / name, f"{rel}/{name}" if rel else name, parts, listing, found, tried, depth + 1, label)
    elif head == "*":
        for name in listing.children(folder):
            _walk(folder / name, f"{rel}/{name}" if rel else name, parts[1:], listing, found, tried, depth + 1, label)
    elif head in listing.children(folder):  # a name after a star is found in the listing, so it is spelled as it is on disk
        _walk(folder / head, f"{rel}/{head}" if rel else head, parts[1:], listing, found, tried, depth + 1, label)


def expand(project: Path, base: str, patterns: Sequence[str], label: str = "'workspaces'") -> tuple[str, ...]:
    """The workspace folders, relative to `base` (the folder that holds the list, itself relative to `project`), sorted. Every inclusion is looked for on disk: a name that has no star must be a real folder that holds a
    `package.json`; one with a star lists the real sub-folders and keeps the ones that hold one (a hidden folder, `node_modules` and `bower_components` are never matched, a link is never followed). The `!` entries
    then take out the folders they match. At most `MAX_WORKSPACES` are left; none at all is a refusal too. `label` is how the refusals call the list (pnpm's is a list of another file)."""
    top = Path(project) / base if base else Path(project)
    inclusions = [each.split("/") for each in patterns if not each.startswith("!")]
    exclusions = [each[1:].split("/") for each in patterns if each.startswith("!")]
    listing = _Listing(label, MAX_LISTED_TOTAL_GLOBSTAR if any("**" in each for each in inclusions) else MAX_LISTED_TOTAL)
    found: set[str] = set()
    missing: list[str] = []
    for parts in inclusions:
        fixed = 0
        while fixed < len(parts) and parts[fixed] not in ("*", "**"):
            fixed += 1
        prefix = "/".join(parts[:fixed])
        folder = _below(top, prefix)
        if fixed == len(parts):  # a name that has no star: one exact folder
            if folder is None or not _has_package_json(folder):
                missing.append(prefix)
            else:
                found.add(prefix)
        elif folder is not None:
            _walk(folder, prefix, parts[fixed:], listing, found, set(), 0, label)
    left = {each for each in found if not any(_glob(out, each.split("/")) for out in exclusions)}
    for each in missing:
        if not any(_glob(out, each.split("/")) for out in exclusions):  # a folder an exclusion names is not wanted, so it is no fault that it is not there
            raise WorkspaceRefused([f"The folder '{each}' is in {label} but is not a folder that holds a package.json."])  # an entry that passed `read_patterns` is plain, so it is safe to show
    if any(not _SEGMENT.fullmatch(name) for each in left for name in each.split("/")):
        raise WorkspaceRefused([f"A folder that {label} matches has a name that is not plain (letters, digits, '_', '.' and '-'), so the tests could not use it."])
    if len(left) > MAX_WORKSPACES:
        raise WorkspaceRefused([f"The project has more than {MAX_WORKSPACES} workspace packages; at most {MAX_WORKSPACES} are read (each one is a folder in the test box)."])
    if not left:
        raise WorkspaceRefused([f"{label} matches no folder that holds a package.json."])
    return tuple(sorted(left))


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
