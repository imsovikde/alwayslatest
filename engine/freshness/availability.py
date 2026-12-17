"""Can the chosen version actually be downloaded?

A version existing and being patchable is not the same as being obtainable.
The upstream downloader knew this — it swallowed mirror failures at debug
level (``src/downloader.py:220-229``) — and the knowledge died with the log.

This module records one probe per mirror for one exact version, so the release
note can say *why* a build was skipped instead of just that it was.
"""

from __future__ import annotations

import json

from . import version as v
from .model import SourceProbe
from .public_version import (  # noqa: PLC2701 - shared transport
    APKPURE_HEADERS,
    UA,
    _fetch,
    aptoide_app_get_url,
)

__all__ = ["probe_mirrors", "probe_apkpure_version", "probe_aptoide_version"]


def probe_apkpure_version(package: str, target: str, timeout: int = 45) -> SourceProbe:
    """Does APKPure's version list contain ``target``?"""
    url = f"https://api.pureapk.com/m/v3/cms/app_detail?hl=en-US&package_name={package}"
    name = "dl:apkpure"
    try:
        status, body = _fetch(url, APKPURE_HEADERS, timeout)
    except ConnectionError as exc:
        return SourceProbe(name=name, url=url, status=None, error=str(exc))

    if status != 200 or not body:
        return SourceProbe(name=name, url=url, status=status, error="empty or non-200 response")

    needle = target.encode()
    if needle in body:
        return SourceProbe(name=name, url=url, status=status, version=target)
    return SourceProbe(name=name, url=url, status=status, error="version not present in listing")


def probe_aptoide_version(package: str, target: str, timeout: int = 30) -> SourceProbe:
    """Does Aptoide currently serve ``target``?"""
    url = aptoide_app_get_url(package)
    name = "dl:aptoide"
    try:
        status, body = _fetch(url, {}, timeout)
    except ConnectionError as exc:
        return SourceProbe(name=name, url=url, status=None, error=str(exc))

    if status != 200 or not body:
        return SourceProbe(name=name, url=url, status=status, error="empty or non-200 response")

    try:
        payload = json.loads(body.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return SourceProbe(name=name, url=url, status=status, error="response was not JSON")

    node = payload.get("nodes", {}).get("meta", {}).get("data", {}) or {}
    returned_pkg = (node.get("package") or "").strip()
    if returned_pkg and returned_pkg != package:
        return SourceProbe(
            name=name,
            url=url,
            status=status,
            error=f"package mismatch: expected {package}, got {returned_pkg}",
        )
    served = ((node.get("file") or {}).get("vername") or "").strip()
    if not served:
        return SourceProbe(name=name, url=url, status=status, error="no version in record")
    if v.eq(served, target):
        return SourceProbe(name=name, url=url, status=status, version=target)
    return SourceProbe(
        name=name,
        url=url,
        status=status,
        error=f"serves {served}, not {target}",
    )


def probe_mirrors(package: str, target: str, timeout: int = 45) -> tuple[SourceProbe, ...]:
    """Probe every mirror that does not need credentials."""
    return (
        probe_apkpure_version(package, target, timeout),
        probe_aptoide_version(package, target, timeout),
    )
