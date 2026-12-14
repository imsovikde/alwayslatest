"""Regression tests for downloader URL validation and local path restrictions.

Covers:
- CWE-73: local file path handling restricted to `playstore` inside cwd.
- CWE-918: SSRF protection on initial URLs, HTTP redirect hops, bundle URLs,
  and untrusted mirror links (Aptoide, Uptodown, APKPure).
- Path traversal sanitization when `download_resource` derives filenames from
  `Content-Disposition` or URL paths.
"""

from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import apkpure, aptoide, downloader, uptodown, utils


def _fake_addrinfo(ip: str, port: int = 443):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    sockaddr = (ip, port, 0, 0) if family == socket.AF_INET6 else (ip, port)
    return [(family, socket.SOCK_STREAM, 6, "", sockaddr)]


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        headers: dict | None = None,
        url: str = "https://cdn.example.com/app.apk",
        body: bytes = b"APKDATA",
        json_data=None,
    ):
        self.status_code = status_code
        self.headers = headers or {}
        self.url = url
        self._body = body
        self.content = body
        self._json_data = json_data
        self.closed = False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size: int = 8192):
        if self._body:
            yield self._body

    def json(self):
        return self._json_data

    def close(self):
        self.closed = True


# ---------------------------------------------------------------------------
# URL validation helper
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "/etc/passwd",
        "file:///etc/passwd",
        "ftp://example.com/app.apk",
        "javascript:alert(1)",
        "https:///no-host.apk",
        "http://example.com:99999/app.apk",
        "https://example.com/app.apk\r\nX-Injected: 1",
    ],
)
def test_validate_download_url_rejects_bad_schemes_and_malformed_urls(bad_url: str) -> None:
    with pytest.raises(ValueError):
        utils.validate_download_url(bad_url)


@pytest.mark.parametrize(
    "disallowed_ip",
    [
        "127.0.0.1",
        "127.0.1.1",
        "::1",
        "10.0.0.1",
        "172.16.0.5",
        "192.168.1.10",
        "169.254.169.254",
        "fe80::1",
        "0.0.0.0",
        "::",
        "224.0.0.1",
        "240.0.0.1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "::ffff:10.0.0.1",
    ],
)
def test_validate_download_url_blocks_non_public_ips(monkeypatch, disallowed_ip: str) -> None:
    monkeypatch.setattr(
        utils.socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: _fake_addrinfo(disallowed_ip, port),
    )
    with pytest.raises(ValueError, match="disallowed IP"):
        utils.validate_download_url("https://mirror.example.com/app.apk")


def test_validate_download_url_fails_closed_on_dns_error(monkeypatch) -> None:
    def _boom(*args, **kwargs):
        raise socket.gaierror("Name or service not known")

    monkeypatch.setattr(utils.socket, "getaddrinfo", _boom)
    with pytest.raises(ValueError, match="Could not resolve"):
        utils.validate_download_url("https://nonexistent.invalid/app.apk")


def test_validate_download_url_rejects_mixed_public_and_private_dns(monkeypatch) -> None:
    monkeypatch.setattr(
        utils.socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: _fake_addrinfo("93.184.216.34", port)
        + _fake_addrinfo("127.0.0.1", port),
    )
    with pytest.raises(ValueError, match="disallowed IP"):
        utils.validate_download_url("https://dual.example.com/app.apk")


def test_validate_download_url_accepts_public_http_and_https(monkeypatch) -> None:
    monkeypatch.setattr(
        utils.socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: _fake_addrinfo("93.184.216.34", port),
    )
    assert (
        utils.validate_download_url("https://cdn.example.com/app.apk")
        == "https://cdn.example.com/app.apk"
    )
    assert (
        utils.validate_download_url("http://cdn.example.com/app.apk")
        == "http://cdn.example.com/app.apk"
    )


# ---------------------------------------------------------------------------
# Redirect-hop SSRF protection & filename sanitization in download_resource
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "redirect_target",
    [
        "http://127.0.0.1:8080/internal-canary.bin",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
    ],
)
def test_download_resource_blocks_redirect_to_internal_or_non_http(
    monkeypatch, tmp_path: Path, redirect_target: str
) -> None:
    monkeypatch.chdir(tmp_path)
    called_urls: list[str] = []

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "public.example.com":
            return _fake_addrinfo("93.184.216.34", port)
        return _fake_addrinfo(host, port)

    def fake_get(url, **kwargs):
        assert kwargs.get("allow_redirects") is False
        called_urls.append(url)
        return _FakeResponse(
            status_code=302,
            headers={"Location": redirect_target},
            url=url,
        )

    monkeypatch.setattr(utils.socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(downloader.session, "get", fake_get)

    with pytest.raises(ValueError):
        downloader.download_resource("https://public.example.com/start.apk")

    assert called_urls == ["https://public.example.com/start.apk"]


def test_download_resource_follows_public_cross_host_redirect(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    called_urls: list[str] = []

    monkeypatch.setattr(
        utils.socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: _fake_addrinfo("93.184.216.34", port),
    )

    def fake_get(url, **kwargs):
        assert kwargs.get("allow_redirects") is False
        called_urls.append(url)
        if url == "https://mirror.example.com/r2?u=abc":
            return _FakeResponse(
                status_code=302,
                headers={"Location": "https://cdn2.example.org/files/app-1.0.apk"},
                url=url,
            )
        return _FakeResponse(
            status_code=200,
            headers={"content-length": "7"},
            url=url,
            body=b"APKDATA",
        )

    monkeypatch.setattr(downloader.session, "get", fake_get)

    out = downloader.download_resource("https://mirror.example.com/r2?u=abc")
    assert called_urls == [
        "https://mirror.example.com/r2?u=abc",
        "https://cdn2.example.org/files/app-1.0.apk",
    ]
    assert out == Path("app-1.0.apk")
    assert (tmp_path / "app-1.0.apk").read_bytes() == b"APKDATA"


def test_download_resource_enforces_max_redirects(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        utils.socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: _fake_addrinfo("93.184.216.34", port),
    )
    monkeypatch.setattr(
        downloader.session,
        "get",
        lambda url, **kw: _FakeResponse(
            status_code=302,
            headers={"Location": "https://public.example.com/next"},
            url=url,
        ),
    )

    with pytest.raises(ValueError, match="Too many redirects"):
        downloader.download_resource("https://public.example.com/loop")


def test_download_resource_sanitizes_traversal_in_content_disposition(
    monkeypatch, tmp_path: Path
) -> None:
    workdir = tmp_path / "work"
    workdir.mkdir()
    monkeypatch.chdir(workdir)

    monkeypatch.setattr(
        utils.socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: _fake_addrinfo("93.184.216.34", port),
    )
    monkeypatch.setattr(
        downloader.session,
        "get",
        lambda url, **kw: _FakeResponse(
            status_code=200,
            headers={
                "content-disposition": 'attachment; filename="../../escaped.apk"',
                "content-length": "4",
            },
            url=url,
            body=b"TEST",
        ),
    )

    out = downloader.download_resource("https://cdn.example.com/download")
    assert out == Path("escaped.apk")
    assert (workdir / "escaped.apk").read_bytes() == b"TEST"
    assert not (tmp_path / "escaped.apk").exists()


def test_download_from_bundle_rejects_internal_bundle_url(monkeypatch) -> None:
    called = False

    def fail_if_called(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("session.get should not be called for disallowed URL")

    monkeypatch.setattr(downloader.session, "get", fail_if_called)

    with pytest.raises(ValueError, match="disallowed IP"):
        downloader.download_from_bundle({"bundle_url": "http://127.0.0.1:8000/bundle.json"})

    assert called is False


# ---------------------------------------------------------------------------
# Local path restriction in download_platform
# ---------------------------------------------------------------------------


def _write_app_config(base: Path, platform: str, app_name: str, package: str = "com.example.app") -> None:
    cfg_dir = base / "apps" / platform
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / f"{app_name}.json").write_text(
        json.dumps({"package": package, "version": ""}), encoding="utf-8"
    )


def test_download_platform_rejects_local_file_from_non_playstore(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _write_app_config(tmp_path, "aptoide", "discord", package="com.discord")
    canary = tmp_path / "canary.apk"
    canary.write_bytes(b"CANARY")

    monkeypatch.setattr(
        downloader.aptoide,
        "get_download_link",
        lambda version, app_name, config: str(canary),
    )

    fp, ver, extra = downloader.download_platform(
        "discord", "aptoide", "", [], override_version="1.0.0"
    )
    assert (fp, ver, extra) == (None, None, [])
    assert canary.exists()
    assert canary.read_bytes() == b"CANARY"


def test_download_platform_accepts_valid_playstore_local_apk_in_workspace(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _write_app_config(tmp_path, "playstore", "discord", package="com.discord")
    merged = tmp_path / "discord-playstore-v1.0.0.apk"
    merged.write_bytes(b"FAKEAPK")

    monkeypatch.setattr(
        downloader.playstore,
        "get_download_link",
        lambda version, app_name, config: merged.name,
    )
    monkeypatch.setattr(
        utils,
        "get_apk_manifest_info",
        lambda path: {"package": "com.discord", "versionName": "1.0.0"},
    )

    fp, ver, extra = downloader.download_platform(
        "discord", "playstore", "", [], override_version="1.0.0"
    )
    assert fp == merged.resolve()
    assert ver == "1.0.0"
    assert extra == []


def test_download_platform_rejects_playstore_path_escaping_workspace(
    monkeypatch, tmp_path: Path
) -> None:
    workdir = tmp_path / "workspace"
    workdir.mkdir()
    outside = tmp_path / "outside.apk"
    outside.write_bytes(b"OUTSIDE")
    escaping_symlink = workdir / "escape.apk"
    escaping_symlink.symlink_to(outside)

    monkeypatch.chdir(workdir)
    _write_app_config(workdir, "playstore", "discord", package="com.discord")

    for bad_path in (str(outside), "../outside.apk", str(escaping_symlink)):
        monkeypatch.setattr(
            downloader.playstore,
            "get_download_link",
            lambda version, app_name, config, p=bad_path: p,
        )
        fp, ver, extra = downloader.download_platform(
            "discord", "playstore", "", [], override_version="1.0.0"
        )
        assert (fp, ver, extra) == (None, None, [])
        assert outside.exists()


# ---------------------------------------------------------------------------
# End-to-end local proof test (Acceptance Criteria)
# ---------------------------------------------------------------------------


def test_local_proof_mocked_aptoide_local_path_and_ssrf_blocked(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _write_app_config(tmp_path, "aptoide", "discord", package="com.discord")
    canary_file = tmp_path / "canary_secret.apk"
    canary_file.write_bytes(b"DO_NOT_DELETE")

    internal_hits: list[str] = []
    mode = {"response": "local"}

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/internal-canary.bin"):
                internal_hits.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"INTERNAL_SECRET")
                return

            if mode["response"] == "local":
                returned_path = str(canary_file)
            else:
                returned_path = f"http://127.0.0.1:{self.server.server_port}/internal-canary.bin"

            payload = {
                "datalist": {
                    "list": [
                        {
                            "file": {
                                "vername": "1.0.0",
                                "vercode": 1,
                                "path": returned_path,
                            }
                        }
                    ]
                }
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(aptoide, "BASE_URL", f"http://127.0.0.1:{port}/api/7/")

        mode["response"] = "local"
        fp_local, ver_local, _ = downloader.download_platform(
            "discord", "aptoide", "", [], override_version="latest"
        )
        assert fp_local is None
        assert ver_local is None
        assert canary_file.exists()
        assert canary_file.read_bytes() == b"DO_NOT_DELETE"

        mode["response"] = "ssrf"
        fp_ssrf, ver_ssrf, _ = downloader.download_platform(
            "discord", "aptoide", "", [], override_version="latest"
        )
        assert fp_ssrf is None
        assert ver_ssrf is None
        assert internal_hits == []
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------------------
# Mirror-level validation (uptodown, apkpure)
# ---------------------------------------------------------------------------


def test_uptodown_rejects_disallowed_data_url_ext(monkeypatch) -> None:
    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "discord.en.uptodown.com":
            return _fake_addrinfo("93.184.216.34", port)
        return _fake_addrinfo(host, port)

    monkeypatch.setattr(utils.socket, "getaddrinfo", fake_getaddrinfo)

    html = b'<button id="detail-download-button" data-url-ext="http://127.0.0.1/secret.apk"></button>'
    fake_session = SimpleNamespace(
        get=lambda url: _FakeResponse(status_code=200, url=url, body=html)
    )
    entry = {
        "versionURL": {
            "url": "https://discord.en.uptodown.com",
            "extraURL": "android/download",
            "versionID": "12345",
        }
    }

    assert uptodown._fetch_version_url("https://discord.en.uptodown.com/android", "1", entry, fake_session) is None


def test_apkpure_direct_download_rejects_disallowed_href(monkeypatch) -> None:
    html = b'<a id="download_link" href="http://169.254.169.254/latest/meta-data/">Download</a>'
    monkeypatch.setattr(
        apkpure,
        "_get",
        lambda url, **kw: _FakeResponse(status_code=200, url=url, body=html),
    )

    assert apkpure._get_direct_download("discord", "com.discord", "1.0.0") is None
