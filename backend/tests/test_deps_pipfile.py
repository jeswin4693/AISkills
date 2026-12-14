"""Slice BV: a `Pipfile` (Pipenv) is read (`conductor/deps.py::_PipfileReader`, design: docs/superpowers/specs/2026-12-14-python-tools-design.md).

Like a `pyproject.toml` it is a TOML file whose strings go through the SAME requirement parser, and it is a second, equal-footing secondary source: the requirements files decide, and a Pipfile beside
them is added only when it is clean and cannot make the list worse. Nothing in it is run, and no byte of it reaches the container.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from skillforge.conductor.check_copy import _is_project_file
from skillforge.conductor.deps import (
    LEFT_OUT_INDEX,
    LEFT_OUT_PIPFILE_NOT_MERGED,
    LEFT_OUT_PIPFILE_UNREADABLE,
    LEFT_OUT_REDIRECTED,
    LEFT_OUT_SETTINGS,
    MAX_REQUIREMENTS,
    NOTHING_TO_INSTALL,
    REQ_FILE_MAX,
    DepsRefused,
    read_python,
)


def write(root: Path, rel: str, text: str | bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return path


def refused(root: Path, folder: str = "") -> DepsRefused:
    with pytest.raises(DepsRefused) as caught:
        read_python(root, folder)
    return caught.value


def said(*labels: str) -> tuple[str, ...]:
    return tuple(sorted(labels))


SAMPLE = (
    '[[source]]\nname = "pypi"\nurl = "https://pypi.org/simple"\nverify_ssl = true\n\n[packages]\n\n[dev-packages]\n'
    'black = ">=25.1.0"\nbuild = ">=1.2.2"\ncodecov = "*"\npytest = ">=6.2.0"\npytest-cov = ">=2.11.0"\n\n[requires]\npython_version = "3.12"\n'
)  # the shape of the one Pipfile found among the 208 popular repositories: an empty [packages] and a list of dev tools
BAD_VERSION = "the version is not one of the forms that are read (* or limits such as ==1.2, >=1,<2)"


# ---- what is read -------------------------------------------------------------------------------------------------------------------------------


def test_a_pipfile_alone_is_read(tmp_path: Path):
    write(tmp_path, "Pipfile", SAMPLE)
    found = read_python(tmp_path, "")
    assert found.text == "black>=25.1.0\nbuild>=1.2.2\ncodecov\npytest-cov>=2.11.0\npytest>=6.2.0\n"
    assert (found.packages, found.has_pytest, found.floating, found.files, found.not_read) == (5, True, True, ("Pipfile",), ())


def test_packages_and_dev_packages_are_both_read(tmp_path: Path):
    write(tmp_path, "Pipfile", '[packages]\nFlask = "==3.0.0"\n[dev-packages]\npytest = "*"\n')
    assert read_python(tmp_path, "").text == "flask==3.0.0\npytest\n"


def test_a_pipfile_in_a_folder_is_named_with_the_folder(tmp_path: Path):
    write(tmp_path, "backend/Pipfile", '[packages]\nflask = "==3.0.0"\n')
    found = read_python(tmp_path, "backend")
    assert found.files == ("backend/Pipfile",) and found.text == "flask==3.0.0\n" and found.floating is False


@pytest.mark.parametrize(
    ("spec", "line"),
    [('"*"', "flask"), ('"==3.0.0"', "flask==3.0.0"), ('">=1,<2"', "flask>=1,<2"), ('">= 1.0, < 2.0"', "flask>=1.0,<2.0"), ('"~=1.2"', "flask~=1.2"), ('"==1.*"', "flask==1.*"), ('"!=1.2.3"', "flask!=1.2.3")],
)
def test_the_version_forms_of_a_pipfile(tmp_path: Path, spec: str, line: str):
    write(tmp_path, "Pipfile", f"[packages]\nflask = {spec}\n")
    assert read_python(tmp_path, "").text == line + "\n"


@pytest.mark.parametrize("spec", ['"1.2"', '""', '"^1.2"', '"==1.0 || ==2.0"', '"===1.0"', '">=1.0 <2.0"', '"latest"'])
def test_a_version_that_is_not_understood_is_refused_in_fixed_words(tmp_path: Path, spec: str):
    write(tmp_path, "Pipfile", f"[packages]\nflask = {spec}\n")
    assert refused(tmp_path).reasons == (f"Pipfile [packages] entry 1: {BAD_VERSION}.",)


def test_the_values_of_a_pipfile_table(tmp_path: Path):
    write(
        tmp_path,
        "Pipfile",
        '[packages]\nuvicorn = { version = ">=0.30", extras = ["standard"] }\n'
        "pywin32 = { version = \"*\", markers = \"sys_platform == 'win32'\" }\n"
        'private = { version = "*", index = "mine" }\ngitpkg = { git = "https://github.com/x/y.git", ref = "main" }\nlocalpkg = { path = ".", editable = true }\n'
        'filepkg = { file = "x.whl" }\nplat = { version = "*", sys_platform = "== \'win32\'" }\nhashed = { version = "==1.0", hashes = ["sha256:abc"] }\nnover = { extras = ["a"] }\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "pywin32 ; sys_platform == 'win32'\nuvicorn[standard]>=0.30\n"
    assert found.not_read == said(LEFT_OUT_REDIRECTED, LEFT_OUT_SETTINGS)


@pytest.mark.parametrize(
    ("source", "said_index"),
    [
        ('name = "pypi"\nurl = "https://pypi.org/simple"\nverify_ssl = true\n', False),
        ('name = "private"\nurl = "https://example.test/simple"\n', True),
        ('name = "private"\nurl = "$PRIVATE_URL"\n', True),
        ('name = "lookalike"\nurl = "https://pypi.org.evil.example/simple"\n', True),
        ('name = "noaddress"\n', True),
        ('name = "lookalike"\nurl = "https://evilpypi.org/simple"\n', True),
    ],
)
def test_a_pipfile_source_other_than_the_public_one_is_said_and_never_used(tmp_path: Path, source: str, said_index: bool):
    # pypi.org is listed first so the tested source is an EXTRA one; a source that is the only one replaces pypi.org (tests/test_deps_review.py)
    write(tmp_path, "Pipfile", '[[source]]\nname = "pypi"\nurl = "https://pypi.org/simple"\n[[source]]\n' + source + '\n[packages]\nflask = "==3.0.0"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and (LEFT_OUT_INDEX in found.not_read) is said_index


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ('"flask --index-url=http://x" = "*"\n', "the name of this package is not a plain package name"),
        ("flask = { version = \"*\", markers = \"python_version >= '3' -e .\" }\n", "the environment marker holds a word that starts with '-', which could be read as an option"),
        ('flask = { version = "*", extras = ["a b"] }\n', "the extras in [ ] must be package-style names separated by commas"),
        ('flask = { version = "*", extras = "a" }\n', "the extras must be a list of names"),
        ('flask = { version = "*", markers = 5 }\n', "the markers must be a string"),
        ('flask = { version = 5 }\n', BAD_VERSION),
        ("flask = 5\n", "this entry is not a string or a table"),
        ('flask = "==1.0\\n--index-url=http://x"\n', BAD_VERSION),
    ],
)
def test_hostile_pipfile_values_are_refused_in_fixed_words(tmp_path: Path, body: str, reason: str):
    write(tmp_path, "Pipfile", "[packages]\n" + body)
    assert refused(tmp_path).reasons == (f"Pipfile [packages] entry 1: {reason}.",)


def test_nothing_of_the_pipfile_reaches_the_installer_except_the_written_again_list(tmp_path: Path):
    write(
        tmp_path,
        "Pipfile",
        '[[source]]\nname = "pypi"\nurl = "https://pypi.org/simple"\n[[source]]\nname = "mine"\nurl = "https://private.example/simple"\n[packages]\nflask = "==3.0.0"\nevil = { git = "https://evil.example/x.git" }\npriv = { version = "*", index = "mine" }\n',
    )
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n"
    assert "evil" not in found.text and "private" not in found.text and "mine" not in found.text


# ---- what is refused ----------------------------------------------------------------------------------------------------------------------------


def test_a_pipfile_with_no_package_table_is_refused_when_it_is_all_there_is(tmp_path: Path):
    write(tmp_path, "Pipfile", '[requires]\npython_version = "3.12"\n')
    assert refused(tmp_path).reasons == ("Pipfile: it has no [packages] or [dev-packages] table, so there is no list of packages to read.",)


def test_an_empty_pipfile_lists_no_packages(tmp_path: Path):
    write(tmp_path, "Pipfile", "[packages]\n[dev-packages]\n")
    assert refused(tmp_path).reasons == ("The package files list no packages.",)


def test_a_package_table_that_is_not_a_table_is_refused(tmp_path: Path):
    write(tmp_path, "Pipfile", 'packages = "flask"\n')
    assert refused(tmp_path).reasons == ("Pipfile [packages]: this must be a table of packages.",)


def test_a_pipfile_that_is_not_utf8_is_refused(tmp_path: Path):
    write(tmp_path, "Pipfile", b"[packages]\nflask = '*' # \xff\n")
    assert refused(tmp_path).reasons == ("Pipfile is not UTF-8 text.",)


def test_a_pipfile_that_is_not_toml_is_refused_with_only_a_line_number(tmp_path: Path):
    write(tmp_path, "Pipfile", '[packages]\nflask = "*"\nthis is not toml SECRET-TOKEN\n')
    reasons = refused(tmp_path).reasons
    assert reasons == ("Pipfile: this is not valid TOML (line 3).",) and "SECRET" not in reasons[0]


def test_a_pipfile_over_the_size_limit_is_refused(tmp_path: Path):
    write(tmp_path, "Pipfile", "[packages]\n" + "# " + "x" * REQ_FILE_MAX + "\n")
    assert refused(tmp_path).reasons == (f"'Pipfile' is too large ({REQ_FILE_MAX + 14:,} bytes; the most is {REQ_FILE_MAX:,}).",)


def test_more_packages_than_the_limit_are_refused(tmp_path: Path):
    write(tmp_path, "Pipfile", "[packages]\n" + "".join(f'pkg{n} = "*"\n' for n in range(MAX_REQUIREMENTS + 1)))
    assert refused(tmp_path).reasons == (f"The files list more than {MAX_REQUIREMENTS:,} requirements.",)


def test_a_project_whose_every_package_is_sent_elsewhere_is_refused_in_words(tmp_path: Path):
    write(tmp_path, "Pipfile", '[packages]\nevil = { git = "https://evil.example/x.git" }\nloc = { path = ".", editable = true }\n')
    assert refused(tmp_path).reasons == (NOTHING_TO_INSTALL,)


def test_the_folder_check_names_all_three_package_files(tmp_path: Path):
    assert refused(tmp_path).reasons == ("There is no requirements*.txt file, pyproject.toml or Pipfile in the chosen folder.",)


def test_a_file_that_only_looks_like_a_pipfile_is_not_read(tmp_path: Path):
    write(tmp_path, "pipfile", '[packages]\nflask = "*"\n')  # pipenv reads the exact name `Pipfile`
    assert refused(tmp_path).reasons == ("There is no requirements*.txt file, pyproject.toml or Pipfile in the chosen folder.",)


def test_a_pipfile_says_a_project_starts_in_its_folder():
    assert _is_project_file("Pipfile") and _is_project_file("pipfile") and not _is_project_file("Pipfile.lock")


# ---- beside the other package files -------------------------------------------------------------------------------------------------------------


def test_a_clean_pipfile_beside_requirements_is_added(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    write(tmp_path, "Pipfile", '[dev-packages]\npytest = ">=8"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest>=8\n" and found.files == ("Pipfile", "requirements.txt") and found.not_read == ()


def test_a_pipfile_that_cannot_be_read_is_left_out_beside_requirements(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask==3.0.0\n")
    write(tmp_path, "Pipfile", '[packages]\npytest = "^8"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.files == ("requirements.txt",) and found.not_read == said(LEFT_OUT_PIPFILE_UNREADABLE)


def test_a_pipfile_pin_that_disagrees_is_left_out_beside_requirements(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask==2.0.0\n")
    write(tmp_path, "Pipfile", '[packages]\nflask = "==3.0.0"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==2.0.0\n" and found.not_read == said(LEFT_OUT_PIPFILE_NOT_MERGED)


def test_a_pipfile_beside_a_hash_pinned_requirements_file_is_left_out(tmp_path: Path):
    write(tmp_path, "requirements.txt", "flask==3.0.0 --hash=sha256:" + "a" * 64 + "\n")
    write(tmp_path, "Pipfile", '[dev-packages]\npytest = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text.startswith("flask==3.0.0") and "pytest" not in found.text and found.not_read == said(LEFT_OUT_PIPFILE_NOT_MERGED)


def test_a_pyproject_with_only_tool_settings_does_not_stop_a_pipfile(tmp_path: Path):
    write(tmp_path, "pyproject.toml", "[tool.black]\nline-length = 100\n")
    write(tmp_path, "Pipfile", '[packages]\nflask = "==3.0.0"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\n" and found.files == ("Pipfile",)


def test_a_pyproject_list_and_a_pipfile_are_merged(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[project]\nname = "demo"\nversion = "1"\ndependencies = ["flask==3.0.0"]\n')
    write(tmp_path, "Pipfile", '[dev-packages]\npytest = "*"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==3.0.0\npytest\n" and found.files == ("Pipfile", "pyproject.toml")


def test_two_different_pins_across_a_pyproject_and_a_pipfile_leave_the_pipfile_out(tmp_path: Path):
    # the pyproject alone installed before this slice, so a Pipfile beside it that disagrees is left out and said, never a refusal
    write(tmp_path, "pyproject.toml", '[project]\nname = "demo"\nversion = "1"\ndependencies = ["flask==2.0.0"]\n')
    write(tmp_path, "Pipfile", '[packages]\nflask = "==3.0.0"\n')
    found = read_python(tmp_path, "")
    assert found.text == "flask==2.0.0\n" and found.files == ("pyproject.toml",) and found.not_read == said(LEFT_OUT_PIPFILE_NOT_MERGED)


def test_a_pyproject_problem_still_refuses_when_a_pipfile_is_fine(tmp_path: Path):
    write(tmp_path, "pyproject.toml", '[project]\nname = "demo"\nversion = "1"\ndependencies = ["-e ."]\n')
    write(tmp_path, "Pipfile", '[packages]\nflask = "==3.0.0"\n')
    assert refused(tmp_path).reasons == ("pyproject.toml [project] dependencies entry 1: an option is not allowed here (a requirement string has none).",)
