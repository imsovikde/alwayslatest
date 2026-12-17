"""Rendering: ``freshness.json`` and the table a human reads.

Both renderers are pure functions of data. No network, no clock other than the
timestamp handed in, no filesystem. That is what makes them snapshot-testable,
and a snapshot test is the only thing that stops a release note from quietly
losing its "patch gap" section.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from .model import ALL_STATUSES, FreshnessRecord
from ..publish.hygiene import normalize_bundle_path, sanitize_optional, sanitize_text

__all__ = [
    "SCHEMA",
    "to_json",
    "write_json",
    "load_json",
    "previous_versions",
    "render_table",
]

SCHEMA = "alwayslatest/freshness@1"

_STATUS_ORDER = {
    "REGRESSION": 0,
    "FAILED": 1,
    "PATCH_GAP": 2,
    "BUILD": 3,
    "UP_TO_DATE": 4,
    "SKIP": 5,
}


def to_json(
    records: Iterable[FreshnessRecord],
    *,
    generated_at: str,
    run_url: str | None = None,
    engine_version: str | None = None,
) -> dict:
    rows = []
    for record in records:
        row = record.to_dict()
        if isinstance(row.get("notes"), list):
            row["notes"] = [
                sanitize_text(note) if isinstance(note, str) else note
                for note in row["notes"]
            ]
        ceiling = row.get("ceiling")
        if isinstance(ceiling, dict):
            if isinstance(ceiling.get("raw_excerpt"), str):
                ceiling["raw_excerpt"] = sanitize_text(ceiling["raw_excerpt"])[:2000]
            if isinstance(ceiling.get("error"), str):
                ceiling["error"] = sanitize_optional(ceiling["error"])
            bundle = ceiling.get("bundle")
            if isinstance(bundle, dict) and isinstance(bundle.get("path"), str):
                bundle["path"] = normalize_bundle_path(bundle["path"])
        rows.append(row)
    rows.sort(key=lambda row: (_STATUS_ORDER.get(row["status"], 9), row["app"]))
    return {
        "schema": SCHEMA,
        "generated_at": generated_at,
        "run_url": run_url,
        "engine_version": engine_version,
        "apps": rows,
        "counts": {status: sum(1 for r in rows if r["status"] == status) for status in ALL_STATUSES},
    }


def write_json(payload: dict, path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return destination


def load_json(path: str | Path) -> dict | None:
    source = Path(path)
    if not source.exists():
        return None
    try:
        # utf-8-sig: PowerShell's Set-Content and several Windows editors write a
        # BOM, and json.loads rejects it. A BOM is not a malformed payload.
        return json.loads(source.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError):
        return None


def previous_versions(payload: dict | None) -> dict[str, str]:
    """Map ``app`` to the version the release page holds, from a previous file.

    ``built_version`` first. A FAILED row carries no build (it must not claim
    one), but it may still name what was published earlier, and that is the
    version a later run must not silently replace with something older.
    """
    if not payload:
        return {}
    out: dict[str, str] = {}
    for row in payload.get("apps", []):
        version = row.get("built_version") or row.get("previous_version")
        if version:
            out[row["app"]] = version
    return out


def render_table(records: Iterable[FreshnessRecord]) -> str:
    """The line-per-app report used by ``python -m engine freshness``."""
    rows = sorted(records, key=lambda r: (_STATUS_ORDER.get(r.status, 9), r.app))
    if not rows:
        return "no records"

    header = f"{'app':<16}{'status':<13}{'public':<14}{'patches<=':<14}{'built':<14}note"
    lines = [header, "-" * len(header)]
    for record in rows:
        public = record.public.get("version") or "-"
        ceiling = record.ceiling.get("max_version") or "-"
        # Parentheses mean "planned, not built". A resolve run has no facts yet.
        if record.built_version:
            built = record.built_version
        elif record.target:
            built = f"({record.target})"
        else:
            built = "-"
        note = record.notes[0] if record.notes else record.behind
        lines.append(
            f"{record.app:<16}{record.status:<13}{public:<14}{ceiling:<14}{built:<14}{note}"
        )
    return "\n".join(lines)
