"""Catalogue access: which apps exist, their packages, and their architectures."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

__all__ = ["CatalogEntry", "load_catalog", "bundle_repo_for", "ROOT", "PRIORITY_APPS"]

ROOT = Path(__file__).resolve().parent.parent
#: The old three-app shortlist. Kept only so `doctor --quick` has a meaning;
#: every default path now walks the whole catalogue.
PRIORITY_APPS = ("youtube", "youtube-music", "duolingo")

_MIRROR_DIRS = ("direct", "playstore", "apkmirror", "uptodown", "apkpure", "apkcombo", "aptoide", "github")


@dataclass(frozen=True)
class CatalogEntry:
    app: str
    source: str
    arches: tuple[str, ...]
    package: str | None
    mirror: str | None
    pinned_version: str | None
    bundle_repo: str | None = None


def _read_json(path: Path) -> dict | list | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _package_for(app: str, root: Path) -> tuple[str | None, str | None, str | None]:
    """Find the package id, mirror name and any pinned version for an app."""
    for mirror in _MIRROR_DIRS:
        path = root / "apps" / mirror / f"{app}.json"
        payload = _read_json(path)
        if not isinstance(payload, dict):
            continue
        package = payload.get("package")
        if package:
            pinned = (payload.get("version") or "").strip() or None
            return package, mirror, pinned
    return None, None, None


def bundle_repo_for(source: str, root: Path | None = None) -> str | None:
    """Which repository supplies the patch bundle for this source.

    ``sources/<source>.json`` is a list whose first element names the source and
    whose remaining elements are repository references. One of those is the CLI
    (``morphe-cli``) and the rest are bundles; the first non-CLI entry is the
    bundle this source builds with.

    Duolingo is the case that exposes this: it builds from ``hoodles``
    (``hoo-dles/morphe-patches``), not from ``MorpheApp/morphe-patches``. Asking
    the wrong repository for a ceiling produces a confident wrong answer.

    sdmaidse is the second case: its bundle lives on **GitLab**, described by
    ``project`` rather than ``user``/``repo``. Returning ``None`` for it left one
    catalogue app permanently FAILED, so non-GitHub providers are returned as a
    ``provider:reference`` string the ceiling reader knows how to hand to the
    patcher.
    """
    root = root or ROOT
    payload = _read_json(root / "sources" / f"{source}.json")
    if not isinstance(payload, list):
        return None
    for ref in payload:
        if not isinstance(ref, dict):
            continue
        provider = (ref.get("provider") or "github").lower()
        if "cli" in str(ref.get("repo", "")).lower():
            continue
        if provider == "github" and ref.get("repo"):
            repo = ref["repo"]
            user = ref.get("user")
            return f"{user}/{repo}" if user else repo
        if provider in ("gitlab", "codeberg") and ref.get("project"):
            return f"{provider}:{ref['project']}"
    return None


def load_catalog(root: Path | None = None) -> list[CatalogEntry]:
    """Join ``patch-config.json`` with ``arch-config.json`` and the mirror configs."""
    root = root or ROOT
    patch_config = _read_json(root / "patch-config.json") or {}
    arch_config = _read_json(root / "arch-config.json") or []

    arches_by_app: dict[tuple[str, str], tuple[str, ...]] = {}
    for row in arch_config if isinstance(arch_config, list) else []:
        key = (row.get("app_name"), row.get("source"))
        arches_by_app[key] = tuple(row.get("arches") or ("universal",))

    entries: list[CatalogEntry] = []
    for row in patch_config.get("patch_list", []):
        app = row.get("app_name")
        source = row.get("source")
        if not app or not source:
            continue
        package, mirror, pinned = _package_for(app, root)
        entries.append(
            CatalogEntry(
                app=app,
                source=source,
                arches=arches_by_app.get((app, source), ("universal",)),
                package=package,
                mirror=mirror,
                pinned_version=pinned,
                bundle_repo=bundle_repo_for(source, root),
            )
        )
    return entries
