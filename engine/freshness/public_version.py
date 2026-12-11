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

#: Version-shaped runs in the protobuf. Two details matter:
#:
#: * up to five segments, because Facebook ships ``589.0.0.103.55`` and
#:   Instagram ``457.0.0.55.73`` — a three-segment pattern matched neither;
#: * the boundaries exclude a neighbouring digit or dot, because a
#:   three-segment pattern without them started one character into
#:   ``2026.49.0`` and produced ``026.49.0``, which then compared as major 26.
#: Version-shaped runs in the protobuf are not used to resolve anything: a
#: review count and a price are version-shaped too. Kept only as the shape
#: reference for the live tests.
_VERSION_RE = re.compile(rb"(?<![\d.])(\d{1,4}(?:\.\d{1,4}){1,4})(?![\d.])")

#: Aptoide is deliberately absent. Its default ``/app/get`` answers from an
#: arbitrary store, and for the catalogue's most important apps that store is
#: the TV or watch variant: YouTube came back as 20.26.46 from ``appstv`` and
#: Google Maps as 11.127.0102 from ``appswatch``, both far below the phone
#: release. A source that confidently names the wrong variant is worse than a
#: source that is silent, because "take the highest answer" cannot tell.
#: ``resolve_aptoide`` is kept for explicit use and for the live tests.
DEFAULT_SOURCES = ("apkpure_api", "playstore_html")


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

    The major bound is 0–9999 on purpose. An earlier version of this function
    capped the major at 60, which is true for YouTube and false for a large
    part of the catalogue: Reddit ships ``2026.40.0`` (a year), Instagram and
    Threads ship ``457.x``, Facebook ``589.x``, Oddmar ``0.111``. Those apps
    were reported as "public version unresolved" while their releases were
    perfectly visible, so the bound is now "any plausible four-digit major"
    rather than a YouTube-shaped guess.
    """
    try:
        parts = v.parse(version)
    except v.VersionError:
        return False
    if not parts:
        return False
    if not (0 <= parts[0] <= 9999):
        return False
    if any(p > 100_000_000 for p in parts):
        return False
    return True


def resolve_apkpure(package: str, timeout: int = 45) -> SourceProbe:
    """Read APKPure's own filename for each release and return the highest.

    The payload is a protobuf. Instead of vendoring a .proto that goes stale,
    this reads the signed download URLs: each carries ``_fn=<base64>`` and the
    decoded filename is ``<App>_v<version>_apkpure.com.<ext>``. That string is
    the vendor's own name for the release, so it cannot be confused with a
    review count, a price, or a version code — which is what a free-form scan
    of the same bytes produced (YouTube 999.99).
    """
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

    if package.encode() not in body:
        return SourceProbe(name=name, url=url, status=status, error="payload does not mention the package")

    found = versions_from_apkpure(body)
    if not found:
        return SourceProbe(name=name, url=url, status=status, error="no signed download URL carried a version")

    return SourceProbe(name=name, url=url, status=status, version=v.max_version(found))


def versions_from_apkpure(body: bytes) -> tuple[str, ...]:
    """Decode every ``_fn`` filename in an APKPure payload into its version."""
    import base64

    found: list[str] = []
    for match in _APKPURE_FILENAME.finditer(body):
        raw = match.group(1)
        try:
            filename = base64.b64decode(raw + b"=" * (-len(raw) % 4)).decode("ascii")
        except (ValueError, UnicodeDecodeError):
            continue
        version = _APKPURE_VERSION.search(filename)
        if version:
            found.append(version.group(1))
    return tuple(found)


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


_PLAY_LOCALES = ("hl=en&gl=US", "hl=en_IN&gl=IN")
_PLAY_QUOTED = re.compile(r'"(\d{1,4}(?:\.\d{1,4}){2,4})"')

#: APKPure signs every download URL with a ``_fn`` parameter holding the
#: base64 of the real filename, e.g. ``YouTube_v21.49.127_apkpure.com.xapk``.
#: That filename is the vendor's own name for the release: it is exact, it
#: carries the full version, and it is present for every package the service
#: hosts. Scanning the protobuf for "anything that looks like a version" is
#: what produced 999.99, because review counts and prices look the same.
_APKPURE_FILENAME = re.compile(rb"_fn=([A-Za-z0-9+/=]+)")
_APKPURE_VERSION = re.compile(r"_v(\d{1,5}(?:\.\d{1,10}){1,4})(?=[\s_\-])")


def versions_from_play_html(text: str) -> tuple[str, ...]:
    """Every quoted version-with-three-or-more-segments in a Play details page.

    Split out from the network call so the extraction rule can be tested
    against a captured page without a live request.
    """
    return tuple(
        candidate
        for candidate in (m.group(1) for m in _PLAY_QUOTED.finditer(text))
        if _plausible(candidate)
    )


def resolve_playstore(package: str, timeout: int = 30) -> SourceProbe:
    """Best effort against the Play details page.

    The page is client-rendered, so the old ``[[["version"]]]`` shape is gone.
    What remains is the version *quoted* in the embedded data blob, alongside
    the app's version history. Two details cost real apps their resolution:

    * ``hl=en_IN&gl=IN`` returns **404** for some packages while
      ``hl=en&gl=US`` returns the page, so the locale is now tried in order;
    * ratings ("4.7") and the minimum Android version ("7.0") are quoted too,
      so only strings with three or more segments count.

    The highest such string is returned. It is an upper bound on what is
    published, and the other sources corroborate it.
    """
    name = "playstore_html"
    url = ""
    status = None
    body = b""
    for locale in _PLAY_LOCALES:
        url = f"https://play.google.com/store/apps/details?id={package}&{locale}"
        try:
            status, body = _fetch(url, {"Accept-Language": "en-US,en;q=0.9"}, timeout)
        except ConnectionError as exc:
            return SourceProbe(name=name, url=url, status=None, error=str(exc))
        if status == 200 and body:
            break

    if status != 200 or not body:
        return SourceProbe(name=name, url=url, status=status, error="empty or non-200 response")

    text = body.decode("utf-8", "replace")
    found = versions_from_play_html(text)
    if not found:
        return SourceProbe(
            name=name,
            url=url,
            status=status,
            error="page carried no quoted version (client-rendered)",
        )
    return SourceProbe(name=name, url=url, status=status, version=v.max_version(found))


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
