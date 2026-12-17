"""Which release asset supersedes which.

Upstream's cleanup compared filenames for exact equality. Because the filename
embeds the version, an old APK never matched a new one, so
``chess-v4.10.18`` sat beside ``chess-v4.10.29`` forever — 717 MB of the
release page was dead weight at the time of import.

Identity is ``(app, arch)`` for APKs and ``(app, arch, kind)`` for sidecars.
One asset per identity. A new version of an identity deletes the old one; a
different identity never does.
"""

from __future__ import annotations

import re
from typing import Iterable

__all__ = ["asset_identity", "canonical_name", "plan_prune", "missing_from_release"]

# youtube-universal-morphe-v21.35.448.apk
# youtube-music-arm64-v8a-morphe-v9.35.54.apk
# chess-arm64-v8a-noam-v4.10.29-googleplay.apk
_APK = re.compile(
    r"^(?P<app>.+?)-(?P<arch>universal|arm64-v8a|armeabi-v7a|armeabi|x86_64|x86)"
    r"-(?P<source>.+?)-v(?P<version>.+)\.apk$",
    re.IGNORECASE,
)

# youtube__morphe__universal.json
_SIDECAR = re.compile(
    r"^(?P<app>.+?)__(?P<source>.+?)__(?P<arch>universal|arm64-v8a|armeabi-v7a|x86_64|x86)\.json$",
    re.IGNORECASE,
)


def asset_identity(name: str) -> tuple[str, str] | None:
    """Return the identity a shipped asset occupies, or None if it is shared.

    ``freshness.json``, ``manifest.json``, ``obtainium.json``,
    ``downloads.html`` and ``build_report.json`` are singletons: they have no
    identity and are never pruned.
    """
    if not name:
        return None
    match = _APK.match(name)
    if match:
        return (match.group("app").lower(), match.group("arch").lower())
    match = _SIDECAR.match(name)
    if match:
        return (match.group("app").lower() + "#sidecar", match.group("arch").lower())
    return None


def canonical_name(name: str) -> str:
    """A name with every separator collapsed, for "is this the same asset?".

    GitHub rewrote the spaces in ``discord-...-v351.11 - Stable.apk`` to dots on
    upload. Comparing its stored name against the local one found no match, so
    plan_prune deleted the asset the same run had just uploaded — the release
    body listed discord and netflix and the release itself did not have them.
    """
    return re.sub(r"[^a-z0-9]+", "-", name.lower())


_canonical = canonical_name


def plan_prune(existing: Iterable[str], incoming: Iterable[str]) -> list[str]:
    """Names on the release that the incoming set supersedes.

    ``existing`` is what the release already holds. ``incoming`` is what this
    run will upload. Anything sharing an identity with an incoming asset but
    not itself incoming gets deleted. Anything with an unknown identity is left
    alone — deleting a file we do not understand is how a storefront loses its
    index.
    """
    incoming = list(incoming)
    incoming_set = set(incoming)
    incoming_canonical = {canonical_name(name) for name in incoming}
    incoming_ids = {asset_identity(name) for name in incoming} - {None}

    doomed: list[str] = []
    for name in existing:
        if name in incoming_set:
            continue
        # The same file under the host's own sanitisation is still this run's
        # upload, not a superseded one.
        if canonical_name(name) in incoming_canonical:
            continue
        identity = asset_identity(name)
        if identity is None:
            continue
        if identity in incoming_ids:
            doomed.append(name)
    return sorted(doomed)


def missing_from_release(built: Iterable[str], held: Iterable[str]) -> list[str]:
    """APKs this run built that the release does not actually hold.

    The audit is written from what arrived, so a build that is missing from the
    release is a contradiction: ``freshness.json`` claims a version, the body
    lists a filename, and a caller that downloads it gets a 404. That is exactly
    what happened when prune deleted the two assets it had uploaded under
    host-sanitised names, and the release claimed 24 builds while holding 22.

    ``held`` is compared canonically, because GitHub rewrites spaces to dots on
    upload and the stored name is not the local one.
    """
    held_canonical = {canonical_name(name) for name in held}
    return [name for name in built if canonical_name(name) not in held_canonical]
