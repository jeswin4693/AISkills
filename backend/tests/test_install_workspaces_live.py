"""Slice BQ, task 6: npm workspaces proven in the REAL box (docs/npm-workspaces.md). Skipped unless a Linux sandbox with the Node image exists on this machine (docs/sandbox-wsl.md).

* **Docker only, no internet:** the real mounts of `workspaces.mounts_for` in the real test box, over a cache layout made by hand the way the installer leaves one. It shows what no scripted test can:
  that Node, started from a workspace package or from the root, finds a sibling by name, finds each package's OWN version of a package that differs from the hoisted one, and that none of it can
  be written to.
* **With the internet**, only when `SKILLFORGE_LIVE_NETWORK=1`: the real lockfile npm 10.9 wrote for three packages, the real `npm ci --ignore-scripts` in the real install container, our real copier
  and `node --test` in the real test box, through the page's own `run_checks`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_checks import by_id, project, propose
from test_install_live import NODE, installed, network, run_install, runner  # noqa: F401  (`runner` is a fixture: pytest finds it by name here)

from skillforge.conductor.checks import TEST_LIMITS, run_checks
from skillforge.conductor.install import PackageInstaller
from skillforge.conductor.install_cache import InstallCache
from skillforge.conductor.workspaces import Placed, mounts_for
from skillforge.sandbox import Mount
from tests.test_deps_workspaces import FIXTURE
from tests.test_deps_workspaces_managers import PNPM, YARN


def write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


def package(root: Path, rel: str, name: str, version: str = "1.0.0") -> None:
    write(root, rel + "/package.json", json.dumps({"name": name, "version": version}))
    write(root, rel + "/index.js", "module.exports = 1;\n")


def test_the_real_box_finds_siblings_and_each_packages_own_versions_through_the_mounts_and_cannot_write_to_them(tmp_path, runner):
    root = project(tmp_path, {
        "packages/a/package.json": '{"name": "@demo/a"}',
        "packages/a/index.js": "module.exports = { ms: require('ms/package.json').version, b: require('b') };\n",
        "packages/b/package.json": '{"name": "b"}',
        "packages/b/index.js": "module.exports = { ms: require('ms/package.json').version };\n",
        "packages/c/package.json": '{"name": "c"}',
    })
    cache = tmp_path / "cache"
    package(cache, "node_modules/ms", "ms", "2.0.0")  # the hoisted version
    for mount_point in ("b", "c", "@demo/a"):  # what the installer leaves where npm made a link: an empty folder for the box to mount over
        (cache / "node_modules" / mount_point).mkdir(parents=True)
    package(cache, "ws/packages/b/node_modules/ms", "ms", "2.1.3")  # the version `b` asked for, installed below it
    nested = cache / "ws" / "packages" / "b" / "node_modules"
    placed = [Placed("@demo/a", "packages/a", None), Placed("b", "packages/b", nested), Placed("c", "packages/c", None)]
    mounts = (Mount(cache / "node_modules", "/node_modules"), *mounts_for(root, placed))

    probe = (
        "const fs = require('fs');\n"
        "const out = { a: require('@demo/a'), ms: require('ms/package.json').version };\n"
        "const tries = { sibling: '/node_modules/b/new.txt', nestedPackage: '/node_modules/b/node_modules/ms/new.txt', fromSkill: '/skill/packages/b/node_modules/new.txt', hoisted: '/node_modules/ms/new.txt' };\n"
        "out.writes = {};\n"
        "for (const [label, path] of Object.entries(tries)) {\n"
        "  try { fs.writeFileSync(path, 'x'); out.writes[label] = 'WRITTEN'; } catch (e) { out.writes[label] = e.code; }\n"
        "}\n"
        "console.log(JSON.stringify(out));\n"
    )
    for folder, expected_ms in (("/skill/packages/c", "2.0.0"), ("/skill/packages/b", "2.1.3"), ("/skill", "2.0.0")):
        result = runner(NODE, root, ["node", "-e", probe], TEST_LIMITS, mounts=mounts, env={}, workdir=folder)
        if result.exit_code != 0 and "is not on this machine yet" in (result.stderr + result.stdout):
            pytest.skip(result.stderr)
        assert result.exit_code == 0, result.stderr + result.stdout
        got = json.loads(result.stdout.strip().splitlines()[-1])
        assert got["a"] == {"ms": "2.0.0", "b": {"ms": "2.1.3"}}, (folder, got)  # a sibling by name, with a's own and b's own versions of ms
        assert got["ms"] == expected_ms, (folder, got)  # what THIS folder gets for `ms`: its own nested one in b, the hoisted one elsewhere
        assert got["writes"] == {"sibling": "EROFS", "nestedPackage": "EROFS", "fromSkill": "EROFS", "hoisted": "EROFS"}, (folder, got)
    assert not list(tmp_path.rglob("new.txt"))  # nothing reached the host, in the project, the copy's folders or the cache


def test_the_real_copier_in_workspaces_mode_follows_no_link_and_looks_for_node_modules_only_outside_node_modules(tmp_path, runner):
    """The tree is built INSIDE the container (where links exist), the way npm leaves one: the root's `node_modules` with a link for a workspace package, the workspace package's own `node_modules`,
    a folder that is itself a link to somewhere else that has a `node_modules` (never followed), and a `node_modules` inside a `node_modules` (never looked into: it is part of a package)."""
    inputs, out = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    out.mkdir()
    script = (
        "set -e; mkdir -p /tmp/w/node_modules/ms /tmp/w/node_modules/ms/node_modules/inner /tmp/w/packages/b/node_modules/ms /tmp/w/packages/real/node_modules/x /tmp/outside/node_modules/leak; "
        "echo root > /tmp/w/node_modules/ms/index.js; echo inner > /tmp/w/node_modules/ms/node_modules/inner/index.js; echo nested > /tmp/w/packages/b/node_modules/ms/index.js; "
        "echo real > /tmp/w/packages/real/node_modules/x/index.js; echo leak > /tmp/outside/node_modules/leak/index.js; echo src > /tmp/w/packages/b/index.js; "
        "ln -s ../packages/b /tmp/w/node_modules/b; ln -s /tmp/outside /tmp/w/packages/linked; "
        "node /tools/copy_tree.js /tmp/w /out/dst --workspaces"
    )
    run = run_install(runner, NODE, inputs, out, script)
    assert run.result.exit_code == 0, run.result.stderr + run.result.stdout
    kept = {str(p.relative_to(out / "dst")).replace("\\", "/") for p in (out / "dst").rglob("*") if p.is_file()}
    assert kept == {
        "node_modules/ms/index.js", "node_modules/ms/node_modules/inner/index.js",  # the root's, with the package's own inner folder (it is part of the package)
        "ws/packages/b/node_modules/ms/index.js", "ws/packages/real/node_modules/x/index.js",  # each workspace package's, below `ws/<its folder>`
    }, kept
    assert "leak" not in "".join(kept) and not (out / "dst" / "node_modules" / "b").exists()  # no link was followed, and no mount point is the copier's business
    assert run.result.stdout.strip().splitlines()[-1].startswith("COPIED 4 SKIPPED"), run.result.stdout


@network
def test_a_real_npm_workspaces_project_is_installed_and_its_tests_run_in_the_box(tmp_path, runner):
    """The fixture is the real lockfile npm wrote for three packages: `@demo/a` needs `b` and `ms@2.0.0`, `b` needs `ms@2.1.3`, `c` needs `@demo/a` and `is-odd`. The tests start in `c`."""
    files = {rel: (FIXTURE / rel).read_text(encoding="utf-8") for rel in ("package.json", "package-lock.json", "packages/a/package.json", "packages/b/package.json", "packages/c/package.json")}
    test = (
        "const test = require('node:test');\nconst assert = require('node:assert');\n\n"
        "test('workspace packages see each other and their own versions of a package', () => {\n"
        "  const a = require('@demo/a');\n"
        "  assert.strictEqual(a.ms, '2.0.0');\n"  # a's own ms, the hoisted one
        "  assert.strictEqual(a.b.ms, '2.1.3');\n"  # b's own ms, installed below it
        "  assert.strictEqual(require('ms/package.json').version, '2.0.0');\n"
        "  assert.strictEqual(require('is-odd')(3), true);\n"
        "});\n\n"
        "test('a change proposed to a sibling is what its importers see', () => {\n"
        "  assert.strictEqual(require('@demo/a').b.changed, true);\n"
        "});\n"
    )
    sources = {
        "packages/a/index.js": "module.exports = { ms: require('ms/package.json').version, b: require('b') };\n",
        "packages/b/index.js": "module.exports = { ms: require('ms/package.json').version, changed: false };\n",
        "packages/c/c.test.js": test,
    }
    root = project(tmp_path, {**files, **sources})
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)
    edit = {"packages/b/index.js": "module.exports = { ms: require('ms/package.json').version, changed: true };\n"}
    report = run_checks(root, propose(root, edit), "node-test", runner, tmp_path / "work" / "copy", folder="packages/c", installer=installer)
    packages = by_id(report)["packages"]
    if packages.status != "passed" and "is not on this machine yet" in packages.detail:
        pytest.skip(packages.detail)
    assert packages.status == "passed" and "npm ci --ignore-scripts" in packages.detail and "workspace" in packages.detail, packages
    before, after = report.tests["before"], report.tests["after"]
    assert before["ran"] == 2 and after["ran"] == 2, report.as_dict()
    assert len(before["failed"]) == 1 and after["failed"] == [], report.as_dict()  # the first test passes both times; the second sees the change only AFTER it was made
    assert report.tests["newly_failing"] == [] and report.outcome == "nothing_found", report.as_dict()
    assert not (root / "packages" / "b" / "node_modules").exists()  # the person's folder was never touched
    saved = installer.install("node", root, "packages/c")  # the second look finds the saved copy, and still names the workspace packages
    assert saved.info["from_cache"] is True and [p.name for p in saved.workspaces] == ["@demo/a", "b", "c"]
    entry = saved.mounts[0].host
    assert not (entry / "b" / "index.js").exists() and not (entry / "@demo" / "a" / "index.js").exists()  # the cache holds an empty mount point where npm made a link, never a package's own files
    assert (saved.workspaces[1].nested / "ms" / "package.json").is_file()


@network
@pytest.mark.parametrize("fixture, lock, saying", [(YARN, "yarn.lock", "Yarn"), (PNPM, "pnpm-lock.yaml", "pnpm")])
def test_a_real_yarn_or_pnpm_workspaces_project_is_installed_and_its_tests_run_in_the_box(tmp_path, runner, fixture, lock, saying):
    """Slice BR. The fixtures are the lockfiles the REAL tools wrote (Yarn 1.22.22, pnpm 9.15.9) for the same three packages as npm's: the lockfile is turned into an npm one by our code, the unchanged
    `npm ci --ignore-scripts` installs it, and the tests start in `c`, which needs `@demo/a` (a sibling, written `workspace:^` for pnpm) and `is-odd`."""
    files = {p.relative_to(fixture).as_posix(): p.read_text(encoding="utf-8") for p in sorted(fixture.rglob("*")) if p.is_file()}
    assert lock in files and ("pnpm-workspace.yaml" in files) == (saying == "pnpm")
    test = (
        "const test = require('node:test');\nconst assert = require('node:assert');\n\n"
        "test('workspace packages see each other and their own versions of a package', () => {\n"
        "  const a = require('@demo/a');\n"
        "  assert.strictEqual(a.ms, '2.0.0');\n"
        "  assert.strictEqual(a.b.ms, '2.1.3');\n"
        "  assert.strictEqual(require('ms/package.json').version, '2.0.0');\n"
        "  assert.strictEqual(require('is-odd')(3), true);\n"
        "});\n\n"
        "test('a change proposed to a sibling is what its importers see', () => {\n"
        "  assert.strictEqual(require('@demo/a').b.changed, true);\n"
        "});\n"
    )
    sources = {
        "packages/a/index.js": "module.exports = { ms: require('ms/package.json').version, b: require('b') };\n",
        "packages/b/index.js": "module.exports = { ms: require('ms/package.json').version, changed: false };\n",
        "packages/c/c.test.js": test,
    }
    root = project(tmp_path, {**files, **sources})
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)
    edit = {"packages/b/index.js": "module.exports = { ms: require('ms/package.json').version, changed: true };\n"}
    report = run_checks(root, propose(root, edit), "node-test", runner, tmp_path / "work" / "copy", folder="packages/c", installer=installer)
    packages = by_id(report)["packages"]
    if packages.status != "passed" and "is not on this machine yet" in packages.detail:
        pytest.skip(packages.detail)
    assert packages.status == "passed" and "npm ci --ignore-scripts" in packages.detail and "workspace" in packages.detail, packages
    assert f"{lock} was turned into an npm lockfile" in packages.detail, packages
    before, after = report.tests["before"], report.tests["after"]
    assert before["ran"] == 2 and after["ran"] == 2, report.as_dict()
    assert len(before["failed"]) == 1 and after["failed"] == [], report.as_dict()
    assert report.tests["newly_failing"] == [] and report.outcome == "nothing_found", report.as_dict()
    assert not (root / "packages" / "b" / "node_modules").exists() and not (root / "node_modules").exists()
    saved = installer.install("node", root, "packages/c")
    assert saved.info["from_cache"] is True and [p.name for p in saved.workspaces] == ["@demo/a", "b", "c"]
    assert (saved.workspaces[1].nested / "ms" / "package.json").is_file()  # b's own ms, below it
