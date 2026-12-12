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
