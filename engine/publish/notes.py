"""The release note, rendered from files and nothing else.

Pure function of ``freshness.json``, the artifact map, and (optionally) the
assets the release already held. No network, no clock, no scraping at render
time. That is what makes a golden-file test possible, and a golden-file test is
the only thing that stops a section from silently disappearing when someone
refactors.

Two claims this file must never make:

* that an artifact was attached when the build jobs handed over nothing — the
  2026-12-11 body said ``BUILD 0`` beside two attached APKs;
* that a release holds nothing when earlier runs' APKs are still in it. A run
  that rebuilds nothing still has a release section full of files.
"""

from __future__ import annotations

from typing import Iterable

from .assets import asset_identity, canonical_name

__all__ = ["render_release_notes", "TITLE"]

TITLE = "alwayslatest"


def _fmt_size(size: int | None) -> str:
    if not size:
        return "-"
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{size / 1024:.0f} KB"


def _row(cells: Iterable[str]) -> str:
    return "| " + " | ".join(str(cell) for cell in cells) + " |"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = [_row(header), _row(["---"] * len(header))]
    lines.extend(_row(row) for row in rows)
    return lines


def _cell(text: object, limit: int = 200) -> str:
    """One table cell: no newlines, no pipes, no unbounded length.

    A note is free text from a build log. `|` and a line break in a cell end
    the row and mangle every row after it, which is exactly what happened when
    the gap note carried a Kotlin stack trace.
    """
    flattened = " ".join(str(text or "").split())
    return flattened.replace("|", "/")[:limit]


def _first_note(record: dict) -> str:
    notes = record.get("notes") or []
    return _cell(notes[0] if notes else "-")


def render_release_notes(
    payload: dict,
    *,
    title_note: str = "",
    artifacts: Iterable[dict] | None = None,
    existing: Iterable[dict] | None = None,
) -> str:
    """Render the release body from a ``freshness.json`` payload.

    ``artifacts`` is what the build jobs handed over this run:
    ``[{"app", "name", "size_bytes", "sha256"}, ...]``.

    ``existing`` is what the release already holds: ``[{"name", "size_bytes"},
    ...]``. Without it, a run that rebuilt nothing renders "no APK was attached
    to this release" while the release section still lists every previous file.
    """
    apps = payload.get("apps", [])
    generated = payload.get("generated_at", "unknown")
    counts = payload.get("counts", {})

    by_app: dict[str, dict] = {}
    for item in artifacts or []:
        app = item.get("app")
        if app and app not in by_app:
            by_app[app] = item
    attached_names = {
        name for item in by_app.values() if (name := item.get("name"))
    }
    attached_canonical = {canonical_name(name) for name in attached_names}
    attached_ids = {
        identity
        for name in attached_names
        if (identity := asset_identity(name)) is not None
    }

    built = [a for a in apps if a["status"] == "BUILD"]
    gaps = [a for a in apps if a["status"] == "PATCH_GAP"]
    idle = [a for a in apps if a["status"] in ("SKIP", "UP_TO_DATE")]
    broken = [a for a in apps if a["status"] in ("FAILED", "REGRESSION")]
    known = {a["app"] for a in apps}

    def _is_held(item: dict) -> bool:
        name = item.get("name")
        if not name:
            return False
        if name in attached_names:
            return False
        if canonical_name(name) in attached_canonical:
            return False
        identity = asset_identity(name)
        if identity is not None and identity in attached_ids:
            return False
        return True

    held = [item for item in (existing or []) if _is_held(item)]

    lines: list[str] = []
    lines.append(f"# {TITLE} - {generated}")
    lines.append("")
    lines.append(
        "The target of every build here is the **newest public release** of that app, "
        "not the newest version its patch bundle declares support for. Where the "
        "release is newer than the bundle's range, the patches are applied with "
        "`--force`; if the result does not verify, the bundle's newest supported "
        "version is built instead and the distance is stated below."
    )
    if title_note:
        lines.append("")
        lines.append(title_note)
    lines.append("")
    lines.append(
        f"`APKs {len(by_app)}` | "
        f"`BUILD {counts.get('BUILD', 0)}` | `PATCH_GAP {counts.get('PATCH_GAP', 0)}` | "
        f"`SKIP {counts.get('SKIP', 0) + counts.get('UP_TO_DATE', 0)}` | "
        f"`FAILED {counts.get('FAILED', 0)}` | "
        f"`REGRESSION {counts.get('REGRESSION', 0)}`"
    )
    lines.append("")

    lines.append("## Attached in this run")
    lines.append("")
    if by_app:
        rows = []
        for record in apps:
            item = by_app.get(record["app"])
            if not item:
                continue
            rows.append([
                record["app"],
                f"`{item.get('name') or '-'}`",
                record.get("built_version") or "-",
                record.get("mode") or "native",
                (record.get("ceiling") or {}).get("max_version") or "-",
                _fmt_size(item.get("size_bytes")),
                f"`{(item.get('sha256') or '')[:16]}`" if item.get("sha256") else "-",
                record.get("behind") or "0",
            ])
        for app, item in by_app.items():
            if app in known:
                continue
            rows.append([
                app,
                f"`{item.get('name') or '-'}`",
                "-",
                "-",
                "-",
                _fmt_size(item.get("size_bytes")),
                f"`{(item.get('sha256') or '')[:16]}`" if item.get("sha256") else "-",
                "-",
            ])
        lines.extend(_table(
            ["App", "APK", "Built", "Mode", "Bundle supports", "Size", "SHA-256", "Behind"],
            rows,
        ))
        if any((r.get("mode") == "forced") for r in apps if r["app"] in by_app):
            lines.append("")
            lines.append(
                "`forced` means the patcher was told to ignore its version check and the "
                "patches were applied to a release newer than the bundle declares support "
                "for. It is the difference between \"newest release\" and \"newest release "
                "the patches were written against\"."
            )
    else:
        lines.append("_nothing was rebuilt in this run_")
    lines.append("")

    if held:
        lines.append("## Held in the release, not rebuilt this run")
        lines.append("")
        rows = [[f"`{item['name']}`", _fmt_size(item.get("size_bytes"))] for item in held]
        lines.extend(_table(["Asset", "Size"], rows))
        lines.append("")

    unattached = [a for a in built + gaps if a["app"] not in by_app]
    if unattached:
        lines.append("## Resolved a build, attached nothing")
        lines.append("")
        rows = [
            [
                a["app"],
                a["status"],
                a.get("target") or a.get("built_version") or "-",
                "the build job produced no verifiable APK",
            ]
            for a in unattached
        ]
        lines.extend(_table(["App", "Status", "Target", "Reason"], rows))
        lines.append("")

    lines.append("## Patch gap - the forced build did not verify")
    lines.append("")
    if gaps:
        rows = [
            [
                a["app"],
                (a.get("public") or {}).get("version") or "-",
                (a.get("ceiling") or {}).get("max_version") or "-",
                a.get("behind") or "-",
                _first_note(a)[:120],
            ]
            for a in gaps
        ]
        lines.extend(_table(
            ["App", "Public", "Patches support", "Behind", "Why"],
            rows,
        ))
    else:
        lines.append("_none - every app was built at its newest public release_")
    lines.append("")

    lines.append("## Skipped - nothing to do, nothing spent")
    lines.append("")
    if idle:
        rows = [
            [a["app"], a["status"], _first_note(a)]
            for a in idle
        ]
        lines.extend(_table(["App", "Status", "Why"], rows))
    else:
        lines.append("_none_")
    lines.append("")

    lines.append("## Failed or refused")
    lines.append("")
    if broken:
        rows = [[a["app"], a["status"], _first_note(a)] for a in broken]
        lines.extend(_table(["App", "Status", "Reason"], rows))
    else:
        lines.append("_none_")
    lines.append("")

    lines.append("## How to read this")
    lines.append("")
    lines.append(
        "- `BUILD` - the newest public release was built. `forced` in the table means "
        "the patches were applied past the version range their bundle declares.\n"
        "- `PATCH_GAP` - the forced build did not produce a verifiable APK, so the "
        "bundle's newest supported version was built; both numbers are in the table.\n"
        "- `SKIP` - nothing was built: already current, or the newest release could "
        "not be obtained. No build minutes were spent.\n"
        "- `FAILED` - nothing usable could be built. The reason is stated, not omitted.\n"
        "- `REGRESSION` - the public release is older than the published one. "
        "Publication refused."
    )
    lines.append("")
    lines.append(
        "Machine-readable audit: `freshness.json` in this release. "
        "Method: `docs/REVERSE-ENGINEERING.md`. Known defects and their fixes: "
        "`docs/GAP-ANALYSIS.md`."
    )
    return "\n".join(lines) + "\n"
