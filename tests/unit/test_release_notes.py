"""The release note is a pure function, so it can be pinned."""

from __future__ import annotations

from engine.freshness import to_json
from engine.freshness.model import FreshnessRecord
from engine.publish.notes import render_release_notes


def _record(app, status, built, public, ceiling, behind="0", size=200_000_000):
    return FreshnessRecord(
        app=app,
        package=f"com.example.{app}",
        arch="universal",
        status=status,
        public={"version": public},
        ceiling={"max_version": ceiling},
        built_version=built,
        behind=behind,
        size_bytes=size,
        sha256="a1b2c3d4e5f60718",
        notes=["measured, not estimated"],
    )


def _render():
    payload = to_json(
        [
            _record("youtube", "PATCH_GAP", "21.35.448", "21.49.127", "21.35.448", behind="minor+14"),
            _record("duolingo", "FAILED", None, "6.108.3", None),
            _record("reddit", "UP_TO_DATE", "2026.40.0", "2026.40.0", "2026.40.0"),
        ],
        generated_at="2026-12-12T00:00:00Z",
    )
    return render_release_notes(payload)


def test_gap_row_appears_with_both_numbers() -> None:
    body = _render()
    assert "## Patch gap" in body
    assert "21.49.127" in body and "21.35.448" in body
    assert "minor+14" in body


def test_failed_app_never_disappears() -> None:
    body = _render()
    assert "## Failed or refused" in body
    assert "duolingo" in body


def test_current_app_lands_in_the_right_section() -> None:
    body = _render()
    synced = body.split("## Skipped - nothing to do")[1].split("## Failed")[0]
    assert "reddit" in synced
    assert "youtube" not in synced


def test_status_counts_are_stated() -> None:
    body = _render()
    assert "`PATCH_GAP 1`" in body
    assert "`FAILED 1`" in body
    assert "`SKIP 1`" in body


def test_render_is_deterministic() -> None:
    assert _render() == _render()


def test_attached_artifacts_carry_size_and_hash() -> None:
    """A body that lists an APK with an empty size column is a false claim."""
    payload = to_json(
        [_record("youtube", "PATCH_GAP", "21.35.448", "21.49.127", "21.35.448", behind="minor+14")],
        generated_at="2026-12-12T00:00:00Z",
    )
    body = render_release_notes(
        payload,
        artifacts=[
            {
                "app": "youtube",
                "name": "youtube-universal-morphe-v21.35.448.apk",
                "size_bytes": 200_929_369,
                "sha256": "4d1934eec6175d49ac7b5c01e3b4288b4ee85441ee419e7da76f4eba4c8a60bc",
            }
        ],
    )
    assert "`APKs 1`" in body
    assert "191.6 MB" in body
    assert "`4d1934eec6175d49`" in body
    assert "youtube-universal-morphe-v21.35.448.apk" in body
    assert "Resolved a build, attached nothing" not in body


def test_a_resolved_build_with_no_artifact_is_called_out() -> None:
    """The 2026-12-11 defect: two APKs attached while the body said BUILD 0."""
    payload = to_json(
        [_record("youtube", "PATCH_GAP", "21.35.448", "21.49.127", "21.35.448")],
        generated_at="2026-12-12T00:00:00Z",
    )
    body = render_release_notes(payload, artifacts=[])
    assert "`APKs 0`" in body
    assert "## Resolved a build, attached nothing" in body
    section = body.split("## Resolved a build, attached nothing")[1].split("##")[0]
    assert "youtube" in section


def test_the_release_does_not_claim_to_hold_nothing_when_it_holds_assets() -> None:
    """A run that rebuilds nothing still has files in the release section."""
    payload = to_json(
        [_record("youtube", "SKIP", None, "21.49.127", "21.35.448")],
        generated_at="2026-12-12T00:00:00Z",
    )
    body = render_release_notes(
        payload,
        artifacts=[],
        existing=[
            {"name": "youtube-universal-morphe-v21.35.448.apk", "size_bytes": 200_929_369},
        ],
    )
    assert "`APKs 0`" in body
    assert "_nothing was rebuilt in this run_" in body
    assert "## Held in the release, not rebuilt this run" in body
    assert "youtube-universal-morphe-v21.35.448.apk" in body
    assert "no APK was attached to this release" not in body


def test_upgraded_version_excludes_superseded_apk_from_held() -> None:
    """Run 49991806690 listed pruned truecaller v26.48.7 as held beside v26.49.9."""
    payload = to_json(
        [
            _record("truecaller", "BUILD", "26.49.9", "26.49.9", "26.49.9"),
            _record("youtube", "SKIP", None, "21.49.127", "21.35.448"),
        ],
        generated_at="2026-12-17T06:28:35Z",
    )
    body = render_release_notes(
        payload,
        artifacts=[
            {
                "app": "truecaller",
                "name": "truecaller-arm64-v8a-heval99-v26.49.9.apk",
                "size_bytes": 106_640_179,
                "sha256": "0123456789abcdef0123456789abcdef",
            }
        ],
        existing=[
            {"name": "truecaller-arm64-v8a-heval99-v26.48.7.apk", "size_bytes": 106_640_179},
            {"name": "youtube-universal-morphe-v21.35.448.apk", "size_bytes": 200_929_369},
        ],
    )
    attached = body.split("## Attached in this run")[1].split("## Held in the release")[0]
    held = body.split("## Held in the release, not rebuilt this run")[1].split("## ")[0]
    assert "truecaller-arm64-v8a-heval99-v26.49.9.apk" in attached
    assert "truecaller-arm64-v8a-heval99-v26.48.7.apk" not in held
    assert "youtube-universal-morphe-v21.35.448.apk" in held


def test_host_renamed_apk_is_not_duplicated_in_held() -> None:
    """GitHub rewrites spaces to dots on upload; canonical matching prevents duplicates."""
    payload = to_json(
        [
            _record("discord", "BUILD", "351.11 - Stable", "351.11 - Stable", "351.11 - Stable"),
            _record("netflix", "BUILD", "9.95.0 build 3 74836", "9.95.0 build 3 74836", "9.95.0 build 3 74836"),
        ],
        generated_at="2026-12-17T06:28:35Z",
    )
    body = render_release_notes(
        payload,
        artifacts=[
            {
                "app": "discord",
                "name": "discord-arm64-v8a-venus-v351.11 - Stable.apk",
                "size_bytes": 150_000_000,
                "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            },
            {
                "app": "netflix",
                "name": "netflix-arm64-v8a-kazexor-patches-v9.95.0 build 3 74836.apk",
                "size_bytes": 120_000_000,
                "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            },
        ],
        existing=[
            {"name": "discord-arm64-v8a-venus-v351.11.-.Stable.apk", "size_bytes": 150_000_000},
            {"name": "netflix-arm64-v8a-kazexor-patches-v9.95.0.build.3.74836.apk", "size_bytes": 120_000_000},
        ],
    )
    assert "discord-arm64-v8a-venus-v351.11 - Stable.apk" in body
    assert "netflix-arm64-v8a-kazexor-patches-v9.95.0 build 3 74836.apk" in body
    assert "## Held in the release, not rebuilt this run" not in body
    assert "discord-arm64-v8a-venus-v351.11.-.Stable.apk" not in body
    assert "netflix-arm64-v8a-kazexor-patches-v9.95.0.build.3.74836.apk" not in body


def test_host_renamed_unknown_identity_apk_matches_canonically() -> None:
    """Even when asset_identity() is None, canonical matching deduplicates host renames."""
    payload = to_json(
        [_record("custom", "BUILD", "1.0", "1.0", "1.0")],
        generated_at="2026-12-17T06:28:35Z",
    )
    body = render_release_notes(
        payload,
        artifacts=[
            {
                "app": "custom",
                "name": "custom app v1 - Stable.apk",
                "size_bytes": 10_000_000,
                "sha256": "cccccccccccccccccccccccccccccccc",
            }
        ],
        existing=[
            {"name": "custom.app.v1.-.Stable.apk", "size_bytes": 10_000_000},
        ],
    )
    assert "custom app v1 - Stable.apk" in body
    assert "## Held in the release, not rebuilt this run" not in body
    assert "custom.app.v1.-.Stable.apk" not in body


def test_rebuilding_one_arch_retains_other_arch_in_held() -> None:
    """Identity is (app, arch): rebuilding arm64-v8a keeps armeabi-v7a held."""
    payload = to_json(
        [_record("truecaller", "BUILD", "26.49.9", "26.49.9", "26.49.9")],
        generated_at="2026-12-17T06:28:35Z",
    )
    body = render_release_notes(
        payload,
        artifacts=[
            {
                "app": "truecaller",
                "name": "truecaller-arm64-v8a-heval99-v26.49.9.apk",
                "size_bytes": 106_640_179,
                "sha256": "0123456789abcdef0123456789abcdef",
            }
        ],
        existing=[
            {"name": "truecaller-arm64-v8a-heval99-v26.48.7.apk", "size_bytes": 106_640_179},
            {"name": "truecaller-armeabi-v7a-heval99-v26.48.7.apk", "size_bytes": 95_000_000},
        ],
    )
    held = body.split("## Held in the release, not rebuilt this run")[1].split("## ")[0]
    assert "truecaller-arm64-v8a-heval99-v26.48.7.apk" not in held
    assert "truecaller-armeabi-v7a-heval99-v26.48.7.apk" in held


def test_unknown_and_unchanged_assets_stay_in_held() -> None:
    """Non-superseded APKs and unknown filenames with None identity remain held."""
    payload = to_json(
        [
            _record("truecaller", "BUILD", "26.49.9", "26.49.9", "26.49.9"),
            _record("reddit", "UP_TO_DATE", "2026.40.0", "2026.40.0", "2026.40.0"),
        ],
        generated_at="2026-12-17T06:28:35Z",
    )
    body = render_release_notes(
        payload,
        artifacts=[
            {
                "app": "truecaller",
                "name": "truecaller-arm64-v8a-heval99-v26.49.9.apk",
                "size_bytes": 106_640_179,
                "sha256": "0123456789abcdef0123456789abcdef",
            }
        ],
        existing=[
            {"name": "reddit-arm64-v8a-morphe-v2026.40.0.apk", "size_bytes": 90_000_000},
            {"name": "custom-unpatterned.apk", "size_bytes": 12_345_678},
            {"name": "freshness.json", "size_bytes": 4096},
        ],
    )
    held = body.split("## Held in the release, not rebuilt this run")[1].split("## ")[0]
    assert "reddit-arm64-v8a-morphe-v2026.40.0.apk" in held
    assert "custom-unpatterned.apk" in held
    assert "freshness.json" in held


def test_skip_is_counted_and_explained() -> None:
    payload = to_json(
        [_record("youtube", "SKIP", None, "21.49.127", "21.35.448")],
        generated_at="2026-12-12T00:00:00Z",
    )
    body = render_release_notes(payload)
    assert "`SKIP 1`" in body
    assert "## Skipped - nothing to do, nothing spent" in body


def test_a_multiline_note_cannot_break_the_table() -> None:
    """The 2026-12-11 gap note was the tail of a Kotlin stack trace.

    It started mid-word ("nitialized"), carried newlines, and split the row.
    A table cell must be one line.
    """
    payload = to_json(
        [_record("youtube", "PATCH_GAP", "21.35.448", "21.49.127", "21.35.448", behind="minor+14")],
        generated_at="2026-12-12T00:00:00Z",
    )
    payload["apps"][0]["notes"] = [
        "nitialized\nCaused by: kotlin.UninitializedPropertyAccessException\n\tat x | y"
    ]
    body = render_release_notes(payload)
    gap = body.split("## Patch gap")[1].split("## Skipped")[0]
    rows = [line for line in gap.splitlines() if line.startswith("| youtube")]
    assert len(rows) == 1, "a note with newlines split the row"
    assert "nitialized Caused by:" in rows[0]
    assert "\t" not in rows[0]


def test_a_bom_prefixed_json_file_still_loads(tmp_path) -> None:
    """PowerShell writes a BOM; a BOM is not a malformed payload."""
    from engine.freshness import load_json

    path = tmp_path / "payload.json"
    path.write_bytes(b"\xef\xbb\xbf" + b'{"apps": [], "counts": {}}')
    assert load_json(path) == {"apps": [], "counts": {}}
