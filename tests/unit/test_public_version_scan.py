"""Reading a version out of APKPure's protobuf without mangling it.

Two real failures motivated these tests:

* The byte scanner had no left boundary, so it started one character into a
  longer number: a payload containing ``2026.49.0`` produced ``026.49.0``.
  That string then compared as major 26 against a bundle ceiling of 2026 and
  the decision logic concluded, confidently, that Reddit was up to date.
* ``_plausible`` capped the major at 60, which is a YouTube-shaped assumption.
  Reddit's 2026, Instagram's 457, Facebook's 589 and Oddmar's 0.111 were all
  rejected, so six apps read as "public version unresolved".
"""

from __future__ import annotations

from engine.freshness import public_version as pv


def _scan(payload: bytes) -> list[str]:
    found = []
    for match in pv._VERSION_RE.finditer(payload):
        candidate = match.group(1).decode()
        if pv._plausible(candidate):
            found.append(candidate)
    return found


def test_a_four_digit_major_is_not_split() -> None:
    """The exact defect: 2026.49.0 must not become 026.49.0."""
    assert _scan(b"com.reddit.frontpage\x00\x012026.49.0\x00") == ["2026.49.0"]


def test_a_five_segment_version_is_read_whole() -> None:
    """The byte shape of a real APKPure payload for com.facebook.katana.

    The version is a length-delimited protobuf field, so the byte before it is
    a length prefix, not a dot — and the byte after it is ``:``, not the end of
    the buffer. Both are why a stricter pattern matched nothing.
    """
    payload = b"\x0e589.0.0.103.55:\x28\x8a\x3c\x4b\x26\x2d"
    assert _scan(payload) == ["589.0.0.103.55"]


def test_a_four_digit_major_is_plausible() -> None:
    assert pv._plausible("2026.49.0")
    assert pv._plausible("457.0.0.57.74")
    assert pv._plausible("589.0.0.103.55")
    assert pv._plausible("0.111")


def test_absurd_numbers_are_still_rejected() -> None:
    assert not pv._plausible("99999.1.1")
    assert not pv._plausible("131.0.0.123456789")


def test_a_version_code_is_not_a_version() -> None:
    """``7078272282`` is a single number, not a dotted version."""
    assert _scan(b"\x08\x887078272282") == []


def test_ordinary_versions_survive() -> None:
    assert _scan(b"\x0821.49.127\x08") == ["21.49.127"]


def test_play_page_versions_exclude_ratings_and_android_level() -> None:
    """Captured shape: the page quotes the version, the rating, and "7.0"."""
    from engine.freshness.public_version import versions_from_play_html

    html = '"4.7","7.0","6.38.11","6.38.12","1.1.1.1"'
    assert sorted(set(versions_from_play_html(html))) == ["1.1.1.1", "6.38.11", "6.38.12"]


def test_play_page_without_a_version_yields_nothing() -> None:
    from engine.freshness.public_version import versions_from_play_html

    assert versions_from_play_html('"4.5","4.6","7.0"') == ()
