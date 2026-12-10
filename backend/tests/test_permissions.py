"""Slice BM (Task Conductor step C3, second part): the permission suggestion made from an approved plan. Offline, no model, nothing applied.

The rules are PURE: a list of the files the plan allows (the same list `rules.md` shows and the hook enforces) and which of them are sensitive go in; three lists of settings rules come out.
`allow` is `Edit(/<file>)` for a file that is not sensitive, `ask` is the same rule for a sensitive one (Claude Code's own order is deny, then ask, then allow, so an `ask` rule wins over an
`allow` rule: seen in a real Claude Code run, docs/permission-suggestions.md), and `deny` is a fixed general net for secrets. A file the net would block is left out and said, because a
deny rule wins and listing it would promise something that cannot happen. The suite and its check are in test_suite_permissions.py."""

from __future__ import annotations

import json
import re

import pytest
from test_suite import plan_for, root  # noqa: F401  (root is a pytest fixture)

from skillforge.conductor import permissions as perm
from skillforge.conductor.models import Reach, Signal

# ---- the rule's shape -------------------------------------------------------------------------------------------------------------------


def test_a_file_becomes_one_edit_rule_in_the_form_that_means_the_project_folder():
    got = perm.suggest(["src/util.py"])
    assert got.allow == ("Edit(/src/util.py)",) and got.ask == ()


def test_the_rule_for_a_name_is_made_by_one_function():
    assert perm.rule("docs/a-b_c.v2.md") == "Edit(/docs/a-b_c.v2.md)"


def test_a_file_that_is_listed_goes_to_exactly_one_of_allow_ask_or_dropped():
    names = ["src/util.py", "src/auth.py", "deploy/.env.example", "docs/readme.md"]
    got = perm.suggest(names, sensitive={"src/auth.py"})
    seen = [*got.allow_files, *got.ask_files, *(n for n, _ in got.dropped)]
    assert sorted(seen) == sorted(names) and len(seen) == len(set(seen))
    assert got.allow_files == ("docs/readme.md", "src/util.py") and got.ask_files == ("src/auth.py",)
    assert [n for n, _ in got.dropped] == ["deploy/.env.example"]


def test_a_sensitive_file_is_asked_about_not_allowed():
    got = perm.suggest(["src/auth.py", "src/util.py"], sensitive={"src/auth.py"})
    assert "Edit(/src/auth.py)" in got.ask and "Edit(/src/auth.py)" not in got.allow
    assert got.allow == ("Edit(/src/util.py)",)


def test_a_name_called_sensitive_that_is_not_listed_adds_nothing():
    got = perm.suggest(["src/util.py"], sensitive={"src/auth.py", "other.py"})
    assert got.ask == () and got.ask_files == () and got.allow == ("Edit(/src/util.py)",)


def test_the_lists_are_sorted_and_the_same_input_gives_the_same_bytes():
    names = ["z.py", "a.py", "m/b.py", "m/a.py"]
    one, two = perm.suggest(names, {"z.py"}), perm.suggest(list(reversed(names)), {"z.py"})
    assert one.allow_files == ("a.py", "m/a.py", "m/b.py") and one.text() == two.text()


def test_the_same_name_listed_twice_is_one_rule():
    got = perm.suggest(["a.py", "a.py", "b.py"])
    assert got.allow == ("Edit(/a.py)", "Edit(/b.py)")


# ---- only plain names ever become a rule -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["a*b.py", "x y.py", "[x].py", "a?.py", "!a.py", "#a.py", "a\\b.py", "../x.py", "/abs.py", "C:/x.py", "a`b.py", "x\ny.py", "trail.py\n", "dir/..", "~/a.py", "a(b).py", "a)b.py", "é.py", "", " lead.py", "ends.", "a//b.py"],
)
def test_a_name_that_is_not_plain_never_becomes_a_rule_and_is_counted(name):
    got = perm.suggest(["ok/file-1.py", name])
    assert got.allow == ("Edit(/ok/file-1.py)",) and got.not_plain == 1 and got.ask == () and got.dropped == ()
    assert name == "" or all(name not in rule for rule in (*got.allow, *got.ask))


def test_no_rule_made_from_a_name_can_hold_a_character_that_changes_what_a_rule_means():
    names = ["src/a.py", "src/@types/a+b.ts", "docs/v1.2-final_x.md", "a-b/c_d/e.f.g"]
    got = perm.suggest(names)
    for rule in (*got.allow, *got.ask):
        inner = re.fullmatch(r"Edit\(/([A-Za-z0-9_./@+-]+)\)", rule)
        assert inner is not None, rule
        assert not set(inner.group(1)) & set("*?[]!#\\ \t\n(),;:\"'`")


# ---- the fixed net of secrets ---------------------------------------------------------------------------------------------------------


def test_the_deny_net_is_four_patterns_each_as_a_read_and_an_edit_rule():
    assert perm.DENY_PATTERNS == ("**/.env", "**/.env.*", "**/*.pem", "**/*.key")
    assert perm.DENY_RULES == (
        "Read(**/.env)", "Edit(**/.env)", "Read(**/.env.*)", "Edit(**/.env.*)", "Read(**/*.pem)", "Edit(**/*.pem)", "Read(**/*.key)", "Edit(**/*.key)",
    )


def test_the_deny_list_is_the_net_whatever_the_plan_holds():
    for names in ([], ["a.py"], ["src/auth.py", "x.py"]):
        assert perm.suggest(names, set(names)).deny == perm.DENY_RULES


@pytest.mark.parametrize(
    "name",
    [".env", "sub/.env", ".env.local", "deploy/.env.example", "config/.env.production", "keys/server.pem", "server.pem", "x.key", "a/b/c.key", ".env/config.json", "keys.pem/readme.md", ".ENV", "Keys/SERVER.PEM", "deploy/.Env.Local"],
)
def test_a_file_the_net_would_block_is_dropped_with_the_pattern_that_blocks_it(name):
    got = perm.suggest([name, "src/ok.py"])
    assert got.allow == ("Edit(/src/ok.py)",) and got.ask == ()
    [(dropped, why)] = got.dropped
    assert dropped == name and ("**/.env" in why or "**/*.pem" in why or "**/*.key" in why)


@pytest.mark.parametrize(
    "name", ["src/envelope.py", "docs/environment.md", "env.py", "src/dotenv.py", "keyboard.py", "src/foo.pem.py", "src/key.py", "pem.txt", "a.keys", "src/.environment", "my.env.py"],
)
def test_a_file_that_only_looks_like_a_secret_is_not_dropped(name):
    got = perm.suggest([name])
    assert got.allow == (f"Edit(/{name})",) and got.dropped == ()


def test_a_sensitive_file_the_net_blocks_is_dropped_not_asked():
    got = perm.suggest(["deploy/.env.example"], sensitive={"deploy/.env.example"})
    assert got.ask == () and got.allow == () and [n for n, _ in got.dropped] == ["deploy/.env.example"]


def test_the_reason_for_a_dropped_file_names_the_net_and_says_deny_wins():
    why = perm.denied_by_net("sub/.env")
    assert why is not None and "**/.env" in why
    assert perm.denied_by_net("src/ok.py") is None


# ---- the settings text -----------------------------------------------------------------------------------------------------------------


def test_the_text_is_settings_json_with_the_three_lists_in_order_and_a_final_newline():
    got = perm.suggest(["a.py", "src/auth.py"], {"src/auth.py"})
    text = got.text()
    assert text.endswith("\n") and not text.endswith("\n\n")
    data = json.loads(text)
    assert list(data) == ["permissions"] and list(data["permissions"]) == ["allow", "ask", "deny"]
    assert data["permissions"]["allow"] == ["Edit(/a.py)"] and data["permissions"]["ask"] == ["Edit(/src/auth.py)"]
    assert data["permissions"]["deny"] == list(perm.DENY_RULES)


def test_empty_lists_are_written_as_empty_lists_not_left_out():
    data = json.loads(perm.suggest([]).text())
    assert data["permissions"]["allow"] == [] and data["permissions"]["ask"] == []


def test_the_text_holds_nothing_but_the_rules():
    got = perm.suggest(["a.py"])
    assert set(json.loads(got.text())) == {"permissions"}
    assert "$schema" not in got.text()


# ---- from a plan: which files are sensitive -------------------------------------------------------------------------------------------


def with_files(plan, files, *, signals=None):
    changed = plan.model_copy(update={"reach": [Reach(target="t", files_reached=list(files), tests_tied=[], risk="low", possible=0)], "mentions": []})
    if signals is not None:
        changed = changed.model_copy(update={"tier": changed.tier.model_copy(update={"signals": signals})})
    return changed


def test_the_files_the_sizing_called_sensitive_are_found_by_the_one_definition_it_uses(root):
    files = ["src/util.py", "src/auth.py", "db/migrations/001.sql", ".github/workflows/ci.yml", "src/payment_api.py", "deploy/terraform/main.tf", "docs/readme.md"]
    plan = with_files(plan_for(root, 2), files, signals=[])
    assert perm.sensitive_names(plan, sorted(files)) == {"src/auth.py", "db/migrations/001.sql", ".github/workflows/ci.yml", "src/payment_api.py", "deploy/terraform/main.tf"}


def test_a_file_the_person_marked_with_a_pattern_is_sensitive_because_the_plan_kept_that_signal(root):
    signal = Signal(name="sensitive code", floor=3, evidence="src/legacy_ledger.py matches your pattern 'src/legacy*'")
    plan = with_files(plan_for(root, 2), ["src/legacy_ledger.py", "src/util.py"], signals=[signal])
    assert perm.sensitive_names(plan, ["src/legacy_ledger.py", "src/util.py"]) == {"src/legacy_ledger.py"}


def test_a_signal_about_a_file_that_is_not_on_the_list_adds_nothing(root):
    signal = Signal(name="sensitive code", floor=3, evidence="src/other.py matches your pattern 'src/*'")
    plan = with_files(plan_for(root, 2), ["src/util.py"], signals=[signal])
    assert perm.sensitive_names(plan, ["src/util.py"]) == set()


def test_only_signals_called_sensitive_code_count(root):
    signals = [
        Signal(name="risk you named", floor=3, evidence='src/util.py you said: "careful"'),
        Signal(name="size of the change", floor=2, evidence="src/util.py reaches 20 files"),
    ]
    plan = with_files(plan_for(root, 2), ["src/util.py"], signals=signals)
    assert perm.sensitive_names(plan, ["src/util.py"]) == set()


def test_what_a_signal_says_after_the_name_cannot_make_another_file_sensitive(root):
    signal = Signal(name="sensitive code", floor=3, evidence="src/a.py has 'auth' in its path src/b.py")
    plan = with_files(plan_for(root, 2), ["src/a.py", "src/b.py"], signals=[signal])
    assert perm.sensitive_names(plan, ["src/a.py", "src/b.py"]) == {"src/a.py"}
