"""Slice BC: the strict reader also reads `pyproject.toml` (`conductor/deps.py::read_python`, design: docs/superpowers/specs/2026-12-09-pyproject-design.md).

A package list from a project is sent to a public registry by a container with a network, so a `pyproject.toml` gets exactly the strictness of a `requirements.txt`: every string goes through the
SAME requirement parser, the output is written again from the parts that were understood, and anything the reader does not foresee is a refusal in fixed words. So these tests are mostly a table of
what is refused, each naming the file, plus what is accepted and what is said about the groups that were not read.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from skillforge.conductor.deps import MAX_LINE, MAX_REQUIREMENTS, REQ_FILE_MAX, DepsRefused, read_python


def write(root: Path, rel: str, text: str | bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return path


NO_LIST = "pyproject.toml: it has no [project] table, no [dependency-groups] table and no Poetry, PDM or uv dependency table, so there is no list of packages to read."
COULD_NOT = "pyproject.toml (could not be read)"  # what is said when a pyproject beside a readable requirements file cannot be used
NOT_MERGED = "pyproject.toml (not merged with the requirements files)"
OWN = "the project itself (listed by its own name)"


def project(root: Path, body: str, rel: str = "pyproject.toml") -> Path:
    """A pyproject.toml that starts with a `[project]` table holding `body`."""
    write(root, rel, '[project]\nname = "demo"\nversion = "1.0"\n' + body)
    return root


def refused(root: Path, folder: str = "") -> DepsRefused:
    with pytest.raises(DepsRefused) as caught:
        read_python(root, folder)
    return caught.value


# ---- what is accepted -----------------------------------------------------------------------------------------------------------------------


def test_a_project_with_only_a_pyproject_toml_is_read(tmp_path: Path):
    project(tmp_path, 'dependencies = ["Flask==3.0.0", "requests[security]>=2.0, <3", "pytest == 9.2.0 ; python_version >= \'3.9\'"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest==9.2.0 ; python_version >= '3.9'\nrequests[security]>=2.0,<3\n"  # the same canonical spelling a requirements file gets
    assert (found.packages, found.floating, found.has_pytest, found.files, found.not_read) == (3, True, True, ("pyproject.toml",), ())


def test_a_pyproject_in_a_folder_is_named_with_the_folder(tmp_path: Path):
    project(tmp_path / "backend", 'dependencies = ["flask==3.0.0"]\n')
    found = read_python(tmp_path, "backend")
    assert found.files == ("backend/pyproject.toml",) and found.text == "flask==3.0.0\n" and found.floating is False


def test_the_test_groups_are_read_in_both_places_and_other_groups_are_said_not_to_be(tmp_path: Path):
    write(
        tmp_path, "pyproject.toml",
        '[project]\nname = "demo"\nversion = "1"\ndependencies = ["flask==3.0.0"]\n'
        '[project.optional-dependencies]\ntest = ["pytest==9.2.0"]\ndocs = ["sphinx==7.0.0"]\n'
        '[dependency-groups]\ndev = ["black==24.1.0"]\nlint = ["ruff==0.5.0"]\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "black==24.1.0\nflask==3.0.0\npytest==9.2.0\n"  # sphinx and ruff are not in it
    assert found.has_pytest is True and found.packages == 3
    assert found.not_read == ("docs", "lint")


@pytest.mark.parametrize("key", ["test", "tests", "testing", "dev", "TESTS", "Test", "DEV"])
def test_a_group_name_is_compared_the_way_package_names_are(tmp_path: Path, key: str):
    project(tmp_path, f'[project.optional-dependencies]\n{key} = ["pytest==9.2.0"]\n')
    assert read_python(tmp_path, "").has_pytest is True


def test_a_group_with_a_spelling_that_normalises_to_a_wanted_name_is_read(tmp_path: Path):
    project(tmp_path, '[dependency-groups]\n"Te.st" = ["pytest==9.2.0"]\n"tests" = ["flask==3.0.0"]\n')  # `Te.st` normalises to `te-st`: not wanted; `tests` is
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.not_read == ("te-st",)


def test_the_groups_that_are_not_read_are_never_checked_and_never_refuse(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0"]\n[project.optional-dependencies]\ndocs = ["x @ https://example.com/x.whl", 5, {include-group = "y"}]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.not_read == ("docs",)  # said, not installed, not judged: nothing from it can reach the container


def test_a_group_in_both_places_is_listed_once(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0"]\n[project.optional-dependencies]\ndocs = ["a==1"]\n[dependency-groups]\nDocs = ["b==1"]\n')
    assert read_python(tmp_path, "").not_read == ("docs",)


def test_only_ten_unread_groups_are_named_and_the_rest_are_counted(tmp_path: Path):
    groups = "".join(f'g{n:02d} = ["a==1"]\n' for n in range(12))
    project(tmp_path, f'dependencies = ["flask==3.0.0"]\n[project.optional-dependencies]\n{groups}')
    found = read_python(tmp_path, "")
    assert found.not_read == tuple(f"g{n:02d}" for n in range(10)) + ("and 2 more",)


def test_a_group_name_that_is_not_a_plain_name_is_counted_and_never_shown(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0"]\n[project.optional-dependencies]\n"we ird\\u202e" = ["a==1"]\ndocs = ["a==1"]\n')
    found = read_python(tmp_path, "")
    assert found.not_read == ("docs", "and 1 more")
    assert "‮" not in repr(found)


def test_a_pyproject_is_merged_with_the_requirements_files_and_repeats_are_one(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0", "requests==2.32.3"]\n')
    write(tmp_path, "requirements-dev.txt", "pytest==9.2.0\nrequests==2.32.3\n")
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest==9.2.0\nrequests==2.32.3\n" and found.packages == 3
    assert found.files == ("pyproject.toml", "requirements-dev.txt")


def test_two_different_pinned_versions_inside_one_pyproject_are_refused(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0", "flask==2.0.0"]\n')
    assert "two different versions of flask are pinned (2.0.0 and 3.0.0)" in str(refused(tmp_path))


def test_a_pin_that_disagrees_with_the_requirements_files_leaves_the_pyproject_out(tmp_path: Path):
    # Before this slice the pyproject was ignored beside a requirements file, so this project installed. It still does: the requirements file wins and the page says what was left out.
    project(tmp_path, 'dependencies = ["flask==3.0.0", "requests==2.0"]\n')
    write(tmp_path, "requirements.txt", "flask==2.0.0\n")
    found = read_python(tmp_path, "")
    assert found.text == "flask==2.0.0\n" and found.files == ("requirements.txt",) and found.not_read == (NOT_MERGED,)


def test_a_pyproject_with_no_packages_beside_a_requirements_file_adds_nothing(tmp_path: Path):
    project(tmp_path, "")
    write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.files == ("requirements.txt",)  # a file that added nothing is not listed as read


def test_one_line_per_package_whatever_the_strings_hold(tmp_path: Path):
    project(tmp_path, 'dependencies = ["a==1", "B==2 ;   python_version  >=  \'3.9\'", "c"]\n')
    found = read_python(tmp_path, "")
    assert found.text.count("\n") == found.packages == 3 and "  " not in found.text


# ---- nothing to read ------------------------------------------------------------------------------------------------------------------------


def test_a_folder_with_neither_file_says_so(tmp_path: Path):
    assert refused(tmp_path).reasons == ("There is no requirements*.txt file, pyproject.toml or Pipfile in the chosen folder.",)


def test_only_the_exact_file_name_counts(tmp_path: Path):
    write(tmp_path, "Pyproject.toml", '[project]\ndependencies = ["flask==3.0.0"]\n')  # pip reads only `pyproject.toml`
    write(tmp_path, "pyproject.toml.bak", '[project]\ndependencies = ["flask==3.0.0"]\n')
    assert refused(tmp_path).reasons == ("There is no requirements*.txt file, pyproject.toml or Pipfile in the chosen folder.",)


def test_a_pyproject_that_lists_no_packages_says_so(tmp_path: Path):
    project(tmp_path, "")
    assert refused(tmp_path).reasons == ("The package files list no packages.",)


def test_a_folder_that_is_a_pyproject_directory_is_not_a_file(tmp_path: Path):
    (tmp_path / "pyproject.toml").mkdir()
    assert "pyproject.toml" in str(refused(tmp_path))


# ---- what is refused, in fixed words, naming the file ---------------------------------------------------------------------------------------


def test_a_file_that_is_not_utf8_is_refused(tmp_path: Path):
    write(tmp_path, "pyproject.toml", b'[project]\nname = "\xff\xfe"\n')
    assert refused(tmp_path).reasons == ("pyproject.toml is not UTF-8 text.",)


def test_a_file_over_the_size_limit_is_refused(tmp_path: Path):
    write(tmp_path, "pyproject.toml", "# " + "x" * REQ_FILE_MAX + "\n")
    reasons = refused(tmp_path).reasons
    assert len(reasons) == 1 and reasons[0].startswith("'pyproject.toml' is too large")  # the wording every package file gets (`_read`)


def test_text_that_is_not_toml_is_refused_with_only_the_line_number(tmp_path: Path):
    write(tmp_path, "pyproject.toml", "[project\nSECRETWORD = \n")
    assert refused(tmp_path).reasons == ("pyproject.toml: this is not valid TOML (line 1).",)


def test_the_parsers_own_message_is_never_shown_because_it_can_hold_the_projects_text(tmp_path: Path):
    # tomllib says `Cannot declare ('a‮',) twice (at line 2, column 1)`: a key of the file, in a sentence of the parser's. Only the digits it counted are used.
    write(tmp_path, "pyproject.toml", '["a\\u202e"]\n["a\\u202e"]\n')
    reasons = refused(tmp_path).reasons
    assert reasons == ("pyproject.toml: this is not valid TOML (line 2).",)
    assert all(char.isprintable() for reason in reasons for char in reason)


def test_a_toml_error_with_no_line_says_only_that_it_is_not_valid(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[project]\ndependencies = ["flask"\n')  # an array that never closes: the parser reports the end of the document, not a line
    assert refused(tmp_path).reasons == ("pyproject.toml: this is not valid TOML.",)


def test_a_byte_order_mark_is_not_toml(tmp_path: Path):
    write(tmp_path, "pyproject.toml", "﻿" + '[project]\ndependencies = ["flask==3.0.0"]\n')
    assert refused(tmp_path).reasons[0].startswith("pyproject.toml: this is not valid TOML")


@pytest.mark.parametrize("nest", [200, 5000])
def test_deeply_nested_values_are_refused_and_never_crash(tmp_path: Path, nest: int):
    write(tmp_path, "pyproject.toml", "a = " + "[" * nest + "]" * nest + "\n")
    assert "pyproject.toml" in str(refused(tmp_path))  # a RecursionError is a refusal, not an exception that ends the check


def test_dependencies_worked_out_by_build_code_are_refused(tmp_path: Path):
    project(tmp_path, 'dynamic = ["dependencies"]\n')
    reasons = refused(tmp_path).reasons
    assert reasons == ("pyproject.toml: its dependencies are worked out by the project's build code (\"dynamic\"), which is never run here.",)


@pytest.mark.parametrize("dynamic", ['"dependencies"', "[1]", "{a = 1}"])
def test_a_dynamic_entry_that_is_not_a_list_of_names_is_refused(tmp_path: Path, dynamic: str):
    project(tmp_path, f"dynamic = {dynamic}\n")
    assert refused(tmp_path).reasons == ("pyproject.toml: the \"dynamic\" entry is not a list of names.",)


def test_a_file_with_no_project_table_and_no_groups_is_refused(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[build-system]\nrequires = ["setuptools"]\n')
    assert refused(tmp_path).reasons == (NO_LIST,)


def test_a_project_that_is_not_a_table_is_the_same_as_none(tmp_path: Path):
    write(tmp_path, "pyproject.toml", "project = 5\n")
    assert refused(tmp_path).reasons == (NO_LIST,)


def test_a_pyproject_that_only_configures_tools_adds_nothing_beside_a_requirements_file(tmp_path: Path):
    # The common layout: tool settings in pyproject.toml, the packages in requirements.txt. It worked before this slice and must keep working.
    write(tmp_path, "pyproject.toml", '[tool.black]\nline-length = 100\n[tool.pytest.ini_options]\naddopts = "-q"\n')
    write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.not_read == () and found.packages == 1


def test_a_pyproject_with_no_project_table_beside_an_empty_requirements_file_gets_the_general_words(tmp_path: Path):
    write(tmp_path, "pyproject.toml", "[tool.black]\nline-length = 100\n")
    write(tmp_path, "requirements.txt", "# nothing yet\n")
    assert refused(tmp_path).reasons == ("The package files list no packages.",)


def test_poetrys_tables_beside_a_requirements_file_are_read_since_slice_bv(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.group.dev.dependencies]\npytest = "^9"\n')
    write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest>=9.0.0,<10.0.0\n" and found.not_read == ()


def test_poetrys_group_tables_beside_a_project_table_are_read_since_slice_bv(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[project]\nname = "x"\nversion = "1"\ndependencies = ["flask==3.0.0"]\n[tool.poetry.group.dev.dependencies]\npytest = "^9"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest>=9.0.0,<10.0.0\n" and found.not_read == ()


def test_groups_made_by_build_code_are_listed_as_not_read(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0"]\ndynamic = ["optional-dependencies", "readme"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.not_read == ("optional-dependencies (made by build code)",)


def test_other_dynamic_fields_do_not_matter(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0"]\ndynamic = ["version", "readme"]\n')
    assert read_python(tmp_path, "").not_read == ()


@pytest.mark.parametrize("value", ['"flask"', "5", "{a = 1}"])
def test_dependencies_that_are_not_a_list_are_refused(tmp_path: Path, value: str):
    project(tmp_path, f"dependencies = {value}\n")
    assert refused(tmp_path).reasons == ("pyproject.toml [project] dependencies: this must be a list of requirement strings.",)


@pytest.mark.parametrize("entry", ["1", "true", "[]", "{a = 1}", "1.5"])
def test_an_entry_that_is_not_a_string_is_refused(tmp_path: Path, entry: str):
    project(tmp_path, f'dependencies = ["flask==3.0.0", {entry}]\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [project] dependencies entry 2: this entry is not a string.",)


def test_an_include_entry_is_only_special_in_a_dependency_group(tmp_path: Path):
    project(tmp_path, 'dependencies = [{include-group = "x"}]\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [project] dependencies entry 1: this entry is not a string.",)
    project(tmp_path, '[project.optional-dependencies]\ntest = [{include-group = "x"}]\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [project.optional-dependencies] test entry 1: this entry is not a string.",)


def test_a_group_is_named_in_a_refusal_the_way_the_reader_compared_it_not_the_way_it_was_written(tmp_path: Path):
    project(tmp_path, '[project.optional-dependencies]\nTests = ["x @ https://a.example/x.whl"]\n')
    assert refused(tmp_path).reasons[0].startswith("pyproject.toml [project.optional-dependencies] tests entry 1: ")


def test_an_included_group_is_refused_in_words(tmp_path: Path):
    project(tmp_path, '[dependency-groups]\ntest = ["pytest==9.2.0", {include-group = "base"}]\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [dependency-groups] test entry 2: a group that includes another group is not followed (list the packages in this group).",)


def test_a_group_that_is_not_a_list_is_refused(tmp_path: Path):
    project(tmp_path, '[project.optional-dependencies]\ntest = "pytest"\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [project.optional-dependencies] test: this must be a list of requirement strings.",)


def test_an_optional_dependencies_entry_that_is_not_a_table_is_refused(tmp_path: Path):
    project(tmp_path, "optional-dependencies = 5\n")
    assert refused(tmp_path).reasons == ("pyproject.toml [project.optional-dependencies]: this must be a table of groups.",)


def test_a_dependency_groups_entry_that_is_not_a_table_is_refused(tmp_path: Path):
    write(tmp_path, "pyproject.toml", 'dependency-groups = 5\n[project]\nname = "x"\nversion = "1"\ndependencies = ["flask"]\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [dependency-groups]: this must be a table of groups.",)


@pytest.mark.parametrize(
    "text",
    [
        "x @ https://example.com/x.whl",
        "x @ git+https://example.com/x.git",
        "x @ file:///tmp/x",
        "git+https://example.com/x.git#egg=x",
        "./local/path",
    ],
)
def test_a_package_from_an_address_or_a_path_is_refused_the_way_a_requirements_line_is(tmp_path: Path, text: str):
    project(tmp_path, f'dependencies = ["{text}"]\n')
    reasons = refused(tmp_path).reasons
    assert len(reasons) == 1 and reasons[0].startswith("pyproject.toml [project] dependencies entry 1: ") and text not in reasons[0]


@pytest.mark.parametrize(
    "text",
    [
        "-e .",
        "--index-url https://evil.example/simple",
        "-r other.txt",
        "flask==1.0 --hash=sha256:" + "ab" * 32,  # a hash is allowed in a requirements file, not in a requirement string
        "flask --no-binary :all:",
        "flask\\t--no-binary :all:",  # a tab is white space, so this is the same as the line above
        "x==1 ; python_version >= '3' --hash=sha256:" + "ab" * 32 + " --other",
    ],
)
def test_an_option_is_refused_because_a_requirement_has_none(tmp_path: Path, text: str):
    project(tmp_path, f'dependencies = ["{text}"]\n')
    reasons = refused(tmp_path).reasons
    assert reasons == ("pyproject.toml [project] dependencies entry 1: an option is not allowed here (a requirement string has none).",)


@pytest.mark.parametrize("escape", ["\\n", "\\r", "\\u000b", "\\u2028", "\\u0085", "\\u202e", "\\u200b", "\\u0000", "\\u001b"])
def test_a_line_break_or_invisible_character_inside_a_string_is_refused(tmp_path: Path, escape: str):
    project(tmp_path, f'dependencies = ["flask{escape}-r other.txt"]\n')
    reasons = refused(tmp_path).reasons
    assert reasons == ("pyproject.toml [project] dependencies entry 1: the entry holds a control or invisible character.",)


def test_a_multi_line_string_cannot_become_two_requirements(tmp_path: Path):
    project(tmp_path, 'dependencies = ["""flask==3.0.0\n--index-url https://evil.example/simple"""]\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [project] dependencies entry 1: the entry holds a control or invisible character.",)


@pytest.mark.parametrize("text", ["flask===1.0", "flask (>=1.0)", "flask>=", "flask>=1.0;", "flask[", "fl ask", "", "   ", "#flask", "flask # a comment"])
def test_what_is_not_a_plain_requirement_is_refused(tmp_path: Path, text: str):
    project(tmp_path, f'dependencies = ["{text}"]\n')
    assert len(refused(tmp_path).reasons) == 1


def test_a_string_over_the_line_limit_is_refused(tmp_path: Path):
    project(tmp_path, 'dependencies = ["' + "a" * (MAX_LINE + 1) + '"]\n')
    assert refused(tmp_path).reasons == (f"pyproject.toml [project] dependencies entry 1: the entry is longer than {MAX_LINE} characters.",)


def test_a_bad_entry_in_a_group_that_is_read_names_the_group(tmp_path: Path):
    project(tmp_path, '[project.optional-dependencies]\ntest = ["pytest==9.2.0", "x @ https://example.com/x.whl"]\n')
    assert refused(tmp_path).reasons[0].startswith("pyproject.toml [project.optional-dependencies] test entry 2: ")


def test_every_problem_is_listed_not_just_the_first(tmp_path: Path):
    project(tmp_path, 'dependencies = ["x @ https://a.example/x.whl", 5, "flask>="]\n[dependency-groups]\ntest = [{include-group = "b"}]\n')
    reasons = refused(tmp_path).reasons
    assert len(reasons) == 4 and all(r.startswith("pyproject.toml ") for r in reasons)


def test_more_requirements_than_the_limit_are_refused(tmp_path: Path):
    names = ", ".join(f'"p{n:05d}"' for n in range(MAX_REQUIREMENTS + 1))
    project(tmp_path, f"dependencies = [{names}]\n")
    assert f"The files list more than {MAX_REQUIREMENTS:,} requirements." in refused(tmp_path).reasons


def test_a_refusal_never_holds_a_character_the_project_chose_beyond_a_strict_token(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0\\u202e evil"]\n[project.optional-dependencies]\ntest = ["pytest\\u001b[31m"]\n')
    for reason in refused(tmp_path).reasons:
        assert reason.isprintable() and "evil" not in reason and "‮" not in reason and "pytest" not in reason


def test_a_requirements_problem_is_still_a_refusal_and_a_pyproject_problem_beside_it_is_not_reported_as_one(tmp_path: Path):
    project(tmp_path, 'dependencies = ["x @ https://a.example/x.whl"]\n')
    write(tmp_path, "requirements.txt", "-e .\n")
    reasons = refused(tmp_path).reasons
    assert len(reasons) == 1 and reasons[0].startswith("requirements.txt line 1")  # the pyproject is only left out, and only when the install can go ahead without it


def test_a_link_in_place_of_the_file_is_not_followed(tmp_path: Path):
    outside = tmp_path / "outside"
    write(outside, "pyproject.toml", '[project]\nname = "x"\nversion = "1"\ndependencies = ["flask==3.0.0"]\n')
    inside = tmp_path / "inside"
    inside.mkdir()
    try:
        (inside / "pyproject.toml").symlink_to(outside / "pyproject.toml")
    except (OSError, NotImplementedError):
        pytest.skip("this system does not allow a link to be made here")
    assert "pyproject.toml" in str(refused(inside))


# ---- beside a readable requirements file, a pyproject never makes things worse (the independent review's Important finding 1) ----------------------------


def baseline_and_with(tmp_path: Path, make_pyproject) -> tuple:
    """What a project with only `requirements.txt` gives, and what it gives once `make_pyproject(root)` has put a pyproject.toml beside it."""
    write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    before = read_python(tmp_path, "")
    make_pyproject(tmp_path)
    return before, read_python(tmp_path, "")


UNUSABLE = {
    "dynamic dependencies (the setuptools layout: requirements.txt is the real list)": '[project]\nname = "x"\nversion = "1"\ndynamic = ["dependencies"]\n[tool.setuptools.dynamic]\ndependencies = {file = ["requirements.txt"]}\n',
    "a direct reference": '[project]\nname = "x"\nversion = "1"\ndependencies = ["foo @ git+https://x.example/foo.git"]\n',
    "an option in a string": '[project]\nname = "x"\nversion = "1"\ndependencies = ["flask --no-binary :all:"]\n',
    "not TOML": "[project\n",
    "TOML 1.1 syntax (a multi-line inline table)": "[tool.black]\nx = {\n  a = 1,\n  b = 2\n}\n",
    "a list that is not a list": '[project]\nname = "x"\nversion = "1"\ndependencies = "flask"\n',
    "a number too large to read": "a = " + "1" * 20000 + "\n",
    "two different pins inside it": '[project]\nname = "x"\nversion = "1"\ndependencies = ["requests==1", "requests==2"]\n',
    "a group that includes another": '[dependency-groups]\ntest = [{include-group = "base"}]\n',
}


@pytest.mark.parametrize("body", list(UNUSABLE.values()), ids=list(UNUSABLE))
def test_a_pyproject_that_cannot_be_used_never_changes_what_a_requirements_file_gives(tmp_path: Path, body: str):
    before, after = baseline_and_with(tmp_path, lambda root: write(root, "pyproject.toml", body))
    assert (after.text, after.packages, after.floating, after.has_pytest, after.files) == (before.text, before.packages, before.floating, before.has_pytest, before.files)
    assert after.not_read == (COULD_NOT,)  # left out, and said so; the reasons are the person's to find by opening the file


@pytest.mark.parametrize(
    "data",
    [b"\xef\xbb\xbf" + b"[tool.black]\nline-length = 100\n", b"\xff\xfe[tool.black]\n", b"# " + b"x" * REQ_FILE_MAX + b"\n"],
    ids=["a byte-order mark (PowerShell 5.1 writes one)", "not UTF-8", "over the size limit"],
)
def test_a_pyproject_file_that_cannot_be_read_does_not_stop_a_requirements_install(tmp_path: Path, data: bytes):
    before, after = baseline_and_with(tmp_path, lambda root: write(root, "pyproject.toml", data))
    assert after.text == before.text and after.files == before.files and after.not_read == (COULD_NOT,)


def test_a_pyproject_directory_beside_a_requirements_file_does_not_stop_it(tmp_path: Path):
    before, after = baseline_and_with(tmp_path, lambda root: (root / "pyproject.toml").mkdir())
    assert after.text == before.text and after.not_read == (COULD_NOT,)


def test_a_hard_linked_pyproject_beside_a_requirements_file_does_not_stop_it(tmp_path: Path):
    other = write(tmp_path / "elsewhere", "any.toml", '[project]\nname = "x"\nversion = "1"\ndependencies = ["bar"]\n')

    def link(root: Path) -> None:
        try:
            os.link(other, root / "pyproject.toml")
        except OSError:
            pytest.skip("this system does not allow a hard link to be made here")

    before, after = baseline_and_with(tmp_path, link)
    assert after.text == before.text and after.not_read == (COULD_NOT,)


def test_a_pyproject_is_not_merged_into_a_hashed_requirements_file(tmp_path: Path):
    # pip switches to --require-hashes for the WHOLE file as soon as one line has a hash, and then refuses a line with no hash: merging an unhashed package in would break an install that worked.
    hashed = "flask==3.0.0 --hash=sha256:" + "ab" * 32 + "\n"
    write(tmp_path, "requirements.txt", hashed)
    project(tmp_path, 'dependencies = ["bar>=1"]\n')
    found = read_python(tmp_path, "")
    assert found.text == hashed and found.files == ("requirements.txt",) and found.not_read == (NOT_MERGED,)


def test_a_pyproject_that_would_take_the_list_past_the_limit_is_left_out(tmp_path: Path):
    write(tmp_path, "requirements.txt", "".join(f"a{n:05d}\n" for n in range(MAX_REQUIREMENTS - 500)))
    project(tmp_path, "dependencies = [" + ", ".join(f'"b{n:05d}"' for n in range(600)) + "]\n")
    found = read_python(tmp_path, "")
    assert found.packages == MAX_REQUIREMENTS - 500 and found.not_read == (NOT_MERGED,)


def test_a_clean_pyproject_beside_an_unhashed_requirements_file_is_still_merged(tmp_path: Path):
    before, after = baseline_and_with(tmp_path, lambda root: project(root, 'dependencies = ["bar>=1"]\n'))
    assert after.text == "bar>=1\nflask==3.0.0\n" and after.files == ("pyproject.toml", "requirements.txt") and after.not_read == () and before.text == "flask==3.0.0\n"


def test_a_pyproject_that_is_the_only_file_is_still_refused_for_every_unusable_shape(tmp_path: Path):
    for body in UNUSABLE.values():
        write(tmp_path, "pyproject.toml", body)
        assert len(refused(tmp_path).reasons) >= 1


def test_the_old_words_are_kept_for_a_project_with_no_pyproject(tmp_path: Path):
    write(tmp_path, "requirements.txt", "# nothing yet\n")
    assert refused(tmp_path).reasons == ("The requirements files list no packages.",)


# ---- the project's own name (finding 2) ---------------------------------------------------------------------------------------------------------------


def test_an_entry_named_like_the_project_itself_is_not_installed_from_the_registry(tmp_path: Path):
    # `my-pkg[test]` in a group is the project asking for its own extra. Sent to the registry it would install a PUBLISHED package with that name, and the tests could import it instead of the code in the folder.
    write(
        tmp_path, "pyproject.toml",
        '[project]\nname = "My_Pkg"\nversion = "1"\ndependencies = ["flask==3.0.0"]\n'
        '[project.optional-dependencies]\ntest = ["MY.PKG"]\n[dependency-groups]\ndev = ["my-pkg[test]>=1", "pytest"]\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest\n" and found.has_pytest is True and found.not_read == (OWN,)


def test_a_package_with_another_name_is_not_taken_for_the_project(tmp_path: Path):
    project(tmp_path, 'dependencies = ["demo-extra==1.0", "other==2.0"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "demo-extra==1.0\nother==2.0\n" and found.not_read == ()


@pytest.mark.parametrize("name_line", ["", "name = 5\n", 'name = ""\n'])
def test_a_project_with_no_usable_name_filters_nothing_and_does_not_crash(tmp_path: Path, name_line: str):
    write(tmp_path, "pyproject.toml", "[project]\n" + name_line + 'dependencies = ["demo==1.0"]\n')
    assert read_python(tmp_path, "").text == "demo==1.0\n"


# ---- other things the reader can say it did not read (finding 4) ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("tool", ["uv", "pdm", "hatch"])
def test_the_other_settings_of_tools_that_hold_dependency_lists_are_said_not_to_be_read(tmp_path: Path, tool: str):
    project(tmp_path, f'dependencies = ["flask==3.0.0"]\n[tool.{tool}]\nx = 1\n')
    assert read_python(tmp_path, "").not_read == (f"[tool.{tool}]",)


def test_a_poetry_table_with_no_dependency_table_says_nothing(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0"]\n[tool.poetry]\nx = 1\n')  # Poetry's own tables are read since slice BV, so a table with nothing in it to read is not "left out"
    assert read_python(tmp_path, "").not_read == ()


def test_a_tool_entry_that_is_not_a_table_says_nothing(tmp_path: Path):
    project(tmp_path, 'dependencies = ["flask==3.0.0"]\n[tool]\npoetry = "x"\nuv = 5\n')
    assert read_python(tmp_path, "").not_read == ()


def test_dependency_groups_are_read_when_there_is_no_project_table(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[dependency-groups]\ndev = ["pytest==9.2.0"]\nlint = ["ruff"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "pytest==9.2.0\n" and found.has_pytest is True and found.files == ("pyproject.toml",) and found.not_read == ("lint",)


def test_a_dependency_groups_table_with_no_wanted_group_lists_no_packages(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[dependency-groups]\nlint = ["ruff"]\n')
    assert refused(tmp_path).reasons == ("The package files list no packages.",)


def test_dynamic_names_are_compared_the_way_package_names_are(tmp_path: Path):
    project(tmp_path, 'dynamic = ["Dependencies"]\n')
    assert "worked out by the project's build code" in str(refused(tmp_path))


def test_a_number_too_large_to_read_is_a_refusal_in_fixed_words_not_an_unexpected_error(tmp_path: Path):
    write(tmp_path, "pyproject.toml", "a = " + "1" * 20000 + "\n")  # tomllib raises a plain ValueError here (Python's own limit on converting a huge integer), not a TOML error
    assert refused(tmp_path).reasons == ("pyproject.toml: this holds a number too large to read.",)
