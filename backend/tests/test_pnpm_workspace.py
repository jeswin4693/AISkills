"""Slice BR, task 3: the strict reader of `pnpm-workspace.yaml` (`conductor/pnpm_workspace.py`, docs/yarn-pnpm-workspaces.md).

pnpm takes its list of workspace folders from `packages:` in this file, and unlike `pnpm-lock.yaml` it is WRITTEN BY HAND: indented or not, quoted or not, with comments, beside other settings
(`catalog`, `overrides`, ...). So the reader is tolerant of what people write and strict about what it acts on: only the `packages` list is read, every other key is skipped and never evaluated,
and anything it does not understand is refused by its line number, never by repeating the line. The folders it returns go through the same `read_patterns` as npm's list.
"""

from __future__ import annotations

import pytest

from skillforge.conductor.pnpm_workspace import MAX_ENTRIES, MAX_LINE, MAX_BYTES, read_packages
from skillforge.conductor.workspaces import WorkspaceRefused


def read(text: str | bytes) -> tuple[str, ...]:
    return read_packages(text.encode("utf-8") if isinstance(text, str) else text)


def refusal(text: str | bytes) -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        read(text)
    return " | ".join(caught.value.reasons)


# ---- what people write -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        'packages:\n  - "packages/*"\n',
        "packages:\n  - 'packages/*'\n",
        "packages:\n  - packages/*\n",
        'packages:\n- "packages/*"\n',  # a list that starts at the key's own column is the commonest way to write it
        'packages:\n    - "packages/*"\n',  # four spaces
        'packages:\r\n  - "packages/*"\r\n',
        '﻿packages:\n  - "packages/*"\n',
        '---\npackages:\n  - "packages/*"\n',
        '# the workspace\npackages:\n\n  # all of them\n  - "packages/*"\n\n',
        'packages:\n  - "packages/*" # every package\n',
        "packages:\n  - 'packages/*'   # every package\n",
        "packages:\n  - packages/* # every package\n",
        'packages: ["packages/*"]\n',
        "packages: ['packages/*']\n",
        "packages: [ packages/* ]\n",
        'packages:\n  - "packages/*"',  # no final line break
        '"packages":\n  - "packages/*"\n',
        "'packages':\n  - 'packages/*'\n",
        'packages :\n  - "packages/*"\n',
        'packages: # every folder that holds a package\n  - "packages/*"\n',  # a comment after the key
        'packages:   # every folder\n- "packages/*"\n',
    ],
)
def test_the_ways_people_write_the_list_are_all_read(text: str):
    assert read(text) == ("packages/*",)


def test_several_entries_keep_their_order():
    assert read('packages:\n  - "apps/*"\n  - "packages/*"\n  - tools/cli\n') == ("apps/*", "packages/*", "tools/cli")
    assert read("packages: [apps/*, 'packages/*', \"tools/cli\"]\n") == ("apps/*", "packages/*", "tools/cli")


def test_an_exclusion_is_returned_as_it_is_for_the_list_reader_to_refuse_in_words():
    assert read("packages:\n  - 'packages/*'\n  - '!**/test/**'\n") == ("packages/*", "!**/test/**")


def test_other_keys_are_skipped_whatever_they_hold_and_before_or_after_the_list():
    text = (
        "catalog:\n  react: ^18.2.0\n  lodash: 4.17.21\n"
        "catalogs:\n  react17:\n    react: ^17.0.2\n"
        "overrides:\n  foo@1: 1.2.3\n"
        "onlyBuiltDependencies:\n- esbuild\n- sharp\n"
        "packages:\n  - 'packages/*'\n"
        "linkWorkspacePackages: true\n"
        "publicHoistPattern:\n  - '*eslint*'\n"
    )
    assert read(text) == ("packages/*",)


def test_a_key_called_packages_further_in_is_not_the_list():
    assert read("catalog:\n  packages: 1.0.0\npackages:\n  - 'a/*'\n") == ("a/*",)
    assert read("overrides:\n  packages:\n    - 'not/this'\npackages:\n  - 'a/*'\n") == ("a/*",)


def test_a_list_item_of_another_key_at_the_left_edge_is_not_an_entry_of_packages():
    assert read("onlyBuiltDependencies:\n- esbuild\npackages:\n- 'a/*'\nignoredBuiltDependencies:\n- core-js\n") == ("a/*",)


def test_the_entries_may_be_written_beside_other_settings_that_this_reader_does_not_understand():
    """What a setting says is not read at all (it is already decided in the lockfile): even a value this reader could not parse is passed over."""
    assert read("something: &anchor [1, 2\npackages:\n  - a/*\nother: |\n  free text: here\n") == ("a/*",)


# ---- what is refused -------------------------------------------------------------------------------------------------------------------------


def test_a_file_without_a_list_of_packages_is_refused_and_pnpms_every_folder_is_not_guessed():
    assert "'packages'" in refusal("catalog:\n  a: 1\n")
    assert "'packages'" in refusal("")
    assert "'packages'" in refusal("# nothing here\n")


def test_an_empty_list_is_refused():
    assert "no folder" in refusal("packages:\n")
    assert "no folder" in refusal("packages: []\n")
    assert "no folder" in refusal("packages:\nother: 1\n")


def test_a_second_list_of_packages_is_refused_because_nothing_may_pick_one():
    assert "more than once" in refusal("packages:\n  - a/*\npackages:\n  - b/*\n")


@pytest.mark.parametrize(
    "text",
    [
        "packages: packages/*\n",  # not a list
        "packages: 3\n",
        "packages:\n  a: b\n",  # a mapping
        "packages:\n  - a: b\n",  # a mapping as an entry
        "packages:\n  -\n    - a\n",  # a list in a list
        "packages:\n  - [a]\n",  # a flow list as an entry
        "packages:\n  - {a: b}\n",
        "packages:\n  - &x a/*\n",  # an anchor
        "packages:\n  - *x\n",  # an alias
        "packages:\n  - !!str a/*\n",  # a tag
        "packages:\n  - !a/*\n",  # starts like a tag: pnpm would not read it as a folder either
        "packages:\n  - |\n    a/*\n",  # a block scalar
        "packages:\n  - >\n    a/*\n",
        "packages:\n  - \"a\\x2fb\"\n",  # an escape would be decoded by YAML and is not here
        "packages:\n  - 'a\n",  # an unclosed quote
        'packages:\n  - "a"junk\n',
        "packages:\n  - 'a' 'b'\n",
        "packages:\n  - a: \n",
        "packages: [a/*\n",  # a one-line list must close on the line
        "packages: [a/*, [b]]\n",
        "packages: [a[b]\n",  # a bracket inside an entry: refused here by its line, not passed on as a name
        "packages: [a{b]\n",
        "packages: [a/*, b{c]\n",
        "packages: [a/*,, b]\n",
        "packages: {a: b}\n",
        "packages: &x [a/*]\n",
        "packages: [a/*] junk\n",
        "packages:\n  - a/*\n  junk\n",  # a line that is not an entry, inside the list
        "packages:\n  - a/*\n    more\n",
        "? packages\n: - a/*\n",
        "packages:\n\ta/*\n",  # a tab
        "packages:\n  - a/*\x00\n",
        "packages:\n  - a/‮*\n",  # bidirectional control
        "packages:\n  - a/​*\n",  # zero width space
        "packages:\n  - a/\x85*\n",
    ],
)
def test_a_shape_this_reader_does_not_understand_is_refused_in_words(text: str):
    assert refusal(text)


def test_a_refusal_names_a_line_and_never_repeats_what_the_file_held():
    marker = "SECRET-MARKER-9X"
    for text in (f"packages:\n  - &{marker} a/*\n", f"packages: {marker}\n", f"packages:\n  - [{marker}]\n", f"packages:\n  - '{marker}\n", f"{marker}\x00:\n", f"packages:\n  a: {marker}\n"):
        said = refusal(text)
        assert marker not in said, said
    assert "line 2" in refusal("packages:\n  - &x a/*\n")


def test_a_file_that_is_not_text_is_refused():
    assert "plain text" in refusal(b"packages:\n  - \xff\xfe\n")
    assert "plain text" in refusal(b"\x00\x01\x02")


def test_the_size_the_line_length_and_the_number_of_entries_are_bounded():
    assert str(MAX_BYTES) in refusal(b"#" * (MAX_BYTES + 1)).replace(",", "")
    assert str(MAX_LINE) in refusal("packages:\n  - '" + "a" * MAX_LINE + "'\n").replace(",", "")
    many = "packages:\n" + "".join(f"  - 'a{i}'\n" for i in range(MAX_ENTRIES + 1))
    assert str(MAX_ENTRIES) in refusal(many)
    assert len(read("packages:\n" + "".join(f"  - 'a{i}'\n" for i in range(MAX_ENTRIES)))) == MAX_ENTRIES


def test_a_deeply_hostile_file_does_not_crash_the_reader():
    for text in ("packages:\n" + "  " * 5000 + "- a\n", "packages: [" * 3000 + "\n", "[" * 100_000, "packages:\n  - '" + "'" * 10_000 + "\n", ":" * 50_000, "\n" * 50_000):
        try:
            read(text)
        except WorkspaceRefused:
            pass
