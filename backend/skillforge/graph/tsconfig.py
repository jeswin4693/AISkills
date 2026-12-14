"""Path aliases of a TypeScript or JavaScript project, read from its `tsconfig.json` or `jsconfig.json`.

`import { x } from "@/lib/api"` is not a package and not a relative path: the project's own config says where `@/` points
(`"paths": {"@/*": ["./src/*"]}`). A config file is data, so it is only read as data: nothing in it is run or followed.
"""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path

CONFIG_NAMES = ("tsconfig.json", "jsconfig.json")
MAX_BYTES = 1_000_000  # the same cap as a source file

# A tsconfig may hold comments and trailing commas, which plain JSON does not allow. Both patterns keep a string whole (group 1), so a `//` or a `,]`
# inside a string is never touched. A string or a comment that is never closed runs to the END of the text (`\Z`) instead of failing: a pattern that
# fails at one quote and then tries again from the next quote reads the rest of the text once per quote, which is minutes for a file made on purpose
# (the independent review of slice BW measured 33 s for 40 KB). Running to the end means the first try always succeeds, so each character is read once.
_STRING = r'"(?:[^"\\]|\\.?)*(?:"|\Z)'
_COMMENTS = re.compile(rf"({_STRING})|//[^\n]*|/\*.*?(?:\*/|\Z)", re.DOTALL)
_COMMAS = re.compile(rf"({_STRING})|,(?=\s*[}}\]])", re.DOTALL)


def _loads(text: str) -> object:
    try:
        return json.loads(text)
    except RecursionError as exc:  # `[[[[...` a thousand deep: not a ValueError, so it would stop the whole run instead of one config
        raise ValueError("nested too deeply") from exc


def _without_comment(match: re.Match[str]) -> str:
    whole = match.group(0)
    if match.group(1) is not None:
        return whole  # a string: kept whole
    if whole.startswith("/*") and not (len(whole) >= 4 and whole.endswith("*/")):
        return whole  # a comment that is never closed: left in, so the JSON reader refuses the file, and it is not read as a shorter one
    return " "


def parse(text: str) -> object:
    """The data in a config file: plain JSON first, then JSON with comments and trailing commas. Raises ValueError for anything else."""
    try:
        return _loads(text)
    except ValueError:
        pass
    text = _COMMENTS.sub(_without_comment, text)
    text = _COMMAS.sub(lambda m: m.group(1) or "", text)
    return _loads(text)


@dataclass(frozen=True)
class Aliases:
    base: str  # the folder (relative to the repository root, POSIX) that the targets of `paths` are written against
    paths: tuple[tuple[str, tuple[str, ...]], ...]  # (pattern, targets) in the file's order

    def _places(self, targets: tuple[str, ...], middle: str) -> list[str]:
        # a target written with backslashes (a file made on Windows) means the same to the compiler as one with slashes
        return [posixpath.normpath(posixpath.join(self.base, t.replace("\\", "/").replace("*", middle))) for t in targets]

    def candidates(self, spec: str) -> list[str]:
        """The places (without extension) that an import written as `spec` may point to. Like the compiler, only the best entry counts:
        an entry without a star that is the spelling itself, otherwise the one whose start before the star is the longest."""
        best: tuple[int, tuple[str, ...], str] | None = None
        for pattern, targets in self.paths:
            if "*" not in pattern:
                if spec == pattern:
                    return self._places(targets, "")
                continue
            prefix, _, suffix = pattern.partition("*")
            if len(spec) >= len(prefix) + len(suffix) and spec.startswith(prefix) and spec.endswith(suffix):
                if best is None or len(prefix) > best[0]:
                    best = (len(prefix), targets, spec[len(prefix): len(spec) - len(suffix)])
        return self._places(best[1], best[2]) if best else []


def load(root: Path, rel: str) -> Aliases | None:
    """The aliases a config file sets, or None when it sets none. Raises ValueError when the file cannot be used at all (too big, not readable, not JSON)."""
    path = root / rel
    try:
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("too big")
        data = parse(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise ValueError(f"unreadable: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("not an object")
    options = data.get("compilerOptions")
    paths = options.get("paths") if isinstance(options, dict) else None
    if not isinstance(options, dict) or not isinstance(paths, dict):
        return None
    base_url = options.get("baseUrl")  # the targets are written against `baseUrl` when there is one, else against the config's own folder
    base = posixpath.normpath(posixpath.join(posixpath.dirname(rel), base_url)) if isinstance(base_url, str) else posixpath.dirname(rel)
    entries = tuple(
        (pattern, tuple(t for t in targets if isinstance(t, str)))
        for pattern, targets in paths.items()
        if isinstance(targets, list)
    )
    return Aliases("" if base == "." else base, entries) if entries else None
