"""Command line entry point: ``python -m engine <command>``.

Commands
--------
``doctor``     environment and source reachability, no writes
``freshness``  resolve public latest vs patch ceiling for the catalogue and
               write ``freshness.json``
``verify``     assert a published manifest never moves backwards
``build``      resolve, decide, then hand the chosen version to the inherited
               build pipeline (which is not allowed to downgrade)
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from . import __version__
from .config import ROOT, load_catalog
from .freshness import (
    DEFAULT_BUNDLE_REPO,
    MODE_FORCED,
    STATUS_BUILD,
    STATUS_FAILED,
    STATUS_PATCH_GAP,
    STATUS_REGRESSION,
    STATUS_SKIP,
    STATUS_UP_TO_DATE,
    decide,
    find_cli,
    find_java,
    load_json,
    previous_versions,
    probe_mirrors,
    render_table,
    resolve_ceiling,
    resolve_public,
    to_json,
    write_json,
)
from .freshness.model import FreshnessRecord
from .freshness import version as v
from .publish.notes import render_release_notes

DEFAULT_CLI = ROOT / "tools" / "morphe-cli.jar"
DEFAULT_FRESHNESS = ROOT / "freshness.json"
DEFAULT_MANIFEST = ROOT / "manifest.json"


def _cli_path(override: str | None) -> Path:
    """Resolve the patcher jar: explicit flag, then canonical name, then newest *all.jar."""
    if override:
        return Path(override)
    return find_cli(ROOT) or DEFAULT_CLI


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_live_asset_names(path: Path | None) -> list[str] | None:
    """Load live release asset filenames from a ``gh release view --json assets`` snapshot.

    Returns ``None`` when the snapshot is omitted, missing, or unreadable so a
    transient GitHub API failure never wipes valid ``previous_version`` floors.
    """
    if path is None:
        return None
    raw = load_json(path)
    if raw is None:
        return None
    if isinstance(raw, dict):
        items = raw.get("assets")
        if not isinstance(items, list):
            return None
    elif isinstance(raw, list):
        items = raw
    else:
        return None

    names: list[str] = []
    for item in items:
        if isinstance(item, str) and item:
            names.append(item)
        elif isinstance(item, dict):
            name = item.get("name")
            if isinstance(name, str) and name:
                names.append(name)
    return names


def _previous_map(path: Path, *, live_assets: Iterable[str] | None = None) -> dict[str, str]:
    payload = load_json(path)
    if payload and payload.get("schema") == "alwayslatest/freshness@1":
        return previous_versions(payload, live_assets=live_assets)
    manifest = load_json(DEFAULT_MANIFEST) or {}
    out: dict[str, str] = {}
    for entry in (manifest.get("entries") or {}).values():
        app = entry.get("app_name")
        built = entry.get("built_version")
        if app and built:
            out[app] = built
    if live_assets is not None:
        from .publish.assets import asset_identity

        live_apps = {
            identity[0]
            for name in live_assets
            if (identity := asset_identity(name)) is not None and not identity[0].endswith("#sidecar")
        }
        out = {app: ver for app, ver in out.items() if app.lower() in live_apps}
    return out


def _check_catalog(root: Path | None = None) -> tuple[list[str], list[str]]:
    """Cross-check ``patch-config.json`` entries against app configs and ``sources/*.json``.

    Returns ``(errors, orphans)`` without making network calls or mutating files.
    """
    base = root or ROOT
    catalog = load_catalog(base)
    errors: list[str] = []
    referenced_sources: set[str] = set()
    for entry in catalog:
        referenced_sources.add(entry.source)
        if not entry.package:
            errors.append(f"{entry.app}: missing package configuration")
        source_file = base / "sources" / f"{entry.source}.json"
        if not source_file.exists():
            errors.append(f"{entry.app}: missing sources/{entry.source}.json")
        elif not entry.bundle_repo:
            errors.append(f"{entry.app}: sources/{entry.source}.json has no resolvable bundle_repo")

    orphans: list[str] = []
    sources_dir = base / "sources"
    if sources_dir.is_dir():
        for path in sorted(sources_dir.glob("*.json")):
            if path.stem not in referenced_sources:
                orphans.append(f"sources/{path.name}")
    return errors, orphans


def cmd_doctor(args: argparse.Namespace) -> int:
    ok = True
    offline = bool(getattr(args, "offline", False))
    print(f"engine        {__version__}")
    print(f"root          {ROOT}")
    print(f"python        {sys.version.split()[0]}")

    java = find_java()
    print(f"java(21+)     {java or 'MISSING'}")
    ok = ok and java is not None

    cli = _cli_path(args.cli)
    print(f"morphe-cli    {cli if cli.exists() else 'MISSING'}")
    if not cli.exists():
        ok = False

    catalog_errors, orphaned_sources = _check_catalog(ROOT)
    if catalog_errors:
        print(f"catalog       INVALID ({len(catalog_errors)} issue(s))")
        for err in catalog_errors:
            print(f"   - {err}")
        ok = False
    else:
        print("catalog       OK")

    for orphan in orphaned_sources:
        print(f"warning       orphaned source file: {orphan}")

    packages = _packages_for(args.apps)
    for app, package in packages.items():
        if not package:
            print(f"public:{app:<14}MISSING_PACKAGE")
            ok = False
            continue
        if offline:
            print(f"public:{app:<14}SKIPPED (offline)  package={package}")
            continue
        probe = resolve_public(package, timeout=args.timeout)
        status = probe.version or "UNRESOLVED"
        print(f"public:{app:<14}{status}  sources={len([s for s in probe.sources if s.ok])}/{len(probe.sources)}")
        if probe.version is None:
            ok = False
        for source in probe.sources:
            print(f"   - {source.name:<16} {source.status} {source.version or source.error}")

    print(f"RESULT        {'OK' if ok else 'BLOCKED'}")
    return 0 if ok else 1


def _packages_for(apps: list[str] | None) -> dict[str, str]:
    catalog = load_catalog(ROOT)
    by_app = {entry.app: entry for entry in catalog}
    wanted = apps or [entry.app for entry in catalog]
    out: dict[str, str] = {}
    for app in wanted:
        entry = by_app.get(app)
        out[app] = (entry.package or "") if entry is not None else ""
    return out


def cmd_freshness(args: argparse.Namespace) -> int:
    catalog = {entry.app: entry for entry in load_catalog()}
    # No list means the whole catalogue. The three-app default is what made the
    # release page claim "always latest" for a tenth of the apps it shipped.
    apps = args.apps or list(catalog)
    live_assets = (
        _load_live_asset_names(Path(args.existing_assets))
        if getattr(args, "existing_assets", None)
        else None
    )
    previous = _previous_map(
        Path(args.previous) if args.previous else DEFAULT_FRESHNESS,
        live_assets=live_assets,
    )

    records: list[FreshnessRecord] = []
    for app in apps:
        entry = catalog.get(app)
        if entry is None or not entry.package:
            records.append(
                FreshnessRecord(
                    app=app,
                    package=None,
                    arch="universal",
                    status=STATUS_FAILED,
                    public={"version": None},
                    ceiling={"max_version": None},
                    notes=["app not present in patch-config/apps config"],
                )
            )
            continue

        public = resolve_public(entry.package, timeout=args.timeout)
        ceiling = resolve_ceiling(
            entry.package,
            repo=entry.bundle_repo or DEFAULT_BUNDLE_REPO,
            cli=_cli_path(args.cli),
            java=find_java(),
            channels=tuple(args.channels.split(",")),
        )

        decision = decide(
            app,
            public=public.version,
            ceiling=ceiling.max_version,
            previous=previous.get(app),
            package=entry.package,
            force=args.force,
        )

        mirror_probes = ()
        if decision.target:
            mirror_probes = probe_mirrors(entry.package, decision.target, timeout=args.timeout)

        notes = [decision.reason]
        if ceiling.error:
            notes.insert(0, ceiling.error)
        available = [p for p in mirror_probes if p.ok]
        if decision.target and not available:
            notes.append("no credential-free mirror confirmed the target")

        records.append(
            FreshnessRecord(
                app=app,
                package=entry.package,
                arch=entry.arches[0] if entry.arches else "universal",
                status=decision.status,
                public=public.to_dict(),
                ceiling=ceiling.to_dict(),
                # built_version is a fact and only a build job may set it, so
                # resolve records the plan in `target` and leaves `built_version`
                # empty. A failed or skipped row therefore cannot claim a build.
                target=decision.target if decision.should_publish else None,
                built_version=None,
                previous_version=previous.get(app),
                mode=decision.mode,
                fallback_version=decision.fallback_version,
                # No ceiling or no public version means no measured gap. "0"
                # reads as "current".
                behind=(
                    decision.behind
                    if decision.public_version and decision.ceiling_version
                    else None
                ),
                notes=notes,
                verified={"mirrors": [p.to_dict() for p in mirror_probes]} if mirror_probes else {},
            )
        )

    payload = to_json(records, generated_at=_now(), run_url=os.environ.get("RUN_URL"), engine_version=__version__)
    write_json(payload, Path(args.out))

    print(render_table(records))
    print()
    print(f"written {args.out}  ({len(records)} apps)")

    if not records:
        print("NO PLAN: the catalogue produced no rows")
        return 2

    regressions = [r for r in records if r.status == STATUS_REGRESSION]
    failed = [r for r in records if r.status == STATUS_FAILED]

    # A per-app anomaly is a report about one app, not a broken pipeline. The
    # plan above is already written and complete. Run 48934653158 wrote all 28
    # rows and then returned 1 because twitter's *published* version string
    # compared above its own public release; the build matrix was never
    # dispatched and the release got nothing. Three consecutive scheduled runs
    # died that way. Refusing to start never protected anything here: a
    # REGRESSION row carries no target, so `cmd_matrix` already refuses to
    # build it, and publish reports it after publishing everything else.
    # `--strict` keeps the old behaviour for a manual audit.
    if regressions:
        print("REGRESSION (recorded, not built): " + ", ".join(r.app for r in regressions))
    if failed:
        print(
            "FAILED (recorded, not built): "
            + ", ".join(f"{r.app}({(r.notes or ['?'])[0][:80]})" for r in failed)
        )
    if args.strict and (regressions or failed):
        return 1
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Every app's published version must be >= the previously published one."""
    current = load_json(Path(args.current)) if args.current else load_json(DEFAULT_FRESHNESS)
    previous = load_json(Path(args.previous)) if args.previous else None
    if current is None:
        print(f"no freshness file at {args.current or DEFAULT_FRESHNESS}")
        return 2
    if previous is None:
        print("no previous snapshot; nothing to compare")
        return 0

    before = previous_versions(previous)
    failures = []
    for row in current.get("apps", []):
        app = row.get("app")
        now = row.get("built_version")
        then = before.get(app)
        if not (now and then):
            continue
        if v.lt(now, then):
            failures.append(f"{app}: {then} -> {now}")
    if failures:
        print("REGRESSION: " + "; ".join(failures))
        return 1
    print(f"monotonic OK across {len(before)} apps")
    return 0


def cmd_notes(args: argparse.Namespace) -> int:
    """Render the release body from a freshness payload. Pure, no network."""
    payload = load_json(Path(args.infile))
    if payload is None:
        print(f"no freshness payload at {args.infile}")
        return 2
    artifacts = None
    if getattr(args, "assets", None):
        artifacts = load_json(Path(args.assets))
        if artifacts is None:
            print(f"no artifact manifest at {args.assets}; rendering without size and hash")

    existing = None
    if getattr(args, "existing", None):
        raw = load_json(Path(args.existing))
        if isinstance(raw, dict):
            existing = raw.get("assets") or []
        elif isinstance(raw, list):
            existing = raw
        if not existing:
            print(f"no existing release assets at {args.existing}")
        else:
            # `gh release view --json assets` names the size `size`, not
            # `size_bytes`, and it also lists the audit files. Passing those
            # through rendered every held APK with a size of "-".
            existing = [
                {
                    "name": item["name"],
                    "size_bytes": item.get("size_bytes") or item.get("size"),
                }
                for item in existing
                if item.get("name") and item["name"].lower().endswith(".apk")
            ]

    body = render_release_notes(payload, artifacts=artifacts, existing=existing)
    Path(args.out).write_text(body, encoding="utf-8")
    print(
        f"wrote {args.out} ({len(body)} bytes, {len(payload.get('apps', []))} apps, "
        f"{len(artifacts or [])} attached APKs)"
    )
    return 0


def cmd_apply_outcomes(args: argparse.Namespace) -> int:
    """Merge the build jobs' outcome files into the freshness payload."""
    from .publish.outcomes import apply_outcomes

    payload = load_json(Path(args.infile))
    if payload is None:
        print(f"no freshness payload at {args.infile}")
        return 2

    directory = Path(args.outcomes)
    outcomes: list[dict] = []
    forced: dict[str, dict] = {}
    if directory.is_dir():
        # Attempt 1 of a forced run writes ``forced-<app>.json`` before the job
        # falls back, because attempt 2 overwrites the plain outcome. Without
        # this the gap is published with no measured reason.
        for path in sorted(directory.glob("forced-*.json")):
            data = load_json(path)
            if isinstance(data, dict) and data.get("app"):
                forced[data["app"]] = data
        for path in sorted(directory.glob("*.json")):
            if path.name.startswith("forced-"):
                continue
            data = load_json(path)
            if isinstance(data, dict):
                if data.get("app") and data["app"] in forced:
                    data = {**data, "forced": forced[data["app"]]}
                outcomes.append(data)
            else:
                print(f"ignoring unreadable outcome: {path}")

    assets = None
    if getattr(args, "assets", None):
        loaded = load_json(Path(args.assets))
        if isinstance(loaded, list):
            assets = loaded

    apply_outcomes(payload, outcomes, assets=assets)
    write_json(payload, Path(args.out))
    print(
        f"applied {len(outcomes)} outcome(s) -> {args.out}  "
        f"({', '.join(f'{k}={v}' for k, v in payload['counts'].items() if v)})"
    )
    return 0


def cmd_matrix(args: argparse.Namespace) -> int:
    """Turn a freshness payload into a GitHub Actions matrix."""
    payload = load_json(Path(args.infile))
    if payload is None:
        print(f"no freshness payload at {args.infile}")
        return 2
    catalog = {entry.app: entry for entry in load_catalog()}
    include = []
    for row in payload.get("apps", []):
        # Only an app this run intends to build. SKIP spends nothing by design.
        if row["status"] != STATUS_BUILD:
            continue
        entry = catalog.get(row["app"])
        include.append(
            {
                "app": row["app"],
                "source": entry.source if entry else "morphe",
                "package": row.get("package"),
                "target": row.get("target") or row.get("built_version"),
                "fallback": row.get("fallback_version"),
                # The build job must know what the release already holds. The
                # monotonic guard lives in src, and without this value it can
                # only compare against an empty string: run 49207986769 fell
                # back from pocketcasts 8.26.3 (published) to 8.16 and
                # replaced it, because the workflow never passed the floor.
                # built_version first for an audit written after a build.
                "previous": row.get("built_version") or row.get("previous_version"),
                "mode": row.get("mode") or "native",
                "arch": row.get("arch") or "universal",
            }
        )
    write_json({"include": include}, Path(args.out))
    print(f"matrix: {len(include)} app(s) -> {args.out}")
    print(json.dumps(include, indent=2))
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    """Resolve, decide, then run the inherited pipeline for one app."""
    catalog = {entry.app: entry for entry in load_catalog()}
    entry = catalog.get(args.app)
    if entry is None or not entry.package:
        print(f"unknown app: {args.app}")
        return 2

    public = resolve_public(entry.package, timeout=args.timeout)
    ceiling = resolve_ceiling(
        entry.package,
        repo=entry.bundle_repo or DEFAULT_BUNDLE_REPO,
        cli=_cli_path(args.cli),
        java=find_java(),
        channels=tuple(args.channels.split(",")),
    )
    previous = _previous_map(DEFAULT_FRESHNESS).get(args.app)
    decision = decide(
        args.app,
        public=public.version,
        ceiling=ceiling.max_version,
        previous=previous,
        package=entry.package,
        force=args.force,
        rollback_authorized=args.rollback_authorized,
        rollback_to=args.rollback_to,
    )

    print(json.dumps({"decision": decision.to_dict()}, indent=2))
    if not decision.should_publish:
        print(f"not publishing: {decision.status} — {decision.reason}")
        return 0 if decision.status in (STATUS_UP_TO_DATE, STATUS_SKIP) else 1
    if args.dry_run:
        print("dry run: would build " + str(decision.target))
        return 0

    target = decision.target
    forced = decision.mode == MODE_FORCED
    if args.version and args.version != "latest":
        # An explicit pin. Still forced, because a pinned version is by
        # definition a deliberate override of the bundle's own check.
        target = args.version
        forced = True

    env = dict(os.environ)
    env["ALWAYSLATEST_TARGET_VERSION"] = target or ""
    env["ALWAYSLATEST_PREVIOUS_VERSION"] = previous or ""
    env["ALWAYSLATEST_ALLOW_DOWNGRADE"] = "1" if args.rollback_authorized else "0"
    env["ALWAYSLATEST_FORCE"] = "1" if forced else "0"
    outcome_path = ROOT / "outcomes" / f"outcome-{args.app}.json"
    outcome_path.parent.mkdir(parents=True, exist_ok=True)
    env["ALWAYSLATEST_OUTCOME"] = str(outcome_path)
    result = subprocess.run(
        [sys.executable, "-m", "src"],
        cwd=str(ROOT),
        env=env,
        text=True,
    )
    print(f"pipeline exit={result.returncode} target={target} forced={forced}")
    if outcome_path.exists():
        print(outcome_path.read_text(encoding="utf-8"))
    return result.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="engine", description="AlwaysLatest build engine")
    parser.add_argument("--cli", default=None, help="path to the patcher jar (auto-discovered in tools/ when omitted)")
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--channels", default="dev,stable", help="patch channels to read, comma separated")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="check environment and source reachability")
    doctor.add_argument("--apps", nargs="*", default=None)
    doctor.add_argument(
        "--offline",
        action="store_true",
        help="skip live network probes and run local environment, catalogue, and source checks only",
    )
    doctor.set_defaults(func=cmd_doctor)

    freshness = sub.add_parser("freshness", help="resolve latest vs patchable and write freshness.json")
    freshness.add_argument("--apps", nargs="*", default=None)
    freshness.add_argument("--out", default=str(DEFAULT_FRESHNESS))
    freshness.add_argument("--previous", default=None)
    freshness.add_argument(
        "--existing-assets",
        default=None,
        help="JSON snapshot of live release assets (e.g. from `gh release view latest --json assets`); "
        "drops previous_version floors for apps whose APK was deleted from the release",
    )
    freshness.add_argument("--force", action="store_true")
    freshness.add_argument(
        "--strict",
        action="store_true",
        help="exit non-zero when an app is FAILED, not only on REGRESSION",
    )
    freshness.set_defaults(func=cmd_freshness)

    verify = sub.add_parser("verify", help="assert no published version moved backwards")
    verify.add_argument("--current", default=None)
    verify.add_argument("--previous", default=None)
    verify.set_defaults(func=cmd_verify)

    build = sub.add_parser("build", help="build one app at the decided version")
    build.add_argument("--app", required=True)
    build.add_argument(
        "--version",
        default="latest",
        help="'latest' (the default) or an explicit version to force",
    )
    build.add_argument("--dry-run", action="store_true")
    build.add_argument("--force", action="store_true")
    build.add_argument("--rollback-to", default=None)
    build.add_argument("--rollback-authorized", action="store_true")
    build.set_defaults(func=cmd_build)

    notes = sub.add_parser("notes", help="render release notes from freshness.json")
    notes.add_argument("--in", dest="infile", default=str(DEFAULT_FRESHNESS))
    notes.add_argument("--out", default=str(ROOT / "RELEASE_NOTES.md"))
    notes.add_argument(
        "--assets",
        default=None,
        help="JSON list of attached APKs ({app,name,size_bytes,sha256}); without it the "
        "body can only describe what was resolved, not what was built",
    )
    notes.add_argument(
        "--existing",
        default=None,
        help="JSON list of assets the release already holds; without it a run that "
        "rebuilds nothing renders as though the release were empty",
    )
    notes.set_defaults(func=cmd_notes)

    merge = sub.add_parser(
        "apply-outcomes", help="merge the build jobs' outcome files into freshness.json"
    )
    merge.add_argument("--in", dest="infile", default=str(DEFAULT_FRESHNESS))
    merge.add_argument("--outcomes", default=str(ROOT / "outcomes"))
    merge.add_argument("--out", default=str(DEFAULT_FRESHNESS))
    # Which APKs actually reached the publish job. Without it a row can claim a
    # build whose asset never made it into the release, and the next run then
    # treats that app as already published and never rebuilds it.
    merge.add_argument("--assets", default=None)
    merge.set_defaults(func=cmd_apply_outcomes)

    matrix = sub.add_parser("matrix", help="turn freshness.json into a build matrix")
    matrix.add_argument("--in", dest="infile", default=str(DEFAULT_FRESHNESS))
    matrix.add_argument("--out", default=str(ROOT / "build_matrix.json"))
    matrix.set_defaults(func=cmd_matrix)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
