import logging
import re
from bs4 import BeautifulSoup
from engine.http_retry import retry_http
from src import session, utils

_GENERIC_SLUGS = frozenset({
    "android",
    "google",
    "widgets",
    "widget",
    "app",
    "apps",
    "mobile",
    "com",
    "org",
    "net",
    "web",
    "client",
    "gp",
    "free",
    "paid",
    "mod",
    "apk",
    "hd",
    "pro",
    "lite",
    "plus",
})


def _get(url: str, session_obj=None):
    client = session if session_obj is None else session_obj
    return retry_http(lambda: client.get(url))


def _extract_explicit_package(soup: BeautifulSoup) -> str | None:
    """Return an explicitly declared Android package name from Uptodown HTML, if present."""
    for attr in ("data-package", "data-pkg"):
        tag = soup.find(attrs={attr: True})
        if tag:
            val = str(tag.get(attr, "")).strip()
            if val:
                return val

    meta = soup.find("meta", attrs={"name": re.compile(r"^package$", re.I)})
    if meta and meta.get("content"):
        val = str(meta["content"]).strip()
        if val:
            return val

    for label in soup.find_all(["td", "th", "dt"]):
        text = label.get_text(" ", strip=True).lower()
        if text in ("package name", "package"):
            sibling = label.find_next_sibling(["td", "dd"])
            if sibling:
                val = sibling.get_text(" ", strip=True)
                if val:
                    return val

    return None


def _verify_package_in_html(soup: BeautifulSoup, html_text: str, expected_package: str) -> bool:
    """Verify that the fetched Uptodown HTML belongs to ``expected_package``."""
    expected = (expected_package or "").strip()
    if not expected:
        return True

    explicit = _extract_explicit_package(soup)
    if explicit is not None:
        return explicit == expected

    pattern = rf"(?<![A-Za-z0-9._-]){re.escape(expected)}(?![A-Za-z0-9._-])"
    return bool(re.search(pattern, html_text))


def get_latest_version(app_name: str, config: dict) -> str:
    # Generate all possible Uptodown names
    possible_names = generate_possible_uptodown_names(config)
    expected_package = config.get("package", "")

    logging.info(f"Trying {len(possible_names)} possible Uptodown names for {app_name}")

    for uptodown_name in possible_names:
        url = f"https://{uptodown_name}.en.uptodown.com/android/versions"
        try:
            response = _get(url)
            if response.status_code == 200:
                logging.info(f"Found: {response.url}")
                html_text = response.content.decode("utf-8", "replace")
                soup = BeautifulSoup(response.content, "html.parser")
                if not _verify_package_in_html(soup, html_text, expected_package):
                    logging.warning(
                        f"Uptodown page {url} package metadata does not match {expected_package}; skipping"
                    )
                    continue
                version_spans = soup.select('#versions-items-list .version')
                versions = [span.text for span in version_spans]

                if versions:
                    # Compare as versions, not as strings. `max()` on the raw
                    # text picks "6.38.9" over "6.38.12" because "9" > "1", so
                    # Uptodown was reporting 6.38.9 for an app whose page says
                    # 6.38.12.
                    highest_version = max(versions, key=utils.normalize_version)
                    logging.info(f"Found version {highest_version} for {app_name}")
                    return highest_version
            elif response.status_code == 404:
                logging.debug(f"Not found: {url}")
                continue
            else:
                response.raise_for_status()
        except Exception as e:
            logging.debug(f"Failed for {url}: {str(e)[:50]}...")
            continue

    logging.warning(f"Could not find Uptodown page for {app_name}")
    return None

def _fetch_version_url(base_url: str, data_code: str, entry: dict, session_obj) -> str | None:
    """Fetch the actual download URL for a given version entry from Uptodown."""
    try:
        version_url_parts = entry["versionURL"]
        version_url = f"{version_url_parts['url']}/{version_url_parts['extraURL']}/{version_url_parts['versionID']}"
        version_page = _get(version_url, session_obj)
        version_page.raise_for_status()
        soup = BeautifulSoup(version_page.content, "html.parser")

        button = soup.find('button', id='detail-download-button')
        if not button:
            return None

        onclick = button.get('onclick', '')
        if onclick and "download-link-deeplink" in onclick:
            version_url += '-x'
            version_page = _get(version_url, session_obj)
            version_page.raise_for_status()
            soup = BeautifulSoup(version_page.content, "html.parser")
            button = soup.find('button', id='detail-download-button')

        if button:
            if 'data-url' in button.attrs:
                return f"https://dw.uptodown.com/dwn/{button['data-url']}"
            if 'data-url-ext' in button.attrs:
                return button['data-url-ext']
    except Exception as e:
        logging.debug(f"Could not fetch version URL: {e}")
    return None


def get_download_link(version: str, app_name: str, config: dict) -> str:
    # Generate all possible Uptodown names
    possible_names = generate_possible_uptodown_names(config)
    expected_package = config.get("package", "")

    logging.info(f"Searching {len(possible_names)} possible Uptodown names for {app_name} v{version}")

    for uptodown_name in possible_names:
        base_url = f"https://{uptodown_name}.en.uptodown.com/android"
        try:
            response = _get(f"{base_url}/versions")
            if response.status_code != 200:
                continue

            html_text = response.content.decode("utf-8", "replace")
            soup = BeautifulSoup(response.content, "html.parser")
            if not _verify_package_in_html(soup, html_text, expected_package):
                logging.warning(
                    f"Uptodown page {base_url}/versions package metadata does not match {expected_package}; skipping"
                )
                continue
            app_name_h1 = soup.find('h1', id='detail-app-name')
            if not app_name_h1 or 'data-code' not in app_name_h1.attrs:
                continue
            data_code = app_name_h1['data-code']

            target_norm = utils.normalize_version(version)

            page = 1
            while True:
                response = _get(f"{base_url}/apps/{data_code}/versions/{page}")
                response.raise_for_status()
                version_data = response.json().get('data', [])

                if not version_data:
                    break

                for entry in version_data:
                    entry_ver = entry.get("version", "")

                    # --- Robust matching: exact OR prefix match ---
                    # Matches "2.371.0", "2.371.0-android", "2.371.0.1", etc.
                    is_match = (
                        entry_ver == version
                        or entry_ver.startswith(version + ".")
                        or entry_ver.startswith(version + "-")
                    )
                    if is_match:
                        logging.info(f"Uptodown matched version '{entry_ver}' for target '{version}'")
                        dl = _fetch_version_url(base_url, data_code, entry, session)
                        if dl:
                            return dl

                # Stop paginating once we've scrolled past the target version.
                if all(utils.normalize_version(entry.get("version", "0")) < target_norm
                       for entry in version_data):
                    break
                page += 1

        except Exception as e:
            logging.debug(f"Pattern {uptodown_name} failed: {str(e)[:50]}...")
            continue

    logging.error(f"Version {version} not found for {app_name}")
    return None

def generate_possible_uptodown_names(config: dict) -> list[str]:
    """Generate deterministic priority-ordered Uptodown URL slugs from config data."""
    app_name = (config.get("name") or "").strip().lower()
    package = (config.get("package") or "").strip().lower()
    url = (config.get("url") or "").strip()

    ordered: list[str] = []
    seen: set[str] = set()

    def add(candidate: str, *, allow_generic: bool = False) -> None:
        slug = (candidate or "").strip().lower()
        if not slug or len(slug) <= 1 or slug in seen:
            return
        if not allow_generic and slug in _GENERIC_SLUGS:
            return
        seen.add(slug)
        ordered.append(slug)

    # 0. Configured URL slug always has highest priority.
    if url:
        m = re.search(r"https?://([^.]+)\.en\.uptodown\.com", url, re.IGNORECASE)
        if m:
            add(m.group(1), allow_generic=True)

    # 1. Configured app name and direct separator variations.
    if app_name:
        add(app_name, allow_generic=True)
        add(app_name.replace("-", ""))
        add(app_name.replace("-", "_"))

    # 2. Specific package-derived slugs (excluding generic single-word tokens).
    package_dash = package.replace(".", "-") if package else ""
    if package:
        add(package_dash)
        for tld in ("com-", "org-", "net-"):
            if package_dash.startswith(tld):
                add(package_dash[len(tld):])

        parts = [p for p in package.split(".") if p]
        if len(parts) >= 2:
            company = parts[1]
            app_basename = parts[-1]
            if company not in _GENERIC_SLUGS:
                add(f"com-{company}")
            if company not in _GENERIC_SLUGS or app_basename not in _GENERIC_SLUGS:
                add(f"com-{company}-{app_basename}")
                add(f"{company}-{app_basename}")
            if len(parts) >= 3:
                add(f"com-{'-'.join(parts[1:])}")
                add(f"com-{parts[1]}{parts[2]}")
            add(company)
            add(app_basename)

    # 3. Safe non-variant suffixes only (never synthesize -lite/-plus/-pro/-hd).
    for suffix in ("-android", "-mobile"):
        if app_name and not app_name.endswith(suffix):
            add(app_name + suffix)
        if package_dash and not package_dash.endswith(suffix):
            add(package_dash + suffix)

    # 4. Company/app combinations.
    if package:
        parts = [p for p in package.split(".") if p]
        if len(parts) >= 2:
            company = parts[1]
            app_basename = parts[-1]
            if app_name and company not in _GENERIC_SLUGS and company not in app_name:
                add(f"{company}-{app_name}")
            if "adobe" in package:
                add(f"adobe-{app_basename}")
                add(f"adobe-{app_basename}-mobile")

    return ordered
