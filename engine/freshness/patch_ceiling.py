"""Where the "patchable up to" number comes from.

The ceiling is not a policy choice, it is a fact about the patch bundle. It is
read by asking the patcher itself:

    java -jar morphe-cli.jar list-versions -f <package> --patches <bundle.mpp>

``list-versions`` prints a "Most common compatible versions" list which can be
shorter than the truth, so ``list-patches --with-packages --with-versions`` is
parsed too and the two are merged. Whatever the merge yields, the bundle's tag
and sha256 are recorded with it: a ceiling without the identity of the bundle
that produced it is a number with no provenance.

Channels matter. ``MorpheApp/morphe-patches`` publishes a stable release and a
stream of ``-dev`` prereleases; the stable channel is what upstream tracked.
Both are read by default and the higher ceiling wins, because a dev bundle that
patches a newer app version is exactly the thing worth knowing.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import version as v
from .model import Bundle, Ceiling

__all__ = [
    "DEFAULT_BUNDLE_REPO",
    "list_releases",
    "download_bundle",
    "run_list_versions",
    "run_list_patches",
    "ceiling_from_outputs",
    "resolve_ceiling",
    "find_cli",
    "find_java",
]

DEFAULT_BUNDLE_REPO = "MorpheApp/morphe-patches"

_VERSION_LINE = re.compile(r"^\s*(\d{1,3}\.\d{1,3}\.\d{1,5})\s*(?:\(|$)")
_ANY_VERSION = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,5})\b")


def _gh_token() -> str | None:
    return os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")


def _api_get(url: str, timeout: int = 30) -> dict:
    import urllib.error
    import urllib.request

    headers = {"Accept": "application/vnd.github+json", "User-Agent": "alwayslatest"}
    token = _gh_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001 - body is best effort
            detail = ""
        raise RuntimeError(f"HTTP {exc.code} {exc.reason}: {detail}".strip()) from exc


def list_releases(repo: str = DEFAULT_BUNDLE_REPO, limit: int = 20) -> list[dict]:
    """Every release in the repository, prereleases included."""
    return _api_get(f"https://api.github.com/repos/{repo}/releases?per_page={limit}")


def download_bundle(url: str, destination: Path, timeout: int = 120) -> tuple[Path, str]:
    """Download a bundle and return (path, sha256)."""
    import urllib.request

    destination.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "alwayslatest"}
    token = _gh_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    digest = hashlib.sha256()
    with urllib.request.urlopen(request, timeout=timeout) as response, destination.open("wb") as handle:
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
            handle.write(chunk)
    return destination, digest.hexdigest()


def find_cli(root: Path | None = None) -> Path | None:
    """Locate the patcher jar.

    The release asset is named ``morphe-desktop-<version>-all.jar``, so anything
    that hardcodes ``morphe-cli.jar`` works on exactly one machine. The
    canonical name wins when present; otherwise the newest ``*all.jar`` in
    ``tools/`` is used.
    """
    root = root or Path(__file__).resolve().parent.parent.parent
    tools = root / "tools"
    canonical = tools / "morphe-cli.jar"
    if canonical.exists():
        return canonical
    if tools.is_dir():
        candidates = sorted(tools.glob("*all.jar"), key=lambda p: p.stat().st_mtime, reverse=True)
        if candidates:
            return candidates[0]
    return None


def find_java() -> str | None:
    """Locate a Java 21+ runtime.

    Morphe CLI is compiled to class file version 65, so Java 17 cannot load it.
    ``ALWAYSLATEST_JAVA`` wins, then ``JAVA_HOME``, then PATH, then any JDK the
    Android Studio installation happens to ship.
    """
    candidates: list[str] = []
    if os.environ.get("ALWAYSLATEST_JAVA"):
        candidates.append(os.environ["ALWAYSLATEST_JAVA"])
    if os.environ.get("JAVA_HOME"):
        candidates.append(str(Path(os.environ["JAVA_HOME"]) / "bin" / "java.exe"))
        candidates.append(str(Path(os.environ["JAVA_HOME"]) / "bin" / "java"))
    found = shutil.which("java")
    if found:
        candidates.append(found)
    candidates.extend(
        [
            r"C:\Program Files\Android\Android Studio\jbr\bin\java.exe",
            "/usr/lib/jvm/temurin-21-jdk-amd64/bin/java",
        ]
    )

    for candidate in candidates:
        if not candidate or not Path(candidate).exists():
            continue
        try:
            result = subprocess.run(
                [candidate, "-version"],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        combined = (result.stderr or "") + (result.stdout or "")
        major = _java_major(combined)
        if major is not None and major >= 21:
            return candidate
    return None


def _java_major(output: str) -> int | None:
    match = re.search(r'version "(\d+)(?:\.(\d+))?', output)
    if not match:
        return None
    first = int(match.group(1))
    if first == 1 and match.group(2):
        return int(match.group(2))
    return first


def run_list_versions(
    java: str,
    cli: Path,
    bundle: Path,
    package: str,
    timeout: int = 300,
) -> tuple[str, int]:
    command = [
        java,
        "-jar",
        str(cli),
        "list-versions",
        "-f",
        package,
        "--patches",
        str(bundle),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, errors="replace")
    return (result.stdout or "") + (result.stderr or ""), result.returncode


def run_list_patches(
    java: str,
    cli: Path,
    bundle: Path,
    package: str,
    timeout: int = 300,
) -> tuple[str, int]:
    command = [
        java,
        "-jar",
        str(cli),
        "list-patches",
        "--with-packages",
        "--with-versions",
        "-f",
        package,
        "--patches",
        str(bundle),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, errors="replace")
    return (result.stdout or "") + (result.stderr or ""), result.returncode


def ceiling_from_outputs(list_versions_output: str, list_patches_output: str = "") -> tuple[str, ...]:
    """Merge both CLI outputs into one newest-first version tuple."""
    versions: set[str] = set()
    for line in list_versions_output.splitlines():
        match = _VERSION_LINE.match(line)
        if match:
            versions.add(match.group(1))
    for match in _ANY_VERSION.finditer(list_patches_output):
        candidate = match.group(1)
        if 1 <= int(candidate.split(".")[0]) <= 60:
            versions.add(candidate)
    return tuple(sorted(versions, key=v.parse, reverse=True))


def resolve_ceiling(
    package: str,
    *,
    repo: str = DEFAULT_BUNDLE_REPO,
    cli: Path | None = None,
    java: str | None = None,
    channels: tuple[str, ...] = ("dev", "stable"),
    cache_dir: Path | None = None,
) -> Ceiling:
    """Read every requested channel and return the highest ceiling found.

    ``channels`` defaults to dev *and* stable, newest bundle per channel. The
    higher ceiling wins; ties go to the stable channel because a stable bundle
    is the one a reader can reproduce.
    """
    java = java or find_java()
    if java is None:
        return Ceiling(bundle=None, error="no Java 21+ runtime found")
    if cli is None or not Path(cli).exists():
        return Ceiling(bundle=None, error="morphe-cli jar not found")

    cache_dir = cache_dir or Path(tempfile.gettempdir()) / "alwayslatest" / "bundles"
    cache_dir.mkdir(parents=True, exist_ok=True)

    try:
        releases = list_releases(repo)
    except Exception as exc:  # network or auth failure
        return Ceiling(bundle=None, error=f"bundle source {repo} unreadable: {exc}")

    wanted: list[dict] = []
    for channel in channels:
        if channel == "stable":
            picked = next((r for r in releases if not r.get("prerelease") and not r.get("draft")), None)
        elif channel == "dev":
            picked = next((r for r in releases if r.get("prerelease") and not r.get("draft")), None)
        else:
            picked = next((r for r in releases if r.get("tag_name") == channel), None)
        if picked and picked not in wanted:
            wanted.append(picked)

    if not wanted:
        return Ceiling(bundle=None, error=f"no releases matched channels {channels}")

    best: Ceiling | None = None
    errors: list[str] = []
    for release in wanted:
        tag = release.get("tag_name") or "unknown"
        channel = "dev" if release.get("prerelease") else "stable"
        asset = next(
            (a for a in release.get("assets", []) if a.get("name", "").endswith(".mpp")),
            None,
        )
        if not asset:
            errors.append(f"{tag}: no .mpp asset")
            continue
        path = cache_dir / asset["name"]
        try:
            if not path.exists() or path.stat().st_size != asset.get("size", -1):
                path, sha = download_bundle(asset["browser_download_url"], path)
            else:
                sha = hashlib.sha256(path.read_bytes()).hexdigest()
        except Exception as exc:
            errors.append(f"{tag}: download failed: {exc}")
            continue

        bundle = Bundle(
            source=repo,
            channel=channel,
            tag=tag,
            url=asset["browser_download_url"],
            sha256=sha,
            path=str(path),
        )

        try:
            versions_output, _ = run_list_versions(java, Path(cli), path, package)
            patches_output, _ = run_list_patches(java, Path(cli), path, package)
        except subprocess.SubprocessError as exc:
            errors.append(f"{tag}: CLI failed: {exc}")
            continue

        merged = ceiling_from_outputs(versions_output, patches_output)
        if not merged:
            errors.append(f"{tag}: CLI returned no versions")
            continue

        ceiling = Ceiling(
            bundle=bundle,
            versions=merged,
            raw_excerpt=versions_output[-1500:],
        )
        if best is None or v.gt(ceiling.max_version, best.max_version):
            best = ceiling
        elif v.eq(ceiling.max_version, best.max_version) and ceiling.bundle.channel == "stable":
            best = ceiling

    if best is None:
        return Ceiling(bundle=None, error="; ".join(errors) or "no usable bundle")
    if errors:
        best = Ceiling(
            bundle=best.bundle,
            versions=best.versions,
            raw_excerpt=best.raw_excerpt + "\n[channel errors] " + "; ".join(errors),
        )
    return best
