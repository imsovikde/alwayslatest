"""The outcome file, not the plan, decides what the release page claims."""

from __future__ import annotations

from engine.freshness import to_json
from engine.freshness.model import (
    STATUS_BUILD,
    STATUS_FAILED,
    STATUS_PATCH_GAP,
    STATUS_SKIP,
    FreshnessRecord,
)
from engine.publish.outcomes import apply_outcomes


def _row(app: str, status: str, target: str, public: str, ceiling: str) -> FreshnessRecord:
    return FreshnessRecord(
        app=app,
        package=f"com.example.{app}",
        arch="universal",
        status=status,
        public={"version": public},
        ceiling={"max_version": ceiling},
        built_version=target,
    )


def _payload():
    return to_json(
        [
            _row("youtube", "BUILD", "21.49.127", "21.49.127", "21.35.448"),
            _row("reddit", "BUILD", "2026.41.0", "2026.41.0", "2026.41.0"),
            _row("spotify", "SKIP", "9.0.1", "9.0.1", "9.0.1"),
        ],
        generated_at="2026-12-12T00:00:00Z",
    )


def test_a_successful_forced_build_is_recorded_as_built() -> None:
    payload = apply_outcomes(
        _payload(),
        [{"app": "youtube", "status": "BUILD", "version": "21.49.127", "mode": "forced"}],
    )
    row = next(r for r in payload["apps"] if r["app"] == "youtube")
    assert row["status"] == STATUS_BUILD
    assert row["built_version"] == "21.49.127"
    assert row["mode"] == "forced"
    assert row["behind"] == "0"


def test_a_stock_build_is_recorded_as_failed_with_its_reason() -> None:
    """A run that applied only the injected patch is not a build.

    On 2026-12-14 truecaller's row said BUILD while the APK carried one patch,
    the engine's "Change installer source". The release must not claim a build
    it does not hold, and the reason has to survive into freshness.json.
    """
    payload = apply_outcomes(
        _payload(),
        [
            {
                "app": "youtube",
                "status": "STOCK",
                "mode": "native",
                "reason": "the patch bundle has no patch that applies to this release",
            }
        ],
    )
    row = next(r for r in payload["apps"] if r["app"] == "youtube")
    assert row["status"] == STATUS_FAILED
    assert row["built_version"] is None
    assert any("no patch that applies" in note for note in row["notes"])



def test_a_forced_build_that_fell_back_publishes_the_gap_not_the_plan() -> None:
    payload = apply_outcomes(
        _payload(),
        [
            {
                "app": "youtube",
                "status": "PATCH_GAP",
                "version": "21.35.448",
                "mode": "native",
                "reason": "forced patch of 21.49.127 failed",
            }
        ],
    )
    row = next(r for r in payload["apps"] if r["app"] == "youtube")
    assert row["status"] == STATUS_PATCH_GAP
    assert row["built_version"] == "21.35.448"
    assert row["behind"] == "minor+14"
    assert any("21.49.127" in n for n in row["notes"])


def test_the_gap_states_how_many_patches_the_forced_run_applied() -> None:
    """The generic sentence hides the measurement that justified the fallback.

    On 2026-12-11 the forced YouTube build applied 8 of 134 patches before the
    rebuild aborted. "Produced no verifiable artifact" is true but does not say
    that the artifact would have been an unpatched app with a new version.
    """
    payload = apply_outcomes(
        _payload(),
        [
            {
                "app": "youtube",
                "status": "PATCH_GAP",
                "version": "21.35.448",
                "mode": "native",
                "forced": {
                    "status": "PATCH_FAILED",
                    "reason": "the forced build applied 8 of 134 patches (6%)",
                    "patches_applied": 8,
                    "patches_total": 134,
                },
            }
        ],
    )
    row = next(r for r in payload["apps"] if r["app"] == "youtube")
    note = row["notes"][0]
    assert "applied 8 of 134 patches" in note
    assert "[8 of 134 patches applied]" in note


def test_a_built_outcome_is_recognised_under_its_own_name() -> None:
    """src says BUILT; freshness says BUILD. Seven apps were lost to that gap.

    Run 48908110569 produced signed APKs for chess, gboard, google-photos,
    pocketcasts, reddit, sdmaidse and twitter, and published all seven as
    FAILED with the reason "no attempt recorded" because "BUILT" matched no
    branch in this function.
    """
    payload = apply_outcomes(
        _payload(),
        [
            {
                "app": "youtube",
                "status": "BUILT",
                "version": "21.49.127",
                "mode": "forced",
                "reason": "no attempt recorded",
            }
        ],
    )
    row = next(r for r in payload["apps"] if r["app"] == "youtube")
    assert row["status"] == STATUS_BUILD
    assert row["built_version"] == "21.49.127"


def test_a_skip_records_no_build() -> None:
    payload = apply_outcomes(
        _payload(),
        [{"app": "spotify", "status": "SKIP", "reason": "no mirror served 9.0.1"}],
    )
    row = next(r for r in payload["apps"] if r["app"] == "spotify")
    assert row["status"] == STATUS_SKIP
    assert row["built_version"] is None


def test_a_missing_outcome_demotes_a_planned_build_to_failed() -> None:
    payload = apply_outcomes(_payload(), [])
    reddit = next(r for r in payload["apps"] if r["app"] == "reddit")
    assert reddit["status"] == STATUS_FAILED
    assert reddit["built_version"] is None
    assert any("no outcome" in n for n in reddit["notes"])


def test_a_build_whose_asset_never_arrived_is_demoted() -> None:
    """Run 48924196086 lost discord and netflix after the fact.

    Both jobs built and uploaded, GitHub renamed the two space-bearing assets,
    and the prune step deleted them. The audit still said BUILD, so the next run
    would have skipped netflix as already published and it would never come back.
    """
    payload = apply_outcomes(
        _payload(),
        [{"app": "spotify", "status": "BUILT", "version": "9.2.8.2987"}],
        assets=[{"app": "youtube", "name": "youtube-universal-morphe-v21.35.448.apk"}],
    )
    row = next(r for r in payload["apps"] if r["app"] == "spotify")
    assert row["status"] == STATUS_FAILED
    assert row["built_version"] is None
    assert any("no file reached the release" in n for n in row["notes"])


def test_a_build_whose_asset_arrived_keeps_its_version() -> None:
    payload = apply_outcomes(
        _payload(),
        [{"app": "spotify", "status": "BUILT", "version": "9.2.8.2987"}],
        assets=[{"app": "spotify", "name": "spotify-arm64-v8a-spicetify-v9.2.8.2987.apk"}],
    )
    row = next(r for r in payload["apps"] if r["app"] == "spotify")
    assert row["status"] == STATUS_BUILD
    assert row["built_version"] == "9.2.8.2987"


def test_a_built_row_names_the_asset_and_its_hash() -> None:
    """The audit has to be checkable without guessing which file it means."""
    payload = apply_outcomes(
        _payload(),
        [{"app": "spotify", "status": "BUILT", "version": "9.2.8.2987"}],
        assets=[
            {
                "app": "spotify",
                "name": "spotify-arm64-v8a-spicetify-v9.2.8.2987.apk",
                "sha256": "a" * 64,
                "size_bytes": 12345,
            }
        ],
    )
    row = next(r for r in payload["apps"] if r["app"] == "spotify")
    assert row["asset"] == "spotify-arm64-v8a-spicetify-v9.2.8.2987.apk"
    assert row["sha256"] == "a" * 64
    assert row["size_bytes"] == 12345


def test_a_demoted_row_keeps_no_asset_identity() -> None:
    """A version that never arrived must not leave a filename behind."""
    payload = apply_outcomes(
        _payload(),
        [{"app": "spotify", "status": "BUILT", "version": "9.2.8.2987"}],
        assets=[{"app": "youtube", "name": "youtube-universal-morphe-v21.35.448.apk"}],
    )
    row = next(r for r in payload["apps"] if r["app"] == "spotify")
    assert row["status"] == STATUS_FAILED
    assert row["asset"] is None
    assert row["sha256"] is None


def test_without_an_asset_list_nothing_is_demoted() -> None:
    """The old call signature must keep working for other entry points."""
    payload = apply_outcomes(
        _payload(), [{"app": "spotify", "status": "BUILT", "version": "9.2.8.2987"}]
    )
    row = next(r for r in payload["apps"] if r["app"] == "spotify")
    assert row["status"] == STATUS_BUILD


def test_a_build_older_than_the_public_release_is_published_as_a_gap() -> None:
    """A job can exit 0 and still produce the wrong version.

    The download step retries "latest" when the exact version string is not
    indexed, so a mirror can serve an older build. Reporting that as BUILD with
    behind 0 is the original lie in a new place.
    """
    payload = apply_outcomes(
        _payload(),
        [{"app": "youtube", "status": "BUILD", "version": "21.35.448", "mode": "forced"}],
    )
    row = next(r for r in payload["apps"] if r["app"] == "youtube")
    assert row["status"] == STATUS_PATCH_GAP
    assert row["built_version"] == "21.35.448"
    assert row["behind"] == "minor+14"
    assert any("older than the public release" in n for n in row["notes"])


def test_counts_follow_the_merged_rows() -> None:
    payload = apply_outcomes(
        _payload(),
        [
            {"app": "youtube", "status": "BUILD", "version": "21.49.127"},
            {"app": "reddit", "status": "SKIP", "reason": "not served"},
            {"app": "spotify", "status": "PATCH_FAILED", "reason": "boom"},
        ],
    )
    assert payload["counts"][STATUS_BUILD] == 1
    assert payload["counts"][STATUS_SKIP] == 1
    assert payload["counts"][STATUS_FAILED] == 1
