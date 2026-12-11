"""Slice BQ, task 4: the test box gets the workspace packages (`conductor/workspaces.py::mounts_for`, `sandbox/docker.py`, `conductor/checks.py`, docs/npm-workspaces.md).

npm joins workspace packages with symbolic links, and the cache holds none. So the box mounts, read-only, the COPY's folder of each workspace package at `/node_modules/<name>`, and the cached packages
npm installed below a workspace at BOTH places the package can be reached from: `/skill/<folder>/node_modules` and `/node_modules/<name>/node_modules` (measured: Node runs a package from where it
found it, so its own nested packages must be found beside that path). The sandbox accepts two narrow new shapes of mount target for this and refuses everything else as before.
"""

from __future__ import annotations

import random
import string
from pathlib import Path

import pytest

from skillforge.conductor.workspaces import MAX_DEPTH, MAX_WORKSPACES, Placed, mounts_for, name_ok
from skillforge.sandbox import Limits, Mount
from skillforge.sandbox import docker as box
from skillforge.sandbox.docker import MODULES_DEPTH
from tests.test_deps import folder_link

LIMITS = Limits(memory="256m", cpus="1", pids=64, timeout_s=10, tmpfs_size="16m")


def run_args(tmp_path: Path, mounts: list[Mount], prefix: tuple[str, ...] = ("docker",), wsl: bool = False) -> list[str]:
    project = tmp_path / "copy"
    project.mkdir(exist_ok=True)
    return box.docker_run_args("img:1", project, ["node", "t.js"], LIMITS, "name1", prefix=prefix, wsl_paths=wsl, mounts=mounts)


def volumes(args: list[str]) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args) if a == "-v"]


# ---- the targets the box accepts --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target",
    [
        "/node_modules/b",
        "/node_modules/@demo/a",
        "/node_modules/my.pkg",
        "/node_modules/a~b",
        "/node_modules/b/node_modules",
        "/node_modules/@demo/a/node_modules",
        "/skill/packages/b/node_modules",
        "/skill/frontend/packages/b/node_modules",
        "/skill/a/node_modules",
        "/skill/a/b/c/d/e/f/g/h/node_modules",
        "/skill/" + "x" * 100 + "/node_modules",
    ],
)
def test_the_shapes_a_workspace_needs_are_accepted(tmp_path: Path, target: str):
    folder = tmp_path / "x"
    folder.mkdir()
    assert any(v.endswith(f":{target}:ro") for v in volumes(run_args(tmp_path, [Mount(folder, target)])))


@pytest.mark.parametrize(
    "target",
    [
        "/skill/packages/b",  # not a node_modules folder
        "/skill/node_modules/x",  # something below it
        "/skill",
        "/skill/../etc/node_modules",
        "/skill/./a/node_modules",
        "/skill/.hidden/node_modules",
        "/skill/a b/node_modules",
        "/skill/a/b/c/d/e/f/g/h/i/node_modules",  # more than eight levels
        "/skill/" + "x" * 101 + "/node_modules",  # a folder name of 101 characters
        "/skill//a/node_modules",
        "/skill/a/node_modules/",
        "/skill/a/node_modules/x/node_modules",
        "/node_modules/../etc",
        "/node_modules/a/b",  # a second name that is not a node_modules
        "/node_modules/a/node_modules/b",
        "/node_modules/@/a",
        "/node_modules/@demo",
        "/node_modules/@demo/",
        "/node_modules/a b",
        "/node_modules/a:b",
        "/node_modules/a,b",
        "/node_modules/.a",
        "/node_modules/a/node_modules/",
        "/node_modules/" + "x" * 101,
        "/tmp/node_modules",
        "/etc/node_modules",
    ],
)
def test_everything_else_is_still_refused(tmp_path: Path, target: str):
    folder = tmp_path / "x"
    folder.mkdir()
    with pytest.raises(ValueError):
        run_args(tmp_path, [Mount(folder, target)])


def test_a_writable_mount_is_still_never_given_to_the_test_box(tmp_path: Path):
    folder = tmp_path / "x"
    folder.mkdir()
    with pytest.raises(ValueError):
        run_args(tmp_path, [Mount(folder, "/node_modules/b", writable=True)])


def test_the_reader_and_the_box_accept_exactly_the_same_package_names(tmp_path: Path):
    """The two rules live in two places on purpose (the sandbox does not import the reader). This pins that they agree BOTH ways, on names made at random and on the edges of the pattern: a name
    the reader lets through must never make the box refuse (the run would end in an error nobody chose), and a name the reader refuses must never reach the box."""
    folder = tmp_path / "x"
    folder.mkdir()
    rng = random.Random(7)
    alphabet = string.ascii_letters + string.digits + "._~-"
    names = ["a", "@s/n", "x" * 100, "@" + "s" * 100 + "/" + "n" * 100, "_a", "a.b", "a~", "node_modules", "@node_modules/a", "@a/node_modules", "a/node_modules", "node_modules/a"]
    for _ in range(400):
        part = lambda: rng.choice(string.ascii_letters + string.digits + "_") + "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))  # noqa: E731
        names.append(f"@{part()}/{part()}" if rng.random() < 0.4 else part())
    names += ["", "@", "@/a", "a/b", ".a", "-a", "~a", "a b", "x" * 101, "a\n", "@a/b/c", "@@a/b", "a/", "/a", "@a/"]
    def box_accepts(target: str) -> bool:
        try:
            run_args(tmp_path, [Mount(folder, target)])
            return True
        except ValueError:
            return False

    suffix = "/node_modules"
    for name in names:
        assert box_accepts(f"/node_modules/{name}{suffix}") == name_ok(name), name  # the packages below a package: the same names
        if name.endswith(suffix) and name_ok(name[: -len(suffix)]):
            assert box_accepts(f"/node_modules/{name}"), name  # by design: this IS the nested shape of the package before it, though it is not a package's name
        else:
            assert box_accepts(f"/node_modules/{name}") == name_ok(name), name
    assert name_ok("node_modules") is False and name_ok("@a/node_modules") is False and name_ok("a") is True


def test_a_workspace_folder_the_reader_accepts_is_a_target_the_box_accepts(tmp_path: Path):
    folder = tmp_path / "x"
    folder.mkdir()
    deepest = "/".join(["a" * 100] * (MAX_DEPTH + 3))  # a base of 3 folders and a workspace of MAX_DEPTH
    assert len(deepest.split("/")) == 7 <= 8
    run_args(tmp_path, [Mount(folder, f"/skill/{deepest}/node_modules")])


# ---- the mounts for a project -----------------------------------------------------------------------------------------------------------------


def placed(name: str, path: str, nested: Path | None = None) -> Placed:
    return Placed(name, path, nested)


def test_each_workspace_package_is_mounted_from_the_copy(tmp_path: Path):
    copy = tmp_path / "copy"
    (copy / "packages" / "b").mkdir(parents=True)
    (copy / "packages" / "a").mkdir(parents=True)
    got = mounts_for(copy, [placed("b", "packages/b"), placed("@demo/a", "packages/a")])
    assert [(m.host, m.target, m.writable) for m in got] == [(copy / "packages" / "a", "/node_modules/@demo/a", False), (copy / "packages" / "b", "/node_modules/b", False)]  # in one order, whatever the input's


def test_packages_below_a_workspace_are_mounted_where_both_paths_find_them(tmp_path: Path):
    copy, cached = tmp_path / "copy", tmp_path / "cache" / "ws" / "packages" / "b" / "node_modules"
    (copy / "packages" / "b").mkdir(parents=True)
    cached.mkdir(parents=True)
    got = mounts_for(copy, [placed("b", "packages/b", cached)])
    assert {(m.target, m.host) for m in got} == {
        ("/node_modules/b", copy / "packages" / "b"),
        ("/skill/packages/b/node_modules", cached),
        ("/node_modules/b/node_modules", cached),
    }
    assert (copy / "packages" / "b" / "node_modules").is_dir() and list((copy / "packages" / "b" / "node_modules").iterdir()) == []  # the mount point, empty, in the COPY


def test_no_mount_point_is_made_for_a_package_with_nothing_below_it(tmp_path: Path):
    copy = tmp_path / "copy"
    (copy / "packages" / "c").mkdir(parents=True)
    mounts_for(copy, [placed("c", "packages/c")])
    assert not (copy / "packages" / "c" / "node_modules").exists()


def test_a_folder_that_is_not_in_the_copy_is_an_error_in_words(tmp_path: Path):
    copy = tmp_path / "copy"
    copy.mkdir()
    with pytest.raises(OSError):
        mounts_for(copy, [placed("b", "packages/b", tmp_path)])


def test_a_mount_point_that_cannot_be_made_is_an_error_in_words(tmp_path: Path):
    """The folder for the packages below `b` cannot be made because the project has a FILE of that name there: said in fixed words, never as the file system's own message (it holds the path)."""
    copy = tmp_path / "copy"
    (copy / "packages" / "b").mkdir(parents=True)
    (copy / "packages" / "b" / "node_modules").write_text("a file, not a folder", encoding="utf-8")
    with pytest.raises(OSError) as raised:
        mounts_for(copy, [placed("b", "packages/b", tmp_path)])
    assert str(raised.value) == "A workspace package's folder could not be prepared for the test box."


def test_a_mount_point_that_is_a_link_is_refused(tmp_path: Path):
    """The copy never holds a link, but a folder that IS one must not become a mount point: the box would mount over wherever it leads."""
    copy, elsewhere = tmp_path / "copy", tmp_path / "elsewhere"
    (copy / "packages" / "b").mkdir(parents=True)
    elsewhere.mkdir()
    folder_link(copy / "packages" / "b" / "node_modules", elsewhere)
    with pytest.raises(OSError, match="could not be prepared"):
        mounts_for(copy, [placed("b", "packages/b", tmp_path)])


@pytest.mark.parametrize("path", ["../outside", "packages/../../outside", "/outside", "packages//b", "packages/./b", ".hidden", "packages/b c", "a:b", ""])
def test_a_folder_that_is_not_a_plain_name_below_the_copy_is_refused_before_anything_is_looked_up(tmp_path: Path, path: str):
    """A path that leaves the copy (`..`) or is not made of plain names must never become a mount, even if it names a real folder: the reader only ever gives plain names, and this is the second lock."""
    copy = tmp_path / "copy"
    (copy / "packages" / "b").mkdir(parents=True)
    (tmp_path / "outside").mkdir()
    (copy / ".hidden").mkdir()
    (copy / "packages" / "b c").mkdir()
    with pytest.raises(OSError, match="not in the copy"):
        mounts_for(copy, [placed("b", path, None)])


def test_a_folder_nested_deeper_than_the_box_accepts_is_an_error_in_words_and_not_a_value_error(tmp_path: Path):
    """Below `/skill` the box accepts at most `MODULES_DEPTH` folders. The reader allows a base of three and a list entry of four, so seven is the most a real project has; a deeper one (the
    function can be called with anything) must say so in fixed words, and never reach the box, whose own refusal is a `ValueError` that nothing at the call site expects."""
    copy = tmp_path / "copy"
    nested = tmp_path / "cache"
    nested.mkdir()
    for depth, ok in ((MODULES_DEPTH, True), (MODULES_DEPTH + 1, False)):
        folder = "/".join(f"d{i}" for i in range(depth))
        (copy / folder).mkdir(parents=True)
        if ok:
            assert len(mounts_for(copy, [placed("x", folder, nested)])) == 3
        else:
            with pytest.raises(OSError, match="nested too deeply"):
                mounts_for(copy, [placed("x", folder, nested)])
    assert not (copy / "/".join(f"d{i}" for i in range(MODULES_DEPTH + 1)) / "node_modules").exists()  # refused before a mount point was made
    deep_without_nested = "/".join(f"e{i}" for i in range(MODULES_DEPTH + 2))
    (copy / deep_without_nested).mkdir(parents=True)
    assert len(mounts_for(copy, [placed("y", deep_without_nested)])) == 1  # nothing is mounted below /skill for it, so the depth is no problem


def test_the_whole_command_of_the_largest_project_fits_the_command_line_of_windows(tmp_path: Path):
    """20 workspace packages, each with packages of its own, every name as long as the reader allows: every mount is a `-v` of the command line, and `wsl -d <distro> -- docker run ...` is one
    Windows command line, which ends at 32,767 characters. A package's NAME (the target in the box) is independent of its folder, so the names are made as long as they can be; the folders on
    this disk are short (a path over 259 characters cannot exist on Windows), and what they lack is added below, mount by mount, up to the longest path Windows allows."""
    copy, cache = tmp_path / "copy", tmp_path / "cache"
    items = []
    for i in range(MAX_WORKSPACES):
        folder = f"packages/w{i:02d}"
        (copy / folder).mkdir(parents=True)
        nested = cache / "ws" / folder / "node_modules"
        nested.mkdir(parents=True)
        items.append(placed(f"@{'s' * 100}/{'n' * 98}{i:02d}", folder, nested))
    mounts = mounts_for(copy, items)
    assert len(mounts) == 3 * MAX_WORKSPACES
    # The plain host path form, so this runs on Linux too (there is no drive letter to map there). The path in WSL form is a few characters longer per mount (`C:\` is `/mnt/c/`): the margin
    # below (30,000 of the 32,767) is far more than 61 mounts times that.
    args = run_args(tmp_path, [Mount(cache, "/node_modules"), *mounts], prefix=("wsl", "-d", "skillforge-ubuntu", "--", "docker"))
    longest_path = 259
    size = sum(len(part) + 1 for part in args) + sum(max(0, longest_path - len(str(m.host.resolve()))) for m in mounts)
    assert size < 30_000, size


def test_a_folder_spelled_differently_from_the_one_in_the_copy_is_not_given_to_the_box(tmp_path: Path):
    """On Windows `Packages/a` opens `packages/a`; the box must be given the folder under the name the project's own files use, or not at all."""
    copy = tmp_path / "copy"
    (copy / "packages" / "a").mkdir(parents=True)
    assert len(mounts_for(copy, [placed("a", "packages/a", None)])) == 1
    for wrong in ("Packages/a", "packages/A"):
        with pytest.raises(OSError):
            mounts_for(copy, [placed("a", wrong, None)])


# ---- slice BQ review: the command line has a limit, and the code now keeps to it ------------------------------------------------------------


def one_package(tmp_path: Path, name: str = "b", nested: bool = True) -> tuple[Path, list[Placed]]:
    copy = tmp_path / "copy"
    (copy / "packages" / "b").mkdir(parents=True)
    cache = tmp_path / "cache" / "ws" / "packages" / "b" / "node_modules"
    cache.mkdir(parents=True)
    return copy, [placed(name, "packages/b", cache if nested else None)]


def text_size(mounts) -> int:
    from skillforge.conductor import workspaces

    return sum(len(str(m.host)) + len(m.target) + workspaces.MOUNT_OVERHEAD for m in mounts)


def test_the_mounts_may_add_up_to_exactly_the_most_text_and_not_a_character_more(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Every mount is `-v host:target:ro` on the one Windows command line (32,767 characters, the paths on the disk can be 259 each): the total is bounded by code, in words, instead of being
    measured once for a worst case that a longer path (a system that allows long paths) would break."""
    from skillforge.conductor import workspaces

    copy, items = one_package(tmp_path)
    size = text_size(mounts_for(copy, items))
    monkeypatch.setattr(workspaces, "MOUNT_TEXT_MAX", size)
    assert len(mounts_for(copy, items)) == 3
    monkeypatch.setattr(workspaces, "MOUNT_TEXT_MAX", size - 1)
    with pytest.raises(OSError) as caught:
        mounts_for(copy, items)
    assert "too long" in str(caught.value) and str(copy) not in str(caught.value)


def test_the_longest_mount_text_that_is_allowed_still_fits_the_command_line_of_windows(tmp_path: Path):
    """The bound is only worth anything if the rest of the command fits beside it: the box's fixed part (measured here with the real argument builder, with the cache mount and the WSL prefix),
    a generous allowance for the test command and its environment, and the longer `/mnt/c/` form of each host path."""
    from skillforge.conductor import workspaces

    fixed = sum(len(part) + 1 for part in run_args(tmp_path, [Mount(tmp_path, "/node_modules")], prefix=("wsl", "-d", "skillforge-ubuntu", "--", "docker")))
    wsl_longer = 4 * 3 * MAX_WORKSPACES  # `C:\` is `/mnt/c/`: four more characters for each of the most mounts there can be (three for each package)
    allowance = 2_000  # the test command (a fixed command and a folder of at most a few hundred characters) and its environment variables
    assert fixed + workspaces.MOUNT_TEXT_MAX + wsl_longer + allowance < 32_767 - 1_000  # and a thousand characters to spare


def test_a_project_of_the_most_packages_with_ordinary_paths_is_well_inside_the_bound(tmp_path: Path):
    from skillforge.conductor import workspaces

    copy, cache = tmp_path / "copy", tmp_path / "cache"
    items = []
    for i in range(MAX_WORKSPACES):
        folder = f"packages/w{i:02d}"
        (copy / folder).mkdir(parents=True)
        nested = cache / "ws" / folder / "node_modules"
        nested.mkdir(parents=True)
        items.append(placed(f"pkg-{i:02d}", folder, nested))
    assert text_size(mounts_for(copy, items)) < workspaces.MOUNT_TEXT_MAX // 2
