"""Slice BV: the package lists of uv, PDM, Poetry and Pipenv (`conductor/deps.py`, design: docs/superpowers/specs/2026-12-14-python-tools-design.md).

The standard tables of `pyproject.toml` were read since slice BC. This slice reads the tools' OWN lists through the same requirement parser (so nothing a requirements file would refuse is
accepted here), and, the part that was found by measurement, never asks the public registry for a package that the project's own tool sends somewhere else (`[tool.uv.sources]`): that name
would be answered by a PUBLISHED package of the same name, not by the code in the folder.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from skillforge.conductor.deps import (
    LEFT_OUT_INDEX,
    LEFT_OUT_OPTIONAL,
    LEFT_OUT_REDIRECTED,
    LEFT_OUT_SETTINGS,
    LEFT_OUT_UNREADABLE,
    NOTHING_TO_INSTALL,
    OWN_NAME,
    DepsRefused,
    _poetry_limits,
    read_python,
)


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


HEAD = '[project]\nname = "demo"\nversion = "1"\n'


def refused(root: Path) -> DepsRefused:
    with pytest.raises(DepsRefused) as caught:
        read_python(root, "")
    return caught.value


def said(*labels: str) -> tuple[str, ...]:
    """What `not_read` holds: the names in one sorted order."""
    return tuple(sorted(labels))


# ---- the redirect rule (the hole found by measurement) ------------------------------------------------------------------------------------------


def test_a_uv_source_leaves_its_package_out_of_the_install(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0", "Apache_Airflow>=2"]\n[tool.uv.sources]\napache-airflow = { workspace = true }\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.packages == 1 and found.files == ("pyproject.toml",)
    assert found.not_read == said("[tool.uv]", LEFT_OUT_REDIRECTED)


def test_the_name_of_a_source_is_compared_in_its_canonical_form(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0", "My.Pkg_core>=1"]\n[tool.uv.sources]\n"my-pkg.CORE" = { path = "../core" }\n')
    assert read_python(tmp_path, "").text == "flask==3.0.0\n"


def test_a_source_that_names_no_listed_package_says_nothing_extra(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0"]\n[tool.uv.sources]\nelsewhere = { workspace = true }\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.not_read == said("[tool.uv]")


def test_a_wanted_group_is_cleaned_by_the_same_rule(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0"]\n[dependency-groups]\ndev = ["pytest>=8", "torch>=2"]\n[tool.uv.sources]\ntorch = { index = "pytorch-cpu" }\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest>=8\n" and LEFT_OUT_REDIRECTED in found.not_read


def test_the_requirements_files_keep_deciding_a_redirected_name(tmp_path: Path):
    write(tmp_path, "requirements.txt", "apache-airflow==2.0.0\n")
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["apache-airflow>=2", "flask==3.0.0"]\n[tool.uv.sources]\napache-airflow = { workspace = true }\n')
    found = read_python(tmp_path, "")
    assert found.text == "apache-airflow==2.0.0\nflask==3.0.0\n"  # the requirements file's own line stays; only the pyproject's entry for that name is dropped


def test_a_project_whose_every_package_is_sent_elsewhere_is_refused_in_words(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["core>=1"]\n[tool.uv.sources]\ncore = { path = "../core" }\n')
    assert refused(tmp_path).reasons == (NOTHING_TO_INSTALL,)


def test_a_pyproject_without_a_source_table_is_read_exactly_as_before(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0", "requests[security]>=2.0, <3"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\nrequests[security]>=2.0,<3\n" and found.not_read == ()


# ---- uv and PDM lists ---------------------------------------------------------------------------------------------------------------------------


def test_uv_dev_dependencies_are_read_like_a_group(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0"]\n[tool.uv]\ndev-dependencies = ["pytest>=8", "Ruff"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest>=8\nruff\n" and found.has_pytest and found.not_read == said("[tool.uv]")


def test_uv_dev_dependencies_alone_are_a_list_of_packages(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.uv]\ndev-dependencies = ["pytest>=8"]\n')
    assert read_python(tmp_path, "").text == "pytest>=8\n"


def test_a_bad_uv_dev_dependency_is_refused_with_its_place(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + '[tool.uv]\ndev-dependencies = ["pytest>=8", "-e ."]\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [tool.uv] dev-dependencies entry 2: an option is not allowed here (a requirement string has none).",)


def test_uv_dev_dependencies_that_are_not_a_list_are_refused(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + '[tool.uv]\ndev-dependencies = "pytest"\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [tool.uv] dev-dependencies: this must be a list of requirement strings.",)


def test_pdm_dev_dependency_groups_are_read_when_wanted_and_the_others_are_said(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0"]\n[tool.pdm.dev-dependencies]\ntest = ["pytest>=8"]\nlint = ["ruff"]\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest>=8\n" and found.not_read == said("[tool.pdm]", "lint")


def test_a_pdm_editable_path_is_refused_by_the_shared_parser(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + '[tool.pdm.dev-dependencies]\ntest = ["-e file:///${PROJECT_ROOT}/"]\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [tool.pdm.dev-dependencies] test entry 1: an option is not allowed here (a requirement string has none).",)


# ---- an extra package index is said, never used --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "said_index"),
    [
        ('[[tool.uv.index]]\nname = "private"\nurl = "https://pypi.devinfra.sentry.io/simple"\n', True),
        ('[[tool.uv.index]]\nname = "pytorch"\nurl = "https://download.pytorch.org/whl/cpu"\nexplicit = true\n', False),
        ('[[tool.uv.index]]\nname = "pypi"\nurl = "https://pypi.org/simple"\n', False),
        ('[[tool.uv.index]]\nname = "lookalike"\nurl = "https://pypi.org.evil.example/simple"\n', True),
        ('[[tool.uv.index]]\nname = "lookalike"\nurl = "http://pypi.org/simple"\n', True),
        ('[[tool.uv.index]]\nname = "noaddress"\n', True),
        ('[[tool.uv.index]]\nname = "lookalike"\nurl = "https://evilpypi.org/simple"\n', True),  # a host that only ENDS with pypi.org
        ('[[tool.uv.index]]\nname = "withport"\nurl = "https://pypi.org:8443/simple"\n', True),
        ('[[tool.uv.index]]\nname = "withuser"\nurl = "https://user@pypi.org/simple"\n', True),
        ('[[tool.uv.index]]\nname = "upper"\nurl = "https://PyPI.org/simple"\n', False),  # host names are not case sensitive\n        ('index-url = "https://example.test/simple"\n', True),
        ('index-url = "https://pypi.org/simple"\n', False),
        ('extra-index-url = ["https://example.test/simple"]\n', True),
        ('extra-index-url = ["https://pypi.org/simple"]\n', False),
        ('index = "https://example.test/simple"\n', True),
    ],
)
def test_an_extra_index_is_said_unless_it_is_the_public_one_or_explicit(tmp_path: Path, tool: str, said_index: bool):
    body = tool if tool.startswith("[[") else "[tool.uv]\n" + tool  # an array of tables names its own table; the plain keys need the [tool.uv] header
    write(tmp_path, "pyproject.toml", HEAD + 'dependencies = ["flask==3.0.0"]\n' + body)
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n"
    assert (LEFT_OUT_INDEX in found.not_read) is said_index


# ---- Poetry's tables ----------------------------------------------------------------------------------------------------------------------------

BAD_CONSTRAINT = "the version constraint is not one of the forms that are read (^1.2, ~1.2, *, 1.2.*, a version, or limits such as >=1,<2)"


@pytest.mark.parametrize(
    ("spec", "limits"),
    [
        ("^1.2.3", ">=1.2.3,<2.0.0"),
        ("^0.2.3", ">=0.2.3,<0.3.0"),
        ("^0.0.3", ">=0.0.3,<0.0.4"),
        ("^0.0.0", ">=0.0.0,<0.0.1"),
        ("^0.0", ">=0.0.0,<0.1.0"),
        ("^0", ">=0.0.0,<1.0.0"),
        ("^1.2", ">=1.2.0,<2.0.0"),
        ("^1", ">=1.0.0,<2.0.0"),
        ("^0.30", ">=0.30.0,<0.31.0"),
        ("~1.2.3", ">=1.2.3,<1.3.0"),
        ("~1.2", ">=1.2.0,<1.3.0"),
        ("~1", ">=1.0.0,<2.0.0"),
        ("*", ""),
        ("1.2.3", "==1.2.3"),
        ("1.2.*", "==1.2.*"),
        ("1.*", "==1.*"),
        (">=1,<2", ">=1,<2"),
        (">=1.0, <2.0", ">=1.0,<2.0"),
        ("~=1.2", "~=1.2"),
        ("!=1.2.3", "!=1.2.3"),
        ("  ^1.2  ", ">=1.2.0,<2.0.0"),
    ],
)
def test_poetry_constraints_become_the_limits_poetry_means(spec: str, limits: str):
    assert _poetry_limits(spec) == limits


@pytest.mark.parametrize("spec", ["^1.0 || ^2.0", "===1.0", ">=1.0 <2.0", "", "^1.0.0rc1", "~1.2.3.4", "latest", "^", "~", "^1.0,<1.5", "1.0 || 2.0", "^1.-2", "^-1"])
def test_a_constraint_that_is_not_understood_is_refused_in_fixed_words(tmp_path: Path, spec: str):
    write(tmp_path, "pyproject.toml", f'[tool.poetry.dependencies]\nflask = "{spec}"\n')
    assert refused(tmp_path).reasons == (f"pyproject.toml [tool.poetry.dependencies] entry 1: {BAD_CONSTRAINT}.",)


def test_a_poetry_project_with_groups_is_read(tmp_path: Path):
    write(
        tmp_path,
        "pyproject.toml",
        '[tool.poetry]\nname = "demo"\nversion = "0.1.0"\n[tool.poetry.dependencies]\npython = "^3.10"\nflask = "^3.0"\nrequests = ">=2.31,<3"\ntomli = "2.0.1"\n'
        '[tool.poetry.group.dev.dependencies]\npytest = "^8.0"\n[tool.poetry.group.docs.dependencies]\nsphinx = "^7"\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3.0.0,<4.0.0\npytest>=8.0.0,<9.0.0\nrequests>=2.31,<3\ntomli==2.0.1\n"
    assert (found.packages, found.has_pytest, found.floating, found.files, found.not_read) == (4, True, True, ("pyproject.toml",), ("docs",))


def test_the_values_of_a_poetry_package_table(tmp_path: Path):
    write(
        tmp_path,
        "pyproject.toml",
        '[tool.poetry.dependencies]\npython = "^3.10"\nuvicorn = { version = "^0.30", extras = ["standard"] }\n'
        "pywin32 = { version = \"^306\", markers = \"sys_platform == 'win32'\" }\n"
        'extra = { version = "^1.0", optional = true }\ngitpkg = { git = "https://github.com/x/y.git" }\nlocalpkg = { path = "../local", develop = true }\n'
        'srcpkg = { version = "^1", source = "private" }\nurlpkg = { url = "https://example.test/x.whl" }\nodd = { version = "^1", python = ">=3.8" }\n'
        'multi = [{ version = "^1", python = "<3.9" }, { version = "^2", python = ">=3.9" }]\nfilepkg = { file = "x.whl" }\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "pywin32>=306.0.0,<307.0.0 ; sys_platform == 'win32'\nuvicorn[standard]>=0.30.0,<0.31.0\n"
    assert found.not_read == said(LEFT_OUT_OPTIONAL, LEFT_OUT_REDIRECTED, LEFT_OUT_SETTINGS)


def test_an_optional_false_is_an_ordinary_package(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nflask = { version = "^3", optional = false }\n')
    assert read_python(tmp_path, "").text == "flask>=3.0.0,<4.0.0\n"


def test_a_poetry_table_with_nothing_to_read_is_left_out_as_settings(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nflask = "^3"\nodd = { extras = ["a"] }\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3.0.0,<4.0.0\n" and found.not_read == said(LEFT_OUT_SETTINGS)


def test_the_old_poetry_dev_dependencies_table_is_the_dev_group(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nflask = "^3"\n[tool.poetry.dev-dependencies]\npytest = "^8"\n')
    assert read_python(tmp_path, "").text == "flask>=3.0.0,<4.0.0\npytest>=8.0.0,<9.0.0\n"


def test_an_optional_poetry_group_is_left_out_and_said(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nflask = "^3"\n[tool.poetry.group.dev]\noptional = true\n[tool.poetry.group.dev.dependencies]\npytest = "^8"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3.0.0,<4.0.0\n" and found.not_read == said(LEFT_OUT_OPTIONAL)


def test_a_group_name_in_poetry_is_compared_in_its_canonical_form(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nflask = "^3"\n[tool.poetry.group.Tests.dependencies]\npytest = "^8"\n')
    assert read_python(tmp_path, "").text == "flask>=3.0.0,<4.0.0\npytest>=8.0.0,<9.0.0\n"


def test_poetry_with_only_the_interpreter_lists_no_packages(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry]\nname = "x"\n[tool.poetry.dependencies]\npython = "^3.11"\n')
    assert refused(tmp_path).reasons == ("The package files list no packages.",)


def test_the_project_table_decides_and_the_poetry_main_table_only_redirects(tmp_path: Path):
    write(
        tmp_path,
        "pyproject.toml",
        HEAD + 'dependencies = ["flask==3.0.0", "other>=1"]\n[tool.poetry.dependencies]\nflask = "^3"\nother = { path = "../other" }\n[tool.poetry.group.dev.dependencies]\npytest = "^8"\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest>=8.0.0,<9.0.0\n"  # [project] is the list; Poetry's main table adds nothing but its redirect
    assert found.not_read == said(LEFT_OUT_REDIRECTED)


def test_poetry_main_table_beside_a_project_table_with_no_list_is_read(tmp_path: Path):
    write(tmp_path, "pyproject.toml", HEAD + '[tool.poetry.dependencies]\nflask = "^3"\n')  # Poetry 2 without `dependencies` in [project]: the Poetry table is the list
    assert read_python(tmp_path, "").text == "flask>=3.0.0,<4.0.0\n"


def test_the_old_poetry_layout_names_the_project_itself(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry]\nname = "demo"\n[tool.poetry.dependencies]\nflask = "^3"\n[tool.poetry.group.dev.dependencies]\nDemo = "*"\npytest = "^8"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3.0.0,<4.0.0\npytest>=8.0.0,<9.0.0\n" and found.not_read == said(OWN_NAME)


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ('"flask --index-url=http://x" = "^1"\n', "the name of this package is not a plain package name"),
        ("flask = { version = \"^1\", markers = \"python_version >= '3' -e .\" }\n", "the environment marker holds a word that starts with '-', which could be read as an option"),
        ('flask = { version = "^1", extras = ["a b"] }\n', "the extras in [ ] must be package-style names separated by commas"),
        ('flask = "^1\\n--index-url=http://x"\n', BAD_CONSTRAINT),
        ("flask = 5\n", "this entry is not a string or a table"),
        ('flask = { version = 5 }\n', BAD_CONSTRAINT),
        ('flask = { version = "^1", extras = "a" }\n', "the extras must be a list of names"),
        ('flask = { version = "^1", markers = 5 }\n', "the markers must be a string"),
    ],
)
def test_hostile_poetry_values_are_refused_by_the_shared_parser_in_fixed_words(tmp_path: Path, body: str, reason: str):
    write(tmp_path, "pyproject.toml", "[tool.poetry.dependencies]\n" + body)
    assert refused(tmp_path).reasons == (f"pyproject.toml [tool.poetry.dependencies] entry 1: {reason}.",)


def test_poetry_beside_requirements_is_added_when_clean(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    write(tmp_path, "pyproject.toml", '[tool.poetry.group.dev.dependencies]\npytest = "^8"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest>=8.0.0,<9.0.0\n" and found.files == ("pyproject.toml", "requirements.txt") and found.not_read == ()


def test_poetry_beside_requirements_is_left_out_when_it_cannot_be_read(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    write(tmp_path, "pyproject.toml", '[tool.poetry.group.dev.dependencies]\npytest = "^8 || ^9"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.not_read == said(LEFT_OUT_UNREADABLE)


@pytest.mark.parametrize(
    ("source", "said_index"),
    [
        ('name = "private"\nurl = "https://example.test/simple"\npriority = "supplemental"\n', True),
        ('name = "private"\nurl = "https://example.test/simple"\npriority = "explicit"\n', False),
        ('name = "pypi"\nurl = "https://pypi.org/simple"\n', False),
        ('name = "PyPI"\npriority = "primary"\n', False),
        ('name = "other"\n', True),
        ('name = "lookalike"\nurl = "https://pypi.org.evil.example/simple"\n', True),
        ('name = "lookalike"\nurl = "https://evilpypi.org/simple"\n', True),
        ('name = "PyPI"\nurl = "https://evil.example/simple"\n', True),  # the name PyPI vouches for nothing when the source has an address of its own
    ],
)
def test_a_poetry_source_is_said_unless_it_is_the_public_one_or_explicit(tmp_path: Path, source: str, said_index: bool):
    # pypi.org is listed first so the tested source is an EXTRA one; a source that is the only one replaces pypi.org (tests/test_deps_review.py)
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\nflask = "^3"\n[[tool.poetry.source]]\nname = "pypi"\nurl = "https://pypi.org/simple"\n[[tool.poetry.source]]\n' + source)
    found = read_python(tmp_path, "")
    assert found.text == "flask>=3.0.0,<4.0.0\n" and (LEFT_OUT_INDEX in found.not_read) is said_index


def test_a_poetry_project_whose_every_package_is_left_out_is_refused_in_words(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.dependencies]\npython = "^3.11"\nlocal = { path = "../local" }\nextra = { version = "^1", optional = true }\n')
    assert refused(tmp_path).reasons == (NOTHING_TO_INSTALL,)


def test_a_project_with_only_an_optional_poetry_group_is_refused_in_words(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[tool.poetry.group.dev]\noptional = true\n[tool.poetry.group.dev.dependencies]\npytest = "^8"\n')
    assert refused(tmp_path).reasons == (NOTHING_TO_INSTALL,)
