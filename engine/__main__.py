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

from . import __version__
from .config import PRIORITY_APPS, ROOT, load_catalog
from .freshness import (
    STATUS_BUILD,
    STATUS_FAILED,
    STATUS_PATCH_GAP,
    STATUS_REGRESSION,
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


def _previous_map(path: Path) -> dict[str, str]:
    payload = load_json(path)
    if payload and payload.get("schema") == "alwayslatest/freshness@1":
        return previous_versions(payload)
    manifest = load_json(DEFAULT_MANIFEST) or {}
    out: dict[str, str] = {}
    for entry in (manifest.get("entries") or {}).values():
        app = entry.get("app_name")
        built = entry.get("built_version")
        if app and built:
            out[app] = built
    return out


def cmd_doctor(args: argparse.Namespace) -> int:
    ok = True
    print(f"engine        {__version__}")
    print(f"root          {ROOT}")
    print(f"python        {sys.version.split()[0]}")

    java = find_java()
    print(f"java(21+)     {java or 'MISSING'}")
    ok = ok and java is not None

    cli = _cli_path(args.cli)
    print(f"morphe-cli    {cli if cli.exists() else 'MISSING'}")

    packages = _packages_for(args.apps)
    for app, package in packages.items():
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
    catalog = load_catalog()
    wanted = apps or list(PRIORITY_APPS)
    out = {}
    for entry in catalog:
        if entry.app in wanted and entry.package:
            out[entry.app] = entry.package
    for app in wanted:
        if app not in out:
            out[app] = ""  # unknown package, resolved later
    return {k: v for k, v in out.items() if v}


def cmd_freshness(args: argparse.Namespace) -> int:
    catalog = {entry.app: entry for entry in load_catalog()}
    apps = args.apps or list(PRIORITY_APPS)
    previous = _previous_map(Path(args.previous) if args.previous else DEFAULT_FRESHNESS)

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
                # built_version is what this row claims the release page holds.
                # A FAILED row holds nothing: upstream recorded the *previously*
                # published version here, so the audit said "duolingo FAILED,
                # built 6.98.4, behind 0" for an app that cannot be built at all.
                built_version=(
                    decision.target
                    if decision.should_publish or decision.status == STATUS_UP_TO_DATE
                    else None
                ),
                previous_version=previous.get(app),
                # No ceiling means no measured gap. "0" reads as "current".
                behind=decision.behind if decision.ceiling_version else None,
                notes=notes,
                verified={"mirrors": [p.to_dict() for p in mirror_probes]} if mirror_probes else {},
            )
        )

    payload = to_json(records, generated_at=_now(), run_url=os.environ.get("RUN_URL"), engine_version=__version__)
    write_json(payload, Path(args.out))

    print(render_table(records))
    print()
    print(f"written {args.out}  ({len(records)} apps)")

    regressions = [r for r in records if r.status == STATUS_REGRESSION]
    failed = [r for r in records if r.status == STATUS_FAILED]
    if regressions:
        print("REGRESSION: " + ", ".join(r.app for r in regressions))
        return 1
    if failed:
        # A FAILED row is a report, not an emergency: an unreachable bundle or a
        # blocked mirror is a fact about the world, not a broken pipeline. It
        # still fails --strict so a workflow can choose.
        print("FAILED: " + ", ".join(f"{r.app}({(r.notes or ['?'])[0][:80]})" for r in failed))
        return 1 if args.strict else 0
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
    body = render_release_notes(payload, artifacts=artifacts)
    Path(args.out).write_text(body, encoding="utf-8")
    print(
        f"wrote {args.out} ({len(body)} bytes, {len(payload.get('apps', []))} apps, "
        f"{len(artifacts or [])} attached APKs)"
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
        if row["status"] not in (STATUS_BUILD, STATUS_PATCH_GAP):
            continue
        entry = catalog.get(row["app"])
        include.append(
            {
                "app": row["app"],
                "source": entry.source if entry else "morphe",
                "package": row.get("package"),
                "target": row.get("built_version"),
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
        return 0 if decision.status == STATUS_UP_TO_DATE else 1
    if args.dry_run:
        print("dry run: would build " + str(decision.target))
        return 0

    env = dict(os.environ)
    env["ALWAYSLATEST_TARGET_VERSION"] = decision.target or ""
    env["ALWAYSLATEST_PREVIOUS_VERSION"] = previous or ""
    env["ALWAYSLATEST_ALLOW_DOWNGRADE"] = "1" if args.rollback_authorized else "0"
    result = subprocess.run(
        [sys.executable, "-m", "src"],
        cwd=str(ROOT),
        env=env,
        text=True,
    )
    print(f"pipeline exit={result.returncode} target={decision.target}")
    return result.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="engine", description="AlwaysLatest build engine")
    parser.add_argument("--cli", default=None, help="path to the patcher jar (auto-discovered in tools/ when omitted)")
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--channels", default="dev,stable", help="patch channels to read, comma separated")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="check environment and source reachability")
    doctor.add_argument("--apps", nargs="*", default=None)
    doctor.set_defaults(func=cmd_doctor)

    freshness = sub.add_parser("freshness", help="resolve latest vs patchable and write freshness.json")
    freshness.add_argument("--apps", nargs="*", default=None)
    freshness.add_argument("--out", default=str(DEFAULT_FRESHNESS))
    freshness.add_argument("--previous", default=None)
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
    notes.set_defaults(func=cmd_notes)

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
