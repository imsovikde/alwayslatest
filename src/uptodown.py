import logging
import re
from src import session, utils
from bs4 import BeautifulSoup

SUPPORTS_ARCH = False
MAX_VERSION_PAGES = 10


def _configured_slug(config: dict) -> str | None:
    """Extract the Uptodown subdomain slug from config['url'], if configured."""
    url = config.get('url', '')
    if url:
        m = re.search(r"https?://([^.]+)\.en\.uptodown\.com", url)
        if m:
            return m.group(1)
    return None

def get_latest_version(app_name: str, config: dict) -> str:
    # Generate all possible Uptodown names
    possible_names = generate_possible_uptodown_names(config)
    
    logging.info(f"Trying {len(possible_names)} possible Uptodown names for {app_name}")
    
    for uptodown_name in possible_names:
        url = f"https://{uptodown_name}.en.uptodown.com/android/versions"
        try:
            response = session.get(url)
            if response.status_code == 200:
                logging.info(f"Found: {response.url}")
                soup = BeautifulSoup(response.content, "html.parser")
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
        version_page = session_obj.get(version_url)
        version_page.raise_for_status()
        soup = BeautifulSoup(version_page.content, "html.parser")

        button = soup.find('button', id='detail-download-button')
        if not button:
            return None

        onclick = button.get('onclick', '')
        if onclick and "download-link-deeplink" in onclick:
            version_url += '-x'
            version_page = session_obj.get(version_url)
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
    configured_slug = _configured_slug(config)

    logging.info(f"Searching {len(possible_names)} possible Uptodown names for {app_name} v{version}")

    for uptodown_name in possible_names:
        base_url = f"https://{uptodown_name}.en.uptodown.com/android"
        try:
            response = session.get(f"{base_url}/versions")
            if response.status_code != 200:
                continue

            soup = BeautifulSoup(response.content, "html.parser")
            app_name_h1 = soup.find('h1', id='detail-app-name')
            if not app_name_h1 or 'data-code' not in app_name_h1.attrs:
                continue
            data_code = app_name_h1['data-code']

            target_norm = utils.normalize_version(version)

            page = 1
            while page <= MAX_VERSION_PAGES:
                response = session.get(f"{base_url}/apps/{data_code}/versions/{page}")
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

            # Authoritative configured URL returned a valid app page without the target version.
            if configured_slug and uptodown_name == configured_slug:
                break

        except Exception as e:
            logging.debug(f"Pattern {uptodown_name} failed: {str(e)[:50]}...")
            continue

    logging.error(f"Version {version} not found for {app_name}")
    return None

def generate_possible_uptodown_names(config: dict) -> list:
    """Generate all possible Uptodown URL patterns from config data in priority order."""
    app_name = config.get('name', '')
    package = config.get('package', '')
    configured_slug = _configured_slug(config)

    candidates = []

    # 0. If URL is given in config, place the configured subdomain slug first
    if configured_slug:
        candidates.append(configured_slug)

    # 1. Exact app_name and basic variations
    if app_name:
        candidates.append(app_name)
        candidates.append(app_name.replace('-', ''))
        candidates.append(app_name.replace('-plus', 'plus'))
        candidates.append(app_name.replace('-', '_'))

    # 2. Package name variations
    if package:
        package_dash = package.replace('.', '-')
        candidates.append(package_dash)

        # Common TLD patterns (com-, org-, net-)
        if package.startswith('com.'):
            candidates.append(package_dash)
            candidates.append(package_dash.replace('com-', ''))

            # com-package variations
            parts = package.split('.')
            if len(parts) >= 2:
                # com-appname
                candidates.append(f"com-{parts[1]}")
                # com-appname-lastpart
                candidates.append(f"com-{parts[1]}-{parts[-1]}")
                # appname only
                candidates.append(parts[1])
                candidates.append(parts[-1])

                # For multi-part packages like com.disney.disneyplus
                if len(parts) >= 3:
                    candidates.append(f"com-{parts[1]}{parts[2]}")
                    candidates.append(f"com-{parts[1]}{parts[2]}-mea")
                    candidates.append(f"com-{'-'.join(parts[1:])}")

    # 3. Common suffixes (these cover 99% of cases)
    suffixes = ['', '-android', '-mobile', '-mea', '-plus', '-pro', '-lite', '-hd', '-apk']
    for suffix in suffixes:
        if app_name:
            candidates.append(app_name + suffix)
        if package:
            candidates.append(package_dash + suffix)

    # 4. Company/app combinations
    if package:
        parts = package.split('.')
        if len(parts) >= 2:
            company = parts[1]
            app_basename = parts[-1]
            candidates.append(f"{company}-{app_basename}")
            if app_name:
                candidates.append(f"{company}-{app_name}")

            # For apps like Adobe
            if 'adobe' in package.lower():
                candidates.append(f"adobe-{app_basename}")
                candidates.append(f"adobe-{app_basename}-mobile")

    # 5. Remove common words and try variations
    if app_name:
        clean_name = app_name
        for word in ['plus', 'pro', 'lite', 'free', 'paid', 'mod']:
            if word in clean_name:
                clean = clean_name.replace(f'-{word}', '').replace(word, '')
                candidates.append(clean)
                candidates.append(f"{clean}-{word}")

    # 6. Lowercase variants (appended after original-case candidates)
    candidates.extend(name.lower() for name in list(candidates))

    # Clean up: remove None/empty, deduplicate while preserving priority order
    return list(dict.fromkeys(name for name in candidates if name and len(name) > 1))
