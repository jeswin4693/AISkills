"""Slice CP, helper 3: guards on the front-door documents (README, roadmap, ui, try-it-yourself, api, the frontend README, the developer guide).

The closing evaluation of 2026-12-21 found these documents behind the code. Each guard below reads the CODE (the routes the app registers, the button text in `frontend/src`, the
folders on disk, the sentences the code writes, the engine rules of the packages) and then asks whether the document says the same. A guard that only looked for a word in the
document would pass while the document is wrong, so none does.

Read-only: it opens files under the repository and builds an app on a temporary library; it starts no server and listens on no port.
"""

from __future__ import annotations

import importlib.metadata
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")  # text mode: a Windows checkout holds CRLF and a tool-written file holds LF, both read as "\n"


def _squeeze(text: str) -> str:
    return " ".join(text.replace("*", "").split())  # a sentence in a document may be wrapped over lines or written in bold


# ---- 1. docs/api.md names every route the app registers ----------------------------------------------------------------------------------------------------------------------------

_PLACEHOLDER = re.compile(r"\{[^}]*\}")


def _normal(path: str) -> str:
    return _PLACEHOLDER.sub("{}", path)  # the code calls a path part {sid} or {rid}, the document {id}: the NAME of a part is not part of the route


def _registered(app) -> set[tuple[str, str]]:
    """Every (method, path) the app answers, as FastAPI's own schema lists them (the schema is built from the registered routes, so a route cannot hide from it)."""
    return {(method.upper(), _normal(path)) for path, item in app.openapi()["paths"].items() for method in item}


def _named_in_api_md() -> set[tuple[str, str]]:
    return {(m, _normal(p)) for m, p in re.findall(r"`(GET|POST|PUT|PATCH|DELETE) (/api/[^`\s?]*)`", _read("docs", "api.md"))}


def test_every_route_the_app_registers_is_named_in_api_md_and_no_route_is_named_that_does_not_exist(tmp_path, monkeypatch):
    from skillforge.api import create_app
    from skillforge.api.hosted import Hosted
    from skillforge.library import Library

    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))  # the app never reads the real data folder here
    local = _registered(create_app(Library(tmp_path / "library")))
    hosted = _registered(create_app(Library(tmp_path / "library-hosted"), hosted=Hosted(token="x" * 40, google_client_id="abc")))
    assert local == hosted, f"the hosted app registers other routes than the local one: {sorted(local ^ hosted)}"  # one list covers both; a route that is only answered with a 403 is still in it
    assert len(local) >= 100, "the guard is no longer reading the routes"
    said = _named_in_api_md()
    assert not (local - said), f"docs/api.md does not name these routes the app registers: {sorted(local - said, key=lambda r: (r[1], r[0]))}"
    assert not (said - local), f"docs/api.md names routes the app does not register: {sorted(said - local)}"


# ---- 2. the roadmap is readable: no paragraph is a hundred thousand characters ----------------------------------------------------------------------------------------------

def test_the_roadmap_has_no_line_longer_than_a_paragraph_and_keeps_its_table_and_its_slices_in_order():
    text = _read("docs", "roadmap.md")
    longest = max(len(line) for line in text.splitlines())
    assert longest < 8000, f"docs/roadmap.md has a line of {longest:,} characters: one paragraph for each slice, with a blank line between"
    lines = text.splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith("| Slice | What | Status |"))
    end = next(i for i in range(first, len(lines)) if not lines[i].strip())  # the table runs to the first blank line (a row may go on over lines that start with no bar)
    table_ids = [line.split("|")[1].strip().split(".")[0] for line in lines[first + 2 : end] if line.startswith("|")]
    assert table_ids[:4] == ["A", "B", "C", "D1"] and "AZ" in table_ids and table_ids[-1] == "D2", f"the table of slices lost its rows or its order: {table_ids}"
    assert "\n## D2. Product: the status, slice by slice\n" in text, "the long status of row D2 has no section of its own"
    section = text.split("\n## D2. Product: the status, slice by slice\n")[1].split("\n## ")[0]
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", section) if p.strip()]
    starts = [re.match(r"\*{0,2}(Slice [A-Z]{2}\b|The audit|Next:|\*\*Next)", p) for p in paragraphs]
    assert len(paragraphs) >= 40 and all(starts), f"every paragraph of the D2 section tells one slice or the closing: {[p[:60] for p, s in zip(paragraphs, starts) if not s]}"
    for slice_id in ("BC", "BD", "BV", "BX", "CA", "CD", "CE", "CJ", "CK", "CM", "CO"):
        assert any(p.lstrip("*").startswith(f"Slice {slice_id}") for p in paragraphs), f"the D2 section has no paragraph that starts with slice {slice_id}"


# ---- 3. the README's layout names real folders, and every folder of the package ----------------------------------------------------------------------------------------------

def _layout_entries() -> list[tuple[str, str]]:
    """(path, kind) for each line of the tree in README's "Layout" section: a top-level line is `├── name`, a nested one `│   ├── name`; a name ending in `/` is a folder."""
    block = _read("README.md").split("\n## Layout\n")[1].split("```")[1]
    entries: list[tuple[str, str]] = []
    top = ""
    for line in block.splitlines()[1:]:  # the first line is the repository's own name
        found = re.match(r"^(│   )?[├└]── (\S+)", line)
        if not found:
            continue
        name = found.group(2)
        if found.group(1) is None:
            top = name if name.endswith("/") else ""
            entries.append((name, "dir" if name.endswith("/") else "file"))
        else:
            assert top, f"a nested line of the layout has no folder above it: {line!r}"
            entries.append((top + name, "dir" if name.endswith("/") else "file"))
    return entries


def test_the_readme_layout_names_only_things_that_exist_and_every_folder_of_the_package_and_the_repository():
    entries = _layout_entries()
    assert len(entries) >= 30, "the guard is not reading the tree"
    for path, kind in entries:
        target = ROOT / path.rstrip("/")
        assert target.is_dir() if kind == "dir" else target.is_file(), f"README.md's layout names {path}, which is not a {'folder' if kind == 'dir' else 'file'} of the repository"
    named = {path for path, _ in entries}
    package = ROOT / "backend" / "skillforge"
    missing = sorted(f"backend/skillforge/{p.name}/" for p in package.iterdir() if p.is_dir() and p.name != "__pycache__" and f"backend/skillforge/{p.name}/" not in named)
    assert not missing, f"README.md's layout does not name these folders of the package: {missing}"
    top_level = sorted(f"{p.name}/" for p in ROOT.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name != "graphify-out" and f"{p.name}/" not in named)
    assert not top_level, f"README.md's layout does not name these folders of the repository: {top_level}"
    assert "graphify-out/" in _read(".gitignore"), "graphify-out is left out of the layout only because it is made output that git ignores"


# ---- 4. the pages' own words: what a document quotes in bold is on the screen ------------------------------------------------------------------------------------------------

_SOURCE_SUFFIXES = (".ts", ".tsx")


def _frontend_words() -> str:
    """All the text of the pages' code (tests and the test folder left out), with the entities a page writes folded into the characters a person sees."""
    parts: list[str] = []
    for path in sorted((ROOT / "frontend" / "src").rglob("*")):
        if path.suffix in _SOURCE_SUFFIXES and ".test." not in path.name and "test" not in path.relative_to(ROOT / "frontend" / "src").parts[:1]:
            parts.append(path.read_text(encoding="utf-8"))
    text = "\n".join(parts)
    return text.replace("&apos;", "'").replace("&ldquo;", "\u201c").replace("&rdquo;", "\u201d").replace("&ndash;", "\u2013")


def _bold_names(text: str) -> list[str]:
    outside_code = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    return [m.strip() for m in re.findall(r"\*\*([^*\n]+?)\*\*", outside_code)]


@pytest.mark.parametrize("doc", ["ui.md", "try-it-yourself.md"])
def test_every_name_in_bold_in_the_page_guides_is_text_a_page_really_shows(doc):
    """In these two guides bold means "this is on the screen" (a button, a tab, a heading, a field, a page of the menu); emphasis is written some other way. The text is looked up in
    `frontend/src`, ending dots and ellipses left off the document's side (a page may write a longer line that begins with it)."""
    words = _frontend_words()
    names = _bold_names(_read("docs", doc))
    assert len(names) >= (60 if doc == "ui.md" else 20), f"docs/{doc} names fewer pages and buttons than it should: the guard is reading too little"
    missing = sorted({n for n in names if n.rstrip("\u2026. ") not in words})
    assert not missing, f"docs/{doc} puts these names in bold but no page's code holds them: {missing}"


def test_the_repository_page_button_is_called_what_the_page_calls_it_in_every_document():
    real = "Build this as a skill"
    assert f"\n            {real}\n" in _read("frontend", "src", "components", "repository", "IdeaCard.tsx"), "the idea card no longer holds the button text this guard names"
    wrong = re.compile(r"Build this skill")
    stale = [str(p.relative_to(ROOT)) for p in sorted([*(ROOT / "docs").rglob("*.md"), ROOT / "README.md", ROOT / "frontend" / "README.md"]) if wrong.search(p.read_text(encoding="utf-8"))]
    assert not stale, f"these documents call the button 'Build this skill': {stale}"
    for name in (("README.md",), ("docs", "ui.md"), ("docs", "repository-page.md")):
        assert real in _read(*name), f"{'/'.join(name)} does not name the button {real!r}"


def test_the_menu_of_the_pages_in_ui_md_is_the_menu_of_the_app():
    """Every page of the left-hand menu has its own row in the table of `docs/ui.md`, in the order of the menu."""
    shell = _read("frontend", "src", "components", "AppShell.tsx")
    nav = re.findall(r'\{ href: "(/[a-z/]*)", label: "([^"]+)"', shell)
    assert len(nav) == 11 and nav[0] == ("/", "Dashboard"), nav  # ten pages and the owner's People page of the hosted version
    ui = _read("docs", "ui.md")
    table = ui.split("\n## What is there\n")[1].split("\n## ")[0]
    rows = [line for line in table.splitlines() if line.startswith("| **")]
    for _href, label in nav:
        assert any(row.startswith(f"| **{label}**") for row in rows), f"docs/ui.md has no row for the page {label!r}"
    order = [next(i for i, row in enumerate(rows) if row.startswith(f"| **{label}**")) for _href, label in nav]
    assert order == sorted(order), "the rows of docs/ui.md are not in the order of the menu"
    for href, _label in nav[1:]:
        assert f"`{href}`" in table, f"docs/ui.md does not give the address {href}"
        assert (ROOT / "frontend" / "src" / "app" / href.strip("/") / "page.tsx").is_file(), f"the menu names {href}, which has no page"


def test_the_page_guides_and_the_frontend_readme_state_no_count_of_tests_that_is_wrong_with_the_next_test():
    """The old guides said "50 unit tests", "42 behaviours" and "about 958" backend tests: each was wrong months ago. The counts of the gates live in one place (the gate run's own table)."""
    counted = re.compile(r"\b\d[\d,]*\s+(?:unit tests|behaviours|backend tests|tests|browser steps)\b|\babout\s+\d{3,}\b", re.IGNORECASE)
    for name in (("docs", "ui.md"), ("docs", "try-it-yourself.md"), ("frontend", "README.md")):
        found = counted.findall(_read(*name))
        assert not found, f"{'/'.join(name)} states a count of tests ({found}); say what the checks cover and point at docs/run-every-gate.md"
    for name in (("docs", "ui.md"), ("frontend", "README.md")):
        assert "run-every-gate.md" in _read(*name), f"{'/'.join(name)} does not point at the one place that holds the gate numbers"


# ---- 5. what a new Windows computer needs, said from the code and the packages -----------------------------------------------------------------------------------------------

def _pinned_packages() -> list[tuple[str, str]]:
    pins = []
    for line in _read("backend", "requirements.txt").splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "-")):
            name, _, version = line.partition("==")
            pins.append((re.split(r"\[", name)[0], version))
    return pins


def test_the_readme_python_minimum_is_the_highest_minimum_the_pinned_packages_ask_for():
    """pyproject.toml names no Python version, so the lowest Python is what the pinned packages need. It is read from the packages' own metadata (when this machine holds the pinned versions)."""
    needs: dict[str, tuple[int, int]] = {}
    for name, version in _pinned_packages():
        dist = importlib.metadata.distribution(name)
        if dist.version != version:
            pytest.skip(f"{name} {dist.version} is installed, not the pinned {version}: the metadata of the pin is not here")
        found = re.search(r">=\s*(\d+)\.(\d+)", dist.metadata.get("Requires-Python") or "")
        if found:
            needs[name] = (int(found.group(1)), int(found.group(2)))
    lowest = max(needs.values())
    readme = _read("README.md")
    section = readme.split("### What a new Windows computer needs")[1].split("\n## ")[0]
    assert f"at least Python {lowest[0]}.{lowest[1]}" in section, f"README.md does not say the packages need at least Python {lowest[0]}.{lowest[1]}"
    assert "FROM python:3.13" in _read("Dockerfile") and "Python 3.13" in readme, "the version everything is tested on is 3.13 in the Dockerfile and in the README"
    assert "requires-python" not in _read("backend", "pyproject.toml"), "pyproject.toml now names a Python version: the README must say it, not the packages' metadata"


def test_the_readme_node_versions_are_the_engine_rules_of_the_lock_file():
    lock = json.loads(_read("frontend", "package-lock.json"))["packages"]
    next_engine = lock["node_modules/next"]["engines"]["node"]
    vitest_engine = lock["node_modules/vitest"]["engines"]["node"]
    assert next_engine == ">=20.9.0" and vitest_engine.startswith("^22.12.0"), f"the engine rules changed ({next_engine}, {vitest_engine}): update README.md"
    section = _read("README.md").split("### What a new Windows computer needs")[1].split("\n## ")[0]
    assert "20.9" in section and "22.12" in section, "README.md must say Next.js needs Node 20.9 and the unit tests need 22.12"
    # Every statement, not just one mention of the number (a README that says 22.12 in one place and 22.14 in another passed the check above):
    vitest_minimum = vitest_engine.split("||")[0].strip().lstrip("^").rsplit(".", 1)[0]  # "^22.12.0 || ..." -> "22.12"
    next_minimum = next_engine.lstrip(">=").rsplit(".", 1)[0]  # ">=20.9.0" -> "20.9"
    assert f"**Node {vitest_minimum} or newer.**" in section and f"the unit tests (vitest) need {vitest_minimum}" in section and f"needs at least {next_minimum};" in section
    short = vitest_engine
    for _ in range(2):  # "^22.12.0 || ^24.0.0 || >=26.0.0" as a person writes it: "^22.12 || ^24 || >=26"
        short = re.sub(r"\.0(?=\s|$)", "", short)
    assert f"`{short}`" in section, "README.md must give the engine rule of vitest from the lock file, so a person on Node 23 or 25 is told"
    assert "FROM node:22" in _read("Dockerfile")


def test_the_readme_says_what_each_missing_tool_does_to_the_app_in_the_words_the_code_uses():
    section = _read("README.md").split("### What a new Windows computer needs")[1].split("\n## ")[0]
    squeezed = _squeeze(section)
    sentences = {  # the code file that writes the sentence, and the sentence
        ("conductor", "gitrun.py"): "git was not found on this computer.",
        ("conductor", "checks.py"): "git was not found on this computer, so the patch could not be tried.",
        ("graph", "query.py"): "No git history, so files that change together are unknown.",
        ("builder", "check_request.py"): "This server has no sandbox to check a change in.",
    }
    for (folder, file), sentence in sentences.items():
        assert sentence in _read("backend", "skillforge", folder, file), f"{folder}/{file} no longer says: {sentence}"
        assert sentence in squeezed, f"README.md does not quote the sentence of {folder}/{file}: {sentence}"
    cli = _read("backend", "skillforge", "cli.py")
    assert '("AVAILABLE: " if s.available else "UNAVAILABLE: ")' in cli and "UNAVAILABLE:" in squeezed and "sandbox-status" in squeezed, "README.md does not say what `sandbox-status` prints when there is none"
    # the graph really does not need git to read a folder: it falls back to walking it
    files = _read("backend", "skillforge", "graph", "files.py")
    assert "_walk_files" in files and "_git_files" in files and "except GIT_FAILURES:" in files and "return None" in files.split("def _git_files")[1].split("def ")[0]


def test_the_readme_gives_the_one_fix_for_a_refused_script_and_names_every_script():
    readme = _read("README.md")
    section = readme.split("### What a new Windows computer needs")[1].split("\n## ")[0]
    assert "running scripts is disabled on this system" in section, "README.md does not show the message PowerShell prints when it refuses a script"
    assert "powershell -ExecutionPolicy Bypass -File" in section, "README.md does not give the one-run fix"
    for script in ("frontend-node-modules.ps1", "linux-tests.ps1", "make-try-samples.ps1"):
        assert (ROOT / "scripts" / script).is_file() and script in section, f"README.md's list of scripts the policy can refuse lacks {script}"
    assert sorted(p.name for p in (ROOT / "scripts").glob("*.ps1")) == ["frontend-node-modules.ps1", "linux-tests.ps1", "make-try-samples.ps1"], "a new .ps1 script exists: name it in README.md"


def test_the_readme_ports_and_the_start_commands_are_the_ones_the_code_uses():
    cli = _read("backend", "skillforge", "cli.py")
    scripts = json.loads(_read("frontend", "package.json"))["scripts"]
    assert 'sv.add_argument("--port", type=int, default=8000)' in cli and "--port 3000" in scripts["dev"] and "--hostname 127.0.0.1" in scripts["dev"]
    section = _read("README.md").split("### What a new Windows computer needs")[1].split("\n## ")[0] + _read("README.md").split("### Update to a newer version")[0]
    for needle in ("8000", "3000", "--port", "SKILLFORGE_UI_ORIGINS", "no start script"):
        assert needle in section, f"README.md's quick start does not mention {needle}"
    # Every port the README names is one of the two the code uses (a README that gave 8000 in one place and 8001 in another passed the needles above):
    named = {number for found in re.findall(r"(?:127\.0\.0\.1|localhost):(\d+)|[Pp]ort (\d{4})\b|--port (\d+)", _read("README.md")) for number in found if number}
    assert named == {"8000", "3000"}, f"README.md names ports other than the two the code uses: {sorted(named)}"
    assert not [p for p in (ROOT / "scripts").iterdir() if p.name.startswith(("start", "run", "serve"))], "a start script exists now: README.md says there is none"
    assert "Ctrl+C stops it" in cli, "serve no longer says how to stop it"


def test_the_readme_update_steps_name_the_commands_and_the_database_upgrade_is_what_the_code_does():
    readme = _read("README.md")
    assert "\n### Update to a newer version\n" in readme
    update = readme.split("\n### Update to a newer version\n")[1].split("\n## ")[0].split("\n### ")[0]
    for needle in ("git pull", "uv pip install --python C:\\dev\\venvs\\aiskills\\Scripts\\python.exe -r backend\\requirements-dev.txt", "npm install", "frontend-node-modules.ps1", "%LOCALAPPDATA%\\skillforge", "docs/database.md#back-up-restore-move"):
        assert needle in update, f"the update steps of README.md lack {needle}"
    assert "upgrades itself" in update and "when `serve` starts" in update and "back up the data folder first" in update.lower()
    # the database is upgraded when `serve` opens it, and a busy port is refused BEFORE that
    cli = _read("backend", "skillforge", "cli.py").split("def _run_serve")[1].split("def _render_models")[0]
    assert "Builder.default(" in cli and cli.index("_check_port_free(") < cli.index("Builder.default("), "serve no longer checks the port before it opens the database"
    assert "db.migrate()" in _read("backend", "skillforge", "builder", "service.py").split("def default")[1].split("builder = cls(")[0], "Builder.default no longer migrates the database"


# ---- 6. which things can be deleted ------------------------------------------------------------------------------------------------------------------------------------------

def test_only_these_things_have_a_delete_route_and_the_readme_does_not_say_a_testing_lab_run_a_scan_or_a_suggestion_run_can_be_deleted(tmp_path, monkeypatch):
    from skillforge.api import create_app
    from skillforge.library import Library

    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    deletes = sorted(path for method, path in _registered(create_app(Library(tmp_path / "library"))) if method == "DELETE")
    assert deletes == ["/api/builds/{}", "/api/library/{}", "/api/me/model", "/api/plans/{}", "/api/task-runs/{}", "/api/task-runs/{}/checks/{}"], deletes
    api_doc = _read("docs", "api.md")
    for path in ("/api/builds/{id}", "/api/library/{name}", "/api/me/model", "/api/plans/{id}", "/api/task-runs/{id}", "/api/task-runs/{id}/checks/{id}"):
        assert re.search(rf"`DELETE {re.escape(path).replace(r'\{id\}', r'\{[a-z]+\}')}", api_doc), f"docs/api.md does not name DELETE {path}"
    readme = _squeeze(_read("README.md"))
    assert "Testing Lab runs, behaviour scans and suggestion runs have no Delete" in readme, "README.md does not say which runs cannot be deleted one by one"
    assert "versions stay until you delete them" not in readme, "README.md still says a library version can be deleted (only a whole entry can)"
    for routes in ("evals.py", "scans.py", "repos.py"):
        assert "@r.delete" not in _read("backend", "skillforge", "api", routes), f"{routes} now has a delete route: README.md says the runs it holds cannot be deleted"


# ---- 7. the developer guide ---------------------------------------------------------------------------------------------------------------------------------------------------

_GUIDE = ("docs", "developer-guide.md")
_SUFFIXES = (".py", ".md", ".ts", ".tsx", ".ps1", ".toml", ".txt", ".json", ".mjs", ".yml")


def _resolves(token: str) -> bool:
    bases = [ROOT, ROOT / "docs", ROOT / "backend", ROOT / "backend" / "skillforge", ROOT / "frontend", ROOT / "frontend" / "src"]
    return any((base / token.rstrip("/")).exists() for base in bases)


def test_every_path_the_developer_guide_names_exists():
    guide = _read(*_GUIDE)
    tokens = set(re.findall(r"`([\w./-]+)`", guide))
    paths = sorted(t for t in tokens if ("/" in t or t.endswith(_SUFFIXES)) and not t.startswith(("-", "~", "http")) and not t.startswith(".claude"))
    assert len(paths) >= 40, "the guide names too few paths for the guard to mean anything"
    missing = [t for t in paths if not _resolves(t)]
    assert not missing, f"docs/developer-guide.md names paths that do not exist: {missing}"
    links = re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", guide)
    broken = [link for link in links if not link.startswith("http") and not (ROOT / "docs" / link).resolve().exists()]
    assert not broken, f"docs/developer-guide.md has links that lead nowhere: {broken}"


def test_the_developer_guide_names_every_folder_of_the_package_the_gates_and_the_four_places_to_extend():
    guide = _read(*_GUIDE)
    for folder in sorted(p.name for p in (ROOT / "backend" / "skillforge").iterdir() if p.is_dir() and p.name != "__pycache__"):
        assert f"`{folder}/`" in guide, f"docs/developer-guide.md does not describe backend/skillforge/{folder}/"
    gates = _read("scripts", "gates.py")
    for flag in ("--quick", "--live", "--only", "--fail-fast"):
        assert f'"{flag}"' in gates and flag in guide, f"docs/developer-guide.md does not explain the gate option {flag}"
    commands = ("python -m pytest -n 6", 'python -m pytest -n 6 -m "not real_git"', "python scripts\\gates.py", "npm run typecheck", "npm test", "npm run e2e")
    for command in commands:
        assert command in guide, f"docs/developer-guide.md does not show: {command}"
    assert "-n" not in _read("backend", "pyproject.toml").split("addopts")[1].split("\n")[0], "-n is in addopts: the guide says it is typed, never configured"
    # provider: a row of SUPPORTED, or a new adapter wired into build_provider
    factory = _read("backend", "skillforge", "providers", "factory.py")
    assert "SUPPORTED = {" in factory and "SUPPORTED" in guide and "build_provider" in guide and "key_variables" in guide
    assert "key_variables()" in _read("backend", "skillforge", "settings", "catalogue.py"), "the Settings page no longer learns a new provider's key from key_variables"
    # language: the three tables the guide names
    languages = _read("backend", "skillforge", "graph", "languages.py")
    for table in ("EXTENSIONS", "STANDARD_LANGS"):
        assert f"{table}" in languages and table in guide
    assert "SPECS: dict[str, Spec]" in _read("backend", "skillforge", "graph", "extract_generic.py") and "SPECS" in guide
    # skill kind: the registry and the four things a kind must write
    kinds = _read("backend", "skillforge", "kinds", "__init__.py")
    assert "KINDS: dict[str, Kind]" in kinds and "KINDS" in guide
    base = _read("backend", "skillforge", "kinds", "base.py")
    for method in ("name_of", "personal_dir", "understand", "build"):
        assert f"def {method}(" in base and f"`{method}`" in guide, f"the guide does not name the method {method} a kind writes"


def test_the_developer_guide_lists_what_the_data_folder_holds_and_only_names_that_the_code_makes():
    from test_docs_facts import _names_the_code_makes_in_the_data_folder

    guide = _read(*_GUIDE)
    section = guide.split("\n## The data folder\n")[1].split("\n## ")[0]
    real = _names_the_code_makes_in_the_data_folder()
    listed = set(re.findall(r"^\| `([^`|]+)` \|", section, re.MULTILINE))
    assert listed, "the guide's data folder section has no table of names"
    copies = {"skillforge.db.before-<revision>-<UTC time>.bak"}  # a pattern, not a name: the code writes `<file>.before-<old version>-<time>.bak` (db/database.py)
    assert not (listed - real - copies), f"the guide names things the code does not make in the data folder: {sorted(listed - real - copies)}"
    database_source = _read("backend", "skillforge", "db", "database.py")
    assert copies <= listed and '.before-' in database_source and '.bak"' in database_source, "the guide's row for the copy before an upgrade no longer matches the code's file name"
    assert {"skillforge.db", "library", "builds", "graphs"} <= listed
    assert "%LOCALAPPDATA%\\skillforge" in section and "SKILLFORGE_DATA_DIR" in section and "docs/database.md#back-up-restore-move" in section


def test_the_developer_guide_is_linked_from_the_readme_and_keeps_to_its_size():
    assert "docs/developer-guide.md" in _read("README.md"), "README.md does not link the developer guide"
    lines = _read(*_GUIDE).splitlines()
    assert 100 <= len(lines) <= 200, f"the developer guide has {len(lines)} lines: about a hundred to a hundred and fifty, a page that is read"
    rules = _read(*_GUIDE).split("\n## The rules, in plain words\n")[1].split("\n## ")[0]
    claude = _read("CLAUDE.md")
    for anchor in ("conductor/gitrun.py", "graph/gitenv.py", "evaluate/grade.py", "skillforge.sandbox", "isolate_git", "MockProvider", "ModelAccess.provider_for", "service_from_env"):
        assert anchor in claude, f"CLAUDE.md no longer holds {anchor}: the guide's rule that names it is out of date"
        assert anchor in rules or anchor.split(".")[-1] in rules, f"the guide's rules do not name {anchor}"


def test_the_roadmap_points_at_a_section_that_exists_and_not_at_a_column_or_the_end_of_a_row():
    """Three sentences once said "see the next column" and "see the end of this row", which a reader cannot follow in a table row of 1,800 characters."""
    text = _read("docs", "roadmap.md")
    assert "next column" not in text and "end of this row" not in text
    assert "\n## D2. Product: the status, slice by slice\n" in text and "\n**Slice CJ (" in text
    assert text.count('details in the section "D2. Product: the status, slice by slice" below') == 1
    assert text.count("(see the paragraph of slice CJ in this section)") == 1


def test_the_readme_update_step_says_the_upgrade_saves_a_copy_first_and_not_that_there_is_no_way_back():
    from skillforge.db.database import BACKUPS_KEPT, RESTORE_HEADING

    readme = _read("README.md")
    assert "no way back" not in readme
    update = readme.split("\n### Update to a newer version\n")[1].split("\n## ")[0]
    assert "skillforge.db.before-<old version>-<time>.bak" in update and f"keeps the newest {BACKUPS_KEPT}" in update
    assert "docs/database.md#" + RESTORE_HEADING.lower().replace(" ", "-") in update
    assert RESTORE_HEADING in _read("docs", "database.md")


def test_the_developer_guide_says_what_live_runs_how_a_language_is_added_and_what_the_data_folder_holds():
    from skillforge import serverlock
    from skillforge.graph import extract_generic, languages

    guide = _read("docs", "developer-guide.md")
    # `--live` runs the opt-in test files; none of them reaches a model or a key
    assert "no model and no key" in guide and "ask a real model" not in guide
    for path in sorted((ROOT / "backend" / "tests").glob("test_*_live.py")):
        assert not re.search(r"skillforge\.(?:ai|providers)|provider_from_env|service_from_env", path.read_text(encoding="utf-8")), f"{path.name} reaches a model: the developer guide says `--live` uses none"
    # a language is `basic` with its file endings alone; `standard` needs a spec, and every name in STANDARD_LANGS has one
    assert languages.level_of("zig") == "basic" and set(languages.STANDARD_LANGS) == set(extract_generic.SPECS)
    assert "That alone gives the honest level `basic`" in guide and "and only then its name to `STANDARD_LANGS`" in guide
    assert "its grammar name to `STANDARD_LANGS`" not in guide
    # the data folder table names the lock and the copy before an upgrade
    assert f"| `{serverlock.LOCK_NAME}` |" in guide and "| `skillforge.db.before-<revision>-<UTC time>.bak` |" in guide


def test_the_lock_is_said_to_cover_the_data_folder_and_not_a_database_somewhere_else():
    text = " ".join(_read("docs", "database.md").split())
    assert "The lock is on the data folder, not on the database: if `SKILLFORGE_DATABASE_URL` puts the database somewhere else" in text
    assert "not on the database" in " ".join(_read("backend", "skillforge", "serverlock.py").split())


def test_the_graph_reads_a_folder_by_walking_it_when_git_cannot_be_started(tmp_path, monkeypatch):
    """The README says the graph works without git. The guard above reads the source; this one RUNS it: git is not there, and the folder's files are still found."""
    from skillforge.graph import files

    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.ts").write_text("export const x = 1;\n", encoding="utf-8")

    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(files, "run_git", no_git)
    assert sorted(files.discover(tmp_path)) == ["b.ts", "pkg/a.py"]


def test_one_failed_read_of_the_grammar_list_is_remembered_by_the_process_and_the_languages_doc_says_so(monkeypatch):
    """The reason printed after a network hiccup is untrue ("has no grammar named"), and it stays until the process restarts. Said in docs/languages.md; if the code stops remembering, this test fails and the doc must change."""
    from skillforge.graph import languages

    reads: list[int] = []

    class Pack:
        def manifest_languages(self):
            reads.append(1)
            if len(reads) == 1:
                raise OSError("the network is down")
            return ["go", "java"]

        def downloaded_languages(self):
            return ["go"]

        def get_parser(self, name):
            return object()

    monkeypatch.delenv("SKILLFORGE_OFFLINE", raising=False)
    monkeypatch.setattr(languages, "_failures", {})
    monkeypatch.setattr(languages, "_parsers", {})
    monkeypatch.setattr(languages, "_pack", lambda: Pack())
    languages._manifest.cache_clear()
    try:
        assert languages.get_parser("go") == (None, "the grammar pack has no grammar named 'go'")
        languages._failures.clear()  # even with each language's own memory cleared, the LIST of grammars is remembered
        assert languages.get_parser("go") == (None, "the grammar pack has no grammar named 'go'") and len(reads) == 1
    finally:
        languages._manifest.cache_clear()
    guide = _read("docs", "languages.md")
    assert "One failed read is remembered for the life of the process" in guide and "has no grammar named" in guide and "restarted" in guide
