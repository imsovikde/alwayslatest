"""Unit and regression tests for arch flags, Uptodown bounds, and APKMirror 404 cache."""

import json
import time
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from src import (
    apkcombo,
    apkmirror,
    apkpure,
    aptoide,
    direct,
    downloader,
    github,
    playstore,
    uptodown,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _resp(status=200, content=b"", text="", json_data=None, headers=None, url="https://example.test"):
    m = Mock()
    m.status_code = status
    m.content = content
    m.text = text or content.decode("utf-8", errors="ignore")
    m.headers = headers or {}
    m.url = url
    if json_data is not None:
        m.json.return_value = json_data
    m.raise_for_status.return_value = None
    return m


# ──────────────────────────────────────────────────────────────────────────────
# 1. Dispatcher SUPPORTS_ARCH tests
# ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("platform", ["uptodown", "apkcombo", "direct"])
def test_dispatcher_skips_universal_retry_for_arch_agnostic_mirrors(platform, tmp_path, monkeypatch):
    cfg_dir = tmp_path / "apps" / platform
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "sample.json").write_text(json.dumps({"package": "com.example.sample", "name": "sample"}))
    monkeypatch.chdir(tmp_path)

    mod = getattr(downloader, platform)
    assert getattr(mod, "SUPPORTS_ARCH", True) is False

    seen_arches = []

    def fake_get_link(version, app_name, config):
        seen_arches.append(config.get("arch"))
        return None

    with patch.object(mod, "get_download_link", side_effect=fake_get_link) as mock_link:
        apk, ver, _ = downloader.download_platform(
            "sample", platform, "cli", [], arch="arm64-v8a", override_version="1.2.3"
        )

    assert apk is None
    assert ver is None
    assert mock_link.call_count == 1
    assert seen_arches == ["arm64-v8a"]


@pytest.mark.parametrize("platform", ["apkmirror", "apkpure", "aptoide", "github", "playstore"])
def test_dispatcher_retries_universal_for_arch_aware_mirrors(platform, tmp_path, monkeypatch):
    cfg_dir = tmp_path / "apps" / platform
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "sample.json").write_text(json.dumps({"package": "com.example.sample", "name": "sample"}))
    monkeypatch.chdir(tmp_path)

    mod = getattr(downloader, platform)
    assert getattr(mod, "SUPPORTS_ARCH", True) is True

    seen_arches = []

    def fake_get_link(version, app_name, config):
        seen_arches.append(config.get("arch"))
        return None

    with patch.object(mod, "get_download_link", side_effect=fake_get_link) as mock_link:
        apk, ver, _ = downloader.download_platform(
            "sample", platform, "cli", [], arch="arm64-v8a", override_version="1.2.3"
        )

    assert apk is None
    assert ver is None
    assert mock_link.call_count == 2
    assert seen_arches == ["arm64-v8a", "universal"]


# ──────────────────────────────────────────────────────────────────────────────
# 2. Uptodown ordering, pagination bounds, and configured-page early stop
# ──────────────────────────────────────────────────────────────────────────────


def test_uptodown_configured_url_slug_is_index_zero():
    gboard_cfg = json.loads((REPO_ROOT / "apps/uptodown/gboard.json").read_text())
    duolingo_cfg = json.loads((REPO_ROOT / "apps/uptodown/duolingo.json").read_text())

    gboard_names = uptodown.generate_possible_uptodown_names(gboard_cfg)
    duolingo_names = uptodown.generate_possible_uptodown_names(duolingo_cfg)

    assert gboard_names[0] == "gboard-the-google-keyboard"
    assert duolingo_names[0] == "duolingo"
    # Deterministic and deduplicated
    assert gboard_names == uptodown.generate_possible_uptodown_names(gboard_cfg)
    assert len(gboard_names) == len(set(gboard_names))
    assert duolingo_names == uptodown.generate_possible_uptodown_names(duolingo_cfg)
    assert len(duolingo_names) == len(set(duolingo_names))


def test_uptodown_caps_pagination_and_stops_after_confirmed_configured_page():
    gboard_cfg = json.loads((REPO_ROOT / "apps/uptodown/gboard.json").read_text())
    requested_urls = []

    def fake_get(url, **kwargs):
        requested_urls.append(url)
        if url == "https://gboard-the-google-keyboard.en.uptodown.com/android/versions":
            return _resp(
                status=200,
                content=b'<html><body><h1 id="detail-app-name" data-code="4242">Gboard</h1></body></html>',
                url=url,
            )
        if "/apps/4242/versions/" in url:
            page = int(url.rsplit("/", 1)[-1])
            # Always newer than target so early-exit by version ordering does not trigger
            return _resp(status=200, json_data={"data": [{"version": f"99.{page}.0"}]}, url=url)
        return _resp(status=404, url=url)

    with patch.object(uptodown.session, "get", side_effect=fake_get):
        result = uptodown.get_download_link("18.0.3.954559732", "gboard", gboard_cfg)

    assert result is None
    assert len(requested_urls) == 1 + uptodown.MAX_VERSION_PAGES
    assert requested_urls[0] == "https://gboard-the-google-keyboard.en.uptodown.com/android/versions"
    # No heuristic slugs probed after the authoritative configured URL was exhausted
    assert all(u.startswith("https://gboard-the-google-keyboard.en.uptodown.com/") for u in requested_urls)


def test_uptodown_preserves_early_exit_when_versions_are_older_than_target():
    gboard_cfg = json.loads((REPO_ROOT / "apps/uptodown/gboard.json").read_text())
    requested_urls = []

    def fake_get(url, **kwargs):
        requested_urls.append(url)
        if url.endswith("/android/versions"):
            return _resp(
                status=200,
                content=b'<html><body><h1 id="detail-app-name" data-code="4242">Gboard</h1></body></html>',
                url=url,
            )
        return _resp(status=200, json_data={"data": [{"version": "10.0.0"}]}, url=url)

    with patch.object(uptodown.session, "get", side_effect=fake_get):
        result = uptodown.get_download_link("18.0.3", "gboard", gboard_cfg)

    assert result is None
    # 1 versions page + 1 paginated API call (stops immediately because 10.0.0 < 18.0.3)
    assert len(requested_urls) == 2


def test_uptodown_falls_back_when_configured_slug_lacks_data_code():
    cfg = {
        "name": "example-app",
        "package": "com.example.app",
        "url": "https://bad-slug.en.uptodown.com/android",
    }
    requested_urls = []

    def fake_get(url, **kwargs):
        requested_urls.append(url)
        if url == "https://bad-slug.en.uptodown.com/android/versions":
            # 200 OK but missing h1#detail-app-name[data-code]
            return _resp(status=200, content=b"<html><body><h1>Not an app page</h1></body></html>", url=url)
        return _resp(status=404, url=url)

    with patch.object(uptodown.session, "get", side_effect=fake_get):
        result = uptodown.get_download_link("1.0.0", "example-app", cfg)

    assert result is None
    assert requested_urls[0] == "https://bad-slug.en.uptodown.com/android/versions"
    assert len(requested_urls) > 1


# ──────────────────────────────────────────────────────────────────────────────
# 3. APKMirror 404 negative cache and Cloudflare block short-circuit
# ──────────────────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _clean_apkmirror_state():
    apkmirror._CF_SESSIONS.clear()
    apkmirror._PAGE_CACHE.clear()
    apkmirror._NOT_FOUND_CACHE.clear()
    apkmirror._good_profile = None
    apkmirror.reset_cloudflare_block()
    yield
    apkmirror._CF_SESSIONS.clear()
    apkmirror._PAGE_CACHE.clear()
    apkmirror._NOT_FOUND_CACHE.clear()
    apkmirror._good_profile = None
    apkmirror.reset_cloudflare_block()


def test_apkmirror_consecutive_fallback_misses_cache_404s_across_universal_retry():
    gboard_cfg = json.loads((REPO_ROOT / "apps/apkmirror/gboard.json").read_text())
    seen_urls = []

    class FakeSession:
        def __init__(self, impersonate=None, **kwargs):
            self.headers = {}

        def get(self, url, **kwargs):
            seen_urls.append(url)
            return _resp(status=404, url=url)

    with (
        patch.object(apkmirror.cffi_requests, "Session", FakeSession),
        patch.object(apkmirror, "get_build_number_for_version", return_value=(None, None)),
        patch.object(apkmirror, "find_release_page_from_main", return_value=None),
        patch("src.apkmirror.time.sleep", return_value=None),
    ):
        cfg_arm64 = dict(gboard_cfg, arch="arm64-v8a")
        cfg_univ = dict(gboard_cfg, arch="universal")
        assert apkmirror.get_download_link("18.0.3.954559732", "gboard", cfg_arm64) is None
        first_pass_count = len(seen_urls)
        assert apkmirror.get_download_link("18.0.3.954559732", "gboard", cfg_univ) is None

    assert first_pass_count == 40
    assert len(seen_urls) == 40
    assert len(seen_urls) == len(set(seen_urls))


def test_apkmirror_default_cf_get_does_not_cache_404():
    calls = []

    class FakeSession:
        def __init__(self, impersonate=None, **kwargs):
            self.headers = {}

        def get(self, url, **kwargs):
            calls.append(url)
            return _resp(status=404, url=url)

    with (
        patch.object(apkmirror.cffi_requests, "Session", FakeSession),
        patch("src.apkmirror.time.sleep", return_value=None),
    ):
        r1 = apkmirror._cf_get("https://www.apkmirror.com/missing", use_cache=True)
        r2 = apkmirror._cf_get("https://www.apkmirror.com/missing", use_cache=True)

    assert r1.status_code == 404
    assert r2.status_code == 404
    assert len(calls) == 2
    assert r1 is not r2
    assert "https://www.apkmirror.com/missing" not in apkmirror._NOT_FOUND_CACHE


@pytest.mark.parametrize("status_code", [403, 500, 502, 503])
def test_apkmirror_never_caches_403_or_5xx_even_with_cache_not_found(status_code):
    calls = []

    class FakeSession:
        def __init__(self, impersonate=None, **kwargs):
            self.headers = {}

        def get(self, url, **kwargs):
            calls.append(url)
            return _resp(status=status_code, text="plain error", headers={}, url=url)

    with (
        patch.object(apkmirror.cffi_requests, "Session", FakeSession),
        patch("src.apkmirror.time.sleep", return_value=None),
    ):
        r1 = apkmirror._cf_get("https://www.apkmirror.com/err", use_cache=True, cache_not_found=True)
        r2 = apkmirror._cf_get("https://www.apkmirror.com/err", use_cache=True, cache_not_found=True)

    assert r1.status_code == status_code
    assert r2.status_code == status_code
    assert len(calls) == 2
    assert "https://www.apkmirror.com/err" not in apkmirror._PAGE_CACHE
    assert "https://www.apkmirror.com/err" not in apkmirror._NOT_FOUND_CACHE


def test_apkmirror_never_caches_429_even_with_cache_not_found():
    responses = [_resp(status=429, text="rate limit"), _resp(status=200, text="ok")]
    calls = []

    class FakeSession:
        def __init__(self, impersonate=None, **kwargs):
            self.headers = {}

        def get(self, url, **kwargs):
            calls.append(url)
            return responses.pop(0)

    with (
        patch.object(apkmirror.cffi_requests, "Session", FakeSession),
        patch("src.apkmirror.time.sleep", return_value=None),
    ):
        r = apkmirror._cf_get("https://www.apkmirror.com/rate", use_cache=True, cache_not_found=True)

    assert r.status_code == 200
    assert len(calls) == 2
    assert "https://www.apkmirror.com/rate" not in apkmirror._NOT_FOUND_CACHE


def test_apkmirror_fallback_loop_breaks_immediately_on_apkmirror_blocked():
    gboard_cfg = json.loads((REPO_ROOT / "apps/apkmirror/gboard.json").read_text())
    calls = []

    def fake_cf_get(url, **kwargs):
        calls.append(url)
        if len(calls) == 2:
            raise apkmirror.ApkMirrorBlocked("CF challenge exhausted")
        return _resp(status=404, url=url)

    with (
        patch.object(apkmirror, "_cf_get", side_effect=fake_cf_get),
        patch.object(apkmirror, "get_build_number_for_version", return_value=(None, None)),
        patch.object(apkmirror, "find_release_page_from_main", return_value=None),
    ):
        result = apkmirror.get_download_link("18.0.3.954559732", "gboard", gboard_cfg)

    assert result is None
    assert len(calls) == 2


def test_apkmirror_fallback_loop_breaks_when_blocked_until_set_mid_loop():
    gboard_cfg = json.loads((REPO_ROOT / "apps/apkmirror/gboard.json").read_text())
    calls = []

    def fake_cf_get(url, **kwargs):
        calls.append(url)
        apkmirror._blocked_until = time.time() + 60.0
        return _resp(status=404, url=url)

    with (
        patch.object(apkmirror, "_cf_get", side_effect=fake_cf_get),
        patch.object(apkmirror, "get_build_number_for_version", return_value=(None, None)),
        patch.object(apkmirror, "find_release_page_from_main", return_value=None),
    ):
        result = apkmirror.get_download_link("18.0.3.954559732", "gboard", gboard_cfg)

    assert result is None
    assert len(calls) == 1


def test_apkmirror_reset_cloudflare_block_clears_not_found_cache():
    apkmirror._NOT_FOUND_CACHE["https://www.apkmirror.com/missing"] = _resp(status=404)
    apkmirror._blocked_until = time.time() + 60.0

    apkmirror.reset_cloudflare_block()

    assert apkmirror._blocked_until == 0.0
    assert apkmirror._NOT_FOUND_CACHE == {}
