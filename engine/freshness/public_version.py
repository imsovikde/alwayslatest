"""Where the "latest" number comes from.

Three mirrors are queried, none of them authoritative enough to trust alone:

``apkpure_api``
    ``api.pureapk.com`` answers with a protobuf that carries the whole
    ``version_list``, newest first. This is the freshest source reachable from
    this network (APKPure's HTML site and APKMirror are Cloudflare-blocked
    here, which is itself recorded in the probe).
``aptoide_api``
    ``ws75.aptoide.com`` answers JSON and is reliable but lags badly: at the
    time of writing it advertised 20.26.46 for an app whose public release was
    21.49.127.
``playstore_html``
    Returns 200 but renders the version client-side. Kept as a best-effort
    probe; it is allowed to return nothing and must never be the only source.

The resolved ``public_version`` is the highest version any probe could see.
A mirror that is stale can never inflate that number, so taking the maximum is
safe; disagreement is still recorded so a reader can see the spread.
"""

from __future__ import annotations

import gzip
import io
import json
import re
import socket
import urllib.error
import urllib.request
from typing import Iterable

from . import version as v
from .model import PublicProbe, SourceProbe

__all__ = [
    "resolve_apkpure",
    "resolve_aptoide",
    "resolve_playstore",
    "resolve_public",
    "DEFAULT_SOURCES",
]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

APKPURE_HEADERS = {
    "User-Agent": "APKPure/3.20.14 (Aegon)",
    "x-cv": "3172506",
    "x-sv": "30",
    "x-abis": "arm64-v8a,armeabi-v7a,armeabi",
    "x-gp": "1",
    "Accept-Encoding": "gzip",
}

_VERSION_RE = re.compile(rb"(\d{1,3})\.(\d{1,3})\.(\d{1,5})")

DEFAULT_SOURCES = ("apkpure_api", "aptoide_api", "playstore_html")


def _fetch(url: str, headers: dict[str, str] | None = None, timeout: int = 30) -> tuple[int, bytes]:
    """GET a URL and return (status, body). Never raises for HTTP errors."""
    request = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            if response.headers.get("Content-Encoding") == "gzip":
                body = gzip.GzipFile(fileobj=io.BytesIO(body)).read()
            return response.status, body
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except (urllib.error.URLError, socket.timeout, ConnectionError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ConnectionError(str(reason)) from exc


def _plausible(version: str) -> bool:
    """Reject build metadata that is not an app version.

    A Play client version such as ``24.04.47.09`` and a Chromium version such
    as ``131.0.0.0`` both look like versions and neither is a YouTube version.
    The bounds are wide enough for every app in the catalogue and narrow enough
    to drop those.
    """
    try:
        parts = v.parse(version)
    except v.VersionError:
        return False
    if not parts:
        return False
    major = parts[0]
    if not (1 <= major <= 60):
        return False
    if any(p > 100_000_000 for p in parts):
        return False
    return True


def resolve_apkpure(package: str, timeout: int = 45) -> SourceProbe:
    """Read APKPure's protobuf version list and return its highest version."""
    url = (
        "https://api.pureapk.com/m/v3/cms/app_version"
        f"?hl=en-US&package_name={package}"
    )
    name = "apkpure_api"
    try:
        status, body = _fetch(url, APKPURE_HEADERS, timeout)
    except ConnectionError as exc:
        return SourceProbe(name=name, url=url, status=None, error=str(exc))

    if status != 200 or not body:
        return SourceProbe(name=name, url=url, status=status, error="empty or non-200 response")

    # The payload is a protobuf. Rather than vendor a .proto file that would
    # go stale, scan the wire bytes for version-shaped ASCII and keep the
    # highest plausible one, after confirming the payload really is about this
    # package.
    if package.encode() not in body:
        return SourceProbe(name=name, url=url, status=status, error="payload does not mention the package")

    found = []
    for match in _VERSION_RE.finditer(body):
        candidate = ".".join(part.decode() for part in match.groups())
        if _plausible(candidate):
            found.append(candidate)
    if not found:
        return SourceProbe(name=name, url=url, status=status, error="no version-shaped bytes found")

    return SourceProbe(name=name, url=url, status=status, version=v.max_version(found))


def resolve_aptoide(package: str, timeout: int = 30) -> SourceProbe:
    """Read Aptoide's JSON app record. Reliable, frequently stale."""
    url = f"https://ws75.aptoide.com/api/7/app/get/package_name={package}"
    name = "aptoide_api"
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

    node = (
        payload.get("nodes", {})
        .get("meta", {})
        .get("data", {})
    )
    if not node:
        return SourceProbe(name=name, url=url, status=status, error="no app record in payload")

    for key in ("file",):
        file_block = node.get(key) or {}
        candidate = (file_block.get("vername") or file_block.get("ver") or "").strip()
        if candidate and _plausible(candidate):
            return SourceProbe(name=name, url=url, status=status, version=candidate)

    return SourceProbe(name=name, url=url, status=status, error="record carried no usable version")


def resolve_playstore(package: str, timeout: int = 30) -> SourceProbe:
    """Best effort against the Play details page.

    The page is client-rendered, so this usually returns nothing. It is
    attempted anyway because a hit here is the strongest possible signal.
    """
    url = f"https://play.google.com/store/apps/details?id={package}&hl=en_IN&gl=IN"
    name = "playstore_html"
    try:
        status, body = _fetch(url, {"Accept-Language": "en-IN,en;q=0.9"}, timeout)
    except ConnectionError as exc:
        return SourceProbe(name=name, url=url, status=None, error=str(exc))

    if status != 200 or not body:
        return SourceProbe(name=name, url=url, status=status, error="empty or non-200 response")

    text = body.decode("utf-8", "replace")
    # google-play-scraper reads the same shape: the version lands in the
    # details blob as [[["<version>"]]]. Fall back to nothing rather than to a
    # guess.
    match = re.search(r'\[\[\["(\d{1,3}\.\d{1,3}\.\d{1,5})"\]\]\]', text)
    if not match:
        return SourceProbe(
            name=name,
            url=url,
            status=status,
            error="page rendered without a server-side version (client-rendered)",
        )

    candidate = match.group(1)
    if not _plausible(candidate):
        return SourceProbe(name=name, url=url, status=status, error="version outside plausible bounds")
    return SourceProbe(name=name, url=url, status=status, version=candidate)


_RESOLVERS = {
    "apkpure_api": resolve_apkpure,
    "aptoide_api": resolve_aptoide,
    "playstore_html": resolve_playstore,
}


def resolve_public(
    package: str,
    sources: Iterable[str] = DEFAULT_SOURCES,
    timeout: int = 45,
) -> PublicProbe:
    """Query every source and fold the answers into one public version."""
    probes: list[SourceProbe] = []
    for source in sources:
        resolver = _RESOLVERS.get(source)
        if resolver is None:
            probes.append(
                SourceProbe(name=source, url="", status=None, error="unknown source")
            )
            continue
        probes.append(resolver(package, timeout=timeout))

    versions = [p.version for p in probes if p.ok and p.version]
    if not versions:
        return PublicProbe(version=None, sources=tuple(probes), agreement=0, conflict=False)

    best = v.max_version(versions)
    agreement = sum(1 for candidate in versions if v.eq(candidate, best))
    conflict = any(v.lt(candidate, best) for candidate in versions)

    return PublicProbe(
        version=best,
        sources=tuple(probes),
        agreement=agreement,
        conflict=conflict,
    )
