"""Reading a version out of APKPure and Play without inventing one.

Two real failures motivated these tests:

* Scanning APKPure's protobuf for "anything that looks like a version" put a
  review count ahead of the release: YouTube resolved to ``999.99`` while the
  payload's own signed download filename said ``21.49.127``.
* ``_plausible`` capped the major at 60, which is a YouTube-shaped assumption.
  Reddit's 2026, Instagram's 457, Facebook's 589 and Oddmar's 0.111 were all
  rejected, so six apps read as "public version unresolved".
"""

from __future__ import annotations

import base64

from engine.freshness import public_version as pv


def _fn_payload(*filenames: str) -> bytes:
    """Build the `_fn=<base64>` shape the real payload uses."""
    parts = []
    for filename in filenames:
        encoded = base64.b64encode(filename.encode()).decode()
        parts.append(f"_fn={encoded}".encode())
    return b"\x08\x01" + b"\x00".join(parts) + b"\x00"


def test_the_filename_is_the_version_not_a_review_count() -> None:
    """YouTube's payload contains 999.99 as data; its filename says 21.49.127."""
    body = _fn_payload(
        "YouTube_v21.49.127_apkpure.com.xapk",
        "YouTube_v21.49.127_apkpure.com.apk",
        "YouTube_v21.49.127-SECONDARY_apkpure.com.apk",
        "YouTube_v21.48.10_apkpure.com.apk",
    )
    assert set(pv.versions_from_apkpure(body)) == {"21.49.127", "21.48.10"}


def test_a_long_build_component_is_kept() -> None:
    """Gboard is 18.8.3.1022711984; truncating the build number invents a version."""
    body = _fn_payload(
        "Gboard_v18.8.3.1022711984-release-arm64-v8a_apkpure.com.xapk",
    )
    assert pv.versions_from_apkpure(body) == ("18.8.3.1022711984",)


def test_a_google_maps_filename_is_read_whole() -> None:
    body = _fn_payload("Google_Maps_v26.49.00.1032234246_apkpure.com.apk")
    assert pv.versions_from_apkpure(body) == ("26.49.00.1032234246",)


def test_a_payload_without_signed_urls_yields_nothing() -> None:
    """junk numbers alone must not become a version."""
    assert pv.versions_from_apkpure(b'\x22\x06999.99\x00') == ()


def test_a_channel_suffix_does_not_hide_the_version() -> None:
    """Discord's filename is 'Discord_v357.17 - Stable_apkpure.com.xapk'."""
    body = _fn_payload(
        "Discord_v357.17 - Stable_apkpure.com.xapk",
        "Discord_v357.13 - Stable_apkpure.com.xapk",
    )
    assert set(pv.versions_from_apkpure(body)) == {"357.17", "357.13"}


def test_a_four_digit_major_is_plausible() -> None:
    assert pv._plausible("2026.49.0")
    assert pv._plausible("457.0.0.57.74")
    assert pv._plausible("589.0.0.103.55")
    assert pv._plausible("0.111")


def test_absurd_numbers_are_still_rejected() -> None:
    assert not pv._plausible("99999.1.1")
    assert not pv._plausible("131.0.0.123456789")


def test_play_page_versions_exclude_ratings_and_android_level() -> None:
    """Captured shape: the page quotes the version, the rating, and "7.0"."""
    html = '"4.7","7.0","6.38.11","6.38.12","1.1.1.1"'
    assert sorted(set(pv.versions_from_play_html(html))) == ["1.1.1.1", "6.38.11", "6.38.12"]


def test_play_page_without_a_version_yields_nothing() -> None:
    assert pv.versions_from_play_html('"4.5","4.6","7.0"') == ()


def test_apkpure_filter_excludes_tv_wear_watch_and_prerelease() -> None:
    body = _fn_payload(
        "YouTube_for_Android_TV_v5.12.0_apkpure.com.apk",
        "YouTube_TV_v22.0.0_apkpure.com.apk",
        "Google_Maps_Wear_OS_v27.0.0_apkpure.com.apk",
        "Spotify_Watch_v9.9.0_apkpure.com.apk",
        "Instagram_v458.0.0.0.10-beta_apkpure.com.apk",
        "Discord_v358.0 - Alpha_apkpure.com.xapk",
        "Chrome_Canary_v135.0.0_apkpure.com.apk",
        "Firefox_Nightly_v135.0.0_apkpure.com.apk",
        "Pinterest_v14.47.0_apkpure.com.apk",
        "Discord_v357.17 - Stable_apkpure.com.xapk",
    )
    assert set(pv.versions_from_apkpure(body)) == {"14.47.0", "357.17"}


def test_default_sources_includes_third_probe_and_preserves_max_semantics(monkeypatch) -> None:
    from engine.freshness.model import SourceProbe

    assert len(pv.DEFAULT_SOURCES) == 3
    assert "apkpure_api" in pv.DEFAULT_SOURCES
    assert "playstore_html" in pv.DEFAULT_SOURCES
    assert "aptoide_api" in pv.DEFAULT_SOURCES

    # Scenario 1: playstore_html fails and apkpure_api lags, third source resolves newest
    monkeypatch.setitem(
        pv._RESOLVERS,
        "apkpure_api",
        lambda pkg, timeout=45: SourceProbe(name="apkpure_api", url="https://apkpure", status=200, version="14.25.0"),
    )
    monkeypatch.setitem(
        pv._RESOLVERS,
        "playstore_html",
        lambda pkg, timeout=45: SourceProbe(name="playstore_html", url="https://play", status=200, error="client-rendered"),
    )
    monkeypatch.setitem(
        pv._RESOLVERS,
        "aptoide_api",
        lambda pkg, timeout=45: SourceProbe(name="aptoide_api", url="https://aptoide", status=200, version="14.47.0"),
    )
    probe = pv.resolve_public("com.pinterest")
    assert probe.version == "14.47.0"
    assert len(probe.sources) == 3
    assert probe.agreement == 1
    assert probe.conflict is True

    # Scenario 2: apkpure_api misses, third source still resolves
    monkeypatch.setitem(
        pv._RESOLVERS,
        "apkpure_api",
        lambda pkg, timeout=45: SourceProbe(name="apkpure_api", url="https://apkpure", status=404, error="not found"),
    )
    probe2 = pv.resolve_public("com.jndapp.minimal.widgets")
    assert probe2.version == "14.47.0"
    assert len(probe2.sources) == 3
    assert probe2.agreement == 1
    assert probe2.conflict is False
