import base64
import re
import logging
import time
import requests as std_requests

from src import session, utils
from bs4 import BeautifulSoup
from urllib.parse import quote, urljoin

# Standard browser headers for web scraping (apkpure.net — no Cloudflare)
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                  'AppleWebKit/537.36 (KHTML, like Gecko) '
                  'Chrome/124.0.0.0 Safari/537.36',
    'Accept-Language': 'en-US,en;q=0.9',
    'Referer': 'https://apkpure.net/',
}

# Headers for the unofficial APKPure mobile app API (api.pureapk.com).
# This API is reverse-engineered from the APKPure Android app.
# It returns version_code per version, which is critical for resolving
# historical versionCodes without relying on Exodus Privacy.
_MOBILE_API_HEADERS = {
    'User-Agent': 'APKPure/3.20.2 (Linux; U; Android 11; en_US)',
    'x-sv': '7',           # security version — tied to APKPure app release
    'x-abis': 'arm64-v8a,armeabi-v7a,armeabi',
    'x-gp': '1',
    'Accept': 'application/json',
}

_MOBILE_API_BASE = "https://api.pureapk.com/m/v3/cms"
_CDN_BASE = "https://d.apkpure.net/b/APK"

BASE = "https://apkpure.net"
_SLEEP = 1.2

# Headers that make api.pureapk.com answer with the full release list. This is
# the APKPure app's own client; the endpoint has no Cloudflare in front of it.
_SIGNED_HEADERS = {
    "User-Agent": "APKPure/3.20.14 (Aegon)",
    "x-cv": "3172506",
    "x-sv": "30",
    "x-abis": "arm64-v8a,armeabi-v7a,armeabi",
    "x-gp": "1",
    "Accept-Encoding": "gzip",
}

_SIGNED_URL_RE = re.compile(rb"https://download\.pureapk\.com/[^\x00-\x20\"'<>]+")
_SIGNED_FN_RE = re.compile(rb"_fn=([A-Za-z0-9+/=]+)")
_FILENAME_VERSION = re.compile(r"_v(\d{1,5}(?:\.\d{1,10}){1,4})", re.IGNORECASE)

#: ABI words as they appear inside APKPure filenames.
_ARCH_WORDS = {
    "arm64-v8a": ("arm64", "arm64-v8a"),
    "armeabi-v7a": ("armeabi", "armeabi-v7a", "armv7"),
    "x86_64": ("x86_64", "x64"),
    "x86": ("x86",),
}


def _signed_entries(package: str) -> list[dict]:
    """Every release APKPure will serve, as ``{version, filename, url}``.

    The mobile API answers with a protobuf, but it embeds the signed download
    URL for each release and the URL carries ``_fn`` — the base64 of the real
    filename, e.g. ``Discord_v357.17 - Stable_apkpure.com.xapk``. That is the
    vendor's own name for the release, so it identifies both the version and
    the container without needing a versionCode.
    """
    url = f"{_MOBILE_API_BASE}/app_version?hl=en-US&package_name={package}"
    resp = std_requests.get(url, headers=_SIGNED_HEADERS, timeout=40)
    if resp.status_code != 200 or not resp.content:
        logging.debug(f"APKPure signed list: status {resp.status_code} for {package}")
        return []

    found: dict[str, dict] = {}
    for raw_url in _SIGNED_URL_RE.findall(resp.content):
        encoded = _SIGNED_FN_RE.search(raw_url)
        if not encoded:
            continue
        try:
            filename = base64.b64decode(
                encoded.group(1) + b"=" * (-len(encoded.group(1)) % 4)
            ).decode("utf-8", "replace")
        except Exception:
            continue
        match = _FILENAME_VERSION.search(filename)
        if not match:
            continue
        version = match.group(1)
        # One URL per (version, container); keep the first, which is the
        # canonical XAPK/APK the vendor lists above the mirrors.
        key = f"{version}|{filename}"
        if key not in found:
            found[key] = {
                "version": version,
                "filename": filename,
                "url": raw_url.decode("ascii", "replace"),
            }

    entries = sorted(
        found.values(), key=lambda e: _normalize(e["version"]), reverse=True
    )
    logging.info(f"APKPure signed list: {len(entries)} releases for {package}")
    return entries


def signed_download_url(
    package: str, version: str | None = None, arch: str | None = None
) -> tuple[str, str] | None:
    """Return ``(url, version)`` for an exact release APKPure will serve.

    ``version`` is matched against the release the vendor names in the
    filename, so a build cannot silently receive a different version. Without
    a version the newest release is returned, which is what the "latest" retry
    in the build path wants.
    """
    entries = _signed_entries(package)
    if not entries:
        return None

    if version:
        pool = [
            entry
            for entry in entries
            if entry["version"] == version
            or entry["version"].startswith(version + ".")
            or entry["version"].startswith(version + "-")
        ]
        if not pool:
            logging.info(
                f"APKPure signed list: {package} has no release named {version} "
                f"(newest is {entries[0]['version']})"
            )
            return None
    else:
        pool = entries

    def rank(entry: dict) -> tuple:
        name = entry["filename"].lower()
        abi = 0
        if arch and arch != "universal":
            abi = 0 if any(word in name for word in _ARCH_WORDS.get(arch, ())) else 1
        if name.endswith(".apk"):
            container = 0
        elif name.endswith(".xapk"):
            container = 1
        else:
            container = 2
        return (abi, container)

    best = sorted(pool, key=rank)[0]
    logging.info(
        f"APKPure signed list: {package} {best['version']} -> {best['filename'][:70]}"
    )
    return best["url"], best["version"]


def _get(url: str, **kwargs):
    time.sleep(_SLEEP)
    kwargs.setdefault("headers", HEADERS)
    kwargs.setdefault("timeout", 20)
    return session.get(url, **kwargs)


def _slug_candidates(config: dict) -> list[str]:
    """Return candidate APKPure URL slugs to try, most-specific first."""
    name = config.get("name", "")
    package = config.get("package", "")
    parts = package.split(".")
    candidates = [name]
    if len(parts) >= 3:
        # e.g. com.instagram.android -> instagram, editor
        candidates.append(f"{parts[1]}-{parts[-1]}")
        candidates.append(parts[-1])
        candidates.append(parts[1])
    candidates.append(package.replace(".", "-"))
    # Deduplicate preserving order
    seen = set()
    result = []
    for c in candidates:
        if c and c not in seen:
            seen.add(c)
            result.append(c)
    return result


def _discover_slug(package: str) -> str | None:
    """Search APKPure by package name to find the correct app slug.
    This is the most reliable way since the package name is unique."""
    try:
        search_url = f"{BASE}/search?q={quote(package)}"
        logging.info(f"APKPure: searching for package {package}")
        resp = _get(search_url)
        if resp.status_code != 200:
            return None
        soup = BeautifulSoup(resp.content, "html.parser")
        # APKPure search results: links like /instagram/com.instagram.android
        for a in soup.find_all("a", href=True):
            href = a["href"].strip("/")
            # Pattern: {slug}/{package}
            if href.endswith(f"/{package}") or href.endswith(f"/{package}/"):
                slug = href.split("/")[0]
                if slug:
                    logging.info(f"APKPure: discovered slug '{slug}' for {package}")
                    return slug
    except Exception as e:
        logging.debug(f"APKPure slug discovery failed: {e}")
    return None


# ──────────────────────────────────────────────────────────────────────────────
# APKPure Mobile API helpers
# ──────────────────────────────────────────────────────────────────────────────

def get_version_code_from_api(package: str, version_name: str) -> int | None:
    """Query the unofficial APKPure mobile API for the versionCode of a specific version.

    The API at api.pureapk.com is reverse-engineered from the APKPure Android app.
    It returns version_code per version and has no Cloudflare protection.

    This is the primary replacement for Exodus Privacy versionCode resolution.

    Args:
        package:      Android package name (e.g. "com.google.android.youtube")
        version_name: Human-readable version string (e.g. "19.16.39")

    Returns:
        The integer versionCode, or None if the version wasn't found / API unavailable.
    """
    try:
        url = f"{_MOBILE_API_BASE}/app_version?pkg={package}"
        logging.info(f"APKPure API: resolving versionCode for {package} {version_name}")
        resp = std_requests.get(url, headers=_MOBILE_API_HEADERS, timeout=20)
        if resp.status_code != 200:
            logging.debug(f"APKPure API: status {resp.status_code} for {package}")
            return None

        data = resp.json()
        # Response structure: {"data": {"list": [{"version_name": "...", "version_code": "..."}]}}
        version_list = (
            data.get("data", {}).get("list")
            or data.get("list")
            or (data if isinstance(data, list) else [])
        )
        if not version_list:
            logging.debug(f"APKPure API: empty version list for {package}")
            return None

        # Collect all matching entries (same version name may have multiple ABIs)
        codes = []
        for entry in version_list:
            vn = entry.get("version_name") or entry.get("version", "")
            vc = entry.get("version_code") or entry.get("versionCode")
            if not vc:
                continue
            # Exact match or prefix match (e.g. "19.16.39" matches "19.16.39-arm64")
            if vn == version_name or vn.startswith(version_name + ".") or vn.startswith(version_name + "-"):
                try:
                    codes.append(int(vc))
                except (ValueError, TypeError):
                    pass

        if codes:
            resolved = max(codes)  # Prefer the highest code (most specific ABI variant)
            logging.info(f"APKPure API: resolved {package} {version_name} → versionCode {resolved}")
            return resolved

        logging.debug(f"APKPure API: version '{version_name}' not found in list for {package}")
    except Exception as e:
        logging.debug(f"APKPure API: error resolving versionCode for {package}: {e}")
    return None


def _cdn_download_url(package: str, version_name: str | None = None) -> str | None:
    """Build a direct APKPure CDN download URL.

    APKPure's CDN at d.apkpure.net serves APKs directly without HTML scraping.
    This is faster and more reliable than following the web scraper flow.

    Preferred: resolve versionCode via mobile API → ?versioncode={vc}.
    Fallback (spec): https://d.apkpure.net/b/APK/{package}?version={version}
    Latest:          https://d.apkpure.net/b/APK/{package}?version=latest

    URLs are returned optimistically — the downloader verifies bytes on GET.
    A best-effort HEAD is attempted to resolve redirects, but HEAD failure
    does not discard the URL (HEAD is often blocked while GET works).

    Args:
        package:      Android package name
        version_name: Specific version to download; None/empty = latest

    Returns:
        The direct CDN URL, or None only when no URL could be constructed.
    """
    try:
        if version_name:
            vc = get_version_code_from_api(package, version_name)
            if vc:
                url = f"{_CDN_BASE}/{package}?versioncode={vc}"
                logging.info(f"APKPure CDN: direct download URL for {package} {version_name} (vc={vc}): {url}")
                return url
            # Spec fallback: version query param (no slug discovery needed)
            url = f"{_CDN_BASE}/{package}?version={quote(version_name)}"
        else:
            url = f"{_CDN_BASE}/{package}?version=latest"

        try:
            resp = std_requests.head(url, headers={**_MOBILE_API_HEADERS, 'User-Agent': 'Mozilla/5.0'},
                                     allow_redirects=True, timeout=10)
            if resp.status_code in (403, 404, 410):
                logging.info(f"APKPure CDN: {resp.status_code} for {package} {version_name or 'latest'} — falling back to HTML scrape")
                return None
            if resp.status_code == 200 and resp.url:
                logging.info(f"APKPure CDN: resolved {package} → {str(resp.url)[:120]}")
                return str(resp.url)
        except Exception as e:
            logging.debug(f"APKPure CDN: HEAD probe failed for {package} (using direct URL): {e}")
        logging.info(f"APKPure CDN: direct download URL for {package} {version_name or 'latest'}: {url}")
        return url
    except Exception as e:
        logging.debug(f"APKPure CDN: direct URL failed for {package}: {e}")
    return None

def _try_get_version_list(slug: str, package: str) -> list[dict] | None:
    """Fetch the version list page for a given (slug, package) combo.
    Returns a list of {version, download_url} dicts, or None on failure."""
    url = f"{BASE}/{slug}/{package}/versions"
    try:
        resp = _get(url)
        if resp.status_code != 200:
            return None
        logging.info(f"APKPure: version list found at {resp.url}")
        soup = BeautifulSoup(resp.content, "html.parser")
        entries = []

        # APKPure version list: each version is in a <div class="ver-item"> or similar
        # The version number is in data-dt-version, href has the download path
        for item in soup.find_all(attrs={"data-dt-version": True}):
            ver = item.get("data-dt-version", "").strip()
            # Find closest anchor to get the version-specific URL
            a = item.find("a", href=True) or (item if item.name == "a" else None)
            if not a:
                # search parent
                parent = item.parent
                a = parent.find("a", href=True) if parent else None
            href = a["href"] if a else None
            if ver:
                entries.append({"version": ver, "href": href})

        # Fallback: look for links to /download/{version}
        if not entries:
            for a in soup.find_all("a", href=True):
                m = re.search(r"/download/([0-9][^/\"']+)", a["href"])
                if m:
                    entries.append({"version": m.group(1), "href": a["href"]})

        return entries if entries else None
    except Exception as e:
        logging.debug(f"APKPure version list fetch failed for {url}: {e}")
        return None


def _get_direct_download(slug: str, package: str, version: str) -> str | None:
    """Try the direct download URL pattern (APKPure's canonical structure)."""
    url = f"{BASE}/{slug}/{package}/download/{version}"
    try:
        resp = _get(url)
        if resp.status_code != 200:
            return None
        soup = BeautifulSoup(resp.content, "html.parser")

        # Try various known selectors for the actual file link
        for selector in [
            "a#download_link",
            "a.download-start-btn",
            "a[href*='apkpure-asset']",
            "a[href*='.apk']",
        ]:
            tag = soup.select_one(selector)
            if tag and tag.get("href"):
                href = tag["href"]
                candidate = urljoin(BASE, href)
                try:
                    return utils.validate_download_url(candidate)
                except ValueError as e:
                    logging.warning(f"APKPure: rejected disallowed direct download URL: {e}")
                    continue

    except Exception as e:
        logging.debug(f"APKPure direct download failed for {url}: {e}")
    return None


def _normalize(ver: str) -> tuple:
    """Normalize a version string to a comparable tuple of ints."""
    parts = re.split(r"[.\-]", ver)
    result = []
    for p in parts:
        m = re.match(r"(\d+)", p)
        result.append(int(m.group(1)) if m else 0)
    return tuple(result)


def get_latest_version(app_name: str, config: dict) -> str | None:
    package = config.get("package", "")

    # The mobile API payload already names every release, newest first, and it
    # is the same list `signed_download_url` serves from. Reading it here keeps
    # the "latest" retry off the apkpure.net search page, which on 2026-12-12
    # answered "could not determine latest version" for pinterest and spotify
    # while the API listed 14.25.0 and 9.2.8.2987 for both.
    signed = _signed_entries(package)
    if signed:
        logging.info(
            f"APKPure: latest version for {app_name} is {signed[0]['version']} (signed list)"
        )
        return signed[0]["version"]

    # Try candidates in order
    for slug in _slug_candidates(config):
        entries = _try_get_version_list(slug, package)
        if entries:
            # Return the lexicographically highest version
            try:
                best = max(entries, key=lambda e: _normalize(e["version"]))
                logging.info(f"APKPure: latest version for {app_name} is {best['version']}")
                return best["version"]
            except Exception:
                pass

    # Last resort: discover the slug via search
    discovered = _discover_slug(package)
    if discovered:
        entries = _try_get_version_list(discovered, package)
        if entries:
            try:
                best = max(entries, key=lambda e: _normalize(e["version"]))
                return best["version"]
            except Exception:
                pass

    logging.error(f"APKPure: could not determine latest version for {app_name}")
    return None


def get_download_link(version: str, app_name: str, config: dict) -> str | None:
    package = config.get("package", "")
    target_norm = _normalize(version)

    # ── Priority 0: the release's own signed URL from the APKPure payload ──
    # The vendor names each release in `_fn` and returns a URL that needs no
    # versionCode. The older versionCode path below calls the API with `pkg=`
    # and parses JSON, which the endpoint does not offer, so it always returned
    # None and every CDN attempt was a 403.
    signed = signed_download_url(package, version, config.get("arch"))
    if signed:
        url, matched = signed
        logging.info(f"APKPure: signed download for {app_name} {matched}")
        return url

    # ── Priority 1: Direct CDN via mobile API versionCode (fastest, most reliable) ──
    cdn_url = _cdn_download_url(package, version)
    if cdn_url:
        logging.info(f"APKPure: CDN direct download for {app_name} {version}")
        return cdn_url

    # ── Priority 2: HTML scraping cascade (slug-based) ──
    all_slugs = list(_slug_candidates(config))

    # Also search APKPure to discover the actual slug (package name is unique)
    discovered = _discover_slug(package)
    if discovered and discovered not in all_slugs:
        all_slugs.insert(0, discovered)  # try discovered first

    for slug in all_slugs:
        # 1. Try the direct download URL (fastest path)
        dl = _get_direct_download(slug, package, version)
        if dl:
            logging.info(f"APKPure: Direct download found for {app_name} {version}")
            return dl

        # 2. Scan the version list for prefix match or closest version
        entries = _try_get_version_list(slug, package)
        if not entries:
            continue

        best_match = None
        closest_entry = None
        closest_diff = None

        for entry in entries:
            ev = entry.get("version", "")
            # Prefix match: "2.371.0" matches "2.371.0", "2.371.0.1", "2.371.0-android"
            is_match = (
                ev == version
                or ev.startswith(version + ".")
                or ev.startswith(version + "-")
            )
            if is_match:
                best_match = entry
                break

            # Track closest for fallback
            try:
                ev_norm = _normalize(ev)
                diff = sum(abs(a - b) * (1000 ** i)
                           for i, (a, b) in enumerate(zip(reversed(ev_norm), reversed(target_norm))))
                if closest_diff is None or diff < closest_diff:
                    closest_diff = diff
                    closest_entry = entry
            except Exception:
                pass

        chosen = best_match
        if not chosen and not version:
            chosen = closest_entry

        if chosen:
            chosen_ver = chosen.get("version", "?")
            if not best_match:
                logging.warning(
                    f"APKPure: exact version {version} not found; "
                    f"using closest '{chosen_ver}' for {app_name}"
                )
            # Try the href from the listing page if present
            href = chosen.get("href")
            if href:
                dl_url = urljoin(BASE, href)
                # Follow the version page to get the actual download link
                try:
                    dl_url = utils.validate_download_url(dl_url)
                    resp = _get(dl_url)
                    if resp.status_code == 200:
                        soup = BeautifulSoup(resp.content, "html.parser")
                        for selector in [
                            "a#download_link",
                            "a.download-start-btn",
                            "a[href*='apkpure-asset']",
                            "a[href*='.apk']",
                        ]:
                            tag = soup.select_one(selector)
                            if tag and tag.get("href"):
                                final = urljoin(BASE, tag["href"])
                                try:
                                    return utils.validate_download_url(final)
                                except ValueError as e:
                                    logging.warning(
                                        f"APKPure: rejected disallowed download URL: {e}"
                                    )
                                    continue
                except ValueError as e:
                    logging.warning(f"APKPure: rejected disallowed version href: {e}")
                except Exception as e:
                    logging.debug(f"APKPure: failed to follow version href: {e}")

            # Last resort: construct direct download URL with chosen version
            dl = _get_direct_download(slug, package, chosen_ver)
            if dl:
                return dl

    logging.error(f"APKPure: no download link found for {app_name} {version}")
    return None
