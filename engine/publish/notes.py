"""The release note, rendered from two files and nothing else.

Pure function of ``freshness.json`` and an artifact map. No network, no clock,
no scraping at render time. That is what makes a golden-file test possible, and
a golden-file test is the only thing that stops a section from silently
disappearing when someone refactors.
"""

from __future__ import annotations

from typing import Iterable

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


def render_release_notes(payload: dict, *, title_note: str = "") -> str:
    """Render the release body from a ``freshness.json`` payload."""
    apps = payload.get("apps", [])
    generated = payload.get("generated_at", "unknown")
    counts = payload.get("counts", {})

    built = [a for a in apps if a["status"] in ("BUILD",)]
    gaps = [a for a in apps if a["status"] == "PATCH_GAP"]
    current = [a for a in apps if a["status"] == "UP_TO_DATE"]
    broken = [a for a in apps if a["status"] in ("FAILED", "REGRESSION")]

    lines: list[str] = []
    lines.append(f"# {TITLE} - {generated}")
    lines.append("")
    lines.append(
        "Every APK here was built from the newest version of that app that could be "
        "patched at the time of this run. Where the patcher lags the public release, "
        "the gap is stated below instead of hidden."
    )
    if title_note:
        lines.append("")
        lines.append(title_note)
    lines.append("")
    lines.append(
        f"`BUILD {counts.get('BUILD', 0)}` | `PATCH_GAP {counts.get('PATCH_GAP', 0)}` | "
        f"`UP_TO_DATE {counts.get('UP_TO_DATE', 0)}` | `FAILED {counts.get('FAILED', 0)}` | "
        f"`REGRESSION {counts.get('REGRESSION', 0)}`"
    )
    lines.append("")

    lines.append("## Built in this run")
    lines.append("")
    if built or gaps:
        rows = [
            [
                a["app"],
                a.get("built_version") or "-",
                (a.get("public") or {}).get("version") or "-",
                a["status"],
                a.get("behind") or "0",
                str(a.get("size_bytes") and _fmt_size(a["size_bytes"]) or "-"),
                f"`{(a.get('sha256') or '')[:12]}`" if a.get("sha256") else "-",
            ]
            for a in built + gaps
        ]
        lines.extend(_table(
            ["App", "Built", "Public latest", "Status", "Behind", "Size", "SHA-256"],
            rows,
        ))
    else:
        lines.append("_nothing needed rebuilding_")
    lines.append("")

    lines.append("## Patch gap - app is ahead of the patches")
    lines.append("")
    if gaps:
        rows = [
            [
                a["app"],
                (a.get("public") or {}).get("version") or "-",
                (a.get("ceiling") or {}).get("max_version") or "-",
                a.get("behind") or "-",
                (a.get("notes") or ["-"])[0][:120],
            ]
            for a in gaps
        ]
        lines.extend(_table(
            ["App", "Public", "Patches support", "Behind", "Why"],
            rows,
        ))
    else:
        lines.append("_none - the patches are current with every app in the catalogue_")
    lines.append("")

    lines.append("## Already current - not rebuilt")
    lines.append("")
    if current:
        rows = [[a["app"], a.get("built_version") or "-", (a.get("public") or {}).get("version") or "-"] for a in current]
        lines.extend(_table(["App", "Version", "Public latest"], rows))
    else:
        lines.append("_none_")
    lines.append("")

    lines.append("## Failed or refused")
    lines.append("")
    if broken:
        rows = [
            [
                a["app"],
                a["status"],
                (a.get("notes") or ["-"])[0][:200],
            ]
            for a in broken
        ]
        lines.extend(_table(["App", "Status", "Reason"], rows))
    else:
        lines.append("_none_")
    lines.append("")

    lines.append("## How to read this")
    lines.append("")
    lines.append(
        "- `BUILD` - the newest public version is patchable and was built.\n"
        "- `PATCH_GAP` - the patches lag the public release. The newest patchable "
        "version was built; the distance is in the table above.\n"
        "- `UP_TO_DATE` - already at the newest patchable version; nothing uploaded.\n"
        "- `FAILED` - nothing usable could be built. The reason is stated, not omitted.\n"
        "- `REGRESSION` - the newest buildable version is older than the published "
        "one. Publication refused."
    )
    lines.append("")
    lines.append(
        "Machine-readable audit: `freshness.json` in this release. "
        "Method: `docs/REVERSE-ENGINEERING.md`. Known defects and their fixes: "
        "`docs/GAP-ANALYSIS.md`."
    )
    return "\n".join(lines) + "\n"
