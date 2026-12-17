"""Offline unit tests for Aptoide leanback=0 filtering and package verification."""

from __future__ import annotations

import base64
import json
from urllib.parse import parse_qs, urlparse

from engine.freshness import availability, public_version as pv
from src import aptoide


class _JsonResp:
    def __init__(self, payload: dict, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.headers: dict[str, str] = {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._payload


def _decode_q(q_param: str) -> str:
    parsed = parse_qs(q_param.lstrip("&"))
    assert "q" in parsed
    return base64.b64decode(parsed["q"][0]).decode("utf-8")


def test_get_q_param_always_emits_leanback_zero() -> None:
    assert _decode_q(aptoide._get_q_param("universal")) == "leanback=0"
    arm64 = _decode_q(aptoide._get_q_param("arm64-v8a"))
    assert "leanback=0" in arm64
    assert "arm64-v8a" in arm64
    armv7 = _decode_q(aptoide._get_q_param("armeabi-v7a"))
    assert "leanback=0" in armv7
    assert "armeabi-v7a" in armv7


def test_get_latest_version_rejects_mismatched_package_and_sends_leanback(monkeypatch) -> None:
    seen_urls: list[str] = []

    def fake_get(url: str, **kw):
        seen_urls.append(url)
        return _JsonResp(
            {
                "datalist": {
                    "list": [
                        {
                            "package": "com.other.tvapp",
                            "file": {"vername": "99.0.0", "path": "https://cdn/wrong.apk"},
                        }
                    ]
                }
            }
        )

    monkeypatch.setattr(aptoide.session, "get", fake_get)
    cfg = {"package": "com.pinterest", "arch": "universal"}
    assert aptoide.get_latest_version("pinterest", cfg) is None
    assert len(seen_urls) == 1
    parsed = parse_qs(urlparse(seen_urls[0]).query)
    assert "leanback=0" in base64.b64decode(parsed["q"][0]).decode("utf-8")


def test_get_download_link_latest_rejects_mismatched_package(monkeypatch) -> None:
    monkeypatch.setattr(
        aptoide.session,
        "get",
        lambda url, **kw: _JsonResp(
            {
                "datalist": {
                    "list": [
                        {
                            "package": "com.other.app",
                            "file": {"vername": "14.47.0", "path": "https://cdn/wrong.apk"},
                        }
                    ]
                }
            }
        ),
    )
    assert aptoide.get_download_link("latest", "pinterest", {"package": "com.pinterest"}) is None


def test_get_latest_and_download_link_accept_matching_package(monkeypatch) -> None:
    monkeypatch.setattr(
        aptoide.session,
        "get",
        lambda url, **kw: _JsonResp(
            {
                "datalist": {
                    "list": [
                        {
                            "package": "com.pinterest",
                            "file": {"vername": "14.47.0", "path": "https://cdn/pinterest.apk"},
                        }
                    ]
                }
            }
        ),
    )
    cfg = {"package": "com.pinterest", "arch": "universal"}
    assert aptoide.get_latest_version("pinterest", cfg) == "14.47.0"
    assert aptoide.get_download_link("latest", "pinterest", cfg) == "https://cdn/pinterest.apk"


def test_probe_aptoide_version_includes_leanback_zero_and_checks_package(monkeypatch) -> None:
    seen_urls: list[str] = []

    def fake_fetch(url: str, headers=None, timeout=30):
        seen_urls.append(url)
        payload = {
            "nodes": {
                "meta": {
                    "data": {
                        "package": "com.pinterest",
                        "file": {"vername": "14.47.0"},
                    }
                }
            }
        }
        return 200, json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(availability, "_fetch", fake_fetch)
    probe = availability.probe_aptoide_version("com.pinterest", "14.47.0")
    assert probe.ok
    assert probe.version == "14.47.0"
    assert "leanback=0" in seen_urls[0]


def test_resolve_aptoide_verifies_package_and_rejects_tv_store(monkeypatch) -> None:
    seen_urls: list[str] = []

    def make_fetch(pkg: str, store: str, ver: str):
        def fake_fetch(url: str, headers=None, timeout=30):
            seen_urls.append(url)
            payload = {
                "nodes": {
                    "meta": {
                        "data": {
                            "package": pkg,
                            "store": {"name": store},
                            "file": {"vername": ver},
                        }
                    }
                }
            }
            return 200, json.dumps(payload).encode("utf-8")

        return fake_fetch

    monkeypatch.setattr(pv, "_fetch", make_fetch("com.wrong.pkg", "apps", "14.47.0"))
    wrong_pkg = pv.resolve_aptoide("com.pinterest")
    assert not wrong_pkg.ok
    assert "package mismatch" in (wrong_pkg.error or "")
    assert "leanback=0" in seen_urls[-1]

    monkeypatch.setattr(pv, "_fetch", make_fetch("com.pinterest", "appstv", "14.47.0"))
    tv_probe = pv.resolve_aptoide("com.pinterest")
    assert not tv_probe.ok
    assert "non-phone store" in (tv_probe.error or "")

    monkeypatch.setattr(pv, "_fetch", make_fetch("com.pinterest", "apps", "14.47.0"))
    ok_probe = pv.resolve_aptoide("com.pinterest")
    assert ok_probe.ok
    assert ok_probe.version == "14.47.0"
