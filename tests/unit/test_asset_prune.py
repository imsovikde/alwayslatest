"""Superseded-asset pruning. The 717 MB defect, in a test."""

from __future__ import annotations

from engine.publish.assets import asset_identity, missing_from_release, plan_prune


def test_identity_of_a_real_asset() -> None:
    assert asset_identity("youtube-universal-morphe-v21.35.448.apk") == ("youtube", "universal")
    assert asset_identity("youtube-music-arm64-v8a-morphe-v9.35.54.apk") == ("youtube-music", "arm64-v8a")
    assert asset_identity("chess-arm64-v8a-noam-v4.10.29-googleplay.apk") == ("chess", "arm64-v8a")


def test_singletons_have_no_identity() -> None:
    for name in ("freshness.json", "manifest.json", "obtainium.json", "downloads.html", "build_report.json"):
        assert asset_identity(name) is None


def test_old_version_is_deleted_new_one_is_not() -> None:
    existing = [
        "chess-arm64-v8a-noam-v4.10.18-googleplay.apk",
        "chess-arm64-v8a-noam-v4.10.29-googleplay.apk",
        "gboard-arm64-v8a-jasonwu-v18.5.4.993608717-release.apk",
        "freshness.json",
    ]
    incoming = [
        "chess-arm64-v8a-noam-v4.10.29-googleplay.apk",
        "gboard-arm64-v8a-jasonwu-v18.8.3.1022711984-release.apk",
    ]
    assert plan_prune(existing, incoming) == [
        "chess-arm64-v8a-noam-v4.10.18-googleplay.apk",
        "gboard-arm64-v8a-jasonwu-v18.5.4.993608717-release.apk",
    ]


def test_other_apps_are_never_touched() -> None:
    existing = ["reddit-arm64-v8a-morphe-v2026.40.0.apk", "twitter-arm64-v8a-piko-v12.39.0-prod.01.apk"]
    incoming = ["youtube-universal-morphe-v21.35.448.apk"]
    assert plan_prune(existing, incoming) == []


def test_a_build_that_never_reached_the_release_is_named() -> None:
    """The release claimed 24 builds and held 22, and nothing noticed.

    Discord and netflix were uploaded and then deleted by the same run's prune,
    because GitHub had rewritten the spaces in their names to dots. The audit
    kept saying the versions were published. This is the check that turns that
    into a failure instead of a 404.
    """
    built = [
        "discord-arm64-v8a-morphe-v351.11 - Stable.apk",
        "youtube-universal-morphe-v21.35.448.apk",
        "netflix-arm64-v8a-morphe-v9.95.0 build 3 74836.apk",
    ]
    held = [
        "youtube-universal-morphe-v21.35.448.apk",
        # The host's own naming. Same file, so it is present.
        "discord-arm64-v8a-morphe-v351.11...Stable.apk",
    ]
    assert missing_from_release(built, held) == [
        "netflix-arm64-v8a-morphe-v9.95.0 build 3 74836.apk"
    ]


def test_nothing_missing_when_every_build_is_held() -> None:
    built = ["youtube-universal-morphe-v21.35.448.apk"]
    assert missing_from_release(built, built) == []
    assert missing_from_release([], ["freshness.json"]) == []


def test_unknown_filenames_are_left_alone() -> None:
    existing = ["something-we-do-not-understand.bin", "freshness.json"]
    assert plan_prune(existing, ["youtube-universal-morphe-v21.35.448.apk"]) == []


def test_three_versions_of_the_same_app_collapse_to_one() -> None:
    existing = [
        "twitter-arm64-v8a-piko-newx-patches-v12.39.0-prod.01.apk",
        "twitter-arm64-v8a-piko-newx-patches-v12.40.1-prod.01.apk",
        "twitter-arm64-v8a-piko-newx-patches-v12.41.0-prod.01.apk",
    ]
    incoming = ["twitter-arm64-v8a-piko-newx-patches-v12.42.0-prod.01.apk"]
    assert len(plan_prune(existing, incoming)) == 3


def test_a_host_renamed_upload_is_not_pruned() -> None:
    """Run 48924196086 deleted the two assets it had just uploaded.

    GitHub rewrote the spaces in these names to dots on upload. plan_prune then
    compared the stored name against the local one, saw no match, and deleted
    them: the release body listed 24 APKs and the release held 22.
    """
    existing = [
        "discord-arm64-v8a-venus-v351.11.-.Stable.apk",
        "netflix-arm64-v8a-kazexor-patches-v9.95.0.build.3.74836.apk",
        "youtube-universal-morphe-v21.35.448.apk",
    ]
    incoming = [
        "discord-arm64-v8a-venus-v351.11 - Stable.apk",
        "netflix-arm64-v8a-kazexor-patches-v9.95.0 build 3 74836.apk",
        "youtube-universal-morphe-v21.35.448.apk",
    ]
    assert plan_prune(existing, incoming) == []


def test_an_older_version_is_still_pruned_when_the_new_name_has_spaces() -> None:
    """The canonical comparison must not disable pruning altogether."""
    existing = ["discord-arm64-v8a-venus-v351.9.-.Stable.apk"]
    incoming = ["discord-arm64-v8a-venus-v351.11 - Stable.apk"]
    assert plan_prune(existing, incoming) == ["discord-arm64-v8a-venus-v351.9.-.Stable.apk"]
