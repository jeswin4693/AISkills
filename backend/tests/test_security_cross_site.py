"""Slice CQ, task 4: a web page on another site cannot make the local server work.

`GET /api/sandbox` starts a Docker probe. A plain request from a page on another site (an image, a `fetch` with no CORS) carries no `Origin`, so the old middleware let it through, and the other page
could not read the answer but could make the probe run. A browser marks such a request `Sec-Fetch-Site: cross-site`; in local mode the middleware now refuses a request that is cross-site without
a trusted `Origin`, and a request whose `Origin` is not trusted whatever its method. A command-line client (it sends neither header), the UI and the hosted version are not affected. Offline.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_api import UI, client, lib  # noqa: F401  (pytest fixtures: a library and a client on `localhost`)

from skillforge.api import app as api_module
from skillforge.api import create_app
from skillforge.api.security import LocalOnlyMiddleware
from skillforge.sandbox import SandboxStatus

OTHER_UI = "http://127.0.0.1:3000"


def tiny(hosts=None) -> TestClient:
    """A one-route app behind the middleware alone: `hosts=None` is local use, a list is the hosted version."""
    app = FastAPI()

    @app.get("/ping")
    def ping() -> dict:
        return {"ok": True}

    app.add_middleware(LocalOnlyMiddleware, origins=[UI, OTHER_UI], hosts=hosts)
    return TestClient(app, base_url="http://localhost")


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "same-site", "Origin": "https://evil.example"},
    ],
    ids=["cross-site-no-origin", "cross-site-bad-origin", "bad-origin-alone", "null-origin", "bad-origin-claims-same-site"],
)
def test_a_request_from_another_site_is_refused_even_when_it_only_reads(headers):
    r = tiny().get("/ping", headers=headers)
    assert r.status_code == 403 and "does not trust" in r.json()["detail"]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Sec-Fetch-Site": "same-origin"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "none"},
        {"Sec-Fetch-Site": "cross-site", "Origin": UI},
        {"Sec-Fetch-Site": "cross-site", "Origin": OTHER_UI},
        {"Origin": UI},
    ],
    ids=["command-line", "same-origin", "same-site", "typed-address", "ui-localhost", "ui-127", "origin-only"],
)
def test_the_ui_a_command_line_client_and_the_address_bar_still_work(headers):
    assert tiny().get("/ping", headers=headers).json() == {"ok": True}


def test_an_origin_added_with_the_environment_variable_is_trusted(lib, monkeypatch):
    monkeypatch.setenv("SKILLFORGE_UI_ORIGINS", "http://localhost:3100")
    c = TestClient(create_app(lib), base_url="http://localhost")
    assert c.get("/api/health", headers={"Sec-Fetch-Site": "cross-site", "Origin": "http://localhost:3100"}).status_code == 200
    assert c.get("/api/health", headers={"Sec-Fetch-Site": "cross-site", "Origin": "http://localhost:3101"}).status_code == 403


def test_the_hosted_version_answers_a_cross_site_get_as_before():
    """Its Google sign-in comes back as a cross-site navigation: the new rule is for local use only."""
    assert tiny(hosts=["site.example"]).get("/ping", headers={"Sec-Fetch-Site": "cross-site"}).json() == {"ok": True}


def test_another_page_cannot_make_the_server_probe_docker(client, monkeypatch):
    calls: list[int] = []
    monkeypatch.setattr(api_module, "probe_sandbox", lambda: calls.append(1) or SandboxStatus(False, "No Linux container engine."))
    assert client.get("/api/sandbox", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403 and calls == []
    assert client.get("/api/sandbox", headers={"Origin": "https://evil.example"}).status_code == 403 and calls == []
    assert client.get("/api/sandbox").json() == {"available": False, "reason": "No Linux container engine."} and calls == [1]
    assert client.get("/api/sandbox", headers={"Sec-Fetch-Site": "cross-site", "Origin": UI}).status_code == 200 and calls == [1, 1]
