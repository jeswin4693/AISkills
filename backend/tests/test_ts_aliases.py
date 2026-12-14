"""Path aliases in TypeScript imports (`@/lib/api`): slice BW, item 1 of the audit of documented limits (docs/superpowers/plans/2026-12-14-limits-audit.md).

Before this slice only `src/` or the top of the folder that was read was tried, so a web app inside a bigger repository (this one's own `frontend/`) lost
every `@/` import when the graph was read from the repository root. The alias is now read from the `tsconfig.json` or `jsconfig.json` nearest to the file.
"""

from __future__ import annotations

import json
import time

import pytest

from skillforge.graph import tsconfig


def imports(g):
    return {(e.src, e.dst) for e in g.edges if e.kind == "imports"}


def calls(g, conf=None):
    return {(e.src, e.dst) for e in g.edges if e.kind == "calls" and (conf is None or e.conf == conf)}


def config(paths, **options):
    return json.dumps({"compilerOptions": {"paths": paths, **options}})


API = "export function fetchAll() { return 1; }\n"
PAGE = 'import { fetchAll } from "@/lib/api";\nexport function Page() { return fetchAll(); }\n'
PAGE_FILE, API_FILE = "web/src/app/page.tsx", "web/src/lib/api.ts"
WEB = {API_FILE: API, PAGE_FILE: PAGE}
NEXT = config({"@/*": ["./src/*"]})


def linked(g):
    return (PAGE_FILE, API_FILE) in imports(g)


def web(graph, text, name="tsconfig.json", **kwargs):
    """The same small web app, in a folder of a bigger repository, with `text` as its config file."""
    return graph({f"web/{name}": text, **WEB}, **kwargs)


# ---- the case the audit measured -------------------------------------------------------------------


def test_an_alias_in_the_tsconfig_of_a_web_app_inside_a_bigger_repository_is_resolved(graph):
    g = web(graph, NEXT)
    assert linked(g)
    assert (f"{PAGE_FILE}::Page", f"{API_FILE}::fetchAll") in calls(g, "resolved")


def test_a_focus_on_a_folder_below_the_config_still_finds_it(graph):
    g = web(graph, NEXT, focus="web/src")
    assert linked(g)


def test_a_jsconfig_is_read_like_a_tsconfig(graph):
    assert linked(web(graph, NEXT, name="jsconfig.json"))


def test_a_tsconfig_wins_over_a_jsconfig_in_the_same_folder(graph):
    g = graph({"web/tsconfig.json": NEXT, "web/jsconfig.json": config({"@/*": ["./elsewhere/*"]}), **WEB})
    assert linked(g)


# ---- how real config files are written ---------------------------------------------------------------


def test_a_tsconfig_with_comments_and_trailing_commas_is_read(graph):
    text = (
        '{\n  // the alias that Next.js writes\n  "compilerOptions": {\n    /* where @/ points */\n'
        '    "paths": { "@/*": ["./src/*",], },\n  },\n}\n'
    )
    assert linked(web(graph, text))


def test_a_tsconfig_that_starts_with_a_byte_order_mark_is_read(graph):
    assert linked(web(graph, "\ufeff" + NEXT))


def test_comment_marks_inside_strings_are_not_comments():
    text = '{"url": "https://example.com/a//b", "note": "/* not a comment */", "q": "say \\"//\\" now", "n": [1, 2,],}'
    assert tsconfig.parse(text) == {"url": "https://example.com/a//b", "note": "/* not a comment */", "q": 'say "//" now', "n": [1, 2]}


def test_text_that_is_not_a_config_is_refused_with_a_value_error():
    with pytest.raises(ValueError):
        tsconfig.parse("{ this is not json")


# ---- what a path entry can say -----------------------------------------------------------------------


def test_an_entry_without_a_star_matches_that_one_spelling_only(graph):
    g = graph({
        "web/tsconfig.json": config({"api": ["./src/lib/api"]}),
        API_FILE: API,
        PAGE_FILE: 'import { fetchAll } from "api";\nexport function Page() { return fetchAll(); }\n',
        "web/src/app/other.tsx": 'import { fetchAll } from "api/extra";\nexport function Other() { return fetchAll(); }\n',
    })
    assert linked(g)
    assert not [e for e in g.edges if e.kind == "imports" and e.src == "web/src/app/other.tsx"]


def test_paths_are_written_against_the_base_url_when_there_is_one(graph):
    assert linked(web(graph, config({"@/*": ["*"]}, baseUrl="src")))  # `@/lib/api` is web/src/lib/api, because `src` is where targets start


def test_the_next_target_is_tried_when_the_first_one_holds_no_such_file(graph):
    assert linked(web(graph, config({"@/*": ["./generated/*", "./src/*"]})))


def test_when_two_entries_match_the_one_with_the_longest_start_is_used_as_the_compiler_does(graph):
    g = graph({"web/tsconfig.json": config({"@/*": ["./src/*"], "@/lib/*": ["./special/*"]}), "web/special/api.ts": API, **WEB})
    assert imports(g) == {(PAGE_FILE, "web/special/api.ts")}  # not web/src/lib/api.ts, which the shorter entry would give


def test_only_the_best_entry_is_tried_and_not_the_ones_that_match_less(graph):
    g = graph({"web/tsconfig.json": config({"@/*": ["./src/*"], "@/lib/*": ["./special/*"]}), **WEB})
    assert not imports(g)  # the compiler stops at `@/lib/*`, and ./special/api does not exist


def test_an_entry_without_a_star_beats_one_with_a_star(graph):
    g = graph({
        "web/tsconfig.json": config({"@/*": ["./src/*"], "@/lib/api": ["./special/api"]}),
        "web/special/api.ts": API,
        **WEB,
    })
    assert imports(g) == {(PAGE_FILE, "web/special/api.ts")}


def test_a_package_name_is_not_mistaken_for_an_alias(graph):
    g = graph({
        "web/tsconfig.json": NEXT,
        # `@x/lib/api` is a scoped package, not `@/lib/api`; web/src/lib/api.ts is where a matcher that only looks at the first letter would wrongly send it
        "web/src/app/page.tsx": 'import { useState } from "react";\nimport { fetchAll } from "@x/lib/api";\nexport function Page() { return useState(fetchAll); }\n',
        API_FILE: API,
    })
    assert not imports(g)


def test_a_target_outside_the_repository_is_never_followed(graph):
    g = web(graph, config({"@/*": ["../../../*"]}))
    assert not imports(g)


# ---- which config applies ----------------------------------------------------------------------------


def test_each_project_uses_its_own_config_when_two_share_a_repository(graph):
    g = graph({
        "a/tsconfig.json": config({"@/*": ["./src/*"]}),
        "a/src/lib/api.ts": API,
        "a/src/page.tsx": PAGE,
        "b/tsconfig.json": config({"@/*": ["./shared/*"]}),
        "b/shared/lib/api.ts": API,
        "b/page.tsx": PAGE,
    })  # the same spelling, `@/lib/api`, means a different file in each project
    assert imports(g) == {("a/src/page.tsx", "a/src/lib/api.ts"), ("b/page.tsx", "b/shared/lib/api.ts")}


def test_a_nested_config_without_paths_uses_the_aliases_of_the_one_above(graph):
    g = graph({"web/tsconfig.json": NEXT, "web/src/app/tsconfig.json": json.dumps({"extends": "../../tsconfig.json"}), **WEB})
    assert linked(g)


def test_without_any_config_the_old_guess_still_holds(graph):
    g = graph({
        "src/lib/api.ts": API,
        "src/app/page.tsx": PAGE,
        "lib/tools.ts": "export function tool() { return 2; }\n",
        "src/app/two.tsx": 'import { tool } from "~/lib/tools";\nexport function Two() { return tool(); }\n',
    })
    assert imports(g) == {("src/app/page.tsx", "src/lib/api.ts"), ("src/app/two.tsx", "lib/tools.ts")}


# ---- a config that cannot be used says so, and never stops the run -----------------------------------


@pytest.mark.parametrize("text", ["{ this is not json", "[1, 2, 3]", json.dumps({"compilerOptions": {"paths": "nope"}})])
def test_a_config_that_cannot_be_used_adds_no_links_and_no_failure(graph, text):
    g = web(graph, text)
    assert not imports(g)


def test_a_config_that_cannot_be_read_is_named_in_the_notes(graph):
    g = web(graph, "{ this is not json")
    assert [n for n in g.notes if "web/tsconfig.json" in n and "could not be read" in n]


def test_a_config_that_sets_no_aliases_is_not_a_problem(graph):
    g = web(graph, json.dumps({"compilerOptions": {"strict": True}}))
    assert not [n for n in g.notes if "could not be read" in n]


def test_a_config_over_a_megabyte_is_not_read(graph):
    g = web(graph, NEXT + " " * 1_100_000)
    assert not imports(g)
    assert [n for n in g.notes if "web/tsconfig.json" in n and "could not be read" in n]


# ---- what the independent review found: a hostile file must not hang or crash the run ------------------
# A config file is part of a repository that may come from anybody. Under the 1 MB cap, text made on purpose could make the comment
# cleaner take minutes (every quote or every `/*` started a new search that ran to the end), or nest so deep that the JSON reader raised
# RecursionError, which is not a ValueError and so was not caught as "a config that cannot be used".


@pytest.mark.parametrize("text", [
    '"' + '\\"' * 15_000,  # a quote and then escaped quotes, never closed
    '{"a": "' + '\\"' * 15_000,
    "/* " * 40_000,  # a comment that opens again and again and never closes
])
def test_hostile_text_is_refused_in_a_moment_and_not_after_minutes(text):
    started = time.monotonic()
    with pytest.raises(ValueError):
        tsconfig.parse(text)
    assert time.monotonic() - started < 3.0  # a fraction of a second now; the quadratic search needed 15 s or more for each of these


@pytest.mark.parametrize("text", ['{"a": 1} /* never closed', '{"a": 1} /*/', '{"a": "never closed'])
def test_a_comment_or_string_that_is_never_closed_is_an_error_and_not_a_shorter_config(text):
    with pytest.raises(ValueError):
        tsconfig.parse(text)


@pytest.mark.parametrize("text", ["[" * 100_000, '{"a":' * 100_000])
def test_text_nested_too_deeply_is_refused_with_a_value_error(text):
    with pytest.raises(ValueError):
        tsconfig.parse(text)


def test_a_config_nested_too_deeply_is_named_in_the_notes_and_stops_nothing(graph):
    g = web(graph, "[" * 100_000)
    assert not imports(g)
    assert [n for n in g.notes if "web/tsconfig.json" in n and "could not be read" in n]


# ---- what the independent review found: the config decides, and a Windows-written target is read ------


def test_an_entry_that_matches_but_finds_no_file_is_not_guessed_into_another_projects_file(graph):
    g = graph({"src/lib/api.ts": API, PAGE_FILE: PAGE, "web/tsconfig.json": config({"@/*": ["./app/*"]})})
    assert not imports(g)  # the config says `@/lib/api` is `web/app/lib/api`, and there is none: the root `src/lib/api.ts` is somebody else's


def test_a_config_with_no_entry_for_this_spelling_still_gets_the_old_guess(graph):
    g = graph({"tsconfig.json": config({"#/*": ["./x/*"]}), "src/lib/api.ts": API, "src/app/page.tsx": PAGE})
    assert imports(g) == {("src/app/page.tsx", "src/lib/api.ts")}


def test_a_target_written_with_backslashes_is_read_like_the_compiler_reads_it(graph):
    assert linked(web(graph, config({"@/*": [".\\src\\*"]})))
