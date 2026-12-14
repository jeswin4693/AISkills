"""Slice BV, after the independent review: the cases the review reproduced (`conductor/deps.py`, design: docs/superpowers/specs/2026-12-14-python-tools-design.md, "After the review").

Each group below is one finding, in the words of its rule: a project that installed before this slice must install the same way (a table that was never read cannot become a refusal), a package
its tool sends elsewhere is never asked of the public registry whichever file or table says so, and a tool whose ONLY package index is not pypi.org is not answered by pypi.org.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from skillforge.conductor.deps import (
    LEFT_OUT_ALREADY_LISTED,
    LEFT_OUT_INDEX,
    LEFT_OUT_OTHER_INDEX,
    LEFT_OUT_PIPFILE_NOT_MERGED,
    LEFT_OUT_PIPFILE_UNREADABLE,
    LEFT_OUT_REDIRECTED,
    LEFT_OUT_TOOL_ENTRIES,
    NOTHING_TO_INSTALL,
    DepsRefused,
    _poetry_limits,
    read_python,
)


def write(root: Path, rel: str, text: str | bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return path


def refused(root: Path) -> DepsRefused:
    with pytest.raises(DepsRefused) as caught:
        read_python(root, "")
    return caught.value


HEAD = '[project]\nname = "demo"\nversion = "1"\n'
CORP = "https://corp.example/simple"


# ---- F1: a bad entry in a tool table that was never read is left out and said, not a refusal ---------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        '[tool.uv]\ndev-dependencies = ["mylib @ git+https://example.com/x.git"]\n',  # uv's own form for a git package
        '[tool.pdm.dev-dependencies]\ndev = ["-e file:///${PROJECT_ROOT}/pkgs/a"]\n',  # PDM's usual editable form
        '[tool.poetry.group.dev.dependencies]\npytest = "^7 || ^8"\n',  # Poetry 2's layout with a constraint that is not read
    ],
    ids=["uv", "pdm", "poetry"],
)
def test_a_bad_entry_in_a_tool_table_beside_a_clean_project_list_does_not_refuse(tmp_path: Path, extra: str):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0"]\n' + extra)
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n"
    assert LEFT_OUT_TOOL_ENTRIES in found.not_read


def test_a_bad_entry_in_a_tool_table_beside_a_dependency_group_does_not_refuse(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[dependency-groups]\ntest = ["pytest"]\n[tool.poetry.dependencies]\ndjango = "^4.2 || ^5.0"\n')
    found = read_python(tmp_path, "")
    assert found.text == "pytest\n" and LEFT_OUT_TOOL_ENTRIES in found.not_read


def test_the_good_entries_of_that_tool_table_are_still_read(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask"]\n[tool.uv]\ndev-dependencies = ["pytest", "mylib @ git+https://example.com/x.git"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\npytest\n" and LEFT_OUT_TOOL_ENTRIES in found.not_read


def test_a_bad_entry_in_a_tool_table_that_is_the_only_list_is_still_a_refusal(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\ndjango = "^4.2 || ^5.0"\n')
    assert any("version constraint is not one of the forms that are read" in reason for reason in refused(tmp_path).reasons)


def test_a_project_table_with_no_packages_does_not_hide_a_bad_poetry_entry(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + '[tool.poetry.dependencies]\ndjango = "^4.2 || ^5.0"\n')
    assert any("version constraint is not one of the forms that are read" in reason for reason in refused(tmp_path).reasons)


def test_a_problem_in_the_standard_list_is_still_a_refusal_whatever_the_tool_tables_say(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask", "-e ."]\n[tool.uv]\ndev-dependencies = ["pytest"]\n')
    assert any("an option is not allowed here" in reason for reason in refused(tmp_path).reasons)


def test_poetrys_main_table_beside_a_project_list_adds_nothing_and_says_nothing_when_an_entry_is_bad(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask"]\n[tool.poetry.dependencies]\nweird = "^1 || ^2"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and LEFT_OUT_TOOL_ENTRIES not in found.not_read


# ---- F2: a Pipfile beside a clean pyproject is judged like one beside requirements files --------------------------------------------------------


def test_a_bad_pipfile_beside_a_clean_pyproject_is_left_out_not_a_refusal(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0"]\n')
    write(tmp_path, "Pipfile", '[packages]\nfoo = "1.2"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.not_read == (LEFT_OUT_PIPFILE_UNREADABLE,)


def test_a_pipfile_that_pins_another_version_than_the_pyproject_is_not_merged(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0"]\n')
    write(tmp_path, "Pipfile", '[packages]\nflask = "==2.0.0"\npytest = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.not_read == (LEFT_OUT_PIPFILE_NOT_MERGED,)


@pytest.mark.parametrize("pipfile", [b"\xff\xfe[packages]\n", None], ids=["not-utf8", "a-folder"])
def test_a_pipfile_that_cannot_be_opened_beside_a_clean_pyproject_is_left_out(tmp_path: Path, pipfile: bytes | None):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask"]\n')
    if pipfile is None:
        (tmp_path / "Pipfile").mkdir()
    else:
        write(tmp_path, "Pipfile", pipfile)
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and found.not_read == (LEFT_OUT_PIPFILE_UNREADABLE,)


def test_a_pyproject_that_lists_nothing_does_not_decide_so_the_pipfile_does(tmp_path: Path):
    write(tmp_path, "pyproject.toml", "[tool.black]\nline-length = 100\n")
    write(tmp_path, "Pipfile", '[packages]\nfoo = "1.2"\n')
    assert any("the version is not one of the forms that are read" in reason for reason in refused(tmp_path).reasons)


def test_a_pyproject_with_a_problem_is_still_a_refusal_beside_a_clean_pipfile(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask", "-e ."]\n')
    write(tmp_path, "Pipfile", '[packages]\npytest = "*"\n')
    assert any("an option is not allowed here" in reason for reason in refused(tmp_path).reasons)


def test_both_clean_files_are_still_merged_with_no_requirements_file(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask"]\n')
    write(tmp_path, "Pipfile", '[dev-packages]\npytest = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\npytest\n" and found.files == ("Pipfile", "pyproject.toml")


# ---- F3: a second file never adds a second set of limits for a package that is already listed ---------------------------------------------------


def test_poetrys_limit_does_not_join_an_exported_pin_for_the_same_package(tmp_path: Path):
    write(tmp_path, "requirements.txt", "requests==2.25.0\n")
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nrequests = "^2.31"\n[tool.poetry.group.dev.dependencies]\npytest = "^8"\n')
    found = read_python(tmp_path, "")
    assert found.text == "pytest>=8.0.0,<9.0.0\nrequests==2.25.0\n" and LEFT_OUT_ALREADY_LISTED in found.not_read


def test_a_pipfile_limit_does_not_join_an_opposite_limit_for_the_same_package(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask>=3\n")
    write(tmp_path, "Pipfile", '[packages]\nflask = "<3"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3\n" and LEFT_OUT_ALREADY_LISTED in found.not_read


def test_the_same_line_in_two_files_is_one_requirement_and_says_nothing(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask>=3\n")
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask>=3"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3\n" and LEFT_OUT_ALREADY_LISTED not in found.not_read


def test_the_first_list_decides_between_two_other_files_too(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask>=3"]\n')
    write(tmp_path, "Pipfile", '[packages]\nflask = "<3"\npytest = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3\npytest\n" and LEFT_OUT_ALREADY_LISTED in found.not_read


def test_a_second_file_is_judged_against_the_list_with_the_first_one_already_in_it(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask\n")
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["a==1"]\n')
    write(tmp_path, "Pipfile", '[packages]\na = "==2"\n')
    found = read_python(tmp_path, "")
    assert found.text == "a==1\nflask\n" and found.not_read == (LEFT_OUT_PIPFILE_NOT_MERGED,)


# ---- F4: a package that is sent elsewhere is left out whichever file or table says so -----------------------------------------------------------


def test_a_uv_source_also_leaves_out_the_pipfiles_copy_of_that_package(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask", "mylib"]\n[tool.uv.sources]\nmylib = { workspace = true }\n')
    write(tmp_path, "Pipfile", '[packages]\nmylib = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and LEFT_OUT_REDIRECTED in found.not_read


def test_a_pipfile_package_sent_elsewhere_is_left_out_in_the_other_table_too(tmp_path: Path):
    write(tmp_path, "Pipfile", '[packages]\nmylib = { git = "https://example.com/x.git" }\nflask = "*"\n[dev-packages]\nmylib = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and found.not_read == (LEFT_OUT_REDIRECTED,)


def test_a_pipfile_package_sent_elsewhere_is_left_out_of_the_pyproject_list_too(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["mylib", "flask"]\n')
    write(tmp_path, "Pipfile", '[packages]\nmylib = { path = "../mylib" }\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and LEFT_OUT_REDIRECTED in found.not_read


def test_a_poetry_package_with_a_list_of_constraints_that_goes_elsewhere_is_left_out(tmp_path: Path):
    write(
        tmp_path,
        "pyproject.toml",
        HEAD + 'dependencies = ["mylib", "flask"]\n[tool.poetry.dependencies]\nmylib = [{ git = "https://example.com/x.git", python = "<3.9" }, { path = "../m", python = ">=3.9" }]\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and LEFT_OUT_REDIRECTED in found.not_read


def test_a_poetry_package_sent_elsewhere_in_a_group_that_is_not_read_still_counts(tmp_path: Path):
    write(
        tmp_path,
        "pyproject.toml",
        HEAD + 'dependencies = ["flask"]\n[tool.poetry.group.docs.dependencies]\nmylib = { path = "../m" }\n[tool.poetry.group.dev.dependencies]\nmylib = "*"\npytest = "*"\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "flask\npytest\n" and LEFT_OUT_REDIRECTED in found.not_read


def test_a_poetry_package_sent_elsewhere_in_an_optional_group_still_counts(tmp_path: Path):
    write(
        tmp_path,
        "pyproject.toml",
        HEAD + 'dependencies = ["mylib", "flask"]\n[tool.poetry.group.dev]\noptional = true\n[tool.poetry.group.dev.dependencies]\nmylib = { path = "../m" }\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and LEFT_OUT_REDIRECTED in found.not_read


def test_a_poetry_name_spelled_another_way_is_still_the_same_package(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["my-lib", "flask"]\n[tool.poetry.dependencies]\nMy_Lib = { path = "../m" }\n')
    assert read_python(tmp_path, "").text == "flask\n"


def test_the_requirements_files_still_decide_a_package_that_a_tool_sends_elsewhere(tmp_path: Path):
    write(tmp_path, "requirements.txt", "mylib==1.0\n")
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["mylib>=1", "flask"]\n[tool.uv.sources]\nmylib = { git = "https://example.com/x.git" }\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\nmylib==1.0\n" and LEFT_OUT_REDIRECTED in found.not_read


@pytest.mark.parametrize("sources", ['[["a"]]', '"mylib"'], ids=["array", "string"])
def test_uv_sources_that_is_not_a_table_redirects_nothing_and_does_not_crash(tmp_path: Path, sources: str):
    write(tmp_path, "pyproject.toml", HEAD + f'dependencies = ["mylib"]\n[tool.uv]\nsources = {sources}\n')
    assert read_python(tmp_path, "").text == "mylib\n"


def test_a_pipfile_source_with_a_mercurial_address_is_sent_elsewhere(tmp_path: Path):
    write(tmp_path, "Pipfile", '[packages]\nmylib = { hg = "https://example.com/hg" }\nflask = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and found.not_read == (LEFT_OUT_REDIRECTED,)


# ---- F5: a tool whose ONLY package index is not pypi.org is not answered by pypi.org ------------------------------------------------------------


@pytest.mark.parametrize("source", [f'[[source]]\nname = "corp"\nurl = "{CORP}"\nverify_ssl = true\n', f'[source]\nname = "corp"\nurl = "{CORP}"\n'], ids=["array", "one-table"])
def test_a_pipfile_whose_only_index_is_not_pypi_is_not_installed(tmp_path: Path, source: str):
    write(tmp_path, "Pipfile", source + '[packages]\ncorp-internal-lib = "*"\n')
    assert refused(tmp_path).reasons == (NOTHING_TO_INSTALL,)


def test_a_pipfile_with_pypi_and_another_index_is_installed_and_the_index_is_said(tmp_path: Path):
    write(tmp_path, "Pipfile", f'[[source]]\nname = "pypi"\nurl = "https://pypi.org/simple"\n[[source]]\nname = "corp"\nurl = "{CORP}"\n[packages]\nflask = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and found.not_read == (LEFT_OUT_INDEX,)


def test_a_pipfile_whose_only_index_is_not_pypi_is_left_out_beside_requirements(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask\n")
    write(tmp_path, "Pipfile", f'[[source]]\nname = "corp"\nurl = "{CORP}"\n[packages]\ncorp-internal-lib = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and LEFT_OUT_OTHER_INDEX in found.not_read


def test_a_poetry_primary_source_that_is_not_pypi_means_its_packages_are_not_installed(tmp_path: Path):
    write(tmp_path, "pyproject.toml", f'[[tool.poetry.source]]\nname = "corp"\nurl = "{CORP}"\npriority = "primary"\n[tool.poetry.dependencies]\ncorp-internal-lib = "^1"\n')
    assert refused(tmp_path).reasons == (NOTHING_TO_INSTALL,)


def test_a_poetry_source_without_a_priority_is_primary_too(tmp_path: Path):
    write(tmp_path, "pyproject.toml", f'[[tool.poetry.source]]\nname = "corp"\nurl = "{CORP}"\n[tool.poetry.dependencies]\ncorp-internal-lib = "^1"\n')
    assert refused(tmp_path).reasons == (NOTHING_TO_INSTALL,)


def test_a_poetry_index_that_replaces_pypi_leaves_the_tool_packages_out_beside_a_project_list(tmp_path: Path):
    write(
        tmp_path,
        "pyproject.toml",
        HEAD + f'dependencies = ["flask"]\n[[tool.poetry.source]]\nname = "corp"\nurl = "{CORP}"\npriority = "primary"\n[tool.poetry.group.dev.dependencies]\npytest = "*"\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and {LEFT_OUT_OTHER_INDEX, LEFT_OUT_INDEX} <= set(found.not_read)


@pytest.mark.parametrize("priority", ["supplemental", "secondary"])
def test_a_poetry_index_that_only_adds_to_pypi_is_said_and_the_packages_are_read(tmp_path: Path, priority: str):
    write(tmp_path, "pyproject.toml", f'[[tool.poetry.source]]\nname = "corp"\nurl = "{CORP}"\npriority = "{priority}"\n[tool.poetry.dependencies]\nflask = "^3"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3.0.0,<4.0.0\n" and found.not_read == (LEFT_OUT_INDEX,)


def test_a_poetry_index_beside_pypi_named_in_the_same_list_is_said_and_the_packages_are_read(tmp_path: Path):
    write(
        tmp_path,
        "pyproject.toml",
        f'[[tool.poetry.source]]\nname = "PyPI"\npriority = "primary"\n[[tool.poetry.source]]\nname = "corp"\nurl = "{CORP}"\npriority = "primary"\n[tool.poetry.dependencies]\nflask = "^3"\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3.0.0,<4.0.0\n" and found.not_read == (LEFT_OUT_INDEX,)


def test_a_pdm_index_is_said(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + f'dependencies = ["flask"]\n[[tool.pdm.source]]\nname = "corp"\nurl = "{CORP}"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and LEFT_OUT_INDEX in found.not_read


def test_a_pdm_index_that_is_pypi_is_not_said(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask"]\n[[tool.pdm.source]]\nname = "pypi"\nurl = "https://pypi.org/simple"\n')
    assert LEFT_OUT_INDEX not in read_python(tmp_path, "").not_read


def test_a_uv_pip_index_is_said(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + f'dependencies = ["flask"]\n[tool.uv.pip]\nindex-url = "{CORP}"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and LEFT_OUT_INDEX in found.not_read


@pytest.mark.parametrize(
    ("setting", "said"),
    [
        (f'index-url = "{CORP}"', True),
        ('index-url = "https://pypi.org/simple"', False),
        (f'extra-index-url = ["{CORP}"]', True),
        ('index = [{ name = "p", url = "https://pypi.org/simple" }]', False),
        (f'index = [{{ name = "c", url = "{CORP}", explicit = true }}]', False),
        (f'index = [{{ name = "c", url = "{CORP}", explicit = "yes" }}]', True),  # only the real `true` makes an index explicit
    ],
)
def test_the_uv_index_settings_are_said_only_when_they_name_another_place(tmp_path: Path, setting: str, said: bool):
    write(tmp_path, "pyproject.toml", HEAD + f'dependencies = ["flask"]\n[tool.uv]\n{setting}\n')
    assert (LEFT_OUT_INDEX in read_python(tmp_path, "").not_read) is said


# ---- F9: the readings the review's deliberate breaks showed nothing pinned ----------------------------------------------------------------------


def test_the_interpreter_limit_is_not_a_package_whatever_its_letter_case(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nPython = "^3.9"\nflask = "*"\n')
    assert read_python(tmp_path, "").text == "flask\n"


def test_poetrys_table_is_used_when_the_project_table_lists_an_empty_dependencies(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + "dependencies = []\n[tool.poetry.dependencies]\nflask = \"^3\"\n")  # a ruling of this slice: only a list that holds packages makes Poetry's table extra detail
    assert read_python(tmp_path, "").text == "flask>=3.0.0,<4.0.0\n"


def test_a_group_whose_optional_is_a_word_and_not_true_is_read(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask"]\n[tool.poetry.group.dev]\noptional = "false"\n[tool.poetry.group.dev.dependencies]\npytest = "*"\n')
    assert read_python(tmp_path, "").text == "flask\npytest\n"


def test_a_group_include_in_a_pdm_list_is_not_a_package(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask"]\n[tool.pdm.dev-dependencies]\ndev = [{ include-group = "x" }]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and LEFT_OUT_TOOL_ENTRIES in found.not_read


def test_a_pdm_group_include_alone_says_it_is_not_a_string(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.pdm.dev-dependencies]\ndev = [{ include-group = "x" }]\n')
    assert any(reason.endswith("entry 1: this entry is not a string.") for reason in refused(tmp_path).reasons)


@pytest.mark.parametrize(("spec", "limits"), [("^123456789.1", ">=123456789.1.0,<123456790.0.0"), ("~123456789", ">=123456789.0.0,<123456790.0.0")])
def test_the_longest_numbers_that_are_read_in_a_caret_or_tilde(spec: str, limits: str):
    assert _poetry_limits(spec) == limits


@pytest.mark.parametrize("spec", ["^1234567890", "~1234567890.1", "^1.2.3.4"])
def test_a_number_longer_than_nine_digits_or_a_fourth_part_is_refused_not_guessed(spec: str):
    from skillforge.conductor.deps import _Bad

    with pytest.raises(_Bad):
        _poetry_limits(spec)


def test_the_standard_lists_of_a_pyproject_still_add_their_limits_for_a_package_a_requirements_file_names(tmp_path: Path):
    # slice BC behaviour, kept: `requirements.txt` names flask, `[project]` caps it. Only the NEW sources (a Pipfile, a tool's own table) give way to a package that is already listed.
    write(tmp_path, "requirements.txt", "flask\n")
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask<3"]\n[dependency-groups]\ntest = ["flask>=2"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\nflask<3\nflask>=2\n" and LEFT_OUT_ALREADY_LISTED not in found.not_read


def test_a_line_that_a_standard_table_and_a_tool_table_both_give_is_a_standard_one(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask\n")
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask<3"]\n[tool.uv]\ndev-dependencies = ["flask<3"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\nflask<3\n" and LEFT_OUT_ALREADY_LISTED not in found.not_read


def test_a_pipfile_line_that_a_requirements_file_gives_too_is_one_requirement_and_says_nothing(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask\n")
    write(tmp_path, "Pipfile", '[packages]\nflask = "*"\npytest = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\npytest\n" and LEFT_OUT_ALREADY_LISTED not in found.not_read


def test_the_old_secondary_flag_of_a_poetry_source_also_only_adds_to_pypi(tmp_path: Path):
    write(tmp_path, "pyproject.toml", f'[[tool.poetry.source]]\nname = "corp"\nurl = "{CORP}"\nsecondary = true\n[tool.poetry.dependencies]\nflask = "^3"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3.0.0,<4.0.0\n" and found.not_read == (LEFT_OUT_INDEX,)


def test_a_pdm_index_given_as_one_table_is_said(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + f'dependencies = ["flask"]\n[tool.pdm.source]\nname = "corp"\nurl = "{CORP}"\n')
    assert LEFT_OUT_INDEX in read_python(tmp_path, "").not_read


def test_a_poetry_package_with_a_list_of_constraints_that_goes_elsewhere_is_named_as_sent_elsewhere(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nmylib = [{ git = "https://example.com/x.git", python = "<3.9" }]\nflask = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask\n" and found.not_read == (LEFT_OUT_REDIRECTED,)


def test_a_poetry_group_that_is_not_read_sends_a_package_elsewhere_whatever_the_spelling(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["my-lib", "flask"]\n[tool.poetry.group.docs.dependencies]\nMy_Lib = { path = "../m" }\n')
    assert read_python(tmp_path, "").text == "flask\n"


def test_a_poetry_source_given_as_one_table_and_not_a_list_is_judged_the_same(tmp_path: Path):
    write(tmp_path, "pyproject.toml", f'[tool.poetry.source]\nname = "corp"\nurl = "{CORP}"\n[tool.poetry.dependencies]\ncorp-internal-lib = "^1"\n')
    assert refused(tmp_path).reasons == (NOTHING_TO_INSTALL,)
