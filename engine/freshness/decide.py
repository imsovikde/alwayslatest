"""The decision that replaced the upstream version walk.

Upstream (``src/__main__.py``, imported at 5ea78afd) enumerated every version
its patch bundle claimed to support, tried the newest, and on a fingerprint
mismatch advanced to the *next older* entry and shipped that build with exit
code 0. A reader of the release page could not tell a today build from a
three-weeks-ago build.

``decide`` is a pure function. It takes what exists, what can be patched, and
what we already shipped, and returns exactly one status. It never consults the
clock, the filesystem, or the network.

The target is the **newest public release**, not the newest version the patch
bundle claims to support. ``morphe patch --force`` exists precisely for that
and was never used upstream. The bundle's ceiling survives as the fallback we
drop to only when a forced patch produces nothing that verifies, which is
reported as ``PATCH_GAP`` rather than hidden.
"""

from __future__ import annotations

from . import version as v
from .model import (
    MODE_FORCED,
    MODE_NATIVE,
    STATUS_BUILD,
    STATUS_FAILED,
    STATUS_REGRESSION,
    STATUS_SKIP,
    Decision,
)

__all__ = ["decide"]


def decide(
    app: str,
    *,
    public: str | None,
    ceiling: str | None,
    previous: str | None = None,
    package: str | None = None,
    bundle_changed: bool = False,
    rollback_authorized: bool = False,
    rollback_to: str | None = None,
    force: bool = False,
    detail: dict | None = None,
) -> Decision:
    """Pick the build target, or refuse to pick one.

    Arguments are the three numbers that matter plus two policy switches:

    ``public``
        Newest version users can download from any mirror we trust.
    ``ceiling``
        Newest version the patch bundle accepts. Legitimately a ceiling: no
        engine can patch a version the patches do not recognise.
    ``previous``
        Version already published for this (app, arch). The floor.
    ``rollback_authorized``
        Explicit, human-authorised permission to go backwards.
    """
    detail = dict(detail or {})

    if rollback_to is not None:
        if not rollback_authorized:
            return Decision(
                status=STATUS_REGRESSION,
                app=app,
                package=package,
                public_version=public,
                ceiling_version=ceiling,
                previous_version=previous,
                reason="rollback requested without authorisation",
                detail=detail,
            )
        return Decision(
            status=STATUS_BUILD,
            app=app,
            package=package,
            target=rollback_to,
            public_version=public,
            ceiling_version=ceiling,
            previous_version=previous,
            reason=f"authorised rollback to {rollback_to}",
            mode=MODE_NATIVE,
            detail=detail,
        )

    if ceiling is None:
        # No bundle could be read. ``--force`` skips the *version check* inside
        # the patcher; it cannot run patches that were never downloaded. So a
        # missing bundle is still fatal, and saying otherwise would be a lie.
        return Decision(
            status=STATUS_FAILED,
            app=app,
            package=package,
            public_version=public,
            ceiling_version=None,
            previous_version=previous,
            reason="patch bundle unreadable: no patches to apply",
            detail=detail,
        )

    if public is None:
        # Mirrors failed. Nothing new can be named, so nothing is built. This is
        # a skip, not an "up to date" claim: an outage is not freshness.
        if previous is not None:
            return Decision(
                status=STATUS_SKIP,
                app=app,
                package=package,
                target=previous,
                public_version=None,
                ceiling_version=ceiling,
                previous_version=previous,
                reason="public version unresolved; last verified build kept, nothing rebuilt",
                detail=detail,
            )
        return Decision(
            status=STATUS_FAILED,
            app=app,
            package=package,
            public_version=None,
            ceiling_version=ceiling,
            previous_version=None,
            reason="public version unresolved and no previous build exists",
            detail=detail,
        )

    # Latest first. The patch bundle's ceiling is no longer the target: it is
    # the fallback. ``morphe patch --force`` ("don't check for compatibility
    # with the supplied APK's version") is what makes the newest release
    # reachable at all.
    target = public
    forced = v.lt(ceiling, public)
    fallback = ceiling if forced else None

    if previous is not None and v.lt(public, previous) and not rollback_authorized:
        return Decision(
            status=STATUS_REGRESSION,
            app=app,
            package=package,
            target=public,
            public_version=public,
            ceiling_version=ceiling,
            previous_version=previous,
            behind=v.behind_by(public, public),
            reason=(
                f"public release {public} is older than the published {previous}; "
                "refusing to downgrade"
            ),
            detail=detail,
        )

    if not force and not bundle_changed and previous is not None and v.eq(target, previous):
        return Decision(
            status=STATUS_SKIP,
            app=app,
            package=package,
            target=target,
            public_version=public,
            ceiling_version=ceiling,
            previous_version=previous,
            behind="0",
            mode=MODE_FORCED if forced else MODE_NATIVE,
            fallback_version=fallback,
            reason="already published at the newest public version; nothing to rebuild",
            detail=detail,
        )

    return Decision(
        status=STATUS_BUILD,
        app=app,
        package=package,
        target=target,
        public_version=public,
        ceiling_version=ceiling,
        previous_version=previous,
        behind="0",
        mode=MODE_FORCED if forced else MODE_NATIVE,
        fallback_version=fallback,
        reason=(
            f"{public} is newer than the newest patched version {ceiling}; "
            "building it with --force and falling back to "
            f"{ceiling} only if the patched output fails verification"
            if forced
            else "newest public version is within the patch bundle's support"
        ),
        detail=detail,
    )
