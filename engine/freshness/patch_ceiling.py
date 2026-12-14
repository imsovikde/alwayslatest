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
from dataclasses import dataclass
from pathlib import Path

from . import version as v
from .model import Bundle, Ceiling

__all__ = [
    "DEFAULT_BUNDLE_REPO",
    "CeilingCache",
    "list_releases",
    "download_bundle",
    "run_list_versions",
    "run_list_patches",
    "parse_bundle_patches",
    "ceiling_from_outputs",
    "resolve_ceiling",
    "find_cli",
    "find_java",
]

DEFAULT_BUNDLE_REPO = "MorpheApp/morphe-patches"

#: A version component can be a build number: Google Maps ships
#: ``26.49.00.1032234246`` and Gboard ``18.8.3.1022711984``. The first
#: component is bounded at five digits so a bare versionCode
#: (``7078272282``) is not mistaken for a version; later components are
#: allowed ten, because that is where the build number lives.
#: A release can carry a variant suffix that is not part of the version:
#: ``18.8.3.1022711984-release-arm64-v8a`` (Gboard) and ``12.41.0-prod.01``
#: (piko-newx). Both were rejected outright by the old patterns, so a bundle
#: the CLI had read perfectly came back as "CLI returned no versions" and the
#: app was planned FAILED. The suffix is consumed and dropped: mirrors index
#: the numeric version, and that is the string a download must ask for.
_VERSION_SUFFIX = r"(?:-[A-Za-z0-9][\w.\-]*)?"
_VERSION_CORE = r"(\d{1,5}(?:\.\d{1,10}){1,4})"
_VERSION_LINE = re.compile(rf"^\s*{_VERSION_CORE}{_VERSION_SUFFIX}(?=\s|$|\(|\[)")
#: `list-patches --with-versions` prints each accepted version alone on an
#: indented line. Matching the whole line stops a version quoted inside a
#: description ("works with Reddit 2026.40.0 and newer") from counting.
_VERSION_ONLY = re.compile(rf"^\s+{_VERSION_CORE}{_VERSION_SUFFIX}\s*$")
_PACKAGE_NAME_RE = re.compile(r"^\s*Package name:\s*(\S+)\s*$")
_COMPAT_VERSIONS_RE = re.compile(r"^\s*Compatible versions:\s*$")


@dataclass(frozen=True)
class _BundleIndex:
    """Parsed output of an unfiltered ``list-patches --with-packages --with-versions`` run."""

    versions_by_package: dict[str, tuple[str, ...]]
    raw_excerpt: str
    error: str | None = None


class CeilingCache:
    """Run-scoped in-memory cache for :func:`resolve_ceiling`.

    Shared across apps within a single ``engine freshness`` invocation and never
    persisted across runs, so release listings, bundle digests, and parsed
    patch indices stay fresh while avoiding redundant network, disk, and JVM work.
    """

    def __init__(self, *, java: str | None = None, java_resolved: bool = False) -> None:
        self._java: str | None = java
        self._java_resolved: bool = java_resolved or (java is not None)
        self.releases: dict[str, list[dict]] = {}
        self.release_errors: dict[str, str] = {}
        self.sha256: dict[tuple[str, int, int], str] = {}
        self.bundle_indexes: dict[str, _BundleIndex] = {}

    @property
    def has_java(self) -> bool:
        return self._java_resolved

    @property
    def java(self) -> str | None:
        return self._java

    def set_java(self, java: str | None) -> None:
        self._java = java
        self._java_resolved = True

    def get_sha256(self, path: Path, size: int, mtime_ns: int) -> str | None:
        return self.sha256.get((str(path), size, mtime_ns))

    def set_sha256(self, path: Path, size: int, mtime_ns: int, digest: str) -> None:
        self.sha256[(str(path), size, mtime_ns)] = digest

#: What the patcher prints when it opened a bundle and found nothing for the
#: package. Distinct from a failure: the bundle is readable, the app is simply
#: not in it. Netflix has no bundle in the Morphe ecosystem that lists
#: ``com.netflix.mediaclient``, and that is a different fact from a dead mirror.
_NO_PATCHES_MARKERS = (
    "no compatible versions found",
    "no patches found",
    "no applicable patches",
)


def _bundle_has_no_patches(output: str) -> bool:
    """True when the CLI read the bundle and found no patches for the package."""
    text = (output or "").lower()
    return any(marker in text for marker in _NO_PATCHES_MARKERS)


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


def download_bundle(
    url: str, destination: Path, timeout: int = 120, attempts: int = 3
) -> tuple[Path, str]:
    """Download a bundle and return (path, sha256).

    A truncated response raises ``IncompleteRead`` mid-stream. That is a
    transient network event, not a fact about the bundle, but treating it as
    fatal removed Instagram from an entire run. Each attempt writes to its own
    ``.part`` file and is renamed into place only after a complete read, so a
    half-written bundle can never be mistaken for a cached one.
    """
    import time
    import urllib.request

    destination.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "alwayslatest"}
    token = _gh_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        partial = destination.with_name(f"{destination.name}.part{attempt}")
        digest = hashlib.sha256()
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response, partial.open("wb") as handle:
                while True:
                    chunk = response.read(1 << 20)
                    if not chunk:
                        break
                    digest.update(chunk)
                    handle.write(chunk)
            if partial.stat().st_size == 0:
                raise IOError("empty body")
            partial.replace(destination)
            return destination, digest.hexdigest()
        except Exception as exc:  # transient read error, timeout, or disk
            last = exc
            partial.unlink(missing_ok=True)
            if attempt < attempts:
                time.sleep(2 * attempt)
    raise IOError(f"download failed after {attempts} attempts: {last}") from last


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
    bundle: Path | str,
    package: str,
    timeout: int = 300,
    prerelease: bool = False,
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
    if prerelease:
        command.append("--prerelease")
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, errors="replace")
    return (result.stdout or "") + (result.stderr or ""), result.returncode


def run_list_patches(
    java: str,
    cli: Path,
    bundle: Path | str,
    package: str | None = None,
    timeout: int = 300,
    prerelease: bool = False,
) -> tuple[str, int]:
    command = [
        java,
        "-jar",
        str(cli),
        "list-patches",
        "--with-packages",
        "--with-versions",
    ]
    if package is not None:
        command.extend(["-f", package])
    command.extend(["--patches", str(bundle)])
    if prerelease:
        command.append("--prerelease")
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, errors="replace")
    return (result.stdout or "") + (result.stderr or ""), result.returncode


def parse_bundle_patches(output: str) -> dict[str, tuple[str, ...]]:
    """Parse unfiltered ``list-patches --with-packages --with-versions`` output.

    Returns a mapping of ``package_name -> newest-first versions tuple``.
    """
    by_package: dict[str, set[str]] = {}
    current_package: str | None = None
    in_versions = False

    for line in output.splitlines():
        pkg_match = _PACKAGE_NAME_RE.match(line)
        if pkg_match:
            current_package = pkg_match.group(1)
            in_versions = False
            continue
        if _COMPAT_VERSIONS_RE.match(line):
            in_versions = current_package is not None
            continue
        if not line.strip():
            in_versions = False
            continue
        if not line[0].isspace():
            current_package = None
            in_versions = False
            continue
        if in_versions and current_package is not None:
            ver_match = _VERSION_ONLY.match(line)
            if ver_match:
                by_package.setdefault(current_package, set()).add(ver_match.group(1))
            elif ":" in line:
                in_versions = False

    return {
        pkg: tuple(sorted(versions, key=v.parse, reverse=True))
        for pkg, versions in by_package.items()
    }


def ceiling_from_outputs(list_versions_output: str, list_patches_output: str = "") -> tuple[str, ...]:
    """Merge both CLI outputs into one newest-first version tuple.

    The two commands format differently and the difference matters:

    ``list-versions`` prints ``<version> (N patches)``, sometimes with a
    ``[versionCodes: ...]`` block for a multi-ABI release.

    ``list-patches --with-versions`` prints a bare indented version under each
    "Compatible versions:" heading.

    Both were originally parsed with three-segment, three-digit-major patterns,
    which silently rejected real releases: Reddit's ``2026.40.0`` (four-digit
    year) and Instagram's ``457.0.0.55.73`` (five segments). The ceiling came
    back empty and the app was reported as unbuildable when its bundle was
    perfectly healthy.
    """
    versions: set[str] = set()
    for line in list_versions_output.splitlines():
        match = _VERSION_LINE.match(line)
        if match:
            versions.add(match.group(1))
    for line in list_patches_output.splitlines():
        match = _VERSION_ONLY.match(line)
        if match:
            versions.add(match.group(1))
    return tuple(sorted(versions, key=v.parse, reverse=True))


def _repo_ref(repo: str) -> str | None:
    """Turn a provider-prefixed reference into something the patcher accepts.

    ``morphe list-versions --patches`` takes a .mpp file, a directory, or a
    GitHub/GitLab/Codeberg *repository URL*, and can fetch the bundle itself.
    That is the only sane path for a source whose releases are not on GitHub,
    because re-implementing each provider's release-asset JSON is how a
    catalogue app ends up permanently FAILED.
    """
    if repo.startswith("gitlab:"):
        return f"https://gitlab.com/{repo.split(':', 1)[1]}"
    if repo.startswith("codeberg:"):
        return f"https://codeberg.org/{repo.split(':', 1)[1]}"
    if repo.startswith(("http://", "https://")):
        return repo
    return None


def _resolve_url_ceiling(
    package: str,
    *,
    ref: str,
    repo: str,
    java: str,
    cli: Path,
    channels: tuple[str, ...],
    timeout: int = 600,
) -> Ceiling:
    best: Ceiling | None = None
    errors: list[str] = []
    for channel in channels:
        prerelease = channel == "dev"
        patches_output = ""
        versions_output = ""
        patches_exc: subprocess.SubprocessError | None = None
        patches_rc = -1
        try:
            patches_output, patches_rc = run_list_patches(
                java, cli, ref, package, timeout=timeout, prerelease=prerelease
            )
        except subprocess.SubprocessError as exc:
            patches_exc = exc

        merged = ceiling_from_outputs("", patches_output) if patches_rc == 0 else ()
        raw_excerpt = patches_output[-1500:]

        if not merged:
            try:
                versions_output, _ = run_list_versions(
                    java, cli, ref, package, timeout=timeout, prerelease=prerelease
                )
            except subprocess.SubprocessError as exc:
                errors.append(f"{channel}: CLI failed: {exc}")
                continue
            merged = ceiling_from_outputs(versions_output, patches_output)
            raw_excerpt = versions_output[-1500:]

        if not merged:
            if patches_exc is not None and not versions_output:
                errors.append(f"{channel}: CLI failed: {patches_exc}")
            elif _bundle_has_no_patches(versions_output) or _bundle_has_no_patches(patches_output):
                # The CLI opened the bundle and looked for this package. Saying
                # "CLI returned no versions" blames the reader for a bundle that
                # does not contain the app at all.
                errors.append(f"{channel}: {repo} publishes no patches for {package}")
            else:
                errors.append(f"{channel}: CLI returned no versions")
            continue
        bundle = Bundle(
            source=repo,
            channel=channel,
            tag=f"{ref}@{channel}",
            url=ref,
            sha256="",
            path=ref,
        )
        ceiling = Ceiling(bundle=bundle, versions=merged, raw_excerpt=raw_excerpt)
        if best is None or v.gt(ceiling.max_version, best.max_version):
            best = ceiling
        elif v.eq(ceiling.max_version, best.max_version) and ceiling.bundle.channel == "stable":
            best = ceiling

    if best is None:
        return Ceiling(bundle=None, error="; ".join(errors) or f"no usable bundle at {ref}")
    if errors:
        best = Ceiling(
            bundle=best.bundle,
            versions=best.versions,
            raw_excerpt=best.raw_excerpt + "\n[channel errors] " + "; ".join(errors),
        )
    return best


def _index_bundle(
    java: str,
    cli: Path,
    path: Path,
    sha: str,
    cache: CeilingCache | None,
) -> _BundleIndex:
    if cache is not None and sha in cache.bundle_indexes:
        return cache.bundle_indexes[sha]
    try:
        patches_output, returncode = run_list_patches(java, cli, path)
        if returncode != 0:
            index = _BundleIndex(
                versions_by_package={},
                raw_excerpt=patches_output[-1500:],
                error=f"list-patches exited with code {returncode}",
            )
        else:
            index = _BundleIndex(
                versions_by_package=parse_bundle_patches(patches_output),
                raw_excerpt=patches_output[-1500:],
            )
    except subprocess.SubprocessError as exc:
        index = _BundleIndex(
            versions_by_package={},
            raw_excerpt="",
            error=f"CLI failed: {exc}",
        )
    if cache is not None:
        cache.bundle_indexes[sha] = index
    return index


def resolve_ceiling(
    package: str,
    *,
    repo: str = DEFAULT_BUNDLE_REPO,
    cli: Path | None = None,
    java: str | None = None,
    channels: tuple[str, ...] = ("dev", "stable"),
    cache_dir: Path | None = None,
    cache: CeilingCache | None = None,
) -> Ceiling:
    """Read every requested channel and return the highest ceiling found.

    ``channels`` defaults to dev *and* stable, newest bundle per channel. The
    higher ceiling wins; ties go to the stable channel because a stable bundle
    is the one a reader can reproduce.
    """
    if java is None:
        if cache is not None and cache.has_java:
            java = cache.java
        else:
            java = find_java()
            if cache is not None:
                cache.set_java(java)
    if java is None:
        return Ceiling(bundle=None, error="no Java 21+ runtime found")
    if cli is None or not Path(cli).exists():
        return Ceiling(bundle=None, error="morphe-cli jar not found")

    cli_path = Path(cli)
    cache_dir = cache_dir or Path(tempfile.gettempdir()) / "alwayslatest" / "bundles"
    cache_dir.mkdir(parents=True, exist_ok=True)

    ref = _repo_ref(repo)
    if ref is not None:
        return _resolve_url_ceiling(
            package, ref=ref, repo=repo, java=java, cli=cli_path, channels=channels
        )

    if cache is not None and repo in cache.release_errors:
        return Ceiling(bundle=None, error=f"bundle source {repo} unreadable: {cache.release_errors[repo]}")
    if cache is not None and repo in cache.releases:
        releases = cache.releases[repo]
    else:
        try:
            releases = list_releases(repo)
        except Exception as exc:  # network or auth failure
            if cache is not None:
                cache.release_errors[repo] = str(exc)
            return Ceiling(bundle=None, error=f"bundle source {repo} unreadable: {exc}")
        if cache is not None:
            cache.releases[repo] = releases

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
            stat = path.stat() if path.exists() else None
            if stat is None or stat.st_size != asset.get("size", -1):
                path, sha = download_bundle(asset["browser_download_url"], path)
                if cache is not None and path.exists():
                    stat = path.stat()
                    cache.set_sha256(path, stat.st_size, stat.st_mtime_ns, sha)
            else:
                sha = cache.get_sha256(path, stat.st_size, stat.st_mtime_ns) if cache is not None else None
                if sha is None:
                    sha = hashlib.sha256(path.read_bytes()).hexdigest()
                    if cache is not None:
                        cache.set_sha256(path, stat.st_size, stat.st_mtime_ns, sha)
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

        bundle_index = _index_bundle(java, cli_path, path, sha, cache)
        merged = bundle_index.versions_by_package.get(package, ())
        raw_excerpt = bundle_index.raw_excerpt

        if not merged:
            try:
                versions_output, _ = run_list_versions(java, cli_path, path, package)
            except subprocess.SubprocessError as exc:
                errors.append(f"{tag}: CLI failed: {exc}")
                continue
            merged = ceiling_from_outputs(versions_output)
            raw_excerpt = versions_output[-1500:]

        if not merged:
            errors.append(f"{tag}: CLI returned no versions")
            continue

        ceiling = Ceiling(
            bundle=bundle,
            versions=merged,
            raw_excerpt=raw_excerpt,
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
