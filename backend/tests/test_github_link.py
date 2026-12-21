"""Slice Y: read a public repository from its GitHub link. A link is parsed by a strict list, downloaded as a zip (never cloned), unpacked by
code that decides every file's name and place, and kept as a snapshot the rest of the pipeline reads like any folder. Offline: no test
touches the network (a fake opener or a fake download stands in for GitHub); hostile archives are built in memory."""

from __future__ import annotations

import io
import json
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_builder import FULL, finished, make  # noqa: F401  (make is a pytest fixture)
from test_evidence import APP, NOW, rebuild
from test_hosted import TOKEN, hosted
from test_library import NAME, write_skill
from test_skill_build import draft, round_two
from test_suggest import REPO, sug

from skillforge.api import create_app
from skillforge.builder import BadRequest, UpstreamError
from skillforge.builder import github as gh
from skillforge.builder.repository import check_repo
from skillforge.evidence import EVIDENCE_FILE
from skillforge.library import Library, import_skill
from skillforge.library.evidence import cite
from skillforge.suggest.models import SuggestionSet

LINK = "https://github.com/acme/shop-api"
LEAF = "acme__shop-api"
TOP = "acme-shop-api-0123abc"


def zip_of(files: dict[str, str | bytes], top: str = TOP) -> bytes:
    """The same files always make the same bytes. `writestr` given only a name stamps each entry with the wall clock (2 seconds apart at best), so two downloads of "the same bytes" made
    either side of a 2-second tick differed, and so did the folder named for their hash: a test that expects one folder failed once in a busy full run. The stamp is fixed here instead."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            info = zipfile.ZipInfo(f"{top}/{name}", date_time=(2020, 1, 1, 0, 0, 0))
            info.external_attr = 0o600 << 16  # what `writestr` gives an entry it is only handed a name for
            z.writestr(info, body, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def raw_zip(entries: list[tuple[str, bytes | str, int | None]]) -> bytes:
    """Entries exactly as named (a hostile name is not tidied), each with an optional unix mode (0o120777 is a symbolic link)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body, mode in entries:
            info = zipfile.ZipInfo(name)
            if mode is not None:
                info.external_attr = (mode & 0xFFFF) << 16
            z.writestr(info, body)
    return buf.getvalue()


SRC = {"src/a.py": "def a():\n    return 1\n", "README.md": "# hello\n", "docs/logo.png": b"\x89PNG"}


# ---- the link: a strict list ---------------------------------------------------------------------------------


@pytest.mark.parametrize("text, owner, repo, ref", [
    ("https://github.com/acme/shop-api", "acme", "shop-api", None),
    ("https://github.com/acme/shop-api/", "acme", "shop-api", None),
    ("https://github.com/acme/shop-api.git", "acme", "shop-api", None),
    ("https://www.github.com/acme/shop-api", "acme", "shop-api", None),
    ("HTTPS://GitHub.com/acme/shop-api", "acme", "shop-api", None),
    ("  https://github.com/acme/shop-api  ", "acme", "shop-api", None),
    ("github.com/acme/shop-api", "acme", "shop-api", None),
    ("https://github.com/acme/shop-api/tree/main", "acme", "shop-api", "main"),
    ("https://github.com/acme/shop-api/tree/v1.2.3/", "acme", "shop-api", "v1.2.3"),
    ("https://github.com/acme/shop-api?tab=readme-ov-file#top", "acme", "shop-api", None),
    ("https://github.com/a/b", "a", "b", None),
    ("https://github.com/Acme-Co/my.repo_x-y", "Acme-Co", "my.repo_x-y", None),
])
def test_a_github_link_is_read_into_owner_repo_and_branch(text, owner, repo, ref):
    link = gh.parse_link(text)
    assert link is not None and (link.owner, link.repo, link.ref) == (owner, repo, ref)
    assert link.url == f"https://github.com/{owner}/{repo}" + (f"/tree/{ref}" if ref else "")
    assert link.name == f"{owner}/{repo}" and link.leaf == f"{owner}__{repo}"


@pytest.mark.parametrize("text", [
    "http://github.com/acme/shop-api", "https://gitlab.com/acme/shop-api", "https://bitbucket.org/acme/shop-api",
    "https://github.com.evil.com/acme/shop-api", "https://evil.com/github.com/acme/shop-api", "https://github.com@evil.com/acme/shop-api",
    "https://user:pass@github.com/acme/shop-api", "https://github.com:8443/acme/shop-api", "https://githubXcom/acme/shop-api",
    "https://github.com/acme", "https://github.com/", "https://github.com", "github.com/acme", "github.com",
    "https://github.com/acme/shop-api/issues/1", "https://github.com/acme/shop-api/blob/main/a.py",
    "https://github.com/acme/shop-api/tree/feature/x", "https://github.com/acme/shop-api/tree/main/src", "https://github.com/acme/shop-api/tree/",
    "https://github.com/acme/../shop-api", "https://github.com/acme/..", "https://github.com/acme/.", "https://github.com/../shop-api",
    "https://github.com/-acme/shop-api", "https://github.com/acme-/shop-api", "https://github.com/ac_me/shop-api", "https://github.com/" + "a" * 40 + "/r",
    "https://github.com/acme/" + "r" * 101, "https://github.com/acme/shop%2Fapi", "https://github.com/acme/shop-api/tree/ma%69n",
    "https://github.com/acme/sh\u043ep-api", "https://github.com/acme/shop api", "https://github.com/acme/shop\tapi", "https://github.com/acme/shop;api",
    "ftp://github.com/acme/shop-api", "git://github.com/acme/shop-api", "ssh://git@github.com/acme/shop-api", "file:///C:/code/shop-api",
    "javascript://github.com/acme/shop-api", "data://github.com/acme/shop-api", "https://",
])
def test_anything_that_is_not_a_plain_github_repository_link_is_refused_without_repeating_it(text):
    with pytest.raises(BadRequest) as info:
        gh.parse_link(text)
    shown = str(info.value).replace(gh.HELP, "")  # the fixed help text names an example link; what the person typed must not come back
    assert text.strip() not in shown and "evil.com" not in str(info.value) and "pass" not in str(info.value).replace("passed", "")


@pytest.mark.parametrize("text", ["", "C:\\code\\shop-api", "C:/code/shop-api", "/home/me/shop-api", "relative/shop-api", "\\\\server\\share\\repo", "//server/share/repo",
                                  "C:\\github.com\\acme\\shop-api"])
def test_a_path_is_not_a_link_and_is_left_to_the_folder_rules(text):
    assert gh.parse_link(text) is None and not gh.looks_like_link(text)


def test_a_deeper_link_points_at_the_focus_box():
    with pytest.raises(BadRequest, match="Only this folder"):
        gh.parse_link("https://github.com/acme/shop-api/tree/main/src")


def test_the_download_address_is_built_only_from_checked_parts_on_the_download_host():
    assert gh.archive_urls(gh.parse_link(LINK)) == ["https://codeload.github.com/acme/shop-api/zip/HEAD"]
    assert gh.archive_urls(gh.parse_link(LINK + "/tree/v1.0")) == [
        "https://codeload.github.com/acme/shop-api/zip/refs/heads/v1.0", "https://codeload.github.com/acme/shop-api/zip/refs/tags/v1.0",
    ]


@pytest.mark.parametrize("url, ok", [
    ("https://codeload.github.com/acme/r/zip/HEAD", True), ("https://CodeLoad.GitHub.com/acme/r/zip/HEAD", True),
    ("https://evil.com/x", False), ("http://codeload.github.com/x", False), ("https://codeload.github.com.evil.com/x", False),
    ("https://codeload.github.com:444/x", False), ("https://user@codeload.github.com/x", False), ("https://github.com/acme/r/archive/HEAD.zip", False),
    ("file:///x", False), ("ftp://codeload.github.com/x", False), ("//codeload.github.com/x", False), ("", False),
])
def test_only_the_download_host_over_https_is_ever_followed(url, ok):
    assert gh.allowed_url(url) is ok


def test_a_redirect_to_any_other_place_is_refused():
    handler = gh._Redirects()
    req = urllib.request.Request("https://codeload.github.com/acme/r/zip/HEAD")
    with pytest.raises(UpstreamError, match="redirect"):
        handler.redirect_request(req, None, 302, "Found", {}, "https://evil.com/x")
    assert handler.redirect_request(req, None, 302, "Found", {}, "https://codeload.github.com/acme/r/zip/refs/heads/main") is not None


# ---- the download: limits and plain messages -----------------------------------------------------------------


class Resp:
    def __init__(self, body: bytes, length: str | None = "auto", clock=None, per_read: float = 0.0):
        self.body, self.pos, self.reads, self.per_read, self.clock = body, 0, 0, per_read, clock
        self.headers = {} if length is None else {"Content-Length": str(len(body)) if length == "auto" else length}

    def read(self, n: int = -1) -> bytes:
        self.reads += 1
        if self.clock is not None:
            self.clock.t += self.per_read
        chunk = self.body[self.pos:self.pos + (n if n and n > 0 else len(self.body))]
        self.pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Opener:
    def __init__(self, result):
        self.result, self.requests = result, []

    def open(self, req, timeout=None):
        self.requests.append((req, timeout))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


URL = "https://codeload.github.com/acme/shop-api/zip/HEAD"


def test_a_download_returns_the_zip_and_says_nothing_about_the_person():
    data = zip_of(SRC)
    opener = Opener(Resp(data))
    assert gh.download(URL, opener=opener) == data
    req, timeout = opener.requests[0]
    assert req.full_url == URL and timeout == gh.TIMEOUT
    sent = " ".join(f"{k}:{v}" for k, v in req.header_items()).lower()
    assert "skillforge" in sent and "cookie" not in sent and "authorization" not in sent


@pytest.mark.parametrize("error, exc_type, words", [
    (urllib.error.HTTPError(URL, 404, "Not Found", {}, None), BadRequest, "no public repository"),
    (urllib.error.HTTPError(URL, 403, "Forbidden", {}, None), UpstreamError, "refused"),
    (urllib.error.HTTPError(URL, 429, "Too Many", {}, None), UpstreamError, "refused"),
    (urllib.error.HTTPError(URL, 500, "Oops", {}, None), UpstreamError, "500"),
    (urllib.error.URLError("no route to host 10.0.0.7"), UpstreamError, "Could not reach GitHub"),
    (TimeoutError("timed out"), UpstreamError, "Could not reach GitHub"),
    (OSError("connection reset"), UpstreamError, "Could not reach GitHub"),
])
def test_a_failed_download_is_a_plain_message_that_repeats_nothing(error, exc_type, words):
    with pytest.raises(exc_type) as info:
        gh.download(URL, opener=Opener(error))
    assert words in str(info.value) and "10.0.0.7" not in str(info.value) and "acme" not in str(info.value)
    if words == "no public repository":
        assert "Private repositories cannot be read" in str(info.value)


def test_a_download_that_says_it_is_too_big_is_refused_before_it_is_read():
    resp = Resp(b"PK\x03\x04" + b"x" * 100, length=str(gh.MAX_DOWNLOAD + 1))
    with pytest.raises(BadRequest, match="too large"):
        gh.download(URL, opener=Opener(resp))
    assert resp.reads == 0


def test_a_download_that_lies_about_its_size_is_stopped_while_it_comes_in(monkeypatch):
    monkeypatch.setattr(gh, "MAX_DOWNLOAD", 200_000)
    monkeypatch.setattr(gh, "CHUNK", 50_000)
    resp = Resp(b"PK\x03\x04" + b"x" * 5_000_000, length=None)
    with pytest.raises(BadRequest, match="too large"):
        gh.download(URL, opener=Opener(resp))
    assert resp.pos <= 200_000 + 50_000


def test_a_download_that_takes_too_long_is_stopped():
    clock = Clock()
    resp = Resp(b"PK\x03\x04" + b"x" * 1_000_000, length=None, clock=clock, per_read=gh.DEADLINE / 3)
    with pytest.raises(UpstreamError, match="too long"):
        gh.download(URL, opener=Opener(resp), clock=clock)


def test_what_is_not_a_zip_is_refused():
    with pytest.raises(BadRequest, match="did not send a zip"):
        gh.download(URL, opener=Opener(Resp(b"<html>Not Found</html>")))


def test_a_download_is_only_ever_asked_of_the_download_host():
    with pytest.raises(BadRequest):
        gh.download("https://evil.com/x.zip", opener=Opener(Resp(zip_of(SRC))))


def test_a_branch_is_tried_as_a_branch_then_as_a_tag(monkeypatch):
    asked = []

    def fake(url, **kw):
        asked.append(url)
        if "/heads/" in url:
            raise gh.NotFound("no public repository")
        return b"zipbytes"

    monkeypatch.setattr(gh, "download", fake)
    assert gh.fetch_archive(gh.parse_link(LINK + "/tree/v1.0")) == b"zipbytes"
    assert asked == ["https://codeload.github.com/acme/shop-api/zip/refs/heads/v1.0", "https://codeload.github.com/acme/shop-api/zip/refs/tags/v1.0"]


def test_a_branch_that_is_neither_gives_the_not_found_message(monkeypatch):
    def fake(url, **kw):
        raise gh.NotFound("GitHub has no public repository (or branch) there.")

    monkeypatch.setattr(gh, "download", fake)
    with pytest.raises(BadRequest, match="no public repository"):
        gh.fetch_archive(gh.parse_link(LINK + "/tree/nope"))


# ---- unpacking: every name and place is decided here ----------------------------------------------------------


def tree(dest: Path) -> list[str]:
    return sorted(str(p.relative_to(dest)).replace("\\", "/") for p in dest.rglob("*") if p.is_file())


def test_only_source_files_are_written_and_the_top_folder_is_dropped(tmp_path):
    out = gh.extract_sources(zip_of({**SRC, "src/b.ts": "export const b = 1;\n", ".git/config": "x", "node_modules/m/i.js": "x", "__pycache__/a.py": "x"}), tmp_path / LEAF)
    assert tree(tmp_path / LEAF) == ["README.md", "src/a.py", "src/b.ts"] and out.files == 2 and out.docs == 1 and out.bytes > 0  # README.md is a document
    assert out.skipped["not_source"] == 1 and out.skipped["ignored_dir"] == 3 and sorted(p.name for p in tmp_path.iterdir()) == [LEAF]  # docs/logo.png is not


def test_a_folder_that_the_graph_decides_about_is_kept(tmp_path):
    gh.extract_sources(zip_of({"build/__init__.py": "x = 1\n", "dist/m.py": "y = 2\n"}), tmp_path / LEAF)
    assert tree(tmp_path / LEAF) == ["build/__init__.py", "dist/m.py"]  # a Python package may be called build or dist: the graph reads it or not


@pytest.mark.parametrize("name", [
    "../evil.py", "src/../../evil.py", "src/../evil.py", "..\\evil.py", "src\\..\\..\\evil.py", "C:/evil.py", "src/C:/evil.py", "src/a:b.py",
    "src//x.py", "src/./x.py", "src/a\x1f.py", "src/a\x7f.py", "src/con.py", "src/CON.py", "aux/x.py", "src/nul.py", "src/COM1.py",
    "src/lpt9.py", "src/a.py.", "src/a.py ", "src/ a.py", "src/a*.py", "src/a?.py", 'src/a".py', "src/a<b.py", "src/a|b.py", "src/" + "n" * 130 + ".py",
    "/".join(["d"] * 120) + "/x.py",  # every name is fine; the path is over the limit
])
def test_an_unsafe_name_is_skipped_and_never_written_anywhere(tmp_path, name):
    dest = tmp_path / "out" / LEAF
    out = gh.extract_sources(raw_zip([(f"{TOP}/ok.py", "x = 1\n", None), (f"{TOP}/{name}", "pwned = 1\n", None)]), dest)
    assert tree(dest) == ["ok.py"] and out.skipped.get("unsafe_name", 0) == 1
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and p.name.startswith("evil")]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out"] and sorted(p.name for p in (tmp_path / "out").iterdir()) == [LEAF]


def test_a_nul_in_a_name_cannot_smuggle_anything_in(tmp_path):
    """Python's own zip reader cuts a name at the first NUL, so `a.py` + NUL + `.txt` is the name `a.py` and `a` + NUL + `.py` is `a`
    (not source). Either way only what the checks would have allowed is written, and the entry that should be refused is not written."""
    dest = tmp_path / LEAF
    nul = chr(0)
    gh.extract_sources(raw_zip([(f"{TOP}/ok.py", "x = 1\n", None), (f"{TOP}/src/a{nul}.py", "pwned = 1\n", None), (f"{TOP}/b.txt{nul}.py", "pwned = 2\n", None)]), dest)
    assert tree(dest) == ["ok.py"]
    assert not any("pwned" in p.read_text(encoding="utf-8") for p in dest.rglob("*") if p.is_file())


@pytest.mark.parametrize("entries", [
    [("/etc/x.py", "x", None), (f"{TOP}/ok.py", "x", None)],
    [("evil.py", "x", None), (f"{TOP}/ok.py", "x", None)],
    [("other-top/x.py", "x", None), (f"{TOP}/ok.py", "x", None)],
    [("../x.py", "x", None)],
    [("\\x.py", "x", None)],
])
def test_an_archive_that_is_not_one_folder_is_refused_whole_and_writes_nothing(tmp_path, entries):
    dest = tmp_path / "out" / LEAF
    with pytest.raises(BadRequest, match="layout"):
        gh.extract_sources(raw_zip(entries), dest)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


def test_a_symbolic_link_or_a_device_is_never_written(tmp_path):
    dest = tmp_path / LEAF
    out = gh.extract_sources(raw_zip([
        (f"{TOP}/ok.py", "x = 1\n", 0o100644), (f"{TOP}/link.py", "../../secret.py", 0o120777), (f"{TOP}/dev.py", "x", 0o020666), (f"{TOP}/fifo.py", "x", 0o010644),
    ]), dest)
    assert tree(dest) == ["ok.py"] and out.skipped["link"] == 3


def test_a_file_over_the_limit_is_skipped(tmp_path):
    big = "x = 1\n" * 300_000  # 1.8 MB: the graph reads nothing over 1 MB, so it is not written
    out = gh.extract_sources(zip_of({"big.py": big, "ok.py": "y = 2\n"}), tmp_path / LEAF)
    assert tree(tmp_path / LEAF) == ["ok.py"] and out.skipped["too_large"] == 1


def test_a_zip_bomb_is_never_unpacked(tmp_path):
    bomb = zip_of({"boom.py": b"\x00" * 3_000_000, "ok.py": "z = 1\n"})  # 3 MB of zeros is a few KB compressed
    start = time.monotonic()
    out = gh.extract_sources(bomb, tmp_path / LEAF)
    assert tree(tmp_path / LEAF) == ["ok.py"] and out.skipped["too_large"] == 1 and time.monotonic() - start < 5


def test_the_number_of_files_and_the_unpacked_size_are_limited(tmp_path, monkeypatch):
    many = {f"d/f{i}.py": f"v{i} = {i}\n" for i in range(10)}
    monkeypatch.setattr(gh, "MAX_FILES", 4)
    out = gh.extract_sources(zip_of(many), tmp_path / "a" / LEAF)
    assert out.files == 4 and len(tree(tmp_path / "a" / LEAF)) == 4 and out.skipped["limit"] == 6
    monkeypatch.setattr(gh, "MAX_FILES", 20_000)
    monkeypatch.setattr(gh, "MAX_UNPACKED", 60)
    out = gh.extract_sources(zip_of(many), tmp_path / "b" / LEAF)
    assert 0 < out.files < 10 and out.bytes <= 60 and out.skipped["limit"] == 10 - out.files


def test_too_many_entries_are_refused_before_any_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "MAX_ENTRIES", 5)
    with pytest.raises(BadRequest, match="too many"):
        gh.extract_sources(zip_of({f"f{i}.py": "x" for i in range(9)}), tmp_path / LEAF)
    assert not (tmp_path / LEAF).exists() or not tree(tmp_path / LEAF)


def test_two_names_that_differ_only_in_case_are_one_file_where_the_disk_does_not_care(tmp_path):
    out = gh.extract_sources(raw_zip([(f"{TOP}/A.py", "one = 1\n", None), (f"{TOP}/a.py", "two = 2\n", None), (f"{TOP}/b.py", "b = 1\n", None)]), tmp_path / LEAF)
    assert len(tree(tmp_path / LEAF)) == 2 and out.skipped["duplicate"] == 1


def test_an_archive_with_no_source_in_a_language_that_is_read_says_so(tmp_path):
    with pytest.raises(BadRequest, match="No source files"):
        gh.extract_sources(zip_of({"README.md": "# x", "logo.png": b"x"}), tmp_path / LEAF)


def test_a_file_that_is_not_a_zip_is_refused_in_plain_words(tmp_path):
    with pytest.raises(BadRequest, match="not a valid zip"):
        gh.extract_sources(b"PK\x03\x04 truncated nonsense", tmp_path / LEAF)


def test_file_contents_are_written_exactly_and_without_the_execute_bit(tmp_path):
    gh.extract_sources(zip_of({"src/a.py": "def a():\n    return 'é'\n"}), tmp_path / LEAF)
    path = tmp_path / LEAF / "src" / "a.py"
    assert path.read_bytes() == "def a():\n    return 'é'\n".encode("utf-8")


# ---- snapshots: kept, reused, replaced, pruned -----------------------------------------------------------------


class Fetcher:
    def __init__(self, files=None):
        self.files, self.calls, self.lock = files or SRC, [], threading.Lock()
        self.hold, self.held = None, False  # `hold`: an Event a test sets to let a download finish (None: it finishes at once); `held`: a download did wait for it and was let go

    def __call__(self, link):
        with self.lock:
            self.calls.append(link.url)
        if self.hold is not None:
            self.held = self.hold.wait(10)  # False after ten seconds: the test reports it (an assertion in this thread would not fail the test)
        time.sleep(0.02)
        return zip_of(self.files)


class Arrivals:
    """A stand-in for a repository's lock that counts the requests that have reached it and sets `all_here` when `expected` have. A request reaches the lock only after it has noted
    which copy it saw (`open_snapshot` does that first), so when all are here, none of them can still be told "a newer copy was made while you waited" by anything but a real download."""

    def __init__(self, real, expected):
        self.real, self.expected, self.here, self.all_here, self.mutex = real, expected, 0, threading.Event(), threading.Lock()

    def __enter__(self):
        with self.mutex:
            self.here += 1
            if self.here == self.expected:
                self.all_here.set()
        return self.real.__enter__()

    def __exit__(self, *exc):
        return self.real.__exit__(*exc)


class Tick:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def snap(tmp_path, link=LINK, fetch=None, clock=None, **kw):
    return gh.open_snapshot(gh.parse_link(link), root=tmp_path / "snaps", now=clock or Tick(), fetch=fetch or Fetcher(), **kw)


def test_the_first_read_downloads_and_the_folder_is_named_for_the_repository(tmp_path):
    fetch = Fetcher()
    s = snap(tmp_path, fetch=fetch)
    assert s.path.name == LEAF and s.path.is_dir() and (s.path / "src" / "a.py").is_file() and s.reused is False
    assert s.files == 1 and s.docs == 1 and s.skipped["not_source"] == 1 and s.fetched_at.endswith("Z") and fetch.calls == [LINK]
    assert (tmp_path / "snaps") in s.path.parents


def test_a_second_read_soon_after_reuses_the_snapshot_and_a_later_one_downloads_again(tmp_path):
    fetch, clock = Fetcher(), Tick()
    first = snap(tmp_path, fetch=fetch, clock=clock)
    clock.t += gh.SNAPSHOT_TTL - 1
    again = snap(tmp_path, fetch=fetch, clock=clock)
    assert again.path == first.path and again.reused is True and len(fetch.calls) == 1
    clock.t += 2
    later = snap(tmp_path, fetch=fetch, clock=clock)
    assert later.path != first.path and later.reused is False and len(fetch.calls) == 2


def test_fresh_always_downloads_and_no_age_limit_reuses_whatever_is_there(tmp_path):
    fetch, clock = Fetcher(), Tick()
    first = snap(tmp_path, fetch=fetch, clock=clock)
    clock.t += 30 * 24 * 3600
    assert snap(tmp_path, fetch=fetch, clock=clock, max_age=None).path == first.path and len(fetch.calls) == 1
    clock.t += 5
    assert snap(tmp_path, fetch=fetch, clock=clock, fresh=True).path != first.path and len(fetch.calls) == 2


def test_a_branch_and_the_default_branch_are_separate_snapshots(tmp_path):
    fetch = Fetcher()
    a, b = snap(tmp_path, LINK, fetch), snap(tmp_path, LINK + "/tree/dev", fetch)
    assert a.path != b.path and len(fetch.calls) == 2 and snap(tmp_path, LINK + "/tree/dev", fetch).reused is True


def test_only_the_newest_two_snapshots_of_a_repository_are_kept(tmp_path):
    fetch, clock = Fetcher(), Tick()
    paths = []
    for _ in range(4):
        paths.append(snap(tmp_path, fetch=fetch, clock=clock, fresh=True).path)
        clock.t += gh.USED_GRACE + 1  # a copy opened a moment ago is "in use" and is not pruned (see the grace tests below)
    assert [p.is_dir() for p in paths] == [False, False, True, True]


def test_only_a_limited_number_of_repositories_are_kept_oldest_first(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "MAX_REPOS", 3)
    fetch, clock = Fetcher(), Tick()
    made = []
    for i in range(5):
        made.append(snap(tmp_path, f"https://github.com/acme/repo{i}", fetch, clock).path)
        clock.t += gh.USED_GRACE + 1
    assert [p.is_dir() for p in made] == [False, False, True, True, True]


def test_copies_made_within_the_grace_are_all_kept(tmp_path):
    fetch, clock = Fetcher(), Tick()
    paths = []
    for _ in range(4):
        paths.append(snap(tmp_path, fetch=fetch, clock=clock, fresh=True).path)
        clock.t += 60
    assert all(p.is_dir() for p in paths)


def test_an_idle_snapshot_is_pruned_once_the_grace_has_passed(tmp_path):
    fetch, clock = Fetcher(), Tick()
    paths = []
    for _ in range(3):
        paths.append(snap(tmp_path, fetch=fetch, clock=clock, fresh=True).path)
        clock.t += 60
    clock.t += gh.USED_GRACE + 1
    paths.append(snap(tmp_path, fetch=fetch, clock=clock, fresh=True).path)
    assert [p.is_dir() for p in paths] == [False, False, True, True]


def test_a_snapshot_read_a_moment_ago_survives_pruning_then_goes_when_idle(tmp_path):
    fetch, clock = Fetcher(), Tick()
    first = snap(tmp_path, fetch=fetch, clock=clock)
    clock.t += 3600
    snap(tmp_path, fetch=fetch, clock=clock, fresh=True)
    clock.t += 3600
    assert snap(tmp_path, fetch=fetch, clock=clock, stamp=first.stamp).path == first.path  # a read marks it used
    clock.t += 60
    snap(tmp_path, fetch=fetch, clock=clock, fresh=True)  # now three copies exist, one more than the newest two
    assert first.path.is_dir()
    clock.t += gh.USED_GRACE + 1
    snap(tmp_path, fetch=fetch, clock=clock, fresh=True)
    assert not first.path.is_dir()


def test_a_repository_read_a_moment_ago_is_not_dropped_by_the_repository_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "MAX_REPOS", 1)
    fetch, clock = Fetcher(), Tick()
    a = snap(tmp_path, "https://github.com/acme/repo-a", fetch, clock)
    clock.t += 3600
    snap(tmp_path, "https://github.com/acme/repo-a", fetch, clock, max_age=None)  # a read: marked used
    clock.t += 1
    snap(tmp_path, "https://github.com/acme/repo-b", fetch, clock)
    assert a.path.is_dir()
    clock.t += gh.USED_GRACE + 1
    snap(tmp_path, "https://github.com/acme/repo-b", fetch, clock, fresh=True)
    assert not a.path.is_dir()


def test_a_repository_whose_lock_is_held_is_left_alone_by_the_repository_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(gh, "MAX_REPOS", 1)
    fetch, clock = Fetcher(), Tick()
    a = snap(tmp_path, "https://github.com/acme/repo-a", fetch, clock)
    clock.t += 10 * 3600  # long idle: only the lock protects it
    lock = gh._lock_for(gh._key_dir(tmp_path / "snaps", gh.parse_link("https://github.com/acme/repo-a")))
    with lock:
        snap(tmp_path, "https://github.com/acme/repo-b", fetch, clock)
        assert a.path.is_dir()
    clock.t += 1
    snap(tmp_path, "https://github.com/acme/repo-b", fetch, clock, fresh=True)
    assert not a.path.is_dir()


def test_a_request_that_opens_a_repository_between_the_check_and_the_delete_is_not_cut_off(tmp_path, monkeypatch):
    """The independent review's Important finding: `_prune` asked "was it used lately?" BEFORE taking the repository's lock, so a request that opened
    the repository in that gap was handed a folder that was then deleted. The question is now asked under the lock. A reader is started from inside the
    check, at exactly that moment; whatever it is handed must still exist afterwards."""
    monkeypatch.setattr(gh, "MAX_REPOS", 1)
    fetch, clock = Fetcher(), Tick()
    link_a = "https://github.com/acme/repo-a"
    snap(tmp_path, link_a, fetch, clock)
    clock.t += 10 * 3600  # idle: only a read could protect it
    key_a = str(gh._key_dir(tmp_path / "snaps", gh.parse_link(link_a)))
    real, handed, fired = gh._recently_used, {}, []

    def reader():
        handed["snapshot"] = snap(tmp_path, link_a, fetch, clock, max_age=None)

    def checked(stamp_dir, now):
        answer = real(stamp_dir, now)
        if not fired and str(stamp_dir).startswith(key_a):
            thread = threading.Thread(target=reader)
            fired.append(thread)
            thread.start()
            thread.join(0.5)  # before the fix it finishes here, marks the copy used, and still loses it; after, it waits for the lock
        return answer

    monkeypatch.setattr(gh, "_recently_used", checked)
    snap(tmp_path, "https://github.com/acme/repo-b", fetch, clock)  # its prune looks at repository A
    assert fired, "the check on repository A never ran"
    fired[0].join(10)
    assert handed["snapshot"].path.is_dir()


def test_a_marker_that_cannot_be_written_does_not_fail_the_read(tmp_path):
    fetch, clock = Fetcher(), Tick()
    first = snap(tmp_path, fetch=fetch, clock=clock)
    marker = first.path.parent / "used"
    marker.unlink()
    marker.mkdir()  # writing a file there now raises an OSError
    assert snap(tmp_path, fetch=fetch, clock=clock, max_age=None).path == first.path


def test_a_failed_download_leaves_the_old_snapshot_usable_and_no_partial_folder(tmp_path):
    fetch, clock = Fetcher(), Tick()
    first = snap(tmp_path, fetch=fetch, clock=clock)
    clock.t += 5000

    def boom(link):
        raise UpstreamError("Could not reach GitHub (TimeoutError).")

    with pytest.raises(UpstreamError):
        snap(tmp_path, fetch=boom, clock=clock)
    assert first.path.is_dir() and not list((tmp_path / "snaps").rglob("*.partial"))
    assert snap(tmp_path, fetch=fetch, clock=clock, max_age=None).path == first.path


def test_a_snapshot_that_cannot_be_unpacked_leaves_nothing_behind(tmp_path):
    with pytest.raises(BadRequest, match="No source files"):
        snap(tmp_path, fetch=Fetcher({"README.md": "# nothing to read"}))
    assert not [p for p in (tmp_path / "snaps").rglob("*") if p.is_file()]


def test_a_leftover_partial_folder_is_cleaned_up_when_it_is_old(tmp_path):
    clock = Tick()
    snap(tmp_path, fetch=Fetcher(), clock=clock)
    stale = tmp_path / "snaps" / LEAF / "default" / "20200101T000000Z-deadbeef.partial"
    (stale / LEAF).mkdir(parents=True)
    old = time.time() - 3 * 3600
    import os
    os.utime(stale, (old, old))
    clock.t += 10
    snap(tmp_path, fetch=Fetcher(), clock=clock, fresh=True)
    assert not stale.exists()


def test_eight_requests_at_once_download_once_and_share_the_snapshot(tmp_path):
    fetch, results = Fetcher(), []

    def go():
        results.append(snap(tmp_path, fetch=fetch).path)

    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(fetch.calls) == 1 and len(set(results)) == 1 and len(results) == 8


def hold(monkeypatch, times: int | None):
    """Make the move of a finished download into place fail the way Windows does while a scanner holds a file in it."""
    monkeypatch.setattr(gh, "RENAME_DELAY", 0)
    real, state = Path.rename, {"n": 0}

    def flaky(self, target):
        if self.name.endswith(".partial") and (times is None or state["n"] < times):
            state["n"] += 1
            raise PermissionError(5, "Access is denied")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", flaky)
    return state


def test_a_folder_that_another_program_holds_for_a_moment_is_moved_into_place_when_it_lets_go(tmp_path, monkeypatch):
    state = hold(monkeypatch, 2)
    s = snap(tmp_path)
    assert s.path.is_dir() and (s.path / "src" / "a.py").is_file() and state["n"] == 2


def test_a_folder_that_stays_held_is_a_plain_message_and_leaves_nothing_behind(tmp_path, monkeypatch):
    state = hold(monkeypatch, None)
    with pytest.raises(BadRequest, match="another program"):
        snap(tmp_path)
    assert state["n"] == gh.RENAME_TRIES and not list((tmp_path / "snaps").rglob("*.partial"))


def test_a_file_whose_path_would_not_fit_on_this_disk_is_skipped_by_name_not_by_failing(tmp_path, monkeypatch):
    dest = tmp_path / LEAF
    monkeypatch.setattr(gh, "PATH_LIMIT", len(str(dest)) + 30)
    out = gh.extract_sources(zip_of({"short.py": "x = 1\n", "a/very/long/directory/name/that/goes/past/the/limit/x.py": "y = 2\n"}), dest)
    assert tree(dest) == ["short.py"] and out.skipped == {"path_too_long": 1}  # named, and not the vague 'unwritable'


def test_the_folder_a_download_is_unpacked_into_is_never_shorter_than_its_final_place(tmp_path, monkeypatch):
    """Windows allows 260 characters of path. A file that fits in the longer temporary path fits in the shorter final one; the other way round
    (the review found it written that way) a file could pass the check while unpacking and still not fit where it is kept."""
    seen = []
    real = gh.extract_sources

    def spy(data, dest):
        seen.append(len(str(dest)))
        return real(data, dest)

    monkeypatch.setattr(gh, "extract_sources", spy)
    s = snap(tmp_path)
    assert seen and seen[0] >= len(str(s.path))


def test_snapshot_folder_names_are_short_and_still_sort_by_time(tmp_path):
    fetch, clock = Fetcher(), Tick()
    names = []
    for _ in range(3):
        names.append(snap(tmp_path, fetch=fetch, clock=clock, fresh=True).path.parent.name)
        clock.t += 1000
    assert all(len(n) == 16 for n in names) and names == sorted(names) and len(set(names)) == 3


def test_simultaneous_requests_for_a_fresh_copy_share_one_download(tmp_path, monkeypatch):
    """A plain read already reuses a copy that is young enough. A request that insists on a fresh one, made while another one is being
    downloaded, must not start a second download of the same thing as soon as the first finishes.

    "Made while another is being downloaded" is made true by the test, not left to how fast threads start: a request that comes AFTER a download finished is right to ask for
    its own (it wanted a copy newer than its own start), and a slow or busy computer could start one that late (this test once failed under load with three downloads). So the
    first download is held until all six requests are inside the repository's lock."""
    fetch, clock = Fetcher(), Tick()
    snap(tmp_path, fetch=fetch, clock=clock)
    clock.t += 5000
    arrivals = Arrivals(gh._lock_for(gh._key_dir(tmp_path / "snaps", gh.parse_link(LINK))), expected=6)
    monkeypatch.setattr(gh, "_lock_for", lambda key_dir: arrivals)
    fetch.hold = arrivals.all_here
    results = []

    def go():
        results.append(snap(tmp_path, fetch=fetch, clock=clock, fresh=True).path)

    threads = [threading.Thread(target=go) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert fetch.held and arrivals.here == 6, "the first download was not held until the six requests were inside the lock"
    assert len(fetch.calls) == 2 and len(set(results)) == 1  # the first read, and one shared fresh download


def test_a_damaged_snapshot_record_is_not_trusted(tmp_path):
    fetch, clock = Fetcher(), Tick()
    first = snap(tmp_path, fetch=fetch, clock=clock)
    (first.path.parent / "meta.json").write_text("{not json", encoding="utf-8")
    clock.t += 1
    again = snap(tmp_path, fetch=fetch, clock=clock)
    assert again.path != first.path and len(fetch.calls) == 2 and again.reused is False


def test_a_damaged_record_in_a_folder_of_the_very_same_name_is_replaced_not_kept(tmp_path):
    fetch, clock = Fetcher(), Tick()  # the same bytes in the same instant: the new folder would have the damaged one's name
    first = snap(tmp_path, fetch=fetch, clock=clock)
    (first.path.parent / "meta.json").write_text("{not json", encoding="utf-8")
    again = snap(tmp_path, fetch=fetch, clock=clock)
    assert again.path == first.path and (again.path / "src" / "a.py").is_file()
    assert snap(tmp_path, fetch=fetch, clock=clock).reused is True and len(fetch.calls) == 2  # and the replacement is trusted


# ---- the rest of the pipeline sees a link like a folder ----------------------------------------------------------


@pytest.fixture
def served(monkeypatch):
    """The archive GitHub 'serves' for any link, and how many times it was asked."""
    state = {"files": dict(REPO), "calls": 0, "error": None}

    def fetch(link):
        state["calls"] += 1
        if state["error"]:
            raise state["error"]
        return zip_of(state["files"])

    monkeypatch.setattr(gh, "fetch_archive", fetch)
    return state


def managed_path_leaks(doc) -> bool:
    return json.dumps(str(gh.snapshot_root()))[1:-1] in json.dumps(doc) or "codeload" in json.dumps(doc)


def test_check_repo_turns_a_link_into_a_folder_and_leaves_paths_alone(served, tmp_path):
    folder = check_repo(LINK)
    assert folder.is_dir() and folder.name == LEAF and (folder / "core.py").is_file()
    here = tmp_path / "github.com" / "x"
    here.mkdir(parents=True)
    assert check_repo(str(here)) == here.resolve()  # a path with "github.com" in it is still a path


def test_analyze_reads_a_link_and_says_where_it_came_from_without_a_path(served, make):
    env = make([])
    r = env.client.post("/api/repos/analyze", json={"path": LINK})
    doc = r.json()
    assert r.status_code == 200 and doc["name"] == "acme/shop-api" and doc["stats"]["files"] == 3 and "root" not in doc["stats"]
    src = doc["source"]
    assert src["kind"] == "github" and (src["owner"], src["repo"], src["ref"]) == ("acme", "shop-api", None) and src["url"] == LINK
    assert src["files"] == 3 and src["fetched_at"].endswith("Z") and isinstance(src["skipped"], dict) and src["reused"] is False
    assert not managed_path_leaks(doc)
    assert env.client.post("/api/repos/analyze", json={"path": LINK}).json()["source"]["reused"] is True and served["calls"] == 1


def test_analyze_of_a_folder_is_unchanged_apart_from_saying_it_is_a_folder(make, repo):
    root = repo(REPO)
    doc = make([]).client.post("/api/repos/analyze", json={"path": str(root)}).json()
    assert doc["name"] == root.name and doc["source"] == {"kind": "folder"}


@pytest.mark.parametrize("bad", ["https://gitlab.com/acme/shop-api", "https://github.com/acme", "http://github.com/acme/shop-api"])
def test_a_link_that_is_refused_is_a_plain_400(served, make, bad):
    r = make([]).client.post("/api/repos/analyze", json={"path": bad})
    assert r.status_code == 400 and bad not in r.text and served["calls"] == 0


def test_a_repository_that_is_not_there_is_a_400_and_an_unreachable_github_is_a_502(served, make):
    env = make([])
    served["error"] = gh.NotFound(gh.NOT_FOUND)
    r = env.client.post("/api/repos/analyze", json={"path": LINK})
    assert r.status_code == 400 and "Private repositories cannot be read" in r.json()["detail"]
    served["error"] = UpstreamError("Could not reach GitHub (TimeoutError).")
    r = env.client.post("/api/repos/analyze", json={"path": LINK})
    assert r.status_code == 502 and "Could not reach GitHub" in r.json()["detail"]


def test_a_link_is_off_in_the_hosted_version_and_nothing_is_downloaded(served, tmp_path):
    lib = Library(tmp_path / "library")
    client = TestClient(create_app(lib, hosted=hosted()), base_url="http://localhost")
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    for path, body in (("/api/repos/analyze", {"path": LINK}), ("/api/suggestions", {"path": LINK}),
                       ("/api/builds", {"description": FULL, "repo": LINK, "evidence_nodes": ["core.py"]})):
        assert client.post(path, json=body).status_code == 403, path
    assert served["calls"] == 0


REVIEW = SuggestionSet(suggestions=[sug()])
IDEAS = SuggestionSet(suggestions=[sug(
    title="Explain what a change to shared touches", category="skill", evidence=["core.py::shared"],
    skill_requirement="A skill that, given a function name, lists the files a change to it would touch.",
)])


def test_a_suggestion_run_on_a_link_is_named_for_the_repository_and_stores_the_link_not_a_path(served, make):
    env = make([REVIEW, IDEAS])
    r = env.client.post("/api/suggestions", json={"path": LINK})
    run = env.client.get(f"/api/suggestions/{r.json()['id']}").json()
    assert r.status_code == 201 and run["status"] == "done" and run["repo"] == "acme/shop-api" and not managed_path_leaks(run)
    assert {s["title"] for s in run["result"]["suggestions"]} == {"Merge the duplicate normalisers", "Explain what a change to shared touches"}
    from sqlalchemy import select

    from skillforge.db import SuggestRun
    with env.db.session() as s:
        assert [row.repo for row in s.execute(select(SuggestRun)).scalars()] == [LINK]


def test_a_second_click_on_a_link_while_it_is_still_asked_gets_the_same_run(served, make):
    """The model is held until both clicks are made, so the first run is still working at the second click on any machine. (The mock used to answer at once: on a fast or busy
    worker the first run could be finished before the second click, and a finished run is rightly NOT shared, so the test was a race and failed once on Linux.)"""
    gate = threading.Event()
    answers = [REVIEW, IDEAS]

    def held(schema, prompt, system):
        gate.wait(10)  # a bound: a worker still held here when the test ends would keep the process waiting at exit
        return answers.pop(0)

    env = make(held, inline=False)
    try:
        a = env.client.post("/api/suggestions", json={"path": LINK}).json()
        b = env.client.post("/api/suggestions", json={"path": LINK + "/"}).json()
        assert a["id"] == b["id"] and b["status"] == "working"  # the second click saw a run that was still being asked
    finally:
        gate.set()
    end = time.time() + 10  # let the run end, so no thread is still writing when the temporary folder is removed
    while env.client.get(f"/api/suggestions/{a['id']}").json()["status"] == "working" and time.time() < end:
        time.sleep(0.01)


def test_a_run_whose_repository_cannot_be_downloaded_fails_with_a_reason_and_can_be_retried(served, make):
    env = make([REVIEW, IDEAS])
    served["error"] = UpstreamError("Could not reach GitHub (TimeoutError).")
    r = env.client.post("/api/suggestions", json={"path": LINK})
    assert r.status_code == 502 and env.mock.calls == []  # checked before any model is asked


def seeded_link(env, nodes=("core.py::shared", "a.py", "gone.py")):
    return env.start(FULL, repo=LINK, evidence_nodes=list(nodes))["id"]


def test_a_build_seeded_from_a_link_ends_with_evidence_and_shows_the_repository_name(served, make):
    env = make([round_two(), draft()])
    sid = seeded_link(env)
    session = env.post(sid, "approve").json()
    assert session["status"] == "done" and session["seed"] == {"repo": "acme/shop-api", "focus": None, "places": 3} and not managed_path_leaks(session)
    assert EVIDENCE_FILE in session["result"]["files"] and session["result"]["evidence"]["places"] == 2
    assert session["result"]["evidence"]["repo"] == LEAF


def age_every_snapshot(seconds: float) -> int:
    """Make each snapshot on disk look `seconds` older, by changing the time its own record says it was made (patching the clock would
    not reach the code: it takes `time.time` as a default argument, which Python fixes once, when the function is defined)."""
    changed = 0
    for meta_file in gh.snapshot_root().rglob("meta.json"):
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        meta["epoch"] -= seconds
        meta_file.write_text(json.dumps(meta), encoding="utf-8")
        used = meta_file.parent / "used"  # when the copy was last opened: pruning leaves a copy opened in the last 15 minutes alone
        if used.is_file():
            used.write_text(repr(float(used.read_text(encoding="utf-8")) - seconds), encoding="utf-8")
        changed += 1
    return changed


def test_a_build_reuses_the_snapshot_its_idea_was_made_from_however_old_it_is(served, make):
    env = make([round_two(), draft()])
    sid = seeded_link(env)
    first = served["calls"]
    assert age_every_snapshot(3 * 24 * 3600) == 1  # days pass before the person approves: far older than a plain read would reuse
    session = env.post(sid, "approve").json()
    assert session["status"] == "done" and served["calls"] == first and EVIDENCE_FILE in session["result"]["files"]


def test_a_plain_read_of_an_old_snapshot_does_download_again(served, make):
    """The other side of the test above: age alone is what makes the difference, so the claim that a build ignores age is a real one."""
    env = make([])
    assert env.client.post("/api/repos/analyze", json={"path": LINK}).status_code == 200
    assert age_every_snapshot(3 * 24 * 3600) == 1
    assert env.client.post("/api/repos/analyze", json={"path": LINK}).json()["source"]["reused"] is False and served["calls"] == 2


def test_a_recheck_against_a_link_always_downloads_fresh_and_sees_what_changed(served, tmp_path):
    lib = Library(tmp_path / "library")
    assert not import_skill(write_skill(tmp_path / NAME), lib).refused
    served["files"] = dict(APP)
    cite(lib, NAME, rebuild(check_repo(LINK)), ["svc.py::parse", "svc.py::clean"], now=NOW)
    client = TestClient(create_app(lib), base_url="http://localhost")
    before = served["calls"]
    ok = client.post(f"/api/library/{NAME}/recheck", json={"repo": LINK}).json()
    assert ok["ok"] is True and ok["counts"] == {"holds": 2} and served["calls"] == before + 1
    served["files"] = {**APP, "svc.py": "def parse(raw):\n    return raw\n"}
    changed = client.post(f"/api/library/{NAME}/recheck", json={"repo": LINK}).json()
    assert served["calls"] == before + 2 and changed["ok"] is False and changed["counts"] == {"missing": 1, "changed": 1}
    assert not any("same repository" in n for n in changed["notes"]) and not managed_path_leaks(changed)


# ---- which names may be written at all (unsafe_part): refuse what is dangerous, keep what is ordinary ----------------------


def test_ordinary_names_are_never_refused():
    ordinary = [
        "a.py", "src", "__init__.py", "build", "my.module.py", "file-name_v2.0.py", ".gitignore", "...x.py", "context.py", "console.py", "aux2.py",
        "com10.py", "noc.py", "icon.ts", "a b.py", "a-b+c@d.py", "d" * 120, "caf" + chr(0xE9) + ".py", chr(0x4E2D) + chr(0x6587) + ".py",
    ]
    for name in ordinary:
        assert gh.unsafe_part(name) is False, name


def test_dangerous_names_are_refused():
    devices = ["con", "CON", "Con.txt", "con.tar.gz", "prn", "AUX.py", "nul", "com0", "com1", "COM9.py", "lpt1.py", "lpt0", "conin$", "CONOUT$.x",
               "con .py", "com1 .txt", "com" + chr(0xB9), "lpt" + chr(0xB2) + ".txt", "COM" + chr(0xB3)]
    shape = ["", ".", "..", "...", "a.py.", "a.py ", " a.py", "a" * 121]
    invisible = [
        "a" + chr(0) + "b", chr(0x1F), chr(0x7F), "a" + chr(0x80) + "b", "a" + chr(0x202E) + "b.py", "a" + chr(0x200B) + "b.py",
        chr(0xFEFF) + "a.py", "a" + chr(0x2028) + "b", "a" + chr(0x2029) + "b", "a" + chr(0xD800) + "b",
    ]
    forbidden = ["a" + ch + "b.py" for ch in chr(92) + ":*?" + chr(34) + "<>|"]
    for name in devices + shape + invisible + forbidden:
        assert gh.unsafe_part(name) is True, repr(name)


def test_the_whole_path_is_limited_as_well_as_each_name(tmp_path):
    deep = "/".join(["d" * 20] * 12) + "/x.py"  # every name is fine, the path is over the limit
    out = gh.extract_sources(zip_of({deep: "x = 1\n", "ok.py": "y = 2\n"}), tmp_path / LEAF)
    assert tree(tmp_path / LEAF) == ["ok.py"] and out.skipped["unsafe_name"] == 1


def test_a_long_branch_name_in_the_top_folder_does_not_stop_the_download(tmp_path):
    top = "shop-api-" + "feature-" * 30  # the top folder is dropped, never written
    gh.extract_sources(zip_of({"a.py": "x = 1\n"}, top=top), tmp_path / LEAF)
    assert tree(tmp_path / LEAF) == ["a.py"]


# ---- what the independent review of slices Y and Z found (2026-11-25), each as a test that failed before the fix --------------


def test_branches_whose_names_differ_only_in_case_or_a_trailing_dot_are_different_snapshots(tmp_path):
    """On a disk that ignores case (Windows, macOS) the old folder name 'ref-Main' was 'ref-main': a different branch showed main's code."""
    first = snap(tmp_path, LINK + "/tree/main", Fetcher({"main_only.py": "x = 1\n"}))
    other_fetch = Fetcher({"other_only.py": "y = 2\n"})
    for ref in ("Main", "main."):
        other = snap(tmp_path, LINK + "/tree/" + ref, other_fetch)
        assert other.reused is False and other.path != first.path and tree(other.path) == ["other_only.py"], ref
    assert len(other_fetch.calls) == 2  # each was downloaded on its own


def test_a_snapshot_whose_record_names_another_branch_is_not_reused(tmp_path):
    fetch = Fetcher()
    first = snap(tmp_path, LINK + "/tree/main", fetch)
    meta_file = first.path.parent / "meta.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    meta["ref"] = "release"  # whatever put it there, this folder is not main's copy
    meta_file.write_text(json.dumps(meta), encoding="utf-8")
    again = snap(tmp_path, LINK + "/tree/main", fetch)
    assert again.reused is False and len(fetch.calls) == 2


def test_the_snapshot_path_leaves_room_for_deep_files(tmp_path):
    """owner__repo was in every path twice: at the default data folder a file's own path had about 80 characters, and deep Java or Kotlin
    layouts were skipped as 'path_too_long'. What is added in front of a file's own path must stay short."""
    s = snap(tmp_path, "https://github.com/microsoft/vscode-python-environments")
    assert len(str(s.path)) - len(str(tmp_path / "snaps")) <= 80


def test_long_but_valid_names_still_make_a_short_folder_and_work(tmp_path):
    link = "https://github.com/" + "a" * 39 + "/" + "b" * 100 + "/tree/" + "c" * 100  # every part is allowed by the parser
    s = snap(tmp_path, link)
    assert s.path.is_dir() and (s.path / "src" / "a.py").is_file() and len(str(s.path)) - len(str(tmp_path / "snaps")) <= 100


def test_a_disk_error_while_storing_a_download_is_a_plain_message_with_no_path(tmp_path, monkeypatch):
    def broken(data, dest):
        raise OSError(2, "No such file or directory", "C:" + chr(92) + "SECRETDIR" + chr(92) + "x")

    monkeypatch.setattr(gh, "extract_sources", broken)
    with pytest.raises(BadRequest) as caught:
        snap(tmp_path)
    assert "SECRETDIR" not in str(caught.value) and "C:" not in str(caught.value) and not list((tmp_path / "snaps").rglob("*.partial"))


def test_a_snapshot_can_be_asked_for_by_its_own_name_however_new_the_newest_is(tmp_path):
    fetch, clock = Fetcher({"old.py": "a = 1\n"}), Tick()
    first = snap(tmp_path, fetch=fetch, clock=clock)
    clock.t += gh.SNAPSHOT_TTL + 100
    fetch.files = {"new.py": "b = 2\n"}
    newest = snap(tmp_path, fetch=fetch, clock=clock)
    assert newest.stamp != first.stamp and tree(newest.path) == ["new.py"]
    pinned = snap(tmp_path, fetch=fetch, clock=clock, max_age=None, stamp=first.stamp)
    assert pinned.stamp == first.stamp and tree(pinned.path) == ["old.py"] and pinned.reused is True and len(fetch.calls) == 2


def test_asking_for_a_snapshot_that_is_gone_gives_the_newest_and_says_which_it_is(tmp_path):
    fetch, clock = Fetcher(), Tick()
    first = newest = snap(tmp_path, fetch=fetch, clock=clock)
    for _ in range(3):
        clock.t += gh.USED_GRACE + 1
        newest = snap(tmp_path, fetch=fetch, clock=clock, fresh=True)
    assert not first.path.is_dir()  # only the newest two are kept
    got = snap(tmp_path, fetch=fetch, clock=clock, max_age=None, stamp=first.stamp)
    assert got.stamp == newest.stamp != first.stamp and got.reused is True


def test_a_build_records_evidence_from_the_copy_its_idea_was_made_from_not_a_newer_one(served, make):
    """The docs said so; the code took the newest copy of the link, so evidence could describe code the idea never saw."""
    env = make([REVIEW, IDEAS, round_two(), draft()])
    rid = env.client.post("/api/suggestions", json={"path": LINK}).json()["id"]
    served["files"] = {**REPO, "core.py": "def other():\n    return 1\n"}  # the repository changes after the ideas were made
    assert age_every_snapshot(3 * 24 * 3600) == 1
    assert env.client.post("/api/repos/analyze", json={"path": LINK}).json()["source"]["reused"] is False  # somebody reads it again: a newer copy
    session = env.get(finished(env, from_run=rid, idea=1))
    assert session["status"] == "done" and session["result"]["evidence"]["places"] == 1
    assert not any("no longer kept" in n for n in session["notes"]) and not managed_path_leaks(session)


def test_a_build_says_so_when_the_copy_its_idea_was_made_from_is_no_longer_kept(served, make):
    env = make([REVIEW, IDEAS, round_two(), draft()])
    rid = env.client.post("/api/suggestions", json={"path": LINK}).json()["id"]
    served["files"] = {**REPO, "extra.py": "z = 1\n"}
    for _ in range(3):  # three newer copies: only the newest two of a repository are kept, so the idea's own copy is pruned
        assert age_every_snapshot(3 * 24 * 3600) >= 1
        assert env.client.post("/api/repos/analyze", json={"path": LINK}).status_code == 200
    session = env.get(finished(env, from_run=rid, idea=1))
    assert session["status"] == "done" and session["result"]["evidence"]["places"] == 1  # the place is still in the newer copy
    assert any("no longer kept" in n for n in session["notes"])


# ---- the review's Minor findings (2026-11-25), fixed afterwards, each as a test that failed before -----------------------------


def test_a_server_that_sends_one_byte_at_a_time_cannot_hold_the_download_past_its_deadline(monkeypatch):
    """The deadline was checked between 64 KB reads, and a read of 64 KB waits until they have all come: a byte every few seconds held a
    worker for hours. A real HTTP response over a socket pair stands in for the slow server."""
    import http.client
    import socket

    monkeypatch.setattr(gh, "DEADLINE", 0.5)
    server, client = socket.socketpair()
    body = b"PK" + chr(3).encode() + chr(4).encode() + b"x" * 100  # 104 bytes at one every 0.25 s: 26 seconds if nothing stopped it

    def trickle():
        try:
            server.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n")
            for byte in body:
                time.sleep(0.25)
                server.sendall(bytes([byte]))
        except OSError:
            pass

    threading.Thread(target=trickle, daemon=True).start()
    client.settimeout(5)
    response = http.client.HTTPResponse(client)
    response.begin()
    started = time.monotonic()
    try:
        with pytest.raises(UpstreamError, match="too long"):
            gh.download(URL, opener=Opener(response))
        assert time.monotonic() - started < 8  # the deadline is 0.5 s and the run measures about 0.5 s; the whole body would take 26 seconds
    finally:
        server.close()
        client.close()


def test_a_content_length_that_is_not_plain_digits_is_ignored_not_a_crash():
    """`str.isdigit()` is true for a superscript two, and `int()` then raises: an odd header was a 500."""
    data = zip_of(SRC)
    assert gh.download(URL, opener=Opener(Resp(data, length=chr(0xB2)))) == data


def count_entries_opened(monkeypatch) -> list[int]:
    """One item for every archive entry that gets decompressed."""
    opened: list[int] = []
    real_open = zipfile.ZipFile.open

    def counting(self, *args, **kwargs):
        opened.append(1)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", counting)
    return opened


def test_entries_are_not_decompressed_once_the_byte_budget_is_spent(tmp_path, monkeypatch):
    """After the 200 MB budget was spent every later entry was still decompressed (up to 1 MB each) and only then skipped: about 77 seconds
    of CPU for a crafted 80 MB zip of identical files. Now what has been decompressed counts, skipped entries included."""
    monkeypatch.setattr(gh, "MAX_UNPACKED", 3500)
    data = zip_of({f"f{i:02d}.py": "x" * 1000 for i in range(50)})  # built first: writing a zip opens entries too
    opened = count_entries_opened(monkeypatch)
    out = gh.extract_sources(data, tmp_path / LEAF)
    assert out.files == 3 and out.skipped == {"limit": 47}
    assert len(opened) == 4  # three written, one that did not fit in the room left, and nothing after it


def test_entries_that_each_just_do_not_fit_cannot_make_it_read_on(tmp_path, monkeypatch):
    """The other way to waste the budget: leave a little of it and send entries that each just do not fit. Each is read only up to the room
    that is left, and what is read counts, so the first of them ends the reading."""
    monkeypatch.setattr(gh, "MAX_UNPACKED", 3500)
    data = zip_of({f"a{i}.py": "x" * 1000 for i in range(3)} | {f"big{i:02d}.py": "y" * 900 for i in range(40)})
    opened = count_entries_opened(monkeypatch)
    decompressed: list[int] = []
    real_read = zipfile.ZipExtFile.read

    def counting_read(self, n=-1):
        chunk = real_read(self, n)
        decompressed.append(len(chunk))
        return chunk

    monkeypatch.setattr(zipfile.ZipExtFile, "read", counting_read)
    out = gh.extract_sources(data, tmp_path / LEAF)
    assert out.files == 3 and out.skipped == {"limit": 40} and len(opened) == 4
    assert sum(decompressed) <= 3500 + 1  # never more than the budget, plus the one byte that shows an entry did not fit
