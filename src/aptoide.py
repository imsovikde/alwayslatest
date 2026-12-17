import base64
import logging
from typing import Dict, Optional
from engine.http_retry import retry_http
from src import session

BASE_URL = "https://ws75.aptoide.com/api/7/"


def _safe_get_json(url: str) -> Optional[dict]:
    """Fetch JSON from Aptoide, returning None (with a warning) on any failure
    instead of raising. This keeps the download chain resilient: a transient
    API hiccup or an unexpected response shape degrades to 'try next platform'
    rather than aborting the whole build."""
    try:
        res = retry_http(lambda: session.get(url))
        res.raise_for_status()
        return res.json()
    except Exception as e:
        logging.debug(f"Aptoide request failed ({url}): {e}")
        return None


def _matching_search_item(items: list, package: str) -> Optional[dict]:
    """Return the first Aptoide search item whose package matches ``package``."""
    for item in items:
        if isinstance(item, dict) and item.get("package") == package:
            return item
    return None


def get_latest_version(app_name: str, config: Dict) -> Optional[str]:
    package = config['package']
    arch = config.get('arch', 'universal')
    q = _get_q_param(arch)
    url = f"{BASE_URL}apps/search?query={package}&limit=1&trusted=true{q}"

    data = _safe_get_json(url) or {}
    items = (((data.get("datalist") or {}).get("list")) or [])
    item = _matching_search_item(items, package)
    if not item:
        logging.warning(f"No matching Aptoide result for {package}")
        return None
    try:
        return item["file"]["vername"]
    except (KeyError, IndexError, TypeError):
        logging.warning(f"Aptoide response missing version for {package}")
        return None


def get_download_link(version: str, app_name: str, config: Dict) -> Optional[str]:
    package = config['package']
    arch = config.get('arch', 'universal')
    q = _get_q_param(arch)

    if version.lower() == "latest":
        url = f"{BASE_URL}apps/search?query={package}&limit=1&trusted=true{q}"
        data = _safe_get_json(url) or {}
        items = (((data.get("datalist") or {}).get("list")) or [])
        item = _matching_search_item(items, package)
        if not item:
            logging.warning(f"No matching Aptoide result for {package}")
            return None
        try:
            return item["file"]["path"]
        except (KeyError, IndexError, TypeError):
            return None

    # Find vercode for specific version
    url_versions = f"{BASE_URL}listAppVersions?package_name={package}&limit=50{q}"
    data = _safe_get_json(url_versions) or {}
    items = (((data.get("datalist") or {}).get("list")) or [])
    vercode = None
    for app in items:
        try:
            if app.get("package") not in (None, package):
                continue
            if app["file"]["vername"] == version:
                vercode = app["file"]["vercode"]
                break
        except (KeyError, TypeError, AttributeError):
            continue
    if not vercode:
        logging.warning(f"Version {version} not found on Aptoide for {package}")
        return None

    # Get meta with download path
    url_meta = f"{BASE_URL}getAppMeta?package_name={package}&vercode={vercode}{q}"
    data = _safe_get_json(url_meta) or {}
    try:
        meta_data = data["data"]
        if meta_data.get("package") not in (None, package):
            logging.warning(f"Aptoide meta package mismatch for {package}: {meta_data.get('package')}")
            return None
        return meta_data["file"]["path"]
    except (KeyError, TypeError, AttributeError):
        logging.warning(f"Aptoide meta missing download path for {package}@{vercode}")
        return None


def _get_q_param(arch: str) -> str:
    cpu_map = {
        'arm64-v8a': 'arm64-v8a,armeabi-v7a,armeabi',
        'armeabi-v7a': 'armeabi-v7a,armeabi',
        'x86_64': 'x86_64,x86',
        'x86': 'x86',
    }
    cpu = cpu_map.get(arch, '')
    q_str = f"myCPU={cpu}&leanback=0" if cpu else "leanback=0"
    return f"&q={base64.b64encode(q_str.encode('utf-8')).decode('utf-8')}"
