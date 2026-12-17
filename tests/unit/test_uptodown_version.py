"""Uptodown's newest version is the newest by value, not by string order.

Measured on 2026-12-13: `https://1-1-1-1.en.uptodown.com/android` advertised
6.38.12 while `uptodown.get_latest_version` returned **6.38.9**, because the
module called `max()` on the version labels as text and "9" sorts above "1".
An app whose true newest release ends in a single digit above 1 was reported
one or more releases behind, which is exactly the kind of quiet staleness the
freshness table must not contain.
"""

from __future__ import annotations

from src import uptodown


class _Response:
    status_code = 200

    def __init__(self, html: str, url: str = "https://1-1-1-1.en.uptodown.com/android/versions"):
        self.content = html.encode()
        self.url = url
        self.headers: dict[str, str] = {}


def _page(*versions: str, package: str = "com.cloudflare.onedotonedotonedotone", data_code: str = "12345") -> str:
    items = "".join(
        f'<div class="item"><span class="version">{version}</span></div>' for version in versions
    )
    pkg_row = (
        f'<table class="technical-information"><tr><td>Package Name</td><td>{package}</td></tr></table>'
        if package
        else ""
    )
    return (
        f'<html><body><h1 id="detail-app-name" data-code="{data_code}">App</h1>'
        f'{pkg_row}<div id="versions-items-list">{items}</div></body></html>'
    )


def _serve(monkeypatch, html: str) -> None:
    monkeypatch.setattr(uptodown.session, "get", lambda url, **kw: _Response(html, url=url))


CONFIG = {"name": "1-1-1-1", "package": "com.cloudflare.onedotonedotonedotone", "version": ""}


def test_the_newest_version_is_the_numerically_newest(monkeypatch) -> None:
    _serve(monkeypatch, _page("6.38.12", "6.38.11", "6.38.10", "6.38.9", "6.38.8"))
    assert uptodown.get_latest_version("1-1-1-1", CONFIG) == "6.38.12"


def test_a_four_part_build_number_does_not_win_on_length(monkeypatch) -> None:
    _serve(monkeypatch, _page("21.9.1", "21.10.1"))
    assert uptodown.get_latest_version("1-1-1-1", CONFIG) == "21.10.1"


def test_generate_possible_uptodown_names_is_deterministic_and_filtered() -> None:
    gboard_cfg = {
        "package": "com.google.android.inputmethod.latin",
        "url": "https://gboard-the-google-keyboard.en.uptodown.com/android",
    }
    first = uptodown.generate_possible_uptodown_names(gboard_cfg)
    second = uptodown.generate_possible_uptodown_names(gboard_cfg)
    assert first == second
    assert first[0] == "gboard-the-google-keyboard"
    assert "google" not in first
    assert "android" not in first

    insta_cfg = {"name": "instagram", "package": "com.instagram.android"}
    insta_slugs = uptodown.generate_possible_uptodown_names(insta_cfg)
    assert insta_slugs[0] == "instagram"
    assert "android" not in insta_slugs
    assert "instagram-lite" not in insta_slugs
    assert "instagram-plus" not in insta_slugs

    yt_cfg = {"name": "youtube", "package": "com.google.android.youtube"}
    yt_slugs = uptodown.generate_possible_uptodown_names(yt_cfg)
    assert yt_slugs[0] == "youtube"
    assert "google" not in yt_slugs
    assert "android" not in yt_slugs
    assert "youtube-plus" not in yt_slugs
    assert "youtube-lite" not in yt_slugs

    mw_cfg = {"name": "minimal-widgets", "package": "com.jndapp.minimal.widgets"}
    mw_slugs = uptodown.generate_possible_uptodown_names(mw_cfg)
    assert mw_slugs[0] == "minimal-widgets"
    assert "widgets" not in mw_slugs


def test_get_latest_version_skips_wrong_package_http_200_page(monkeypatch) -> None:
    cfg = {"name": "instagram", "package": "com.instagram.android"}
    seen_urls: list[str] = []

    def fake_get(url, **kw):
        seen_urls.append(url)
        if url.startswith("https://instagram.en.uptodown.com/"):
            return _Response(_page("99.0.0", package="com.instagram.lite"), url=url)
        if url.startswith("https://com-instagram-android.en.uptodown.com/"):
            return _Response(_page("457.0.0.55.73", package="com.instagram.android"), url=url)
        return _Response(_page("1.0.0", package="com.other.app"), url=url)

    monkeypatch.setattr(uptodown.session, "get", fake_get)
    assert uptodown.get_latest_version("instagram", cfg) == "457.0.0.55.73"
    assert seen_urls[0] == "https://instagram.en.uptodown.com/android/versions"


def test_get_download_link_skips_wrong_package_http_200_page(monkeypatch) -> None:
    cfg = {"name": "instagram", "package": "com.instagram.android"}

    class _JsonResponse(_Response):
        def __init__(self, payload: dict, url: str):
            super().__init__("", url=url)
            self._payload = payload

        def json(self):
            return self._payload

        def raise_for_status(self):
            return None

    class _DownloadPageResponse(_Response):
        def raise_for_status(self):
            return None

    def fake_get(url, **kw):
        if url == "https://instagram.en.uptodown.com/android/versions":
            return _Response(_page("457.0.0", package="com.instagram.lite", data_code="999"), url=url)
        if url == "https://com-instagram-android.en.uptodown.com/android/versions":
            return _Response(_page("457.0.0", package="com.instagram.android", data_code="42"), url=url)
        if url == "https://com-instagram-android.en.uptodown.com/android/apps/42/versions/1":
            return _JsonResponse(
                {
                    "data": [
                        {
                            "version": "457.0.0",
                            "versionURL": {
                                "url": "https://com-instagram-android.en.uptodown.com/android",
                                "extraURL": "download",
                                "versionID": "777",
                            },
                        }
                    ]
                },
                url=url,
            )
        if url == "https://com-instagram-android.en.uptodown.com/android/download/777":
            return _DownloadPageResponse(
                '<html><body><button id="detail-download-button" data-url="abc123"></button></body></html>',
                url=url,
            )
        return _Response(_page("1.0.0", package="com.other.app"), url=url)

    monkeypatch.setattr(uptodown.session, "get", fake_get)
    link = uptodown.get_download_link("457.0.0", "instagram", cfg)
    assert link == "https://dw.uptodown.com/dwn/abc123"
