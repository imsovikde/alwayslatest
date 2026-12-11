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
    already = body.split("## Already current")[1].split("## Failed")[0]
    assert "reddit" in already
    assert "youtube" not in already


def test_status_counts_are_stated() -> None:
    body = _render()
    assert "`PATCH_GAP 1`" in body
    assert "`FAILED 1`" in body
    assert "`UP_TO_DATE 1`" in body


def test_render_is_deterministic() -> None:
    assert _render() == _render()
