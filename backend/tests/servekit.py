"""Small helpers for tests of `python -m skillforge serve` that must never really serve (slice CO).

`stub_server` swaps the four things `_run_serve` ends up starting for recorders: the folder handle (`Library`), the database and its sweeps
(`Builder.default`), the web app (`create_app`) and the listener (`uvicorn.run`). A test then asks what was called, and in what order.
Nothing here listens on a port, and the data folder is whatever the conftest's autouse fixture made in `tmp_path_factory`.

Slice CP: `serve` also takes a lock on `<data folder>/server.lock` (serverlock.py). Some tests that use this kit clear SKILLFORGE_DATA_DIR, and the folder is then the REAL one
of the person's computer, which no test may touch: so the lock is a recorder too (`Started.locks`), unless a test asks for the real one with `real_lock=True` (tests/test_server_lock.py).
"""

from __future__ import annotations

import socket
from dataclasses import dataclass, field
from types import SimpleNamespace

from skillforge import cli

# Everything `Hosted.from_env` reads: a test that is not about the hosted version starts from a machine with none of it set.
HOSTED_NAMES = (
    "SKILLFORGE_MODE", "SKILLFORGE_ACCESS_TOKEN", "SKILLFORGE_GOOGLE_CLIENT_ID", "SKILLFORGE_ALLOWED_EMAILS", "SKILLFORGE_SHARED_KEY_CALLS_PER_DAY",
)


@dataclass
class Started:
    """What `_run_serve` started, in order. `order` holds the names; the lists hold what each call was given."""

    order: list[str] = field(default_factory=list)
    libraries: int = 0
    builders: list[dict] = field(default_factory=list)
    servers: list[dict] = field(default_factory=list)
    locks: list[tuple] = field(default_factory=list)  # (folder, port) of every lock `serve` asked for while the lock is a recorder

    @property
    def nothing(self) -> bool:
        return not self.order


class _NoLock:
    """What the recorder hands back in place of a held lock: nothing on disk, and `release` does nothing."""

    def release(self) -> None:
        pass


def stub_server(monkeypatch, *, real_lock: bool = False) -> Started:
    import uvicorn

    import skillforge.api
    from skillforge import serverlock
    from skillforge.builder import Builder

    for name in HOSTED_NAMES:
        monkeypatch.delenv(name, raising=False)
    started = Started()

    def library():
        started.order.append("library")
        started.libraries += 1
        return SimpleNamespace(name="a library that was not made")

    def builder(_library, **options):
        started.order.append("builder")
        started.builders.append(options)
        return SimpleNamespace(name="a builder that was not made")

    def app(_library, **options):
        started.order.append("app")
        return SimpleNamespace(name="an app that was not made", options=options)

    def run(the_app, **options):
        started.order.append("uvicorn")
        started.servers.append({"app": the_app, **options})

    def lock(folder, **options):
        started.locks.append((folder, options.get("port")))
        return _NoLock()

    if not real_lock:
        monkeypatch.setattr(serverlock, "hold", lock)
    monkeypatch.setattr(cli, "Library", library)
    monkeypatch.setattr(Builder, "default", builder)
    monkeypatch.setattr(skillforge.api, "create_app", app)
    monkeypatch.setattr(uvicorn, "run", run)
    return started


def serve_args(*argv: str):
    """The arguments the REAL parser builds for `skillforge serve ...` (never a copy of its defaults)."""
    return cli._parser().parse_args(["serve", *argv])


def free_port(host: str = "127.0.0.1") -> int:
    """A port nobody holds right now: the operating system picks it (port 0) and it is given back at once."""
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((host, 0))
        return probe.getsockname()[1]


def hold_a_port(host: str = "127.0.0.1") -> tuple[socket.socket, int]:
    """Someone else's server: a socket that is bound and listening on a port the OS chose. The caller closes it."""
    held = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
    held.bind((host, 0))
    held.listen()
    return held, held.getsockname()[1]
