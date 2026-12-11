"""The freshness contract and the monotonic invariant over it."""

from __future__ import annotations

from engine.freshness import previous_versions, to_json
from engine.freshness.model import FreshnessRecord
from engine.freshness import version as v


def _record(app: str, status: str, built: str | None) -> FreshnessRecord:
    return FreshnessRecord(
        app=app,
        package=f"com.example.{app}",
        arch="universal",
        status=status,
        public={"version": "21.49.127"},
        ceiling={"max_version": "21.35.448"},
        built_version=built,
    )


def test_schema_and_counts() -> None:
    payload = to_json(
        [
            _record("youtube", "PATCH_GAP", "21.35.448"),
            _record("duolingo", "BUILD", "6.99.1"),
            _record("reddit", "UP_TO_DATE", "2026.40.0"),
        ],
        generated_at="2026-12-12T00:00:00Z",
    )
    assert payload["schema"] == "alwayslatest/freshness@1"
    assert payload["counts"]["PATCH_GAP"] == 1
    assert payload["counts"]["BUILD"] == 1
    # Regressions and failures sort to the front so a reader cannot miss them.
    assert payload["apps"][0]["status"] == "PATCH_GAP"


def test_previous_versions_round_trip() -> None:
    payload = to_json([_record("youtube", "PATCH_GAP", "21.35.448")], generated_at="x")
    assert previous_versions(payload) == {"youtube": "21.35.448"}


def test_monotonic_check_catches_a_downgrade() -> None:
    before = to_json([_record("youtube", "BUILD", "21.35.448")], generated_at="a")
    after = to_json([_record("youtube", "BUILD", "21.30.216")], generated_at="b")
    then = previous_versions(before)
    now = previous_versions(after)
    assert v.lt(now["youtube"], then["youtube"])


def test_monotonic_check_allows_equal_and_newer() -> None:
    before = previous_versions(to_json([_record("youtube", "BUILD", "21.35.448")], generated_at="a"))
    for candidate in ("21.35.448", "21.49.127"):
        assert not v.lt(candidate, before["youtube"])
