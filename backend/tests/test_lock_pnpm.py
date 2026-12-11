"""Slice BP, task 3: the strict reader of a pnpm `pnpm-lock.yaml`, lockfile version 9.0 (`conductor/lock_pnpm.py`, docs/yarn-pnpm.md).

Like the Yarn reader's tests: the real file a real pnpm wrote, then a long table of what is refused. The two package managers were run on the same project, so their trees must agree.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from skillforge.conductor.lock_convert import ConvertError, layout
from skillforge.conductor.lock_pnpm import read_pnpm
from skillforge.conductor.lock_yarn import read_yarn
from tests.lockkit import every_request_is_answered, version_seen

FIXTURES = Path(__file__).parent / "fixtures" / "lockfiles"
SHA512 = "sha512-" + "A" * 86 + "=="

MINI = f"""lockfileVersion: '9.0'

settings:
  autoInstallPeers: true
  excludeLinksFromLockfile: false

importers:

  .:
    dependencies:
      a:
        specifier: ^1.0.0
        version: 1.0.0

packages:

  a@1.0.0:
    resolution: {{integrity: {SHA512}}}

snapshots:

  a@1.0.0: {{}}
"""
PACKAGE = {"dependencies": {"a": "^1.0.0"}}


def real() -> tuple[bytes, dict]:
    return (FIXTURES / "pnpm9" / "pnpm-lock.yaml").read_bytes(), json.loads((FIXTURES / "pnpm9" / "package.json").read_text("utf-8"))


def read(text: str | bytes, package: dict | None = None):
    return read_pnpm(text if isinstance(text, bytes) else text.encode("utf-8"), package if package is not None else PACKAGE)


def refused(text: str | bytes, package: dict | None = None) -> str:
    with pytest.raises(ConvertError) as caught:
        read(text, package)
    return str(caught.value)


def edit(old: str, new: str) -> str:
    assert old in MINI
    return MINI.replace(old, new)


# ---- the real file --------------------------------------------------------------------------------------------------------------------------


def test_the_real_pnpm_lock_of_a_small_project_is_read():
    data, package = real()
    graph = read_pnpm(data, package)
    assert len(graph.packages) == 22
    assert sorted(edge.name for edge in graph.root) == ["chokidar", "debug", "is-odd", "make-dir", "semver"]
    chokidar = graph.packages["chokidar@3.6.0"]
    assert chokidar.resolved == "https://registry.npmjs.org/chokidar/-/chokidar-3.6.0.tgz"  # pnpm writes no address: the registry's standard one is made from the name and version
    assert chokidar.integrity.startswith("sha512-7VT13fmj")
    assert [edge.name for edge in chokidar.dependencies] == ["anymatch", "braces", "glob-parent", "is-binary-path", "is-glob", "normalize-path", "readdirp"]
    assert [(e.name, e.spec) for e in chokidar.optional_dependencies] == [("fsevents", "2.3.3")]
    assert graph.packages["fsevents@2.3.3"].os == ("darwin",)


def test_the_real_pnpm_lock_is_laid_out_the_way_npm_would_place_it():
    data, package = real()
    tree = layout(read_pnpm(data, package))
    assert every_request_is_answered(tree) == []
    assert version_seen(tree, "node_modules/make-dir", "semver") == "6.3.2" and version_seen(tree, "", "semver") == "5.7.3"
    assert version_seen(tree, "node_modules/is-odd", "is-number") == "6.0.0" and version_seen(tree, "node_modules/to-regex-range", "is-number") == "7.0.0"
    assert tree["node_modules/fsevents"]["optional"] is True and tree["node_modules/fsevents"]["os"] == ["darwin"]


def test_yarn_and_pnpm_give_the_same_packages_for_the_same_project():
    """The same package.json, locked by yarn 1.22 and by pnpm 9, a few minutes apart: the same versions at the same places (the specs written beside them differ, as each tool keeps its own)."""
    y_data, package = (FIXTURES / "yarn1" / "yarn.lock").read_bytes(), json.loads((FIXTURES / "yarn1" / "package.json").read_text("utf-8"))
    p_data, p_package = real()
    assert package == p_package
    from_yarn = {place: entry["version"] for place, entry in layout(read_yarn(y_data, package)).items()}
    from_pnpm = {place: entry["version"] for place, entry in layout(read_pnpm(p_data, p_package)).items()}
    assert from_yarn == from_pnpm


def test_windows_line_endings_are_read_the_same():
    data, package = real()
    assert layout(read_pnpm(data.replace(b"\n", b"\r\n"), package)) == layout(read_pnpm(data, package))


# ---- shapes that are fine -------------------------------------------------------------------------------------------------------------------


def test_the_smallest_lockfile_is_read():
    graph = read(MINI)
    assert list(graph.packages) == ["a@1.0.0"] and graph.root[0].key == "a@1.0.0"


def test_a_package_with_peer_dependencies_in_its_key_is_one_package_per_set_of_peers():
    text = MINI.replace("      a:\n        specifier: ^1.0.0\n        version: 1.0.0\n", "      a:\n        specifier: ^1.0.0\n        version: 1.0.0(p@1.0.0)\n")
    text = text.replace("  a@1.0.0: {}\n", "  a@1.0.0(p@1.0.0):\n    dependencies:\n      p: 1.0.0\n\n  p@1.0.0: {}\n")
    text = text.replace("    resolution: {integrity: " + SHA512 + "}\n", "    resolution: {integrity: " + SHA512 + "}\n\n  p@1.0.0:\n    resolution: {integrity: " + SHA512 + "}\n", 1)
    graph = read(text)
    assert graph.root[0].key == "a@1.0.0(p@1.0.0)" and [(e.name, e.key) for e in graph.packages["a@1.0.0(p@1.0.0)"].dependencies] == [("p", "p@1.0.0")]


def test_a_package_installed_under_another_name_is_read_with_its_real_name():
    text = MINI.replace("      a:\n        specifier: ^1.0.0\n        version: 1.0.0\n", "      width:\n        specifier: npm:a@^1.0.0\n        version: a@1.0.0\n")
    edge = read(text, {"dependencies": {"width": "npm:a@^1.0.0"}}).root[0]
    assert (edge.name, edge.key) == ("width", "a@1.0.0")
    tree = layout(read(text, {"dependencies": {"width": "npm:a@^1.0.0"}}))
    assert tree["node_modules/width"]["name"] == "a"


def test_a_scoped_package_is_read():
    text = MINI.replace("      a:\n", "      '@s/a':\n").replace("  a@1.0.0:\n", "  '@s/a@1.0.0':\n").replace("  a@1.0.0: {}", "  '@s/a@1.0.0': {}").replace("version: 1.0.0", "version: 1.0.0")
    graph = read(text, {"dependencies": {"@s/a": "^1.0.0"}})
    assert graph.packages["@s/a@1.0.0"].resolved == "https://registry.npmjs.org/@s/a/-/a-1.0.0.tgz"


def test_os_cpu_and_libc_lists_and_requires_build_are_kept():
    text = edit("    resolution: {integrity: " + SHA512 + "}\n", "    resolution: {integrity: " + SHA512 + "}\n    engines: {node: '>=8'}\n    cpu: [x64, arm64]\n    os: [linux, '!win32']\n    libc: [glibc]\n    requiresBuild: true\n")
    pkg = read(text).packages["a@1.0.0"]
    assert (pkg.os, pkg.cpu, pkg.libc, pkg.has_install_script) == (("linux", "!win32"), ("x64", "arm64"), ("glibc",), True)


def test_comments_blank_lines_deprecation_notes_and_a_peer_dependency_list_do_not_matter():
    text = "# a comment\n" + edit("    resolution: {integrity: " + SHA512 + "}\n", "    resolution: {integrity: " + SHA512 + "}\n    deprecated: 'it''s old: use b'\n    hasBin: true\n    peerDependencies:\n      c: '*'\n    peerDependenciesMeta:\n      c:\n        optional: true\n    bundledDependencies:\n      - x\n")
    assert "a@1.0.0" in read(text).packages


def test_only_the_importer_dot_is_read_and_a_project_with_no_packages_is_fine():
    text = "lockfileVersion: '9.0'\n\nsettings:\n  autoInstallPeers: true\n\nimporters:\n\n  .: {}\n"
    graph = read(text, {})
    assert dict(graph.packages) == {} and graph.root == ()


# ---- what is refused, and the words -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["'6.0'", "'9.1'", "9", "'10.0'", "''"])
def test_a_lockfile_of_any_other_version_is_refused(version: str):
    assert "not lockfile version 9.0" in refused(edit("lockfileVersion: '9.0'", f"lockfileVersion: {version}"))


def test_a_file_that_is_not_a_lockfile_is_refused():
    for text in ("", "importers:\n  .: {}\n"):
        assert "version 9.0" in refused(text, {})
    for text in ("hello\n", "- a\n- b\n"):
        assert "does not understand" in refused(text, {})


def test_a_workspace_is_refused():
    text = edit("packages:\n", "  packages/x:\n    dependencies: {}\n\npackages:\n")
    assert "workspace" in refused(text)


def test_patched_dependencies_are_refused():
    assert "patched" in refused(edit("importers:", "patchedDependencies:\n  a@1.0.0:\n    hash: abc\n    path: patches/a.patch\n\nimporters:"))


def test_an_injected_dependencies_meta_is_refused():
    assert "dependenciesMeta" in refused(edit("    dependencies:\n      a:\n", "    dependenciesMeta:\n      a:\n        injected: true\n    dependencies:\n      a:\n"))


@pytest.mark.parametrize(
    "resolution",
    [
        "{tarball: https://evil.example/a.tgz}",
        "{integrity: " + SHA512 + ", tarball: https://registry.npmjs.org/a/-/a-1.0.0.tgz}",
        "{directory: ../a, type: directory}",
        "{type: git, repo: https://github.com/x/a.git, commit: abcdef0123456789abcdef0123456789abcdef01}",
        "{}",
    ],
)
def test_a_package_whose_resolution_is_more_than_an_integrity_hash_is_refused(resolution: str):
    assert "does not come from the public npm registry" in refused(edit("resolution: {integrity: " + SHA512 + "}", f"resolution: {resolution}"))


@pytest.mark.parametrize("field", ["name: a", "version: 1.0.0"])
def test_a_package_that_names_itself_is_refused_as_not_a_plain_registry_package(field: str):
    assert "not a plain registry package" in refused(edit("    resolution: {integrity: " + SHA512 + "}\n", "    resolution: {integrity: " + SHA512 + "}\n    " + field + "\n"))


@pytest.mark.parametrize("field", ["id: https://x/a.tgz", "patched: true"])
def test_a_snapshot_that_names_an_id_or_is_patched_is_refused(field: str):
    assert "not a plain registry package" in refused(edit("  a@1.0.0: {}\n", f"  a@1.0.0:\n    {field}\n"))


@pytest.mark.parametrize("integrity", ["md5-abcdefabcdefabcdefabcdef", "sha512-short", "x", "''"])
def test_an_integrity_that_is_not_a_hash_is_refused(integrity: str):
    assert "integrity value that is not a sha hash" in refused(edit(SHA512, integrity))


@pytest.mark.parametrize("version", ["link:../a", "file:../a", "github.com/x/a/abcdef0123456789abcdef0123456789abcdef01", "https://example.com/a.tgz", "1.0", "latest", "../a"])
def test_a_project_dependency_that_is_not_a_registry_version_is_refused(version: str):
    text = edit("        version: 1.0.0\n", f"        version: {version}\n")
    assert "not a registry version" in refused(text) or "not an exact version" in refused(text)


@pytest.mark.parametrize("key", ["a@link:../a", "a@file:../a", "a@https://example.com/a.tgz", "a@github.com/x/a", "a"])
def test_a_snapshot_that_is_not_a_registry_package_is_refused(key: str):
    assert "not a registry package" in refused(edit("snapshots:\n\n  a@1.0.0: {}\n", f"snapshots:\n\n  a@1.0.0: {{}}\n\n  '{key}': {{}}\n"))


def test_a_package_without_a_description_is_refused():
    assert "no description" in refused(edit("snapshots:\n\n  a@1.0.0: {}\n", "snapshots:\n\n  a@1.0.0: {}\n\n  b@1.0.0: {}\n"))


def test_a_dependency_the_file_does_not_list_is_refused_and_names_both_packages():
    message = refused(edit("  a@1.0.0: {}\n", "  a@1.0.0:\n    dependencies:\n      b: 1.0.0\n"))
    assert "'a' asks for 'b'" in message and "does not list" in message


def test_a_package_json_the_lockfile_does_not_match_is_refused():
    assert "out of step" in refused(MINI, {"dependencies": {"a": "^1.0.0", "b": "^1.0.0"}})
    assert "out of step" in refused(MINI, {"dependencies": {"a": "^2.0.0"}})
    assert "out of step" in refused(MINI, {"dependencies": {"a": "^1.0.0"}, "devDependencies": {"z": "1"}})
    assert "out of step" in refused(MINI, {})


def test_an_importer_entry_that_is_not_a_specifier_and_a_version_is_refused():
    assert "not a specifier and a version" in refused(edit("        version: 1.0.0\n", "        version: 1.0.0\n        extra: x\n"))


def test_a_package_that_is_both_required_and_optional_is_refused():
    text = edit("  a@1.0.0: {}\n", "  a@1.0.0:\n    dependencies:\n      a: 1.0.0\n    optionalDependencies:\n      a: 1.0.0\n")
    assert "both required and optional" in refused(text)


@pytest.mark.parametrize(
    "line",
    ["  &anchor x: 1", "  x: *alias", "  x: !!str y", "  x: |", "  x: >", "  x: 'unterminated", "  x: {a: 1", "  x: [1, 2", "  x: a # comment", "  x: a: b", "   odd: 1", "  - item", "x"],
)
def test_yaml_this_reader_does_not_understand_is_refused_by_its_line_number(line: str):
    message = refused(MINI.replace("settings:\n", f"settings:\n{line}\n"))
    assert re.search(r"line [345] is a line this reader does not understand", message), message


def test_a_duplicate_key_is_refused():
    assert "does not understand" in refused(edit("settings:\n  autoInstallPeers: true\n", "settings:\n  autoInstallPeers: true\n  autoInstallPeers: false\n"))
    assert "does not understand" in refused(MINI + "\nsnapshots:\n")


def test_a_key_with_nothing_under_it_is_refused():
    assert "does not understand" in refused(edit("settings:\n", "settings:\nnothing:\n"))


def test_a_hostile_line_is_never_repeated_in_the_refusal():
    for hostile in ("  x: &EVIL anchor", "  EVIL: *EVIL", "  x: !EVIL tagged", "  \x1b[31mEVIL: 1"):
        message = refused(MINI.replace("settings:\n", f"settings:\n{hostile}\n"))
        assert "EVIL" not in message and "\x1b" not in message


@pytest.mark.parametrize("junk", ["\x00", "\x1b", "\x7f", "\u202e", "\ufeff", "\x0b", "\r", "\t"])
def test_a_file_with_control_or_invisible_characters_is_refused_as_not_plain_text(junk: str):
    assert "not plain text" in refused(MINI + f"# {junk}x\n")


def test_bytes_that_are_not_utf8_are_refused():
    assert "not plain text" in refused(MINI.encode() + b"# \xff\n")


def test_a_line_over_the_length_limit_is_refused_by_its_number():
    assert "longer than 4,000" in refused(edit("settings:\n", "settings:\n  x: " + "a" * 4_100 + "\n"))


def test_more_than_twenty_thousand_packages_are_refused_in_words():
    packages = "".join(f"  p{i}@1.0.0:\n    resolution: {{integrity: {SHA512}}}\n\n" for i in range(20_001))
    snapshots = "".join(f"  p{i}@1.0.0: {{}}\n\n" for i in range(20_001))
    text = f"lockfileVersion: '9.0'\n\nimporters:\n\n  .: {{}}\n\npackages:\n\n{packages}snapshots:\n\n{snapshots}"
    assert "most is 20,000" in refused(text, {})


def test_nesting_deeper_than_twelve_levels_is_refused_not_a_crash():
    deep = "".join("  " * i + "k:\n" for i in range(1, 40)) + "  " * 40 + "k: 1\n"
    assert "does not understand" in refused(edit("settings:\n", "settings:\n" + deep.replace("  k:", "  k:", 1)))


def test_a_deeply_nested_flow_collection_is_refused_not_a_crash():
    assert "does not understand" in refused(edit("settings:\n", "settings:\n  x: " + "[" * 500 + "]" * 500 + "\n"))


def test_the_written_graph_holds_only_text_that_matched_a_pattern():
    data, package = real()
    for pkg in read_pnpm(data, package).packages.values():
        assert pkg.resolved.startswith("https://registry.npmjs.org/") and pkg.integrity.startswith("sha512-")


# ---- the smaller rules (added after listing what each line of the reader is for) ------------------------------------------------------------------


@pytest.mark.parametrize("value", ["[a b]", "['a b']", "[x/y]", "[" + ", ".join(["x"] * 25) + "]", "x", "{a: b}"])
def test_a_platform_list_that_is_not_a_short_list_of_plain_names_is_refused(value: str):
    text = edit("    resolution: {integrity: " + SHA512 + "}\n", "    resolution: {integrity: " + SHA512 + "}\n    os: " + value + "\n")
    assert "not a plain list of names" in refused(text)


def test_an_optional_dependency_of_a_snapshot_is_read_as_optional():
    text = edit("  a@1.0.0: {}\n", "  a@1.0.0:\n    optionalDependencies:\n      b: 1.0.0\n\n  b@1.0.0: {}\n")
    text = text.replace("    resolution: {integrity: " + SHA512 + "}\n", "    resolution: {integrity: " + SHA512 + "}\n\n  b@1.0.0:\n    resolution: {integrity: " + SHA512 + "}\n", 1)
    pkg = read(text).packages["a@1.0.0"]
    assert [e.name for e in pkg.optional_dependencies] == ["b"] and pkg.dependencies == ()


def test_a_version_that_is_not_exact_in_a_snapshot_key_is_refused():
    assert "not an exact version" in refused(edit("  a@1.0.0: {}\n", "  a@1.0.0: {}\n\n  b@1.0: {}\n"))


# ---- survivors of the first round of deliberate breaks (slice BP): the small YAML reader, on its own ------------------------------------------------


def parse(text: str):
    from skillforge.conductor.lock_pnpm import _lines, _parse

    return _parse(_lines(text.encode("utf-8")))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a: 'it''s'\n", {"a": "it's"}),
        ("a: {x: [1, 2], y: 3}\n", {"a": {"x": ["1", "2"], "y": "3"}}),
        ("a: ['x, y', z]\n", {"a": ["x, y", "z"]}),
        ("a: []\nb: {}\n", {"a": [], "b": {}}),
        ("a:\n  b: 1\n  c:\n    - x\n    - y\n", {"a": {"b": "1", "c": ["x", "y"]}}),
        ("'@s/a@1.0.0': {}\n", {"@s/a@1.0.0": {}}),
        ('a: "b\\n"\n', {"a": "b\\n"}),  # a quoted string is never decoded: the backslash stays
    ],
)
def test_the_small_yaml_reader_reads_what_pnpm_writes(text: str, expected):
    assert parse(text) == expected


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("a:\n b: 1\n", 2),  # an odd indent
        ("a: b:\n", 1),  # a scalar that ends in a colon
        ('a: "abc\n', 1),  # a quote that does not close
        ("a: {x: 1}}\n", 1),  # a closing brace too many
        ("a: [x,,y]\n", 1),  # an empty piece
        ("a: [x,]\n", 1),
        ("a: {x: 12\n", 1),  # a brace that does not close (its last character must not be taken for it)
        ("a: [x, yz\n", 1),
        ("a: {x: 1, x: 2}\n", 1),  # a key twice in one line
        ("a: {x:}\n", 1),  # a key with nothing after it
        ("a: 1\n  b: 2\n", 2),  # a line indented under a value that is not a block: it must not be dropped
        ("a: 1\n- b\n", 2),
        ("- a\nb: 1\n", 2),
        ("  a: 1\n", 1),  # the first line is indented
        ("a:\nb: 1\n", 1),  # a key with nothing under it
        ("a: 1\na: 2\n", 2),  # a key twice
    ],
)
def test_the_small_yaml_reader_refuses_the_rest_by_the_line_number(text: str, line: int):
    with pytest.raises(ConvertError) as caught:
        parse(text)
    assert f"line {line} is a line this reader does not understand" in str(caught.value), str(caught.value)


def test_the_line_count_limit_is_exact(monkeypatch: pytest.MonkeyPatch):
    from skillforge.conductor import lock_pnpm

    lines = MINI.count("\n") + 1  # what `split("\n")` makes of it
    monkeypatch.setattr(lock_pnpm, "MAX_LINES", lines)
    assert "a@1.0.0" in read(MINI).packages
    monkeypatch.setattr(lock_pnpm, "MAX_LINES", lines - 1)
    assert "more than" in refused(MINI)


def test_the_line_length_limit_is_exact(monkeypatch: pytest.MonkeyPatch):
    from skillforge.conductor import lock_pnpm

    longest = max(len(line) for line in MINI.split("\n"))
    monkeypatch.setattr(lock_pnpm, "MAX_LINE", longest)
    assert "a@1.0.0" in read(MINI).packages
    monkeypatch.setattr(lock_pnpm, "MAX_LINE", longest - 1)
    assert "is longer than" in refused(MINI)


# ---- survivors: the shape rules of the lockfile itself --------------------------------------------------------------------------------------------


def test_a_lockfile_with_no_importer_for_the_project_is_refused_in_those_words():
    assert "no importer for the project itself" in refused("lockfileVersion: '9.0'\n\nimporters: {}\n", {})


def test_an_importer_that_is_not_a_mapping_is_refused():
    assert "importer for the project that is not a mapping" in refused("lockfileVersion: '9.0'\n\nimporters:\n  .: x\n", {})


def test_a_project_dependency_the_file_does_not_list_is_refused_in_the_lockfiles_own_words():
    message = refused(edit("        version: 1.0.0\n", "        version: 2.0.0\n"))
    assert "package.json asks for 'a', which 'pnpm-lock.yaml' does not list" in message


def test_a_version_that_is_not_text_is_refused():
    assert "a version that is not text" in refused(edit("        version: 1.0.0\n", "        version: [1]\n"))


def test_a_dependency_version_that_starts_like_a_version_but_is_not_an_exact_one_is_refused():
    assert "not an exact version" in refused(edit("  a@1.0.0: {}\n", "  a@1.0.0:\n    dependencies:\n      b: 1.2.3.4\n"))


def test_a_dependency_with_a_name_that_is_not_plain_is_refused_without_repeating_it():
    message = refused(edit("  a@1.0.0: {}\n", "  a@1.0.0:\n    dependencies:\n      'bad name': 1.0.0\n"))
    assert "asks for a package whose name is not a plain package name" in message and "bad name" not in message


def test_a_project_dependency_with_a_name_that_is_not_plain_is_never_shown():
    """`read_pnpm` is given the project's package.json as it is, so a name in it can be anything."""
    text = edit("      a:\n        specifier: ^1.0.0\n        version: 1.0.0\n", "      'bad name':\n        specifier: ^1.0.0\n")
    message = refused(text, {"dependencies": {"bad name": "^1.0.0"}})
    assert "not a specifier and a version" in message and "bad name" not in message and "a package" in message


@pytest.mark.parametrize(
    ("old", "new", "words"),
    [
        ("  a@1.0.0: {}\n", "  a@1.0.0:\n    dependencies: x\n", "the dependencies of 'a' are not a list of names and versions"),
        ("snapshots:\n\n  a@1.0.0: {}\n", "snapshots: x\n", "'packages' or 'snapshots' that is not a list"),
        ("  a@1.0.0: {}\n", "  a@1.0.0: x\n", "the entry for 'a' is not a mapping"),
        ("    dependencies:\n      a:\n        specifier: ^1.0.0\n        version: 1.0.0\n", "    dependencies: x\n", "the project's 'dependencies' are not a list of names"),
    ],
)
def test_a_section_that_is_not_a_mapping_is_refused_in_words(old: str, new: str, words: str):
    assert words in refused(edit(old, new))


def test_a_package_installed_under_another_name_is_written_with_npms_alias_spelling_when_a_snapshot_asks_for_it():
    text = edit("  a@1.0.0: {}\n", "  a@1.0.0:\n    dependencies:\n      b: c@1.0.0\n\n  c@1.0.0: {}\n")
    text = text.replace("    resolution: {integrity: " + SHA512 + "}\n", "    resolution: {integrity: " + SHA512 + "}\n\n  c@1.0.0:\n    resolution: {integrity: " + SHA512 + "}\n", 1)
    asked = read(text).packages["a@1.0.0"].dependencies[0]
    assert (asked.name, asked.key, asked.spec) == ("b", "c@1.0.0", "npm:c@1.0.0")
    assert layout(read(text))["node_modules/a"]["dependencies"] == {"b": "npm:c@1.0.0"}


def test_the_projects_optional_dependencies_are_read_as_optional():
    text = edit("    dependencies:\n      a:\n", "    optionalDependencies:\n      a:\n")
    graph = read(text, {"optionalDependencies": {"a": "^1.0.0"}})
    assert graph.root == () and [(e.name, e.key) for e in graph.root_optional] == [("a", "a@1.0.0")]
    assert layout(graph)["node_modules/a"]["optional"] is True


def test_a_section_of_package_json_that_is_not_a_mapping_counts_as_empty_here():
    """Not a rule worth having for its own sake: `deps.read_node` refuses such a package.json before any lockfile is read. It is what this reader does when called on its own."""
    assert "a@1.0.0" in read(MINI, {"dependencies": {"a": "^1.0.0"}, "devDependencies": ["x"]}).packages


# ---- the independent review of slice BP ---------------------------------------------------------------------------------------------------------------


def seconds(call) -> float:
    import time

    started = time.perf_counter()
    call()
    return time.perf_counter() - started


def test_review_i1_a_snapshot_key_with_many_peer_groups_and_a_bad_end_is_refused_at_once():
    """The suffix of a key is a list of `(...)` groups, and the old pattern could cut `(a)(a)(a)...` into groups in 2^n ways: 26 groups took about 7 seconds and 60 never finished, with the whole
    server held (Python's `re` has no time limit). The pattern is now one group and a plain loop checks the brackets. The margin is large on purpose: the old code needs seconds, this needs milliseconds."""
    hostile = "foo@1.0.0" + "(a)" * 26 + "!"
    as_key = edit("  a@1.0.0: {}\n", f"  a@1.0.0: {{}}\n\n  '{hostile}': {{}}\n")
    as_dependency = edit("  a@1.0.0: {}\n", f"  a@1.0.0:\n    dependencies:\n      b: 1.0.0{'(a)' * 26}!\n")
    for text, words in ((as_key, "not a registry package"), (as_dependency, "not a registry version")):
        elapsed = seconds(lambda text=text, words=words: pytest.raises(ConvertError, read, text))
        assert elapsed < 1.0, elapsed
        assert words in refused(text)


@pytest.mark.parametrize("suffix", ["(react@18.2.0)", "(react@18.2.0)(react-dom@18.2.0)", "(react-dom@18.2.0(react@18.2.0))", "(a@1(b@2(c@3)))(d@4)"])
def test_the_peer_suffixes_pnpm_writes_are_still_read(suffix: str):
    text = edit("  a@1.0.0: {}\n", f"  a@1.0.0: {{}}\n\n  'b@1.0.0{suffix}': {{}}\n")
    text = text.replace("    resolution: {integrity: " + SHA512 + "}\n", "    resolution: {integrity: " + SHA512 + "}\n\n  b@1.0.0:\n    resolution: {integrity: " + SHA512 + "}\n", 1)
    assert f"b@1.0.0{suffix}" in read(text).packages


@pytest.mark.parametrize("suffix", ["(a)b(c)", "((a)", "(a))", "(a))(b", "()", "(a)(", ")(a)", "(a)x", "x(a)", "(a)))((((a))"])  # the last closes more than it opened before it opens again, and ends level
def test_a_peer_suffix_whose_brackets_do_not_pair_up_is_refused(suffix: str):
    text = edit("  a@1.0.0: {}\n", f"  a@1.0.0: {{}}\n\n  'b@1.0.0{suffix}': {{}}\n")
    message = refused(text)
    assert "not a registry package" in message or "not an exact version" in message  # a letter glued to the version is a version problem; brackets that do not pair up are a key problem


def test_review_m5_a_byte_order_mark_at_the_start_is_read_the_same_but_one_inside_is_still_refused():
    data, package = real()
    assert layout(read_pnpm("\ufeff".encode("utf-8") + data, package)) == layout(read_pnpm(data, package))
    assert "not plain text" in refused(MINI + "# \ufeff\n")
    assert "not plain text" in refused("\ufeff\ufeff".encode("utf-8") + MINI.encode("utf-8"))
