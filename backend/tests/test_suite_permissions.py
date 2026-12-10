"""Slice BM (Task Conductor step C3, second part): every suite carries the permission suggestion as one DATA file, and the build checks it. Offline, no model, nothing applied.

The file is `skills/<task>/files/suggested-permissions.json`, valid Claude Code settings JSON, made by code from the same list of allowed files `rules.md` shows and the hook enforces. The check
`the permission suggestion lists the files rules.md lists...` is passed only if it ran, and fails in words for each way the file can be wrong. What Claude Code does with the rules is
listed as NOT run (it was tried by hand: docs/permission-suggestions.md). The pure rules are in test_permissions.py."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

import pytest
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_plan_sessions import answers_for
from test_suite import NAME, approval_of, plan_for, root, suite_of, text  # noqa: F401  (root is a pytest fixture)
from test_suite_api import approved
from test_suite_enforce import edited, hooked, plain
from test_suite_save import name_of, plugins, save
from test_trace_api import approved_for

from skillforge.conductor import permissions as perm
from skillforge.conductor.models import Reach, Signal
from skillforge.conductor.suite import allowed_files, build_suite, check_suite, describe, suite_zip
from skillforge.results import FAILED, NOT_RUN, PASSED

PERM = f"skills/{NAME}/files/suggested-permissions.json"
RULES = f"skills/{NAME}/files/rules.md"
CHECK = perm.PROOF_CHECK
NOT_RUN_CHECK = perm.NOT_RUN_CHECK


def doc_of(suite) -> dict:
    return json.loads(text(suite, PERM))["permissions"]


def with_files(plan, files, signals=None):
    changed = plan.model_copy(update={"reach": [Reach(target="t", files_reached=list(files), tests_tied=[], risk="low", possible=0)], "mentions": []})
    if signals is not None:
        changed = changed.model_copy(update={"tier": changed.tier.model_copy(update={"signals": signals})})
    return changed


def check_of(suite, name=CHECK):
    return next(c for c in check_suite(suite) if c.name == name)


def rewrite(suite, new: dict | str | bytes | None):
    if new is None:
        return edited(suite, PERM, None)
    data = new if isinstance(new, bytes) else new.encode("utf-8") if isinstance(new, str) else (json.dumps(new, indent=2) + "\n").encode("utf-8")
    return edited(suite, PERM, data)


def settings(allow=(), ask=(), deny=perm.DENY_RULES) -> dict:
    return {"permissions": {"allow": list(allow), "ask": list(ask), "deny": list(deny)}}


# ---- what the suite holds ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", [0, 1, 2, 3])
def test_every_suite_carries_the_suggestion_as_valid_settings_json(root, tier):
    plan = plan_for(root, tier)
    suite = suite_of(plan)
    assert PERM in suite.files
    data = json.loads(text(suite, PERM))
    assert list(data) == ["permissions"] and list(data["permissions"]) == ["allow", "ask", "deny"]
    listed, _ = allowed_files(plan)
    assert sorted(r[len("Edit(/"):-1] for r in data["permissions"]["allow"] + data["permissions"]["ask"]) == listed


def test_the_suggestion_lists_the_files_rules_md_lists_and_no_others(root):
    suite = suite_of(plan_for(root, 2))
    listed = [line[3:-1] for line in text(suite, RULES).splitlines() if line.startswith("- `")]
    rules = doc_of(suite)
    assert listed and sorted(r[len("Edit(/"):-1] for r in rules["allow"] + rules["ask"]) == sorted(listed)


def test_the_file_is_the_same_with_the_hook_and_without_it(root):
    plan = plan_for(root, 2)
    assert plain(plan).files[PERM] == hooked(plan).files[PERM]


def test_the_same_plan_makes_the_same_bytes_twice(root):
    plan = plan_for(root, 2)
    assert suite_of(plan).files[PERM] == suite_of(plan).files[PERM]


def test_the_hash_in_suite_json_is_the_hash_of_the_file(root):
    suite = suite_of(plan_for(root, 2))
    listed = json.loads(text(suite, f"skills/{NAME}/files/suite.json"))["files"]
    assert listed[PERM] == hashlib.sha256(suite.files[PERM]).hexdigest()


def test_the_zip_carries_the_file_and_it_is_the_same_bytes(root):
    suite = suite_of(plan_for(root, 2))
    with zipfile.ZipFile(io.BytesIO(suite_zip(suite))) as z:
        assert z.read(f"{NAME}/{PERM}") == suite.files[PERM]


def test_the_readme_says_what_the_file_is_and_that_nothing_applies_it(root):
    readme = text(suite_of(plan_for(root, 2)), "README.md")
    assert "suggested-permissions.json" in readme
    assert "nothing applies it" in readme and ".claude/settings.local.json" in readme


def test_a_sensitive_file_the_plan_reaches_is_asked_about_not_allowed(root):
    files = ["src/util.py", "src/auth.py", "db/migrations/001.sql"]
    suite = suite_of(with_files(plan_for(root, 2), files, signals=[]))
    rules = doc_of(suite)
    assert rules["allow"] == ["Edit(/src/util.py)"] and rules["ask"] == ["Edit(/db/migrations/001.sql)", "Edit(/src/auth.py)"]


def test_a_file_the_net_blocks_is_not_in_the_rules_but_rules_md_still_lists_it(root):
    plan = with_files(plan_for(root, 2), ["src/util.py", "deploy/.env.example"], signals=[])
    suite = suite_of(plan)
    rules = doc_of(suite)
    assert rules["allow"] == ["Edit(/src/util.py)"] and rules["ask"] == []
    assert "- `deploy/.env.example`" in text(suite, RULES)  # the list the person was shown is not changed by this slice
    assert [c for c in check_suite(suite) if c.status == FAILED] == []


def test_a_repository_with_a_folder_named_home_or_users_does_not_fail_the_machine_path_check(root):
    """`Edit(/home/views.py)` looks like a path on somebody's machine to the check that guards what we generate: a repository's own file names are data, as in rules.md."""
    plan = with_files(plan_for(root, 2), ["home/views.py", "Users/model.py", "src/ok.py"], signals=[])
    assert [c for c in check_suite(suite_of(plan)) if c.status == FAILED] == []


def test_a_plan_that_allows_no_file_makes_an_empty_suggestion_with_the_net_and_a_passing_check(root):
    plan = with_files(plan_for(root, 2), [], signals=[])
    suite = suite_of(plan)
    assert doc_of(suite) == {"allow": [], "ask": [], "deny": list(perm.DENY_RULES)}
    assert check_of(suite).status == PASSED


def test_a_name_that_is_not_plain_is_in_no_rule(root):
    plan = with_files(plan_for(root, 2), ["ok/file-1.py", "a*b.py", "x y.py", "[x].py"], signals=[])
    suite = suite_of(plan)
    assert doc_of(suite)["allow"] == ["Edit(/ok/file-1.py)"] and suite.left_out == 3
    assert check_of(suite).status == PASSED


# ---- no instruction is made of the plan's words ------------------------------------------------------------------------------------------------


def test_no_skill_names_the_permission_file_or_holds_one_of_its_rules(root):
    suite = suite_of(with_files(plan_for(root, 2), ["src/auth.py", "src/util.py"], signals=[]))
    for path, data in suite.files.items():
        if path.endswith("/SKILL.md"):
            body = data.decode("utf-8")
            assert "Edit(/" not in body and "suggested-permissions" not in body, path


# ---- the check -------------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", [0, 1, 2, 3])
def test_the_check_passes_on_every_suite_and_nothing_fails(root, tier):
    suite = suite_of(plan_for(root, tier))
    got = check_of(suite)
    assert got.status == PASSED and "allowed" in got.detail
    assert [c for c in check_suite(suite) if c.status == FAILED] == []


def test_the_check_passes_with_the_hook_too(root):
    assert [c for c in check_suite(hooked(plan_for(root, 2))) if c.status == FAILED] == []


def test_what_claude_code_does_with_the_rules_is_listed_as_not_run(root):
    got = check_of(suite_of(plan_for(root, 2)), NOT_RUN_CHECK)
    assert got.status == NOT_RUN and "scratch project" in got.detail and "docs/permission-suggestions.md" in got.detail


@pytest.mark.parametrize(
    "bad,why",
    [
        (None, "missing"),
        ("not json {", "not valid JSON"),
        (b"\xff\xfe\x00", "not valid JSON"),
        ("[]", "is not a JSON object"),
        ({"permissions": {"allow": [], "ask": []}}, "the permissions object does not have exactly allow, ask and deny"),
        ({"permissions": {"allow": [], "ask": [], "deny": [], "defaultMode": "bypassPermissions"}}, "the permissions object does not have exactly allow, ask and deny"),
        ({"permissions": {"allow": "Edit(/a.py)", "ask": [], "deny": list(perm.DENY_RULES)}}, "must be a list of strings"),
        ({"permissions": {"allow": [1], "ask": [], "deny": list(perm.DENY_RULES)}}, "must be a list of strings"),
        # The three below are refused by the top-level guard and by nothing else: a sentence that only that guard says is asserted, because a later guard
        # ("the permissions object does not have exactly ...") begins with the same words and would hide a missing top-level guard (found by a deliberate break).
        ({"permissions": [], "other": 1}, "does not have exactly the one key permissions"),
        ({"permissions": {}, "hooks": {}}, "does not have exactly the one key permissions"),
        ({"other": 1}, "does not have exactly the one key permissions"),
        # A file whose permissions are completely right and that carries one more top-level key (a hook, a mode, anything): only the top-level guard can refuse it.
        ({**settings(), "hooks": {"PreToolUse": []}}, "does not have exactly the one key permissions"),
        ({**settings(), "defaultMode": "bypassPermissions"}, "does not have exactly the one key permissions"),
    ],
)
def test_a_file_of_the_wrong_shape_fails_the_check_in_words(root, bad, why):
    suite = rewrite(suite_of(plan_for(root, 2)), bad)
    got = check_of(suite)
    assert got.status == FAILED and why in got.detail, got.detail


def good_rules(root):
    suite = suite_of(plan_for(root, 2))
    return suite, doc_of(suite)


@pytest.mark.parametrize(
    "mutate,why",
    [
        (lambda r: r["allow"].append("Edit(/src/other.py)"), "does not list it"),
        (lambda r: r["allow"].pop(), "there is no rule for"),
        (lambda r: r["allow"].append(r["allow"][0]), "two rules for"),
        (lambda r: r["ask"].append(r["allow"][0]), "two rules for"),
        (lambda r: r["allow"].append("Bash(rm:*)"), "not of the form"),
        (lambda r: r["allow"].append("Edit(/src/*.py)"), "not of the form"),
        (lambda r: r["allow"].append("Edit(src/util2.py)"), "not of the form"),
        (lambda r: r["allow"].append("Write(/src/util2.py)"), "not of the form"),
        (lambda r: r["allow"].append("Edit(//etc/passwd)"), "not of the form"),
        (lambda r: r["allow"].append("Edit(/../x.py)"), "not of the form"),
        (lambda r: r["allow"].append("Edit(/src/x.py) "), "not of the form"),
        (lambda r: r["deny"].pop(), "deny list"),
        (lambda r: r["deny"].append("Read(/secrets/**)"), "deny list"),
        (lambda r: r["deny"].reverse(), "deny list"),
        (lambda r: r.update(deny=[]), "deny list"),
        (lambda r: r["allow"].append("Edit(/.env)"), "blocks"),
        (lambda r: r["ask"].append("Edit(/keys/server.pem)"), "blocks"),
    ],
)
def test_each_way_the_rules_can_be_wrong_fails_the_check_and_says_which(root, mutate, why):
    suite, rules = good_rules(root)
    mutate(rules)
    got = check_of(rewrite(suite, {"permissions": rules}))
    assert got.status == FAILED and why in got.detail, got.detail


def unlisted_rules(rules, count):
    """`count` rules for files rules.md does not list: each one is one problem of its own, in the one sentence "<file> has a rule but rules.md does not list it"."""
    rules["allow"].extend(f"Edit(/extra/file{n}.py)" for n in range(1, count + 1))
    return rules


def test_a_long_list_of_problems_is_cut_at_five_and_says_how_many_more_there_were(root):
    suite, rules = good_rules(root)
    got = check_of(rewrite(suite, {"permissions": unlisted_rules(rules, 8)}))
    assert got.status == FAILED
    assert got.detail.count("has a rule but rules.md does not list it") == 5, got.detail
    assert got.detail.endswith(" (and 3 more)"), got.detail
    assert "file6.py" not in got.detail and "file1.py" in got.detail and "file5.py" in got.detail


def test_exactly_five_problems_are_all_shown_and_nothing_is_said_to_be_missing(root):
    suite, rules = good_rules(root)
    got = check_of(rewrite(suite, {"permissions": unlisted_rules(rules, 5)}))
    assert got.status == FAILED
    assert got.detail.count("has a rule but rules.md does not list it") == 5, got.detail
    assert "more)" not in got.detail, got.detail


def test_a_file_the_net_blocks_but_rules_md_lists_is_fine_only_when_the_rules_leave_it_out(root):
    plan = with_files(plan_for(root, 2), ["src/util.py", "app/.env"], signals=[])
    suite = suite_of(plan)
    assert check_of(suite).status == PASSED
    bad = rewrite(suite, settings(allow=["Edit(/src/util.py)", "Edit(/app/.env)"]))
    got = check_of(bad)
    assert got.status == FAILED and "app/.env" in got.detail


def test_a_file_missing_from_the_rules_that_the_net_does_not_block_fails_the_check(root):
    plan = with_files(plan_for(root, 2), ["src/util.py", "src/other.py"], signals=[])
    suite = suite_of(plan)
    got = check_of(rewrite(suite, settings(allow=["Edit(/src/util.py)"])))
    assert got.status == FAILED and "src/other.py" in got.detail


def test_the_check_is_failed_not_passed_when_rules_md_cannot_be_read(root):
    suite = suite_of(plan_for(root, 2))
    got = check_of(edited(suite, RULES, None))
    assert got.status == FAILED and "rules.md" in got.detail


def test_a_failed_check_is_a_failed_check_of_the_suite_so_the_zip_would_be_refused(root):
    suite = rewrite(suite_of(plan_for(root, 2)), None)
    assert [c.name for c in check_suite(suite) if c.status == FAILED] == [CHECK]


# ---- what the page is shown ---------------------------------------------------------------------------------------------------------------------


def test_describe_gives_the_page_the_suggestion_without_a_path_to_parse(root):
    plan = with_files(plan_for(root, 2), ["src/util.py", "src/auth.py", "deploy/.env.example"], signals=[])
    suite = suite_of(plan)
    got = describe(suite, check_suite(suite))["permissions"]
    assert got["path"] == PERM and got["text"] == text(suite, PERM)
    assert got["allow"] == ["Edit(/src/util.py)"] and got["ask"] == ["Edit(/src/auth.py)"] and got["deny"] == list(perm.DENY_RULES)
    assert got["dropped"] == [{"file": "deploy/.env.example", "reason": perm.denied_by_net("deploy/.env.example")}]


def test_the_names_that_were_not_plain_are_counted_once_by_the_suite_and_are_in_no_rule(root):
    suite = suite_of(with_files(plan_for(root, 2), ["ok.py", "a*b.py", "c d.py"], signals=[]))
    shown = describe(suite, check_suite(suite))
    assert shown["left_out"] == 2 and shown["permissions"]["allow"] == ["Edit(/ok.py)"]
    assert "not_plain" not in shown["permissions"]


def test_the_file_is_listed_as_data_not_as_a_skill_or_a_script(root):
    suite = suite_of(plan_for(root, 2))
    roles = {f["path"]: f["role"] for f in describe(suite, check_suite(suite))["files"]}
    assert roles[PERM] == "data"


def test_the_skills_token_total_does_not_count_the_data_file(root):
    plan = plan_for(root, 2)
    suite = suite_of(plan)
    skills = describe(suite, check_suite(suite))["skills_tokens"]
    only = sum(-(-len(b) // 4) for p, b in suite.files.items() if p.endswith("/SKILL.md"))
    assert skills == only


# ---- over HTTP, in the zip and in the library ------------------------------------------------------------------------------------------------


def test_the_route_carries_the_suggestion_for_a_real_plan_and_every_check_passes(make):
    env = make(answers_for())
    doc = approved(env)
    body = env.client.get(f"/api/plans/{doc['id']}/suite").json()
    name = body["name"]
    assert body["permissions"]["path"] == f"skills/{name}/files/suggested-permissions.json"
    assert [c for c in body["checks"] if c["status"] == FAILED] == []
    assert next(c for c in body["checks"] if c["name"] == CHECK)["status"] == "passed"
    rows = {f["path"]: f for f in body["files"]}
    assert rows[body["permissions"]["path"]]["text"] == body["permissions"]["text"]


def test_the_download_route_hands_out_the_file(make):
    env = make(answers_for())
    doc = approved(env)
    r = env.client.get(f"/api/plans/{doc['id']}/suite.zip")
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert any(n.endswith("/files/suggested-permissions.json") for n in z.namelist())


def test_saving_the_suite_keeps_the_file_byte_for_byte(make, root):
    env = make([])
    doc = approved_for(env, root)
    assert save(env, doc["id"]).status_code == 200
    _version, kept = plugins(env).read(name_of(doc))
    body = env.client.get(f"/api/plans/{doc['id']}/suite").json()
    assert kept[body["permissions"]["path"]] == body["permissions"]["text"].encode("utf-8")
