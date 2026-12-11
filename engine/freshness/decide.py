"""The decision that replaced the upstream version walk.

Upstream (``src/__main__.py``, imported at 5ea78afd) enumerated every version
its patch bundle claimed to support, tried the newest, and on a fingerprint
mismatch advanced to the *next older* entry and shipped that build with exit
code 0. A reader of the release page could not tell a today build from a
three-weeks-ago build.

``decide`` is a pure function. It takes what exists, what can be patched, and
what we already shipped, and returns exactly one of five statuses. It never
consults the clock, the filesystem, or the network.
"""

from __future__ import annotations

from . import version as v
from .model import (
    STATUS_BUILD,
    STATUS_FAILED,
    STATUS_PATCH_GAP,
    STATUS_REGRESSION,
    STATUS_UP_TO_DATE,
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
            detail=detail,
        )

    if ceiling is None:
        # No bundle could be read. Without a ceiling there is no defensible
        # target, so nothing is published and the run fails loudly.
        return Decision(
            status=STATUS_FAILED,
            app=app,
            package=package,
            public_version=public,
            ceiling_version=None,
            previous_version=previous,
            reason="patch ceiling unavailable: no bundle could be read",
            detail=detail,
        )

    if public is None:
        # Mirrors failed. A previous build is still the newest thing we know
        # how to make, so keep it and say the claim is unverified rather than
        # inventing freshness.
        if previous is not None:
            return Decision(
                status=STATUS_UP_TO_DATE,
                app=app,
                package=package,
                target=previous,
                public_version=None,
                ceiling_version=ceiling,
                previous_version=previous,
                reason="public version unresolved; keeping last verified build",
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

    # The only place a target is computed. Newest of what exists, capped by
    # what can be patched.
    target = v.min_version([public, ceiling])

    if previous is not None and v.lt(target, previous) and not rollback_authorized:
        return Decision(
            status=STATUS_REGRESSION,
            app=app,
            package=package,
            target=target,
            public_version=public,
            ceiling_version=ceiling,
            previous_version=previous,
            behind=v.behind_by(target, public),
            reason=(
                f"newest buildable version {target} is older than the published "
                f"{previous}; refusing to downgrade"
            ),
            detail=detail,
        )

    if v.lt(ceiling, public):
        return Decision(
            status=STATUS_PATCH_GAP,
            app=app,
            package=package,
            target=target,
            public_version=public,
            ceiling_version=ceiling,
            previous_version=previous,
            behind=v.behind_by(target, public),
            reason=(
                f"patches support up to {ceiling}, public release is {public}; "
                "building the newest patchable version and publishing the gap"
            ),
            detail=detail,
        )

    if (
        not force
        and not bundle_changed
        and previous is not None
        and v.eq(target, previous)
    ):
        return Decision(
            status=STATUS_UP_TO_DATE,
            app=app,
            package=package,
            target=previous,
            public_version=public,
            ceiling_version=ceiling,
            previous_version=previous,
            behind="0",
            reason="already built at the newest patchable version",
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
        behind=v.behind_by(target, public),
        reason="newest version is patchable",
        detail=detail,
    )
