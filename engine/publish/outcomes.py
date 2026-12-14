"""Merge what the build jobs actually did back into the audit.

``freshness.json`` is written by ``resolve``, before any build runs. It can
therefore only say what the engine *intended*: "build 21.49.127, forced". If the
forced patch then fails and the job falls back to 21.35.448, a release page
still claiming 21.49.127 would be lying.

Each build job writes ``outcome-<app>.json``; this module applies those outcomes
to the payload before the release body is rendered. The rule is simple: the
outcome file wins over the plan.
"""

from __future__ import annotations

from typing import Any, Iterable

from ..freshness import version as v
from ..freshness.model import (
    STATUS_BUILD,
    STATUS_FAILED,
    STATUS_PATCH_GAP,
    STATUS_SKIP,
)

__all__ = ["apply_outcomes", "recount"]


def recount(payload: dict) -> dict:
    """Recompute ``counts`` from the rows, so they cannot drift from the table."""
    from ..freshness.model import ALL_STATUSES

    rows = payload.get("apps", [])
    payload["counts"] = {
        status: sum(1 for r in rows if r.get("status") == status) for status in ALL_STATUSES
    }
    return payload


def _note(row: dict, message: str) -> None:
    notes = row.setdefault("notes", [])
    if message and message not in notes:
        notes.insert(0, message)


#: ``src`` records what happened to the build ("BUILT", "PATCH_FAILED");
#: ``freshness`` records what the app needs ("BUILD", "FAILED"). Both spellings
#: were in use and the publisher only knew one. On 2026-12-12 seven apps that
#: produced a signed APK were published as FAILED with the placeholder reason
#: "no attempt recorded", because "BUILT" fell through to the else branch.
_STATUS_ALIASES = {
    "BUILT": STATUS_BUILD,
    "PATCH_FAILED": STATUS_FAILED,
    "FAILED": STATUS_FAILED,
    # The patcher exited 0 but applied only the engine-injected installer
    # patch, so the "build" is a stock app. There is no artifact to publish,
    # and the row must not claim a build the release does not hold.
    "STOCK": STATUS_FAILED,
}


def apply_outcomes(payload: dict, outcomes: Iterable[dict], assets: list | None = None) -> dict:
    """Apply build outcomes to a freshness payload. Returns the same object.

    ``assets`` is what the publish job actually received (``artifacts.json``).
    A row may only claim a build if that build's APK arrived: run 48924196086
    published 24 APKs in its release body and held 22, because the prune step
    deleted discord and netflix after the host renamed them. The audit said
    those two were built, so the next run would have skipped netflix as
    "already published" and it would have stayed missing forever.
    """
    by_app: dict[str, dict[str, Any]] = {}
    for outcome in outcomes or []:
        app = outcome.get("app")
        if app:
            by_app[app] = outcome

    for row in payload.get("apps", []):
        outcome = by_app.get(row.get("app"))
        if not outcome:
            # No outcome at all means the job never ran or never reported.
            # A row that expected a build must not keep claiming one.
            if row.get("status") == STATUS_BUILD:
                row["status"] = STATUS_FAILED
                row["built_version"] = None
                _note(row, "the build job produced no outcome file")
            continue

        status = _STATUS_ALIASES.get(outcome.get("status"), outcome.get("status"))
        version = outcome.get("version")
        row["failed_patches"] = list(outcome.get("failed_patches") or [])

        if status == STATUS_BUILD:
            built = version or row.get("built_version")
            public = (row.get("public") or {}).get("version")
            row["built_version"] = built
            row["mode"] = outcome.get("mode") or row.get("mode") or "native"
            if built and public and v.lt(built, public):
                # The job reported success but produced something older than
                # the release it was aiming at — the download retried "latest"
                # and the mirror served a previous build. That is a gap, not a
                # fresh build, and it must not be labelled BUILD with a zero
                # distance.
                row["status"] = STATUS_PATCH_GAP
                row["behind"] = v.behind_by(built, public)
                _note(
                    row,
                    f"the build job produced {built}, which is older than the public "
                    f"release {public}; published as a gap",
                )
            else:
                row["status"] = STATUS_BUILD
                row["behind"] = "0"
            if row["failed_patches"]:
                _note(
                    row,
                    f"{len(row['failed_patches'])} patch(es) reported as failed by the "
                    "patcher; the artifact is built but those features are absent",
                )

        elif status == STATUS_PATCH_GAP:
            # The forced build failed verification and the job fell back.
            built = version or row.get("built_version")
            public = (row.get("public") or {}).get("version")
            row["status"] = STATUS_PATCH_GAP
            row["built_version"] = built
            row["mode"] = outcome.get("mode") or "native"
            row["behind"] = v.behind_by(built, public) if built and public else None

            # Prefer the measured reason the forced attempt recorded. The
            # generic sentence hides the interesting part: how many patches the
            # forced run actually applied before it was refused.
            forced = outcome.get("forced") or {}
            reason = forced.get("reason")
            counts = ""
            if forced.get("patches_total"):
                counts = (
                    f" [{forced.get('patches_applied', 0)} of "
                    f"{forced['patches_total']} patches applied]"
                )
            _note(
                row,
                (reason + counts if reason else None)
                or (
                    f"patching {public} with --force produced no verifiable artifact; "
                    f"built {built} instead and published the gap"
                ),
            )

        elif status == STATUS_SKIP:
            row["status"] = STATUS_SKIP
            row["built_version"] = None
            _note(row, outcome.get("reason") or "skipped: nothing obtainable")

        else:  # PATCH_FAILED, FAILED, anything unrecognised
            row["status"] = STATUS_FAILED
            row["built_version"] = None
            _note(row, outcome.get("reason") or "the build job failed")

    if assets is not None:
        arrived: dict[str, dict[str, Any]] = {}
        for asset in assets:
            if isinstance(asset, dict) and asset.get("app") and asset.get("name"):
                arrived.setdefault(asset["app"], asset)
        for row in payload.get("apps", []):
            if row.get("status") not in (STATUS_BUILD, STATUS_PATCH_GAP):
                continue
            if not row.get("built_version"):
                continue
            shipped = arrived.get(row.get("app"))
            if shipped:
                # Name the file the version came from. Without this the audit
                # says "spotify 9.2.8.2987" and leaves a reader to guess which
                # of the release's assets that is; the filename carries the
                # architecture and the patch source. sha256 lets the download
                # be checked against the file that was actually signed.
                row["asset"] = shipped.get("name")
                row["sha256"] = shipped.get("sha256")
                row["size_bytes"] = shipped.get("size_bytes")
                continue
            # The job said it built something and no file reached the release.
            # Claiming BUILD here is how an app silently stops being rebuilt.
            row["status"] = STATUS_FAILED
            row["built_version"] = None
            row["behind"] = None
            row["asset"] = None
            row["sha256"] = None
            row["size_bytes"] = None
            _note(
                row,
                "the build job reported an artifact but no file reached the "
                "release; it will be rebuilt next run",
            )

    return recount(payload)
