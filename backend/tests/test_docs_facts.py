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
