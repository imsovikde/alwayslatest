"""Version ordering. The cases that broke the upstream comparison."""

from __future__ import annotations

import pytest

from engine.freshness import version as v


@pytest.mark.parametrize(
    "left,right,expected",
    [
        ("1.10.0", "1.9.9", 1),          # lexical compare says the opposite
        ("21.35.448", "21.9.1", 1),      # lexical compare says the opposite
        ("18.58.3", "18.8.3", 1),
        ("21.35.448", "21.35.448", 0),
        ("6.98.4", "6.99.1", -1),
        ("21.35.448", "21.49.127", -1),
        ("4.10.29", "4.10.18", 1),
        ("351.11", "350.8", 1),
    ],
)
def test_compare(left: str, right: str, expected: int) -> None:
    assert v.compare(left, right) == expected


def test_four_part_build_number_is_ordered_numerically() -> None:
    assert v.gt("18.8.3.1022711984", "18.8.3.999")
    assert v.gt("18.8.3.999", "18.5.4.100")


def test_channel_and_arch_suffixes_are_stripped() -> None:
    assert v.eq("4.10.29-googleplay", "4.10.29")
    assert v.eq("21.35.448-arm64-v8a", "21.35.448")
    assert v.eq("v21.35.448", "21.35.448")


def test_discord_dash_component() -> None:
    # "351.11.-.Stable" — the dash is a placeholder, not a number.
    assert v.parse("351.11.-.Stable") == (351, 11)
    assert v.gt("351.11.-.Stable", "350.8.-.Stable")


def test_unparseable_version_raises() -> None:
    with pytest.raises(v.VersionError):
        v.parse("nightly")


def test_max_and_min_ignore_garbage() -> None:
    assert v.max_version(["21.9.1", "nightly", "21.35.448", None]) == "21.35.448"
    assert v.min_version(["21.9.1", "21.35.448"]) == "21.9.1"


def test_behind_by() -> None:
    assert v.behind_by("21.35.448", "21.35.448") == "0"
    assert v.behind_by("21.35.448", "21.49.127") == "minor+14"
    assert v.behind_by("21.49.127", "21.35.448") == "ahead"
    assert v.behind_by("20.10.1", "21.10.1") == "major+1"
