"""Helpers for the lockfile tests (slice BP): walk a written npm tree the way Node does."""

from __future__ import annotations


def resolve(tree: dict[str, dict], place: str, name: str) -> str | None:
    """The place `name` is found at when asked for from `place`: the package's own `node_modules`, then each folder above it, as Node does."""
    here = place
    while True:
        candidate = f"{here}/node_modules/{name}" if here else f"node_modules/{name}"
        if candidate in tree:
            return candidate
        if not here:
            return None
        cut = here.rfind("/node_modules/")
        here = here[:cut] if cut >= 0 else ""


def version_seen(tree: dict[str, dict], place: str, name: str) -> str | None:
    """The version a package at `place` gets when it asks for `name` (the project itself is place "")."""
    found = resolve(tree, place, name)
    return tree[found]["version"] if found else None


def every_request_is_answered(tree: dict[str, dict]) -> list[str]:
    """What is wrong with a tree, as words: a package whose dependency (required or optional) is found nowhere. Empty when the tree is whole."""
    wrong: list[str] = []
    for place, entry in tree.items():
        for field in ("dependencies", "optionalDependencies"):
            for dep in entry.get(field, {}):
                if resolve(tree, place, dep) is None:
                    wrong.append(f"{place} cannot find {dep}")
    return wrong
