"""The contract of ``decide()``: newest public release first, forced if needed.

The rule this file enforces is the whole product: the target is the newest
version that exists, and the patch bundle's ceiling is a fallback rather than a
cap. Every test that used to assert "target = min(public, ceiling)" now asserts
the opposite, because that is the change.
"""

from __future__ import annotations

import pytest

from engine.freshness.decide import decide
from engine.freshness.model import (
    MODE_FORCED,
    MODE_NATIVE,
    STATUS_BUILD,
    STATUS_FAILED,
    STATUS_REGRESSION,
    STATUS_SKIP,
)


def test_build_when_public_is_inside_the_bundles_support() -> None:
    d = decide("youtube", public="21.49.127", ceiling="21.49.127", previous="21.35.448")
    assert d.status == STATUS_BUILD
    assert d.target == "21.49.127"
    assert d.mode == MODE_NATIVE
    assert d.fallback_version is None
    assert d.behind == "0"
    assert d.should_publish


def test_a_newer_public_release_is_built_forced_not_skipped() -> None:
    """The defect this whole redesign exists to remove.

    YouTube 21.49.127 is newer than every patch bundle. The old decision
    returned PATCH_GAP and built 21.35.448, so the "always latest" claim was
    false by 14 releases. Newest wins; the ceiling becomes the fallback.
    """
    d = decide("youtube", public="21.49.127", ceiling="21.35.448", previous="21.35.448")
    assert d.status == STATUS_BUILD
    assert d.target == "21.49.127"
    assert d.mode == MODE_FORCED
    assert d.fallback_version == "21.35.448"
    assert d.behind == "0", "the target is the public release, so nothing is behind"
    assert d.should_publish


def test_force_is_implied_by_a_version_above_the_ceiling() -> None:
    d = decide("x", public="9.49.53", ceiling="9.35.54", previous=None)
    assert d.mode == MODE_FORCED
    assert d.fallback_version == "9.35.54"


def test_regression_never_publishes() -> None:
    # A public release older than what we already shipped. Refuse.
    d = decide("youtube", public="21.20.0", ceiling="21.20.0", previous="21.35.448")
    assert d.status == STATUS_REGRESSION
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
    assert d.mode == MODE_NATIVE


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


def test_a_published_build_with_metadata_is_not_a_regression() -> None:
    """Run 48934653158 refused to start with "REGRESSION: twitter, netflix".

    The published strings were ``12.50.0-prod.01`` and ``9.95.0 build 3 74836``;
    the public releases are ``12.50.0`` and ``9.95.0``. Those are the same
    releases, and the run must proceed.
    """
    netflix = decide(
        "netflix",
        public="9.95.0",
        ceiling="9.95.0",
        previous="9.95.0 build 3 74836",
        package="com.netflix.mediaclient",
        force=True,
    )
    assert netflix.status != STATUS_REGRESSION

    twitter = decide(
        "twitter",
        public="12.50.0",
        ceiling="12.41.0",
        previous="12.50.0-prod.01",
        package="com.twitter.android",
        force=True,
    )
    assert twitter.status != STATUS_REGRESSION


def test_already_at_the_newest_is_skipped_not_rebuilt() -> None:
    """A skip spends nothing. It is not a freshness claim, so it is not UP_TO_DATE."""
    d = decide("youtube", public="21.35.448", ceiling="21.35.448", previous="21.35.448")
    assert d.status == STATUS_SKIP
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


def test_missing_bundle_fails_loudly() -> None:
    """--force skips the version check, not the download of the patches."""
    d = decide("youtube", public="21.49.127", ceiling=None, previous="21.35.448")
    assert d.status == STATUS_FAILED
    assert not d.should_publish
    assert "bundle" in d.reason


def test_unresolved_public_is_a_skip_not_a_freshness_claim() -> None:
    d = decide("youtube", public=None, ceiling="21.35.448", previous="21.35.448")
    assert d.status == STATUS_SKIP
    assert "unresolved" in d.reason


def test_unresolved_public_without_history_fails() -> None:
    d = decide("youtube", public=None, ceiling="21.35.448", previous=None)
    assert d.status == STATUS_FAILED


@pytest.mark.parametrize(
    "public,ceiling,expected_mode",
    [
        ("21.49.127", "21.35.448", MODE_FORCED),
        ("21.35.448", "21.35.448", MODE_NATIVE),
        ("21.35.448", "21.49.127", MODE_NATIVE),
    ],
)
def test_the_target_is_always_the_public_release(public, ceiling, expected_mode) -> None:
    d = decide("x", public=public, ceiling=ceiling, previous=None)
    assert d.target == public
    assert d.mode == expected_mode
