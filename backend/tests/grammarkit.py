"""What a test does when a tree-sitter grammar it needs is not on this computer (slice CP; the rule is in tests/test_grammar_skips.py).

Python, JavaScript and TypeScript parse with grammars that are installed with the project. Every other language is downloaded on first use by `tree-sitter-language-pack`, which needs the internet
once. A test that needs such a grammar calls `need("java")`:

- the grammar PACK is missing: the test FAILS (the pack is in requirements.txt, so this is a broken install, not a property of the machine);
- the pack is there but the grammar could not be loaded (no internet, offline mode): the test SKIPS with one explicit reason (`explain`). That reason is deliberately not on the gates tool's list of
  known skips (scripts/gates_skips.py), so a gate run that had to skip such a test is "unclear", never "passed".
"""

from __future__ import annotations

import pytest


def explain(name: str, why: str | None) -> str:
    """The one sentence a test gives when a grammar is missing: what, why, and the command that fixes it."""
    return f"a grammar these tests need is missing here ({name}): {why}. With the internet on, run: python -m skillforge languages --download-all"


def require_pack():
    """The grammar pack, or a failure in plain words when it is not installed."""
    from skillforge.graph import languages

    pack = languages._pack()
    if pack is None:
        pytest.fail("the grammar pack (tree-sitter-language-pack, listed in requirements.txt) is not installed: run pip install -r requirements.txt")
    return pack


def need(*names: str) -> None:
    """Skip the test when one of these grammars cannot be loaded; fail it when the grammar pack is not installed."""
    from skillforge.graph import languages

    require_pack()
    for name in names:
        parser, why = languages.get_parser(name)
        if parser is None:
            pytest.skip(explain(name, why))
