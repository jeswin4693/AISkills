"""Slice AV, task 9: the install proven in a REAL container (docs/install-packages.md). Skipped unless a Linux sandbox with the Python and Node images exists on this machine (see
docs/sandbox-wsl.md). The scripted tests of test_install.py and test_checks.py can only assume what pip, npm and the locked containers really do; these show it.

Two groups:

* **No internet needed.** Each test builds its own inputs in a temp folder: a hand-made wheel, a source archive whose `setup.py` writes a marker file, an npm tarball whose `postinstall`
  writes one. pip is told (by its own environment variables) to use only a local folder, so the real install code runs end to end and only the registry is replaced.
* **With the internet**, only when `SKILLFORGE_LIVE_NETWORK=1`: the same flow against the real pypi.org and registry.npmjs.org.

Every "the marker does not exist" claim has a CONTROL: the same container is made to run the same code with the protection off, and the marker must then appear. Without it a test would pass
even if the marker could never have been written.
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import subprocess
import tarfile
import time
import zipfile
from pathlib import Path

import pytest
from test_checks import by_id, project, propose

import skillforge.conductor.install as install_module
from skillforge.conductor.checks import TEST_LIMITS, SandboxCheckRunner, run_checks
from skillforge.conductor.install import ASSETS, KINDS, NODE_INSTALL_SCRIPT, PY_INSTALL_SCRIPT, PackageInstaller
from skillforge.conductor.install_cache import InstallCache, measure
from skillforge.sandbox import INSTALL_LIMITS, Mount, SandboxUnavailable, Watch, probe_sandbox

PYTHON, NODE = KINDS["python"].image, KINDS["node"].image
network = pytest.mark.skipif(os.environ.get("SKILLFORGE_LIVE_NETWORK") != "1", reason="needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it")


@pytest.fixture(scope="module")
def runner():
    sandbox = probe_sandbox()
    if not sandbox.available:
        pytest.skip(f"no Linux sandbox on this machine: {sandbox.reason}")
    return SandboxCheckRunner()


class Box:
    """The real runner, with two things changed for a test and nothing else: the install container may be given a folder of wheels (and pip told to use ONLY it, so no registry is needed), and
    its command may be replaced. Every flag, mount, limit and watch is the real code's."""

    def __init__(self, real, *, wheels: Path | None = None, argv: tuple[str, ...] | None = None) -> None:
        self.real, self.wheels, self.argv = real, wheels, argv

    def status(self):
        return self.real.status()

    def __call__(self, *args, **kwargs):
        return self.real(*args, **kwargs)

    def install(self, image, mounts, argv, limits, *, workdir, env, watch):
        if self.wheels is not None:
            mounts = (*mounts, Mount(self.wheels, "/wheels"))
            env = {**env, "PIP_NO_INDEX": "1", "PIP_FIND_LINKS": "/wheels"}
        return self.real.install(image, mounts, self.argv or argv, limits, workdir=workdir, env=env, watch=watch)


def run_install(runner, image, inputs: Path, out: Path, script: str, env=None, watch=None):
    """One command in the real install container, with the three folders the installer gives it (`/in`, `/tools`, `/out`): for a test that needs to see what the container wrote."""
    tools = out.parent / "tools"
    tools.mkdir(exist_ok=True)
    for name in ("copy_tree.py", "copy_tree.js"):
        (tools / name).write_bytes((ASSETS / name).read_bytes())
    mounts = (Mount(inputs, "/in"), Mount(tools, "/tools"), Mount(out, "/out", writable=True))
    try:
        return runner.install(image, mounts, ("sh", "-c", script), INSTALL_LIMITS, workdir="/tmp", env=env or {}, watch=watch)
    except SandboxUnavailable as exc:  # the image has not been pulled: the message carries the command
        pytest.skip(str(exc))


def installed(result):
    """An install that could not run because an image is missing is a skip, not a failure of the code under test."""
    if result.status != "passed" and "is not on this machine yet" in result.detail:
        pytest.skip(result.detail)
    return result


# ---- inputs built by hand ---------------------------------------------------------------------------------------------------------------------


def make_wheel(folder: Path, name: str = "fixturepkg", version: str = "1.0", extra: dict[str, bytes] | None = None) -> Path:
    """A wheel is a zip of the package, a `.dist-info` folder (METADATA, WHEEL) and a RECORD that lists every file with its hash."""
    dist = f"{name}-{version}.dist-info"
    files: dict[str, bytes] = {
        f"{name}/__init__.py": b'VALUE = "from-the-wheel"\n',
        f"{dist}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n".encode(),
        f"{dist}/WHEEL": b"Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        **(extra or {}),
    }
    record = []
    for path, raw in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
        record.append(f"{path},sha256={digest},{len(raw)}")
    record.append(f"{dist}/RECORD,,")
    files[f"{dist}/RECORD"] = ("\n".join(record) + "\n").encode()
    wheel = folder / f"{name}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, raw in files.items():
            archive.writestr(path, raw)
    return wheel


def add_to_tar(archive: tarfile.TarFile, files: dict[str, str]) -> None:
    for path, text in files.items():
        raw = text.encode()
        info = tarfile.TarInfo(path)
        info.size = len(raw)
        archive.addfile(info, io.BytesIO(raw))


def make_sdist(folder: Path, name: str = "fixturesrc", version: str = "1.0") -> Path:
    """A SOURCE archive, which pip would have to BUILD: it names an in-tree build backend (PEP 517) whose module writes a marker into /out, the one folder the install container may write, the
    moment pip imports it. It needs no setuptools and no network, so the only thing between this code and a run is pip's refusal to build."""
    path = folder / f"{name}-{version}.tar.gz"
    with tarfile.open(path, "w:gz") as archive:
        add_to_tar(archive, {
            f"{name}-{version}/pyproject.toml": '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n',
            f"{name}-{version}/backend.py": 'open("/out/ran-build-backend", "w").write("ran")\n\n\ndef build_wheel(wheel_directory, config_settings=None, metadata_directory=None):\n    raise SystemExit("this fixture builds nothing")\n',
            f"{name}-{version}/PKG-INFO": f"Metadata-Version: 1.0\nName: {name}\nVersion: {version}\n",
        })
    return path


def make_npm_tarball(folder: Path) -> Path:
    """An npm package whose `postinstall` script writes a marker into /out."""
    path = folder / "fixturenpm-1.0.0.tgz"
    package_json = (
        '{"name": "fixturenpm", "version": "1.0.0", "main": "index.js", '
        '"scripts": {"postinstall": "node -e \\"require(\'fs\').writeFileSync(\'/out/ran-postinstall\', \'ran\')\\""}}\n'
    )
    with tarfile.open(path, "w:gz") as archive:
        add_to_tar(archive, {"package/package.json": package_json, "package/index.js": 'module.exports = "from-the-tarball";\n'})
    return path


USES_PKG = "import unittest\n\nimport fixturepkg\n\n\nclass Uses(unittest.TestCase):\n    def test_value(self):\n        self.assertEqual(fixturepkg.VALUE, 'from-the-wheel')\n"


# ---- no internet needed ------------------------------------------------------------------------------------------------------------------------


def test_a_wheel_is_installed_by_the_real_script_saved_and_importable_in_the_box_with_no_network(tmp_path, runner):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    make_wheel(wheels)
    root = project(tmp_path, {"requirements.txt": "fixturepkg==1.0\n", "test_it.py": USES_PKG, "app.py": "x = 1\n"})
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), Box(runner, wheels=wheels))

    first = installed(installer.install("python", root, ""))
    assert first.status == "passed", first.detail
    assert first.info["from_cache"] is False and "wheels only" in first.detail
    site = first.mounts[0].host
    assert (site / "fixturepkg" / "__init__.py").read_text(encoding="utf-8") == 'VALUE = "from-the-wheel"\n'  # saved by the container's copier, as plain files
    assert (site / "fixturepkg-1.0.dist-info" / "METADATA").is_file()
    stage = tmp_path / "installs-in"
    assert not stage.exists() or list(stage.iterdir()) == []  # the inputs staged for the container are gone

    report = run_checks(root, propose(root, {"app.py": "x = 2\n"}), "python-unittest", runner, tmp_path / "work" / "copy", installer=installer)
    checks = by_id(report)
    assert checks["packages"].status == "passed" and "Used the saved install" in checks["packages"].detail, checks["packages"]  # the second use needs no container
    assert checks["tests"].status == "passed", checks["tests"]  # the test box (no network) imported the package through /deps
    assert report.tests["before"]["ran"] == 1 and report.outcome == "nothing_found", report.as_dict()


def test_the_install_container_is_the_locked_box_with_one_writable_folder(tmp_path, runner):
    inputs, out = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    out.mkdir()
    script = "id -u > /out/who; (touch /etc/x 2>/dev/null && echo wrote-etc || echo no-etc) >> /out/who; (touch /in/x 2>/dev/null && echo wrote-in || echo no-in) >> /out/who"
    run = run_install(runner, PYTHON, inputs, out, script)
    assert run.result.exit_code == 0, run.result.stderr
    assert (out / "who").read_text(encoding="utf-8").split() == ["65534", "no-etc", "no-in"]  # nobody, a read-only root, a read-only /in


def test_a_source_only_package_is_refused_and_its_build_code_never_runs(tmp_path, runner):
    inputs, out = tmp_path / "in", tmp_path / "out"
    (inputs / "wheels").mkdir(parents=True)
    out.mkdir()
    (inputs / "requirements.txt").write_text("fixturesrc==1.0\n", encoding="utf-8")
    make_sdist(inputs / "wheels")
    env = {**KINDS["python"].env, "PIP_NO_INDEX": "1", "PIP_FIND_LINKS": "/in/wheels"}

    run = run_install(runner, PYTHON, inputs, out, PY_INSTALL_SCRIPT, env=env)  # the exact script the installer runs
    assert run.result.exit_code not in (0, None), run.result.stdout
    assert "fixturesrc" in run.result.stderr + run.result.stdout  # pip says which package it found no wheel for
    assert not (out / "ran-build-backend").exists() and not (out / "site").exists()

    # The control: the SAME script with the one flag removed. pip then builds the archive, so its code runs and the marker appears. That shows the marker above was absent because of the flag,
    # not because the code could never have run here.
    without = PY_INSTALL_SCRIPT.replace("--only-binary=:all: ", "")
    assert without != PY_INSTALL_SCRIPT
    control = tmp_path / "control"
    control.mkdir()
    run_install(runner, PYTHON, inputs, control, without, env=env)
    assert (control / "ran-build-backend").read_text(encoding="utf-8") == "ran"


def test_npm_with_scripts_switched_off_installs_the_package_and_never_runs_its_postinstall(tmp_path, runner):
    inputs = tmp_path / "in"
    inputs.mkdir()
    make_npm_tarball(inputs)
    (inputs / "package.json").write_text('{"name": "fixture", "version": "1.0.0"}\n', encoding="utf-8")
    # The REAL script, changed only to install the local tarball (and to need no registry): its flags are the ones a person's install gets, so a change to them is seen here.
    script = NODE_INSTALL_SCRIPT.replace("cp /in/package.json /in/package-lock.json /tmp/work/", "cp /in/package.json /tmp/work/").replace("npm ci", "npm install /in/fixturenpm-1.0.0.tgz --offline")
    assert script != NODE_INSTALL_SCRIPT and "--ignore-scripts" in script and "/in/package-lock.json" not in script

    out = tmp_path / "out"
    out.mkdir()
    run = run_install(runner, NODE, inputs, out, script)
    assert run.result.exit_code == 0, run.result.stderr + run.result.stdout
    assert (out / "node_modules" / "fixturenpm" / "index.js").is_file()  # the package is there
    assert not (out / "ran-postinstall").exists()  # its install script was not run

    control = tmp_path / "control"  # the same script with scripts allowed: the same package writes its marker
    control.mkdir()
    run = run_install(runner, NODE, inputs, control, script.replace("--ignore-scripts ", ""))
    assert run.result.exit_code == 0, run.result.stderr + run.result.stdout
    assert (control / "ran-postinstall").read_text(encoding="utf-8") == "ran"


def test_the_real_copier_in_the_real_node_box_leaves_out_what_this_system_cannot_load_and_never_follows_a_link(tmp_path, runner):
    """What the copier's unit tests cannot show on a Windows machine, in the real container (Linux, glibc): a package for the OTHER libc is left out, and a `package.json` that is a link is not followed to
    a manifest elsewhere (it is skipped, and the package is kept). The tree is built INSIDE the container, where links and a libc exist; the copier is the real one, run the way the installer runs it."""
    inputs, out = tmp_path / "in", tmp_path / "out"
    inputs.mkdir()
    out.mkdir()
    script = (
        "set -e; mkdir -p /tmp/nm/gnu /tmp/nm/musl /tmp/nm/plain /tmp/nm/linked /tmp/nm/@s/other; "
        """echo '{"libc":["glibc"]}' > /tmp/nm/gnu/package.json; echo '{"libc":["musl"]}' > /tmp/nm/musl/package.json; """
        """echo '{"name":"plain"}' > /tmp/nm/plain/package.json; echo '{"os":["plan9"]}' > /tmp/foreign.json; ln -s /tmp/foreign.json /tmp/nm/linked/package.json; """
        """echo '{"libc":["musl"]}' > /tmp/nm/@s/other/package.json; """
        "for d in gnu musl plain linked @s/other; do echo x > /tmp/nm/$d/index.js; done; "
        "node /tools/copy_tree.js /tmp/nm /out/dst"
    )
    run = run_install(runner, NODE, inputs, out, script)
    assert run.result.exit_code == 0, run.result.stderr + run.result.stdout
    kept = {str(p.relative_to(out / "dst")).replace("\\", "/") for p in (out / "dst").rglob("*") if p.is_file()}
    assert kept == {"gnu/index.js", "gnu/package.json", "plain/index.js", "plain/package.json", "linked/index.js"}  # the musl ones are out, the link was not followed
    assert run.result.stdout.strip().splitlines()[-2:] == ["NOT FOR THIS SYSTEM 2", "COPIED 5 SKIPPED 1"]


def test_the_box_with_the_packages_mounted_cannot_write_to_them_and_has_no_network(tmp_path, runner):
    deps = tmp_path / "deps"
    deps.mkdir()
    (deps / "marker.txt").write_text("x", encoding="utf-8")
    root = project(tmp_path, {"a.py": "x = 1\n"})
    probe = (
        "import socket\n"
        "for label, path in (('NEW', '/deps/new.txt'), ('OVERWRITE', '/deps/marker.txt')):\n"
        "    try:\n        open(path, 'w')\n        print(label, 'WRITTEN')\n    except OSError as e:\n        print(label, 'BLOCKED', e.errno)\n"
        "try:\n    socket.create_connection(('1.1.1.1', 80), timeout=3)\n    print('SOCKET CONNECTED')\nexcept OSError as e:\n    print('SOCKET BLOCKED', e.errno)\n"
    )
    result = runner(PYTHON, root, ["python", "-c", probe], TEST_LIMITS, mounts=[Mount(deps, "/deps")], env={"PYTHONPATH": "/deps"})
    assert result.exit_code == 0, result.stderr
    lines = result.stdout.strip().split("\n")
    assert lines[:2] == ["NEW BLOCKED 30", "OVERWRITE BLOCKED 30"], result.stdout  # 30 is "read-only file system"
    assert len(lines) == 3 and lines[2].startswith("SOCKET BLOCKED"), result.stdout
    assert "WRITTEN" not in result.stdout and "CONNECTED" not in result.stdout
    assert not (deps / "new.txt").exists() and (deps / "marker.txt").read_text(encoding="utf-8") == "x"


def running_installs(runner) -> str:
    status = runner.status()  # warms the probe
    assert status[0]
    prefix = runner._current().prefix
    done = subprocess.run([*prefix, "ps", "-q", "--filter", "name=skillforge-install"], capture_output=True, timeout=30)
    return done.stdout.decode("utf-8", "ignore").replace("\x00", "").strip()


def test_an_install_that_writes_past_the_bound_is_killed_and_nothing_is_kept(tmp_path, runner, monkeypatch):
    monkeypatch.setattr(install_module, "ENTRY_MAX_BYTES", 5_000_000)  # the real bound is 600 MB: a small one shows the same code path with a 40 MB write
    flood = ("sh", "-c", "dd if=/dev/zero of=/out/big bs=1M count=40 2>/dev/null; sleep 120")  # writes past the bound, then would run on for two minutes
    root = project(tmp_path, {"requirements.txt": "fixturepkg==1.0\n"})
    cache = InstallCache(tmp_path / "installs")
    installer = PackageInstaller(cache, Box(runner, argv=flood))

    started = time.monotonic()
    result = installed(installer.install("python", root, ""))
    elapsed = time.monotonic() - started

    assert result.status == "could_not_run" and "larger than 5 MB" in result.detail, result.detail
    assert elapsed < 100, f"the watch did not stop the container: {elapsed:.0f} s"  # the `sleep 120` was cut short
    assert list(cache.root.iterdir()) == []  # no entry, no private folder
    stage = tmp_path / "installs-in"
    assert not stage.exists() or list(stage.iterdir()) == []
    for _ in range(20):  # `docker run --rm` takes a moment to remove what was killed
        if not running_installs(runner):
            break
        time.sleep(1)
    assert running_installs(runner) == "", "an install container is still running"
    assert measure(tmp_path / "installs")[1] == 0  # nothing at all is left in the cache folder


# ---- with the internet --------------------------------------------------------------------------------------------------------------------------


@network
def test_a_pinned_package_is_installed_from_pypi_once_and_used_from_the_saved_copy_after(tmp_path, runner):
    test = "import unittest\n\nimport six\n\n\nclass T(unittest.TestCase):\n    def test_version(self):\n        self.assertEqual(six.__version__, '1.17.0')\n"
    root = project(tmp_path, {"requirements.txt": "six==1.17.0\n", "app.py": "x = 1\n", "test_six.py": test})
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)

    first = run_checks(root, propose(root, {"app.py": "x = 2\n"}), "python-unittest", runner, tmp_path / "work" / "one", installer=installer)
    packages = by_id(first)["packages"]
    if packages.status != "passed" and "is not on this machine yet" in packages.detail:
        pytest.skip(packages.detail)
    assert packages.status == "passed" and packages.detail.startswith("Installed 1 packages"), packages
    assert by_id(first)["tests"].status == "passed" and first.outcome == "nothing_found", first.as_dict()

    second = run_checks(root, propose(root, {"app.py": "x = 3\n"}), "python-unittest", runner, tmp_path / "work" / "two", installer=installer)
    assert "Used the saved install" in by_id(second)["packages"].detail and by_id(second)["tests"].status == "passed"


@network
def test_a_pinned_pytest_project_whose_change_breaks_one_test_is_tests_regressed_by_name(tmp_path, runner):
    files = {
        "requirements.txt": "pytest==8.3.4\n",
        "calc.py": "def add(a, b):\n    return a + b\n",
        "test_calc.py": "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n\n\ndef test_zero():\n    assert add(0, 0) == 0\n",
    }
    root = project(tmp_path, files)
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)
    report = run_checks(root, propose(root, {"calc.py": "def add(a, b):\n    return a - b\n"}), "python-pytest", runner, tmp_path / "work" / "copy", installer=installer)
    packages = by_id(report)["packages"]
    if packages.status != "passed" and "is not on this machine yet" in packages.detail:
        pytest.skip(packages.detail)
    assert packages.status == "passed", packages
    assert report.outcome == "tests_regressed", report.as_dict()
    assert report.tests["before"]["ran"] == 2 and report.tests["before"]["failed"] == []
    assert any("test_add" in name for name in report.tests["newly_failing"]) and not any("test_zero" in name for name in report.tests["newly_failing"]), report.tests


@network
def test_a_project_with_only_a_pyproject_installs_its_packages_and_test_group_and_never_builds_itself(tmp_path, runner):
    # Slice BC. The build backend named here does not exist: `pip install .` would fail on it, and a build would run its code. The check reads the lists and installs only those.
    pyproject = (
        '[build-system]\nrequires = ["setuptools"]\nbuild-backend = "no_such_backend.build"\n'
        '[project]\nname = "demo"\nversion = "1.0"\ndependencies = ["six==1.17.0"]\n'
        '[project.optional-dependencies]\ntest = ["pytest==8.3.4"]\ndocs = ["sphinx==7.0.0"]\n'
    )
    test = "import six\n\n\ndef test_six():\n    assert six.__version__ == '1.17.0'\n"
    root = project(tmp_path, {"pyproject.toml": pyproject, "app.py": "x = 1\n", "test_app.py": test})
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)
    report = run_checks(root, propose(root, {"app.py": "x = 2\n"}), "python-pytest", runner, tmp_path / "work" / "copy", installer=installer)
    packages = by_id(report)["packages"]
    if packages.status != "passed" and "is not on this machine yet" in packages.detail:
        pytest.skip(packages.detail)
    assert packages.status == "passed" and packages.detail.startswith("Installed 2 packages from pyproject.toml"), packages
    assert packages.detail.endswith("Left out of the install: docs."), packages  # sphinx was never asked for
    assert by_id(report)["tests"].status == "passed" and report.outcome == "nothing_found", report.as_dict()


@network
def test_a_real_lockfile_goes_through_npm_ci_and_node_test(tmp_path, runner):
    package_json = '{"name": "fixture", "version": "1.0.0", "dependencies": {"is-number": "7.0.0"}}\n'
    inputs, out = tmp_path / "lock-in", tmp_path / "lock-out"
    inputs.mkdir()
    out.mkdir()
    (inputs / "package.json").write_text(package_json, encoding="utf-8")
    ask = (  # a real lockfile comes from npm itself, in the one container that has a network
        "mkdir /tmp/w && cp /in/package.json /tmp/w/ && cd /tmp/w && npm install --package-lock-only --ignore-scripts --no-audit --no-fund --registry https://registry.npmjs.org/"
        " --userconfig /tmp/none-user --globalconfig /tmp/none-global --cache /tmp/npm-cache && cp package-lock.json /out/package-lock.json"
    )
    asked = run_install(runner, NODE, inputs, out, ask)
    assert asked.result.exit_code == 0, asked.result.stderr + asked.result.stdout

    test = "const test = require('node:test');\nconst assert = require('node:assert');\nconst isNumber = require('is-number');\n\ntest('is-number', () => {\n  assert.strictEqual(isNumber(5), true);\n});\n"
    root = project(tmp_path, {"package.json": package_json, "package-lock.json": (out / "package-lock.json").read_text(encoding="utf-8"), "index.js": "module.exports = 1;\n", "index.test.js": test})
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)
    report = run_checks(root, propose(root, {"index.js": "module.exports = 2;\n"}), "node-test", runner, tmp_path / "work" / "copy", installer=installer)
    packages = by_id(report)["packages"]
    if packages.status != "passed" and "is not on this machine yet" in packages.detail:
        pytest.skip(packages.detail)
    assert packages.status == "passed" and "npm ci --ignore-scripts" in packages.detail, packages
    assert by_id(report)["tests"].status == "passed" and report.outcome == "nothing_found", report.as_dict()


# ---- a project locked by Yarn or pnpm: the real tool's real file, the real registry, the real test box (slice BP) -----------------------------------

LOCK_FIXTURES = Path(__file__).parent / "fixtures" / "lockfiles"
TREE_TEST = (
    "const test = require('node:test');\nconst assert = require('node:assert');\n\n"
    "test('the packages sit where Node finds them', () => {\n"
    "  assert.strictEqual(require('semver/package.json').version, '5.7.3');\n"  # the top copy, which the project asked for
    "  require('make-dir');\n"  # needs its own semver 6 one folder down
    "  assert.strictEqual(require('is-odd')(3), true);\n"  # needs its own is-number 6 (while chokidar's chain wants is-number 7)
    "  assert.strictEqual(typeof require('debug'), 'function');\n"
    "  assert.strictEqual(typeof require('chokidar').watch, 'function');\n"
    "});\n"
)


@network
@pytest.mark.parametrize(("kind", "lock"), [("yarn1", "yarn.lock"), ("pnpm9", "pnpm-lock.yaml")])
def test_a_real_yarn_or_pnpm_project_is_installed_by_npm_ci_and_its_tests_run_in_the_box(tmp_path, runner, kind, lock):
    files = {name: (LOCK_FIXTURES / kind / name).read_text(encoding="utf-8") for name in ("package.json", lock)}
    root = project(tmp_path, {**files, "index.js": "module.exports = 1;\n", "index.test.js": TREE_TEST})
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)
    report = run_checks(root, propose(root, {"index.js": "module.exports = 2;\n"}), "node-test", runner, tmp_path / "work" / "copy", installer=installer)
    packages = by_id(report)["packages"]
    if packages.status != "passed" and "is not on this machine yet" in packages.detail:
        pytest.skip(packages.detail)
    assert packages.status == "passed" and f"{lock} was turned into an npm lockfile" in packages.detail and "npm ci --ignore-scripts" in packages.detail, packages
    assert by_id(report)["tests"].status == "passed" and report.outcome == "nothing_found", report.as_dict()
    saved = installer.install("node", root, "")  # the saved copy that the run just made
    assert saved.info["from_cache"] is True
    entry = saved.mounts[0].host
    assert not (entry / "fsevents").exists(), "a package for macOS only must not be in a copy the Linux test box is given"
    assert (entry / "semver" / "package.json").is_file() and (entry / "make-dir" / "node_modules" / "semver").is_dir()
