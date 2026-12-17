"""Reading APKPure's own signed URLs, and naming the file that arrives.

The build jobs could not download 16 of the 26 planned apps on 2026-12-12. The
log said `APKPure CDN: 403 for com.discord 357.17` because the versionCode
lookup called `app_version?pkg=` and parsed JSON, while the endpoint takes
`package_name=` and answers with a protobuf. Every CDN attempt was therefore a
403, and the 16 apps fell through to "no mirror served".

The payload does carry a signed `download.pureapk.com` URL per release, and the
`_fn` parameter is the base64 of the vendor's own filename. These tests pin that
contract without touching the network.
"""

from __future__ import annotations

import base64

from src import apkpure, utils


class _Response:
    status_code = 200

    def __init__(self, content: bytes, url: str = "https://api.pureapk.com/"):
        self.content = content
        self.url = url
        self.headers: dict[str, str] = {}


def _payload(*filenames: str) -> bytes:
    parts = []
    for index, filename in enumerate(filenames):
        encoded = base64.b64encode(filename.encode()).decode()
        parts.append(
            f"https://download.pureapk.com/b/APK/tok{index}?"
            f"_fn={encoded}&as=deadbeef&ai=123".encode()
        )
    return b"\x08\x01" + b"\x00".join(parts) + b"\x00"


def _serve(monkeypatch, body: bytes) -> None:
    monkeypatch.setattr(apkpure.std_requests, "get", lambda url, **kw: _Response(body))


def test_an_exact_release_is_found_by_its_filename(monkeypatch) -> None:
    _serve(
        monkeypatch,
        _payload(
            "Discord_v357.13 - Stable_apkpure.com.xapk",
            "Discord_v357.17 - Stable_apkpure.com.xapk",
        ),
    )
    url, version = apkpure.signed_download_url("com.discord", "357.17")
    assert version == "357.17"
    assert "tok1" in url


def test_a_missing_release_is_not_silently_substituted(monkeypatch) -> None:
    """Asking for 1.100.62 must not return 1.99.57 under the same name."""
    _serve(monkeypatch, _payload("Brave_v1.99.57_apkpure.com.xapk"))
    assert apkpure.signed_download_url("com.brave.browser", "1.100.62") is None


def test_the_newest_release_is_used_when_none_is_requested(monkeypatch) -> None:
    _serve(
        monkeypatch,
        _payload(
            "Spotify_v9.2.4.2644_apkpure.com.xapk",
            "Spotify_v9.2.8.2987_apkpure.com.xapk",
        ),
    )
    _, version = apkpure.signed_download_url("com.spotify.music")
    assert version == "9.2.8.2987"


def test_a_plain_apk_wins_over_a_split_bundle(monkeypatch) -> None:
    _serve(
        monkeypatch,
        _payload(
            "Maps_v26.49.00.1032234246_apkpure.com.xapk",
            "Maps_v26.49.00.1032234246_apkpure.com.apk",
        ),
    )
    url, _ = apkpure.signed_download_url("com.google.android.apps.maps", "26.49.00.1032234246")
    assert "/APK/tok1?" in url, url


def test_the_requested_abi_wins_when_the_vendor_ships_one_per_abi(monkeypatch) -> None:
    _serve(
        monkeypatch,
        _payload(
            "App_v1.0.0-armeabi-v7a_apkpure.com.apk",
            "App_v1.0.0-arm64-v8a_apkpure.com.apk",
        ),
    )
    url, _ = apkpure.signed_download_url("com.example.app", "1.0.0", arch="arm64-v8a")
    assert "/APK/tok1?" in url, url


def test_the_saved_file_uses_the_vendor_filename(monkeypatch) -> None:
    token = base64.b64encode(b"Discord_v357.17 - Stable_apkpure.com.xapk").decode()
    response = _Response(b"", url=f"https://download.pureapk.com/b/XAPK/abc?_fn={token}")
    assert utils.extract_filename(response) == "Discord_v357.17 - Stable_apkpure.com.xapk"


def test_the_latest_lookup_reads_the_signed_list(monkeypatch) -> None:
    """The "latest" retry answered nothing for pinterest and spotify.

    `get_latest_version` scraped the apkpure.net search page, which failed with
    "could not determine latest version" while the API listed 14.25.0 and
    9.2.8.2987 for those two. Both apps were then skipped although a buildable
    release existed.
    """
    _serve(
        monkeypatch,
        _payload(
            "Pinterest_v14.25.0_apkpure.com.apk",
            "Pinterest_v14.24.0_apkpure.com.apk",
        ),
    )
    version = apkpure.get_latest_version("pinterest", {"package": "com.pinterest"})
    assert version == "14.25.0"


def test_signed_entries_filters_tv_wear_and_prerelease_variants(monkeypatch) -> None:
    _serve(
        monkeypatch,
        _payload(
            "YouTube_for_Android_TV_v22.0.0_apkpure.com.apk",
            "YouTube_Wear_OS_v22.1.0_apkpure.com.apk",
            "YouTube_v22.2.0-beta_apkpure.com.apk",
            "YouTube_v22.3.0-alpha_apkpure.com.apk",
            "YouTube_v22.4.0-canary_apkpure.com.apk",
            "YouTube_v22.5.0-nightly_apkpure.com.apk",
            "YouTube_v21.49.127_apkpure.com.apk",
        ),
    )
    entries = apkpure._signed_entries("com.google.android.youtube")
    assert [e["version"] for e in entries] == ["21.49.127"]
    url, version = apkpure.signed_download_url("com.google.android.youtube")
    assert version == "21.49.127"
    assert "tok6" in url

