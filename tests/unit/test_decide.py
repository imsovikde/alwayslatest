"""The five decisions, including the one the upstream code could not make."""

from __future__ import annotations

import pytest

from engine.freshness.decide import decide
from engine.freshness.model import (
    STATUS_BUILD,
    STATUS_FAILED,
    STATUS_PATCH_GAP,
    STATUS_REGRESSION,
    STATUS_UP_TO_DATE,
)


def test_build_when_public_is_patchable() -> None:
    d = decide("youtube", public="21.49.127", ceiling="21.49.127", previous="21.35.448")
    assert d.status == STATUS_BUILD
    assert d.target == "21.49.127"
    assert d.behind == "0"
    assert d.should_publish


def test_patch_gap_builds_the_ceiling_and_labels_the_distance() -> None:
    d = decide("youtube", public="21.49.127", ceiling="21.35.448", previous="21.30.216")
    assert d.status == STATUS_PATCH_GAP
    assert d.target == "21.35.448"
    assert d.behind == "minor+14"
    assert d.public_version == "21.49.127"
    assert d.should_publish


def test_regression_never_publishes() -> None:
    # The exact upstream failure: newest patchable version is older than what
    # is already published.
    d = decide("youtube", public="21.20.0", ceiling="21.20.0", previous="21.35.448")
    assert d.status == STATUS_REGRESSION
    assert d.target is not None
    assert not d.should_publish
    assert not d.should_build


def test_regression_survives_force() -> None:
    d = decide("youtube", public="21.20.0", ceiling="21.20.0", previous="21.35.448", force=True)
    assert d.status == STATUS_REGRESSION


def test_authorised_rollback_is_the_only_way_down() -> None:
    d = decide(
        "youtube",
        public="21.49.127",
        ceiling="21.49.127",
        previous="21.49.127",
        rollback_to="21.35.448",
        rollback_authorized=True,
    )
    assert d.status == STATUS_BUILD
    assert d.target == "21.35.448"


def test_rollback_without_authorisation_is_refused() -> None:
    d = decide(
        "youtube",
        public="21.49.127",
        ceiling="21.49.127",
        previous="21.49.127",
        rollback_to="21.35.448",
        rollback_authorized=False,
    )
    assert d.status == STATUS_REGRESSION


def test_up_to_date_is_a_no_op() -> None:
    d = decide("youtube", public="21.35.448", ceiling="21.35.448", previous="21.35.448")
    assert d.status == STATUS_UP_TO_DATE
    assert d.target == "21.35.448"
    assert not d.should_build
    assert not d.should_publish


def test_bundle_change_forces_a_rebuild_at_the_same_version() -> None:
    d = decide(
        "youtube",
        public="21.35.448",
        ceiling="21.35.448",
        previous="21.35.448",
        bundle_changed=True,
    )
    assert d.status == STATUS_BUILD


def test_missing_ceiling_fails_loudly() -> None:
    d = decide("youtube", public="21.49.127", ceiling=None, previous="21.35.448")
    assert d.status == STATUS_FAILED
    assert not d.should_publish
    assert "ceiling" in d.reason


def test_unresolved_public_keeps_last_verified_build() -> None:
    d = decide("youtube", public=None, ceiling="21.35.448", previous="21.35.448")
    assert d.status == STATUS_UP_TO_DATE
    assert "unresolved" in d.reason


def test_unresolved_public_without_history_fails() -> None:
    d = decide("youtube", public=None, ceiling="21.35.448", previous=None)
    assert d.status == STATUS_FAILED


@pytest.mark.parametrize("public,ceiling,expected", [
    ("21.49.127", "21.35.448", "21.35.448"),
    ("21.35.448", "21.49.127", "21.35.448"),
    ("21.9.1", "21.10.0", "21.9.1"),
])
def test_target_is_always_the_lower_of_public_and_ceiling(public, ceiling, expected) -> None:
    d = decide("x", public=public, ceiling=ceiling, previous=None)
    assert d.target == expected
