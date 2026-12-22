"""Slice CA: guards on the docs, for the kinds of staleness the audit of 2026-12-14 found most (read-only: they open files under the repository and nothing else).

* `docs/database.md` described 5 of the 12 tables and said "Two migrations exist now" when there were 18. A new table with no paragraph in it now fails a test.
* `docs/database.md` named the migrations that rebuild a table from their comments, not their code: the sentence is now compared with the migrations read as syntax.
* `docs/trace-page.md` held a half-filled template (`{N['be_win']}`), printed as it was. No document may hold one.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = sorted([*(ROOT / "docs").rglob("*.md"), ROOT / "README.md", ROOT / "frontend" / "README.md"])  # every document, the specs and plans too

# A number a script was to fill in, in the shapes it was written in: {N['x']}, {N["x"]}, {N['a-b']}, {N['x']:,}. Plain braces in code samples and JSON do not match it.
PLACEHOLDER = re.compile(r"\{[A-Za-z_]\w*\[(['\"])[^'\"\]]+\1\][^{}\n]*\}")
CODE_SPAN = re.compile(r"`[^`\n]*`")  # a placeholder QUOTED in backticks (the audit and these records talk about it) is not an unfilled one


def unfilled(text: str) -> list[str]:
    return [m.group(0) for m in PLACEHOLDER.finditer(CODE_SPAN.sub("", text))]


def test_every_table_has_its_own_paragraph_in_database_md():
    """A paragraph starts with the table's name in backticks (a name mentioned inside another table's paragraph is not a description of it); `users` and `user_models` share one."""
    from skillforge.db import models, user_models, users  # noqa: F401  (importing them puts their tables on the one metadata)
    from skillforge.db.models import Base

    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    missing = sorted(name for name in Base.metadata.tables if not re.search(rf"^`(?:\w+` and `)?{re.escape(name)}`", text, re.MULTILINE))
    assert not missing, f"docs/database.md has no paragraph for these tables: {missing}"
    assert len(Base.metadata.tables) >= 12  # the guard is looking at the real tables, not at an empty metadata


def test_database_md_names_exactly_the_migrations_that_rebuild_a_table():
    """"only `0003` and `0004` use `batch_alter_table`" is a claim about the code, and the review of slice CA found it wrong once: it named 0006, whose comments only MENTION the call.
    The migrations are read as syntax (a call, not a word), so a comment cannot make it true or false."""
    import ast

    versions = ROOT / "backend" / "skillforge" / "db" / "migrations" / "versions"
    assert versions.is_dir()
    real = sorted(
        path.name[:4]
        for path in versions.glob("*.py")
        if any(isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "batch_alter_table" for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
    )
    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    said = re.search(r"only ((?:`\d{4}`(?:, | and )?)+) use `batch_alter_table`", text)
    assert said, "database.md no longer has the sentence that names the migrations that use batch_alter_table"
    assert sorted(re.findall(r"\d{4}", said.group(1))) == real


def test_database_md_states_no_number_of_migrations():
    """A count of migrations is wrong with the next migration; the folder is the list."""
    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    assert not re.search(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|\d+) migrations? (exist|exists|are|is|so far|now)\b", text, re.IGNORECASE)


def test_the_placeholder_shape_matches_every_way_it_was_written_and_nothing_else():
    for text in ["{N['be_win']}", '{N["be_win"]}', "{N['a-b']}", "{N['be_win']:,}", "backend {N['be_win']} passed / {N['web']} skipped"]:
        assert unfilled(text), text
    for text in ['{"a": 1}', "{x}", "{items[0]}", "f(x)[0]", "`{N['be_win']}` is quoted, not unfilled"]:
        assert not unfilled(text), text


def test_no_document_holds_an_unfilled_template_placeholder():
    found = {}
    for path in DOCS:  # each file is read once: this folder is synced by OneDrive and a read costs about 30 ms
        hits = unfilled(path.read_text(encoding="utf-8"))
        if hits:
            found[str(path.relative_to(ROOT))] = hits[:3]
    assert not found, f"unfilled placeholders: {found}"
    assert len(DOCS) > 150  # the guard is reading the docs folder and its sub-folders, not a short glob


def test_the_fifth_walk_gate_numbers_are_filled_in_all_three_places_and_no_interim_sentence_is_left():
    # The README line, the roadmap row and the walk record each said "the numbers are added in the next commit" while the
    # one full run was going. The measured numbers are the tool's own printout (`ALL GATES passed on commit 2ab1cfe`).
    files = [ROOT / "README.md", ROOT / "docs" / "roadmap.md", ROOT / "docs" / "superpowers" / "plans" / "2026-12-21-fifth-walk.md"]
    interim = ["was still running when this was pushed", "numbers are added in the next commit", "Not measured yet when this record"]
    measured = ["10,433 passed and 51 skipped", "10,354 passed and 130 skipped", "63 passed", "230 of 230", "1,243"]
    for path in files:
        text = path.read_text(encoding="utf-8")
        name = path.name
        assert not [s for s in interim if s in text], f"{name} still holds an interim sentence"
        assert not [s for s in measured if s not in text], f"{name} lacks a measured number: {[s for s in measured if s not in text]}"


def test_the_stop_a_job_doc_names_the_routes_and_the_server_sentences():
    """Slice CK (docs/stop-a-job.md): the doc names the three stop routes the API really declares and the three sentences the server writes, WORD FOR WORD. The sentences are read from the code, so
    changing one there without the doc fails here; the roadmap must link to the doc."""
    from skillforge.builder.job_stops import STOPPED_BUILD, STOPPED_RUN, STOPPED_SCAN

    doc = (ROOT / "docs" / "stop-a-job.md").read_text(encoding="utf-8")
    declared = {  # the route as the doc writes it -> the file that declares it and the decorator it uses
        "/api/builds/{id}/stop": ("builds.py", '@r.post("/builds/{sid}/stop")'),
        "/api/suggestions/{id}/stop": ("repos.py", '@r.post("/suggestions/{rid}/stop")'),
        "/api/scans/{id}/stop": ("scans.py", '@r.post("/scans/{rid}/stop")'),
    }
    for route, (file, decorator) in declared.items():
        assert route in doc, f"docs/stop-a-job.md does not name {route}"
        source = (ROOT / "backend" / "skillforge" / "api" / file).read_text(encoding="utf-8")
        assert decorator in source, f"{file} no longer declares {decorator}: the doc names a route that is gone"
    for name, sentence in (("STOPPED_BUILD", STOPPED_BUILD), ("STOPPED_RUN", STOPPED_RUN), ("STOPPED_SCAN", STOPPED_SCAN)):
        assert name in doc, f"docs/stop-a-job.md does not name {name}"
        assert sentence in doc, f"docs/stop-a-job.md does not hold the sentence of {name} word for word"
    assert "stop-a-job.md" in (ROOT / "docs" / "roadmap.md").read_text(encoding="utf-8"), "docs/roadmap.md does not link to docs/stop-a-job.md"


def test_the_web_falls_back_to_the_same_three_sentences_the_server_writes():
    """The page shows the server's own words first and these when they are missing (frontend/src/lib/stopJob.ts): the two copies must not drift apart."""
    from skillforge.builder.job_stops import STOPPED_BUILD, STOPPED_RUN, STOPPED_SCAN

    web = (ROOT / "frontend" / "src" / "lib" / "stopJob.ts").read_text(encoding="utf-8")
    for sentence in (STOPPED_BUILD, STOPPED_RUN, STOPPED_SCAN):
        assert f'"{sentence}"' in web, f"frontend/src/lib/stopJob.ts has no copy of: {sentence}"


def _limit_in_doc(doc: str, label: str) -> int:
    """The number in the first cell after `label` in a row of the limits table (`| One entry | 500 characters | ...`)."""
    row = re.search(rf"^\| {re.escape(label)} \| ([\d,]+)", doc, re.MULTILINE)
    assert row, f"docs/edit-requirement.md has no row for: {label}"
    return int(row.group(1).replace(",", ""))


def test_the_edit_requirement_doc_names_the_route_the_limits_and_the_sentences_the_code_has():
    """Slice CM (docs/edit-requirement.md): the route the API really declares, every limit as a number the code holds, the per-item refusal sentences of `CHANGE_RULES` and the server's own sentences, WORD FOR WORD.
    The numbers and sentences are read from the code, so changing one there without the doc fails here; the other pages that talk about it must link to the doc and no longer say the Builder cannot edit."""
    from skillforge.api import builds as api
    from skillforge.build import requirements as req
    from skillforge.builder import service

    doc = (ROOT / "docs" / "edit-requirement.md").read_text(encoding="utf-8")
    assert "/api/builds/{id}/requirement" in doc
    assert '@r.post("/builds/{sid}/requirement")' in (ROOT / "backend" / "skillforge" / "api" / "builds.py").read_text(encoding="utf-8"), "builds.py no longer declares the route the doc names"
    for label, value in (
        ("Text sent in one change", api.MAX_CHANGE),
        ("Entries in a list item", req.MAX_ENTRIES),
        ("One entry", req.MAX_ENTRY),
        ("The goal or the failure behavior", req.MAX_SINGLE),
        ("Changes in one session", service.MAX_CHANGES),
    ):
        assert _limit_in_doc(doc, label) == value, f"docs/edit-requirement.md states a different limit than the code for: {label}"
    for slot, rule in req.CHANGE_RULES.items():
        assert rule in doc, f"docs/edit-requirement.md does not hold the refusal sentence of {slot} word for word"
    for word in req.NONE_WORDS:  # the words a plain "none" can be written with (the review of slice CM found three of seven missing from the doc)
        assert f"`{word}`" in doc, f"docs/edit-requirement.md does not name the none-word {word!r}"
    get_row = next(line for line in (ROOT / "docs" / "api.md").read_text(encoding="utf-8").splitlines() if line.startswith("| `GET /api/builds/{id}` |"))
    assert "`edited`" in get_row, "the GET row of a session in docs/api.md does not list `edited` among its fields"  # the POST row says it too, so the row itself is read
    service_source = (ROOT / "backend" / "skillforge" / "builder" / "service.py").read_text(encoding="utf-8")
    for in_code, in_doc in (  # what service.py writes (the last one is a template: the number comes from MAX_CHANGES) and what the doc must hold
        ("There is no requirement waiting for approval in this session, so there is nothing to change.",) * 2,
        ("This session just moved on. Reload it.",) * 2,
        ("You have changed this requirement {MAX_CHANGES} times already. Approve it, or start over.", f"You have changed this requirement {service.MAX_CHANGES} times already. Approve it, or start over."),
    ):
        assert in_code in service_source, f"service.py no longer says: {in_code}"  # read from the code too, so a doc cannot drift from a sentence nobody writes any more
        assert in_doc in doc, f"docs/edit-requirement.md does not hold the sentence word for word: {in_doc}"
    web = (ROOT / "frontend" / "src" / "components" / "builder" / "RequirementCard.tsx").read_text(encoding="utf-8")
    assert "Save or cancel your change before you approve." in web and "Save or cancel your change before you approve." in doc
    # slice CN: the page's limit is the server's limit, and the sentence the page says over it is the one the doc quotes (the page builds it from CHANGE_MAX)
    builder_ts = (ROOT / "frontend" / "src" / "lib" / "builder.ts").read_text(encoding="utf-8")
    limit_in_web = re.search(r"export const CHANGE_MAX = ([\d_]+)", builder_ts)
    assert limit_in_web and int(limit_in_web.group(1).replace("_", "")) == api.MAX_CHANGE, "the page's CHANGE_MAX is not the server's MAX_CHANGE"
    over = f"This text has {api.MAX_CHANGE + 1:,} characters; the limit is {api.MAX_CHANGE:,}."
    assert over in doc, "docs/edit-requirement.md does not quote the sentence the page says over the limit"
    assert "This text has" in web and "the limit is" in web, "RequirementCard.tsx no longer says the over-the-limit sentence the doc quotes"
    assert "lone surrogate" in doc and "Escape" in doc and "whitespace-pre-line" not in doc  # the keyboard and the lone surrogate are in the doc; a CSS class is not a thing a person reads
    # review of slice CN, three sentences of the doc were not true:
    # 1. the box itself stops a paste at the limit (maxLength), so the over-the-limit line is for a text already in the box, never for "a paste"
    assert "maxLength={CHANGE_MAX}" in web, "the box no longer stops typing at the limit, so the doc's sentence about a paste is no longer true"
    assert "or a paste" not in doc and "a paste is cut at 5,000 characters" in doc, "docs/edit-requirement.md must say a paste is cut at the limit, not that it can show the over-the-limit line"
    # 2. the page reloads on ANY 409 (it never reads the sentence) and keeps the box only when the reloaded session still awaits approval; the doc says so with the sentence the server gives in that case
    assert "The saved requirement cannot be read, so it cannot be changed." in service_source and "The saved requirement cannot be read, so it cannot be changed." in doc
    assert "if the server says *This session just moved on. Reload it.*" not in doc, "the page reloads on any 409, not only on one sentence"
    assert "keeps the box open" in doc and "still waiting for approval" in doc, "the doc does not say the box stays when the reloaded session is still awaiting approval"
    # the roadmap and README say "the list of what is left is in edit-requirement.md": slice CO fixed five items of slice CN's list, so the page must hold only what is really left (and no longer list the fixed ones);
    # the page must name every test file of slices CN and CO (that exist)
    for left in ("do not use the same words", "made only of punctuation (`...`) is still kept", "not tested for \"none\" by the checklist", "Escape is ignored while a save is on its way"):
        assert left in doc, f"docs/edit-requirement.md does not list a thing the roadmap says is listed there: {left}"
    for fixed in ("A goal or a criterion made only of punctuation", "does not say that none is not an answer", "does not say that the text you typed was dropped", "The other three bodies refuse it", "Two older lists of"):
        assert fixed not in doc, f"docs/edit-requirement.md still lists as left a thing slice CO fixed: {fixed}"
    for test_file in ("test_requirement_none.py", "test_surrogate_bodies.py", "test_cited_place_surrogate.py", "test_none_everywhere.py", "test_words_not_punctuation.py"):
        assert (ROOT / "backend" / "tests" / test_file).is_file() and f"tests/{test_file}" in doc, f"docs/edit-requirement.md does not name tests/{test_file}"
    # slice CO: the notice of a change that was too late. The sentence is the one the page says, the page keeps it (the card hands it over with `onLost`), and the doc names the component and the Dismiss button
    notice_source = (ROOT / "frontend" / "src" / "components" / "builder" / "LostChangeNotice.tsx").read_text(encoding="utf-8")
    page_source = (ROOT / "frontend" / "src" / "app" / "builder" / "[id]" / "page.tsx").read_text(encoding="utf-8")
    assert "Your change was not saved" in notice_source and "Your change was not saved" in doc, "the notice's title is not the sentence the doc quotes"
    assert "onLost" in web and "onLost" in page_source and "LostChangeNotice" in page_source, "the card no longer hands a lost change to the page"
    assert "LostChangeNotice.tsx" in doc and "**Dismiss**" in doc, "docs/edit-requirement.md does not name the notice component and its Dismiss button"
    assert "the text typed in the box is not kept" not in doc, "docs/edit-requirement.md still says a 409 drops the typed text without a word"
    # the "none" words are one list: the build page names each of them too (slices CN and CO)
    build_doc = (ROOT / "docs" / "build.md").read_text(encoding="utf-8")
    for word in req.NONE_WORDS:
        assert f"`{word}`" in build_doc, f"docs/build.md does not name the none-word {word!r}"
    # 3. for the outputs and the acceptance criteria the checklist's none test IS the one the change uses now (slice CN), so the doc may not call it narrower
    assert "is narrower" not in doc, "docs/edit-requirement.md still says the checklist's none test is narrower"
    assert "the goal and the failure behavior" in doc.split("A plain \"none\"")[1].split("3. **The text is its own evidence.**")[0], "docs/edit-requirement.md does not say which two items the checklist leaves to this check"
    for page in ("api.md", "ui.md", "roadmap.md", "build.md"):
        assert "edit-requirement.md" in (ROOT / "docs" / page).read_text(encoding="utf-8"), f"docs/{page} does not link to docs/edit-requirement.md"
    assert "The Builder cannot edit a requirement" not in (ROOT / "docs" / "ui.md").read_text(encoding="utf-8"), "docs/ui.md still says the Builder cannot edit a requirement"


def test_slice_co_claims_about_none_words_the_notice_the_keys_and_the_numbering_are_true_of_the_code():
    """Review of slice CO: the guards above only proved that words EXIST in the docs. These read the code for the claims that could go false without a word changing:
    the web's list of none words is the server's (the result page numbers criteria by it), the closing marks the doc names are the ones `is_none_word` strips, the two older lists really use
    `is_none_word`, the 409 notice is handed over only AFTER the 'still waiting for approval' exit, the keys and the focus rule are the ones the doc describes, and the notice's lifetime
    is the one the page and the docs both say (it is page state: a reload removes it)."""
    from skillforge.build import requirements as req

    src = lambda *parts: (ROOT.joinpath(*parts)).read_text(encoding="utf-8")  # noqa: E731
    doc = src("docs", "edit-requirement.md")
    build_doc = src("docs", "build.md")
    ui_doc = src("docs", "ui.md")
    api_doc = src("docs", "api.md")
    requirements_source = src("backend", "skillforge", "build", "requirements.py")
    api_source = src("backend", "skillforge", "api", "builds.py")
    card = src("frontend", "src", "components", "builder", "RequirementCard.tsx")
    notice = src("frontend", "src", "components", "builder", "LostChangeNotice.tsx")
    page = src("frontend", "src", "app", "builder", "[id]", "page.tsx")
    builder_ts = src("frontend", "src", "lib", "builder.ts")

    # 1. the page's none words are the server's (the page numbers the acceptance criteria the way the builder does: a drift shows the tests under the wrong criterion)
    found = re.search(r"export const NONE_WORDS[^=]*=\s*\[(.*?)\]", builder_ts, re.DOTALL)
    assert found, "frontend/src/lib/builder.ts has no `export const NONE_WORDS = [...]`"
    assert set(re.findall(r'"([^"]*)"', found.group(1))) == set(req.NONE_WORDS), "the web's NONE_WORDS is not the server's NONE_WORDS"
    assert "isNoneWord" in builder_ts and "isNoneWord(" in builder_ts.split("export function traceability")[1].split("export function parseTests")[0], "traceability does not use isNoneWord"

    # 2. the closing marks: the code strips exactly ` .,!;:` and the pages name each of those marks
    assert 'strip(" .,!;:")' in requirements_source, "is_none_word no longer strips ` .,!;:`: the docs name those marks"
    for page_name, text in (("docs/edit-requirement.md", doc), ("docs/build.md", build_doc)):
        for mark in ("full stop", "comma", "exclamation mark", "semicolon", "colon"):
            assert mark in text, f"{page_name} does not name the closing mark: {mark}"

    # 3. "the two older lists use it as well" (build.md): the architect's criteria and the quality checks
    for name in ("architect.py", "quality.py"):
        assert "is_none_word" in src("backend", "skillforge", "build", name), f"build/{name} no longer uses is_none_word, and docs/build.md says it does"

    # 4. the lone-surrogate 422s of docs/api.md: the three rows, and the three sentences the code has
    assert api_doc.count("a character that cannot be saved (half of an emoji)") >= 3, "docs/api.md names the lone surrogate in fewer than the three routes"
    assert "a cited place has a character that cannot be saved" in api_source and "an answer has a character that cannot be saved" in api_source

    # 5. the 409: the notice is handed over only when the reloaded session is no longer waiting for approval (so: no notice and the box stays otherwise), and it is page state
    exit_still_waiting = card.index('if (next.status === "awaiting_approval") throw e')
    assert exit_still_waiting < card.index("onLost?.("), "onLost is called before the 'still waiting for approval' exit: the doc says there is no notice then"
    assert "useState" in page and "setLostChange" in page, "the notice is no longer the page's own state"
    for text in (doc, ui_doc):
        assert "leave the page or reload it" in text, "a doc no longer says the notice goes when you leave or reload the page"
    assert "leave or reload this page" in notice, "the notice does not tell the person it goes when they leave or reload the page"
    assert "stays, also when the build finishes" in doc

    # 6. the keys and the focus rule of the Keyboard paragraph
    assert "onKeyDown={onEscape}" in card and "isComposing" in card and "229" in card, "the Escape handler is not on the open item's block, or it no longer leaves an IME composition alone"
    assert "input method (IME)" in doc and "from **Save change** and from **Cancel**" in doc
    assert "cardRoot" in card and "outside the requirement card" in doc, "the focus-return rule and the doc's sentence about it differ"
    # 7. the notice for a keyboard and a screen-reader user (review of slice CO): it takes the focus, and only its short explanation is in the live region
    assert "The keyboard focus moves to the notice when it appears" in doc and "is still numbered" in doc
    assert "tabIndex={-1}" in notice and 'role="status"' in notice and "aria-labelledby" in notice, "the notice no longer takes the focus or has its live region and name"


# ---- the documents after slice CO (what an independent audit of the whole app found) -----------------------------------------------------------------------------------------------
# Each guard reads the code or the files for the claim a document makes, never only the wording (a doc that says the code does X was the usual defect).


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")  # text mode: a Windows checkout holds CRLF and a tool-written file holds LF, both read as "\n"


def test_the_readme_no_longer_says_the_builder_makes_mcp_servers_and_names_what_the_code_does():
    """README said "describe a skill, an agent or an MCP server" (MCP generation was dropped in slice AY), "a tab for skills, agents and plugins" (the Library has a tab for every registered kind) and
    "needs a model set up in `.env`" (the Settings page can do it). The old words must be gone and the true ones there, and what is true is read from the kind registry and the pages."""
    from skillforge.kinds import all_kinds

    readme = _read("README.md")
    for stale in (
        "describe a skill, an agent or an MCP server in a sentence",
        "with a tab for skills, agents and\nplugins:",
        "The Builder\nneeds a model set up in `.env`",
    ):
        assert stale not in readme, f"README.md still says: {stale!r}"
    assert "MCP server in Python and in Node" not in _read("docs", "build.md"), "docs/build.md still says the builder makes MCP servers in Python and in Node"
    assert [k.key for k in all_kinds() if k.conversational] == ["skill", "agent"], "the kinds the Builder describes in words changed: README says a skill or an agent"
    assert "describe a skill or an agent in a sentence" in readme
    assert "mcp" in [k.key for k in all_kinds()], "the registry has no MCP kind any more: README says the Library has an MCP servers tab"
    assert "{k.label}s" in _read("frontend", "src", "app", "library", "page.tsx"), "the Library page no longer makes one tab for each registered kind"
    assert "with a tab for each kind: skills, agents, plugins and MCP servers" in readme
    assert (ROOT / "frontend" / "src" / "app" / "settings" / "page.tsx").is_file() and "set it up on the **Settings** page" in readme


def test_the_readme_and_the_roadmap_point_at_the_one_list_of_what_is_left_and_no_longer_list_what_slice_co_fixed():
    """Slice CO fixed five items that the README's and the roadmap's lists of slice CN named as left. The truth now lives in one place: "Left after slice CO" in docs/edit-requirement.md."""
    readme, roadmap, doc = _read("README.md"), _read("docs", "roadmap.md"), _read("docs", "edit-requirement.md")
    for stale in (
        "a 409 reload says nothing about the text you typed",
        "ruled by the lead",
        "punctuation-only goals and a label-looking line in the first description",
        "Deferred, with reasons (the list is in [edit-requirement.md](edit-requirement.md)): a lone surrogate in `evidence_nodes`",
        "a label-looking line in the first description or an answer, a goal made only of punctuation",
        "one Important ruled on purpose: a 409 reload does not say that the typed text was dropped",
    ):
        assert stale not in readme and stale not in roadmap, f"README.md or docs/roadmap.md still lists a thing slice CO fixed: {stale!r}"
    assert "Left after slice CO" in readme and "Left after slice CO" in roadmap and "Left after slice CO" in doc
    link = "(docs/edit-requirement.md#what-it-does-not-do-on-purpose)"
    slice_co_section = readme.split("## The leftovers of slice CN")[1].split("\n## ")[0]
    slice_cn_section = readme.split("## The small clean-up after slice CM (slice CN)")[1].split("\n## ")[0]
    assert link in slice_co_section and link in slice_cn_section, "the README sections of slices CN and CO must each link to the section of edit-requirement.md that holds the list"
    assert "Left after slice CO" in slice_co_section and "Left after slice CO" in slice_cn_section
    assert re.search(r"^## What it does not do \(on purpose\)$", doc, re.MULTILINE), "docs/edit-requirement.md has no heading the README's link can reach"
    # slice CO is told in both places, with its design and plan
    for design in ("specs/2026-12-21-cleanup-after-cn-design.md", "plans/2026-12-21-cleanup-after-cn.md"):
        assert (ROOT / "docs" / "superpowers" / design).is_file()
        assert design in readme and design in roadmap, f"README.md or docs/roadmap.md does not link to {design}"
    assert re.search(r"^## .*\(slice CO\)$", readme, re.MULTILINE), "README.md has no section for slice CO"
    assert "**Slice CO**" in roadmap, "docs/roadmap.md has no paragraph for slice CO"
    assert "Left after slice CO" in roadmap.split("**Slice CO**")[1].split("**Next:**")[0], "the roadmap paragraph of slice CO does not point at the list of what is left"


def _names_the_code_makes_in_the_data_folder() -> set[str]:
    """The top-level files and folders of the data folder, read from the code: every `data_dir() / "x"`, `builds_root.parent / "x"` and `root.parent / "x"` in the package, the library folder and the
    backup folder of every registered kind (read from the registry and from `Library.backups`), and the two files SQLite adds next to the database."""
    from skillforge import serverlock
    from skillforge.kinds import all_kinds
    from skillforge.library.store import Library

    found: set[str] = {serverlock.LOCK_NAME}  # the one name the pattern below cannot see: the lock file is named by a constant
    pattern = re.compile(r'(?:data_dir\(\)|builds_root\.parent|\broot\.parent)\s*/\s*"([A-Za-z0-9_.-]+)"')
    for path in (ROOT / "backend" / "skillforge").rglob("*.py"):
        found.update(pattern.findall(path.read_text(encoding="utf-8")))
    for kind in all_kinds():
        found.add(kind.library_dir)
        found.add(Library(ROOT / "x" / kind.library_dir, kind.key).backups.name)
    if "skillforge.db" in found:
        found.update({"skillforge.db-wal", "skillforge.db-shm"})
    return found


def test_database_md_has_the_backup_section_and_names_every_folder_the_code_makes_in_the_data_folder():
    from skillforge.builder import github, retention
    from skillforge.conductor import install_cache

    doc = _read("docs", "database.md")
    assert "\n## Back up, restore, move\n" in doc
    section = doc.split("\n## Back up, restore, move\n")[1].split("\n## ")[0]
    names = _names_the_code_makes_in_the_data_folder()
    assert len(names) >= 15 and {"skillforge.db", "builds", "graphs", "library", "backups", "applies", "users"} <= names, f"the guard no longer reads the code: {sorted(names)}"
    rows = "\n".join(line for line in section.splitlines() if line.startswith("|"))  # the table is the list: a name mentioned only in a sentence does not count
    missing = sorted(name for name in names if not re.search(rf"`{re.escape(name)}\\?`", rows))
    assert not missing, f"the section 'Back up, restore, move' of docs/database.md does not name these files or folders of the data folder: {missing}"
    # the numbers the section states are the code's
    assert f"default is **{retention.DEFAULT_KEEP_DAYS}**" in section and "SKILLFORGE_USAGE_KEEP_DAYS" in section
    assert f"at most {github.KEEP_PER_REPO} copies for each repository" in section and f"at most {github.MAX_REPOS} repositories" in section
    assert install_cache.TOTAL_MAX_BYTES == 2_000_000_000 and "About 2 GB at most" in section
    import inspect

    from skillforge.ai.cache import FileCache

    cache_defaults = inspect.signature(FileCache.__init__).parameters
    assert cache_defaults["ttl_s"].default == 7 * 24 * 3600 and cache_defaults["max_entries"].default == 500 and "older than 7 days go, at most 500 are kept" in section
    # where the folder is, how the folder is chosen, and the rule that a copy is taken with the server stopped
    store = _read("backend", "skillforge", "graph", "store.py")
    assert 'os.environ.get("SKILLFORGE_DATA_DIR")' in store and 'os.environ.get("LOCALAPPDATA")' in store and 'return base / "skillforge"' in store
    assert "%LOCALAPPDATA%\\skillforge" in section and "SKILLFORGE_DATA_DIR" in section and "PRAGMA journal_mode=WAL" in _read("backend", "skillforge", "db", "database.py")
    assert "Stop the server first" in section and "`-wal`" in section and "Copy the whole folder" in section
    # what is outside the folder: the .env is the repository's own, and the library install targets are Claude's folders
    assert 'parents[3] / ".env"' in _read("backend", "skillforge", "settings", "store.py") and "`.env`" in section
    assert 'Path.home() / ".claude" / "skills"' in _read("backend", "skillforge", "kinds", "skill.py") and "~/.claude/skills" in section and "~/.claude/agents" in section
    # the version rule and the two server rules, in the words the server uses
    for sentence in (
        "This data folder was written by a newer version of SkillForge (its database version is not known to this copy), so your data was not changed. Update this copy of the code, or point SKILLFORGE_DATA_DIR at another folder.",
        "Port {port} on {host} is already in use. If it is another SkillForge server, close that one (two servers must not use one data folder). If it is another program, pick another port with --port.",
    ):
        assert sentence in section, f"docs/database.md does not hold the sentence word for word: {sentence}"
    assert "upgraded **in place**" in section and "forward only" in section and "The upgrade itself cannot be undone" in section
    for option in ("SKILLFORGE_DATA_DIR", "SKILLFORGE_UI_ORIGINS", "SKILLFORGE_USAGE_KEEP_DAYS", "SKILLFORGE_WSL_DISTRO"):
        assert f"`{option}`" in section
    assert "docs/database.md#back-up-restore-move" in _read("README.md"), "README.md does not point at the section"


def test_gitignore_keeps_the_tool_folders_and_logs_of_a_persons_own_computer_out_of_git():
    lines = [line.strip() for line in _read(".gitignore").splitlines()]
    for needed in (".claude/", ".superpowers/", "*.log"):
        assert needed in lines, f".gitignore does not hold the line {needed}"


def test_env_example_says_the_truth_about_openai_and_does_not_offer_the_four_environment_only_options_as_lines():
    example = _read(".env.example")
    openai = next(line for line in example.splitlines() if line.startswith("#   openai"))
    lowered = openai.lower()
    assert "not verified live" in lowered and lowered.count("verified live") == lowered.count("not verified live"), "the OpenAI line of .env.example must say it was not verified live"
    notes = _read("docs", "environment-notes.md")
    assert "OpenAI branch" in notes.split("### Not verified live")[1], "docs/environment-notes.md no longer lists OpenAI as not verified live: the .env.example line must follow it"
    options = ("SKILLFORGE_DATA_DIR", "SKILLFORGE_UI_ORIGINS", "SKILLFORGE_USAGE_KEEP_DAYS", "SKILLFORGE_WSL_DISTRO")
    for option in options:
        assert option in example, f".env.example does not name {option}"
        assert not re.search(rf"^#?\s*{option}\s*=", example, re.MULTILINE), f".env.example offers {option} as a line of the file: it is read only from a real environment variable"
    assert "real environment variable" in example and "NOT options of this file" in example


def test_settings_md_names_the_four_environment_only_options_and_the_synced_folder_warning():
    """The four options are read straight from the process environment (the code is read for each), and the page says a key in `.env` is synced when the checkout is."""
    doc = _read("docs", "settings.md")
    where = {  # option -> the file that reads it
        "SKILLFORGE_DATA_DIR": ("graph", "store.py"),
        "SKILLFORGE_USAGE_KEEP_DAYS": ("builder", "retention.py"),
        "SKILLFORGE_UI_ORIGINS": ("api", "security.py"),
        "SKILLFORGE_WSL_DISTRO": ("sandbox", "docker.py"),
    }
    for option, parts in where.items():
        assert f"`{option}`" in doc, f"docs/settings.md does not name {option}"
        source = _read("backend", "skillforge", *parts)
        assert option in source and "environ" in source, f"{'/'.join(parts)} does not read {option} from the environment"
        assert option not in _read("backend", "skillforge", "settings", "catalogue.py"), f"{option} is on the Settings page's list, so docs/settings.md is wrong that it is not"
    assert "Read only from a real environment variable" in doc and "`serve` stops if one is written in `.env`" in doc
    assert "(OneDrive, Dropbox), the keys are synced too" in doc and "Keep the checkout in a folder that is not synced" in doc
    assert 'parents[3] / ".env"' in _read("backend", "skillforge", "settings", "store.py")  # the file is in the checkout


def test_the_readme_quick_start_claims_about_the_script_the_log_and_the_port_are_true_of_the_files():
    readme, script = _read("README.md"), _read("scripts", "frontend-node-modules.ps1")
    assert "frontend-node-modules.ps1" in readme and "after EVERY `npm install`" in script, "the script no longer says to run it after every npm install, which README.md says"
    assert 'param([string]$Target = "C:\\dev\\frontend")' in script and "C:\\dev\\frontend" in readme, "the script no longer moves the folders to C:\\dev\\frontend, which README.md says"
    assert "docs.astral.sh/uv" in readme and "`uv` installs it" in readme
    # "the server's log is in its window only": nothing in the package makes a file handler, and `serve` hands uvicorn a console log level only
    for path in (ROOT / "backend" / "skillforge").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"\bFileHandler\(|basicConfig\([^)]*filename", source), f"{path.name} writes a log file: README.md says the server writes none"
    cli = _read("backend", "skillforge", "cli.py")
    assert 'log_level="info"' in cli and "log_config" not in cli and 'sv.add_argument("--port", type=int, default=8000)' in cli and 'sv.add_argument("--host", default="127.0.0.1"' in cli
    assert "Port 8000 on 127.0.0.1 is already in use" in readme and "writes no log file" in readme


def test_the_roadmaps_closing_statement_is_true_of_the_code_for_its_four_measured_items():
    roadmap = _read("docs", "roadmap.md")
    assert "\n## Closing statement (2026-12-21)\n" in roadmap
    closing = roadmap.split("\n## Closing statement (2026-12-21)\n")[1]
    # 1. the Testing Lab has no Stop: no route of the Lab's file stops a run
    assert "/stop" not in _read("backend", "skillforge", "api", "evals.py") and "Testing Lab runs have no Stop button" in closing
    # 2. citing and refreshing are command line only: the API has no route for them, the command has both
    app, cli = _read("backend", "skillforge", "api", "app.py"), _read("backend", "skillforge", "cli.py")
    assert '"/library/{name}/cite"' not in app and '"/library/{name}/refresh"' not in app and '"cite"' in cli and '"refresh"' in cli and "command line only" in closing
    # 3. built in slice CQ: the direct packages are pinned exactly AND backend/constraints.txt pins the rest (its content is pinned in test_constraints.py)
    pins = [line for line in _read("backend", "requirements.txt").splitlines() if line.strip() and not line.startswith(("#", "-"))]
    assert pins and all("==" in line for line in pins), "a direct package of backend/requirements.txt is not pinned exactly"
    assert (ROOT / "backend" / "constraints.txt").is_file() and "3. **Built in slice CQ: the Python packages are fully locked.**" in closing
    # 4. built in slice CQ: GET /api/sandbox still runs the probe, and local use now refuses a request that a browser marks cross-site (the behaviour is pinned in test_security_cross_site.py)
    security = _read("backend", "skillforge", "api", "security.py")
    assert 'not self.hosted and self._from_another_site(headers)' in security and '"sec-fetch-site"' in security
    assert '@api.get("/sandbox")' in app and "probe_sandbox()" in app.split('@api.get("/sandbox")')[1].split("@api.")[0] and "`GET /api/sandbox`" in closing
    assert "4. **Built in slice CQ:" in closing and "Cross-site reads (slice CQ)" in _read("docs", "api.md")


def test_no_text_file_of_the_repository_holds_the_owners_windows_user_name_or_the_employers_folder():
    """The tracked files must not carry a person's Windows user name or the name of their employer's OneDrive folder (a path in a doc, or test data that was a copy of a real path). The search words
    are built from two halves so that this file does not hold them itself."""
    import os

    name = re.compile(r"(?<![A-Za-z0-9])" + "jj" + "1" + r"(?![A-Za-z0-9])", re.IGNORECASE)
    folder = re.compile("OneDrive - " + "Apt" + "ean-online", re.IGNORECASE)  # three pieces: not even the employer's name stands in this file
    extensions = {".md", ".py", ".ts", ".tsx", ".mjs", ".json", ".ps1", ".yml", ".toml", ".txt", ".cfg"}
    skipped = {"__pycache__", "node_modules", ".next", ".pytest_cache", ".venv", "venv"}
    scanned, found = 0, []
    for top in ("docs", "backend", "frontend/src", "frontend/e2e", "scripts"):
        for folder_path, dirs, files in os.walk(ROOT / top):
            dirs[:] = [d for d in dirs if d not in skipped]
            for file in files:
                if os.path.splitext(file)[1].lower() not in extensions:
                    continue
                path = Path(folder_path) / file
                text = path.read_bytes().decode("utf-8", errors="replace")
                scanned += 1
                if name.search(text) or folder.search(text):
                    found.append(str(path.relative_to(ROOT)))
    readme = (ROOT / "README.md").read_text(encoding="utf-8", errors="replace")
    if name.search(readme) or folder.search(readme):
        found.append("README.md")
    assert scanned > 500, "the scan is not reading the repository"
    assert not found, f"a personal name is in these files (use a placeholder such as C:\\path\\to\\AISkills or OneDrive - Company): {sorted(found)}"


def test_the_docs_hold_the_same_four_server_options_and_the_same_sentences_as_the_code(monkeypatch):
    """The four option names, the newer-database sentence and the busy-port sentence are WRITTEN in the code (`cli.py`, `db/database.py`) and QUOTED in the docs: a change to one must show in the other.
    The busy-port sentence is made by the real function on a port that is really held, so its words are the code's own, not a copy."""
    from servekit import hold_a_port

    from skillforge import cli
    from skillforge.db.database import NEWER_DATABASE

    assert len(cli.SERVER_ENV_ONLY) == 4 and len(set(cli.SERVER_ENV_ONLY)) == 4
    for doc in (("docs", "settings.md"), ("docs", "database.md"), (".env.example",)):
        text = _read(*doc)
        for name in cli.SERVER_ENV_ONLY:
            assert name in text, f"{'/'.join(doc)} does not name {name}, which `serve` reads only from a real environment variable"

    held, port = hold_a_port()
    try:
        try:
            cli._check_port_free("127.0.0.1", port)
        except ValueError as exc:
            said = str(exc)
        else:
            raise AssertionError("a port that is held was not refused")
    finally:
        held.close()
    template = said.replace(str(port), "{port}", 1).replace("127.0.0.1", "{host}", 1)
    assert template.startswith("Port {port} on {host} is already in use."), template  # the shape the docs quote

    def squeeze(text: str) -> str:
        return " ".join(text.replace("*", "").split())  # a sentence in a document may be wrapped over lines and written in italics

    database_md = squeeze(_read("docs", "database.md"))
    assert squeeze(NEWER_DATABASE) in database_md, "docs/database.md does not quote the sentence `serve` prints for a data folder from a newer version"
    assert squeeze(template) in database_md, "docs/database.md does not quote the sentence `serve` prints for a busy port"

    # the other refusal: a port that is not busy but cannot be opened (Windows keeps some back), and a number that is no port at all
    import errno

    def refused(host: str, number: int) -> str:
        try:
            cli._check_port_free(host, number)
        except ValueError as exc:
            return str(exc)
        raise AssertionError("the port was not refused")

    monkeypatch.setattr(cli.socket, "create_server", lambda *a, **k: (_ for _ in ()).throw(PermissionError(errno.EACCES, "REASON")))
    kept_back = refused("127.0.0.1", 8005).replace("8005", "{port}", 1).replace("127.0.0.1", "{host}", 1).replace("REASON", "{what the system said}", 1)
    assert "cannot be opened" in kept_back and "already in use" not in kept_back, kept_back
    assert squeeze(kept_back) in database_md, "docs/database.md does not quote the sentence `serve` prints for a port the system will not open"
    assert "0 to 65535" in refused("127.0.0.1", 65536) and "outside 0 to 65535" in database_md, "docs/database.md does not say a port number outside 0 to 65535 is refused"


def test_graph_md_quotes_the_focus_note_the_graph_writes_and_says_the_focus_rule(tmp_path):
    """The note a focused read writes for relative imports that leave the folder is WRITTEN in `graph/build.py` and QUOTED in docs/graph.md: the guard reads the code's own sentence from a real focused read."""
    from conftest import write_files

    from skillforge.graph.build import build_graph

    root = write_files(tmp_path, {"pkg/a/x.py": "from ..results import R\n", "pkg/a/__init__.py": "", "pkg/results.py": "class R: ...\n"})
    graph = build_graph(root, focus="pkg/a", with_history=False, use_cache=False)
    sentences = [n for n in graph.notes if "outside the focus folder" in n]
    assert len(sentences) == 1 and sentences[0].startswith("1 relative import(s) point outside the focus folder and were not checked"), graph.notes
    template = sentences[0].replace("1 ", "N ", 1)

    def squeeze(text: str) -> str:
        return " ".join(text.replace("*", "").split())

    graph_md = squeeze(_read("docs", "graph.md"))
    assert squeeze(template) in graph_md, "docs/graph.md does not quote the note a focused read writes for imports that leave the folder"
    assert "a target equal to the focus folder itself is left out too" in graph_md.lower(), "docs/graph.md lost the rule for a target equal to the focus folder"
    assert "Without `--focus` nothing changes." in graph_md


def test_runner_md_quotes_the_sentences_and_numbers_the_runner_uses_for_the_answers_that_stay():
    """The answers-stay paragraph of docs/runner.md quotes the line and the notes the runner writes into every prompt and the three numbers that bound them: a change in the code must show in the doc."""
    from skillforge.conductor import runner

    runner_md = " ".join(_read("docs", "runner.md").split())
    for sentence in (runner.ANSWERS_INTRO, runner.ANSWERS_EARLIER, runner.ANSWERS_CUT):
        assert sentence in runner_md, f"docs/runner.md does not quote the runner's own sentence: {sentence}"
    assert f"limited to {runner.ANSWERS_CHARS:,} characters" in runner_md, "docs/runner.md does not state the limit of all the answers in a prompt"
    assert f"One answer is at most {runner.ANSWER_MAX:,} characters and one question {runner.ASK_MAX:,}" in runner_md, "docs/runner.md does not state the limit of one answer and one question"
    assert runner.ASK_MAX + runner.ANSWER_MAX + 200 < runner.ANSWERS_CHARS, "the doc says one pair never reaches the limit: that is no longer true of the numbers"
    assert runner.LESS_THAN_SHOWN in runner_md and "A question is shown on one line" in runner_md, "docs/runner.md does not say how a begun tag at the end of a text and a question are shown"
    assert "A run with no answer has no such tag and no such line." in runner_md


def test_suite_md_quotes_the_sentence_the_plan_says_for_a_file_no_run_can_be_allowed_to_change(tmp_path):
    """docs/suite.md quotes the sentence `conductor/named_files.py` writes (made by the real function on a real file, so the words are the code's own) and the number of names it shows."""
    from conftest import write_files

    from skillforge.conductor import named_files

    root = write_files(tmp_path, {"README.md": "# x\n", "CONTRIBUTING.md": "# y\n"}).resolve()
    one = named_files.statements(root, set(), "add a note to README.md")
    two = named_files.statements(root, set(), "add a note to README.md and CONTRIBUTING.md")
    assert len(one) == 1 and len(two) == 1, (one, two)
    suite_md = " ".join(_read("docs", "suite.md").split())
    assert one[0] in suite_md, "docs/suite.md does not quote the sentence the plan says for one file that is not source code"
    assert "two or more names: `A and B are ... change them ...`" in suite_md, "docs/suite.md lost the plural form of the sentence"
    assert two[0] == "README.md and CONTRIBUTING.md are not source code that SkillForge reads, so the plan cannot allow a run to change them: a run will be refused if it tries."
    assert named_files.MAX_SHOWN == 5 and "more than five: five names and `and N more`" in suite_md
    assert f"first {named_files.MAX_LOOKED_AT} different file-like names" in suite_md, "docs/suite.md does not state how many names are looked at"
    assert "**the allowed list is a safety list and was not widened**" in suite_md


def test_the_docs_say_that_a_request_in_the_middle_of_its_work_holds_the_server_on_ctrl_c_and_the_code_sets_no_graceful_timeout():
    """Slice CQ review (I2): Ctrl+C asks every JOB to stop, but a request (making a Task Plan calls the model inside it) is not a job: uvicorn waits for it, a second Ctrl+C does not cut it short,
    and `timeout_graceful_shutdown` only turns the wait into an error while the process still waits (all measured on a stand-in server with a 40-second request). The docs must not say "in seconds" without this,
    and the sentence "no setting is used" must stay true of `serve`."""
    stop = (ROOT / "docs" / "stop-a-job.md").read_text(encoding="utf-8")
    assert "A request that is in the middle of its work holds the server, and a second Ctrl+C does not cut it short" in stop and "`timeout_graceful_shutdown`" in stop
    for name in ("README.md", "docs/roadmap.md"):
        assert "in the middle of a model call" in (ROOT / name).read_text(encoding="utf-8"), f"{name} says Ctrl+C stops serve in seconds without saying a request in a model call holds it"
    assert "timeout_graceful_shutdown" not in (ROOT / "backend" / "skillforge" / "cli.py").read_text(encoding="utf-8")


def test_the_docs_say_where_the_class_name_of_a_failure_is_and_that_a_file_that_cannot_be_parsed_is_named_instead():
    """Slice CQ review (I3): "the class name and the traceback are in the server's log" was untrue for about a dozen sites; the guard in test_plain_failures.py now keeps the code true,
    and the documents say it in the same words: the log holds it for a failure of the server's own work, and a file of the person's that cannot be parsed is named in the message."""
    for name in ("README.md", "docs/api.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "a failure of the server's own work" in text and "a file of yours that cannot be parsed" in text, name


def test_install_packages_md_says_how_often_a_refused_rename_is_tried_and_for_how_long_and_the_code_agrees():
    """Found by the one full run of slice CQ: a live test failed once at the rename of a folder of just-written packages into the cache. The document gives the number of tries and the longest wait,
    and both are computed from the code's own constants."""
    from skillforge.conductor import install_cache

    longest = sum(install_cache.RENAME_DELAY * n for n in range(1, install_cache.RENAME_TRIES))
    text = (ROOT / "docs" / "install-packages.md").read_text(encoding="utf-8")
    assert f"**A refused rename is tried again**: the cache tries {install_cache.RENAME_TRIES} times" in text, "docs/install-packages.md does not give the number of tries"
    assert f"about {round(longest)} seconds in all" in text, f"docs/install-packages.md does not give the longest wait ({longest} seconds)"
