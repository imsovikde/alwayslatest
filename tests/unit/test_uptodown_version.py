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


def _page(*versions: str) -> str:
    items = "".join(
        f'<div class="item"><span class="version">{version}</span></div>' for version in versions
    )
    return f'<html><body><div id="versions-items-list">{items}</div></body></html>'


def _serve(monkeypatch, html: str) -> None:
    monkeypatch.setattr(uptodown.session, "get", lambda url, **kw: _Response(html))


CONFIG = {"name": "1-1-1-1", "package": "com.cloudflare.onedotonedotonedotone", "version": ""}


def test_the_newest_version_is_the_numerically_newest(monkeypatch) -> None:
    _serve(monkeypatch, _page("6.38.12", "6.38.11", "6.38.10", "6.38.9", "6.38.8"))
    assert uptodown.get_latest_version("1-1-1-1", CONFIG) == "6.38.12"


def test_a_four_part_build_number_does_not_win_on_length(monkeypatch) -> None:
    _serve(monkeypatch, _page("21.9.1", "21.10.1"))
    assert uptodown.get_latest_version("1-1-1-1", CONFIG) == "21.10.1"
