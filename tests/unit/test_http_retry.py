"""Offline unit tests for shared HTTP retry helper and client integrations.

All tests run 100% offline with zero real sleeps.
"""

from __future__ import annotations

import base64
import io
import json
import time
import urllib.error
import urllib.request
from email.message import Message

from engine import http_retry
from engine.freshness import patch_ceiling, public_version as pv
from src import apkcombo, apkmirror, apkpure, aptoide, uptodown


class _Resp:
    def __init__(
        self,
        status_code: int = 200,
        content: bytes = b"",
        headers: dict[str, str] | None = None,
        url: str = "https://example.test/",
        json_data: dict | None = None,
    ):
        self.status_code = status_code
        self.content = content
        self.text = content.decode("utf-8", "replace")
        self.headers = headers or {}
        self.url = url
        self._json_data = json_data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if self._json_data is not None:
            return self._json_data
        return json.loads(self.content.decode("utf-8"))


class _UrllibResp:
    def __init__(self, body: bytes, status: int = 200, headers: dict[str, str] | None = None):
        self._body = body
        self.status = status
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _http_error(code: int, retry_after: str | None = None, extra_headers: dict[str, str] | None = None):
    hdrs = Message()
    if retry_after is not None:
        hdrs["Retry-After"] = retry_after
    for k, v in (extra_headers or {}).items():
        hdrs[k] = v
    return urllib.error.HTTPError("https://example.test", code, "err", hdrs, io.BytesIO(b"rate limited"))


def test_parse_retry_after_and_compute_backoff() -> None:
    assert http_retry.parse_retry_after("7", max_delay=30.0) == 7.0
    assert http_retry.parse_retry_after("120", max_delay=30.0) == 30.0
    assert http_retry.parse_retry_after("invalid") is None
    # HTTP-date 10 seconds in the future
    now = 1_700_000_000.0
    date_str = "Tue, 14 Nov 2023 22:13:30 GMT"
    assert abs(http_retry.parse_retry_after(date_str, now=now, max_delay=60.0) - 10.0) < 0.01

    assert http_retry.compute_backoff(1, retry_after="4") == 4.0
    d1 = http_retry.compute_backoff(1, base_delay=0.5, max_delay=30.0, rand=lambda: 0.0)
    d2 = http_retry.compute_backoff(2, base_delay=0.5, max_delay=30.0, rand=lambda: 0.0)
    assert d1 == 0.5
    assert d2 == 1.0


def test_public_version_fetch_retries_429_retry_after_and_5xx(monkeypatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))

    attempts = [
        _http_error(429, retry_after="3"),
        _http_error(503),
        _UrllibResp(b"ok-body", status=200),
    ]

    def fake_urlopen(req, timeout=30):
        item = attempts.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    status, body = pv._fetch("https://example.test/app")
    assert status == 200
    assert body == b"ok-body"
    assert sleeps[0] == 3.0
    assert len(sleeps) == 2


def test_patch_ceiling_api_get_retries_429_and_5xx(monkeypatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))

    attempts = [
        _http_error(429, retry_after="2"),
        _http_error(502),
        _UrllibResp(b'[{"tag_name": "v1.0.0"}]', status=200),
    ]

    def fake_urlopen(req, timeout=30):
        item = attempts.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    data = patch_ceiling._api_get("https://api.github.com/repos/example/repo/releases")
    assert data == [{"tag_name": "v1.0.0"}]
    assert sleeps[0] == 2.0
    assert len(sleeps) == 2


def test_apkpure_signed_entries_retries_429_and_5xx(monkeypatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))

    fn = base64.b64encode(b"Pinterest_v14.47.0_apkpure.com.apk").decode()
    ok_body = f"https://download.pureapk.com/b/APK/tok0?_fn={fn}".encode()
    responses = [
        _Resp(429, headers={"Retry-After": "4"}),
        _Resp(503),
        _Resp(200, content=ok_body),
    ]
    monkeypatch.setattr(apkpure.std_requests, "get", lambda url, **kw: responses.pop(0))

    entries = apkpure._signed_entries("com.pinterest")
    assert [e["version"] for e in entries] == ["14.47.0"]
    assert sleeps[0] == 4.0
    assert len(sleeps) == 2


def test_aptoide_safe_get_json_retries_429_and_5xx(monkeypatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))

    responses = [
        _Resp(429, headers={"Retry-After": "1"}),
        _Resp(500),
        _Resp(200, json_data={"ok": True}),
    ]
    monkeypatch.setattr(aptoide.session, "get", lambda url, **kw: responses.pop(0))

    assert aptoide._safe_get_json("https://ws75.aptoide.com/api/7/test") == {"ok": True}
    assert sleeps[0] == 1.0
    assert len(sleeps) == 2


def test_uptodown_retries_429_retry_after(monkeypatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))

    html = (
        '<html><body><table><tr><td>Package Name</td><td>com.pinterest</td></tr></table>'
        '<div id="versions-items-list"><span class="version">14.47.0</span></div></body></html>'
    ).encode()
    responses = [
        _Resp(429, headers={"Retry-After": "2"}),
        _Resp(200, content=html),
    ]
    monkeypatch.setattr(uptodown.session, "get", lambda url, **kw: responses.pop(0))

    ver = uptodown.get_latest_version("pinterest", {"name": "pinterest", "package": "com.pinterest"})
    assert ver == "14.47.0"
    assert sleeps == [2.0]


def test_apkcombo_get_retries_429_and_5xx(monkeypatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))
    apkcombo._site_down_until = 0.0

    responses = [
        _Resp(429, headers={"Retry-After": "3"}),
        _Resp(503),
        _Resp(200, content=b"ok"),
    ]

    class _FakeSess:
        def get(self, url, **kw):
            return responses.pop(0)

    monkeypatch.setattr(apkcombo, "_session", lambda: _FakeSess())
    resp = apkcombo._get("https://apkcombo.com/test")
    assert resp.status_code == 200
    assert 3.0 in sleeps


def test_apkmirror_honors_retry_after_on_429_and_retries_5xx(monkeypatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))
    apkmirror._CF_SESSIONS.clear()
    apkmirror._PAGE_CACHE.clear()
    apkmirror._good_profile = None
    apkmirror.reset_cloudflare_block()

    responses = [
        _Resp(429, headers={"Retry-After": "6"}),
        _Resp(502),
        _Resp(200, content=b"ok"),
    ]

    class _FakeSess:
        def get(self, url, **kw):
            return responses.pop(0)

    monkeypatch.setattr(apkmirror, "_get_cf_session", lambda profile: _FakeSess())
    resp = apkmirror._cf_get("https://www.apkmirror.com/test", use_cache=False)
    assert resp.status_code == 200
    assert 6.0 in sleeps
    assert apkmirror._blocked_until == 0.0
