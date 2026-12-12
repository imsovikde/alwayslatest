"""Regression tests for run-scoped ceiling caching and per-bundle CLI indexing."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from engine import __main__ as cli
from engine.freshness import model as fm
from engine.freshness import patch_ceiling as pc
from engine.freshness.patch_ceiling import (
    CeilingCache,
    parse_bundle_patches,
    resolve_ceiling,
)

MULTI_PACKAGE_PATCHES = """
INFO: Morphe data root: /tmp/morphe-data
Index: 0
Name: Universal patch
Description: Works with YouTube 99.0.0 and newer.
Enabled: true
Compatible packages:
\tPackage name: com.google.android.youtube
\tCompatible versions:
\t\t21.35.448
\t\t21.34.42
\tPackage name: com.google.android.apps.youtube.music
\tCompatible versions:
\t\t8.12.53
\t\t8.11.50

Index: 1
Name: Reddit patch
Description: Supports Reddit 2026.99.0 in description text.
Enabled: true
Compatible packages:
\tPackage name: com.reddit.frontpage
\tCompatible versions:
\t\t2026.40.0
\t\t2026.37.0-prod.01

Index: 2
Name: Any-version patch
Description: No version constraints.
Enabled: true
Compatible packages:
\tPackage name: com.example.universal
"""


def _make_releases(repo: str, dev_bytes: bytes, stable_bytes: bytes) -> list[dict]:
    slug = repo.replace("/", "__")
    return [
        {
            "tag_name": "v2.0.0-dev.1",
            "prerelease": True,
            "draft": False,
            "assets": [
                {
                    "name": f"{slug}-dev.mpp",
                    "size": len(dev_bytes),
                    "browser_download_url": f"https://example.test/{slug}-dev.mpp",
                }
            ],
        },
        {
            "tag_name": "v1.0.0",
            "prerelease": False,
            "draft": False,
            "assets": [
                {
                    "name": f"{slug}-stable.mpp",
                    "size": len(stable_bytes),
                    "browser_download_url": f"https://example.test/{slug}-stable.mpp",
                }
            ],
        },
    ]


def test_parse_bundle_patches_extracts_multiple_packages_and_ignores_descriptions() -> None:
    index = parse_bundle_patches(MULTI_PACKAGE_PATCHES)

    assert index["com.google.android.youtube"] == ("21.35.448", "21.34.42")
    assert index["com.google.android.apps.youtube.music"] == ("8.12.53", "8.11.50")
    assert index["com.reddit.frontpage"] == ("2026.40.0", "2026.37.0")
    assert "com.example.universal" not in index
    # Description-only versions must never leak into any package.
    assert "99.0.0" not in index["com.google.android.youtube"]
    assert "2026.99.0" not in index["com.reddit.frontpage"]


def test_cmd_freshness_probes_java_and_cli_once_across_catalog(monkeypatch, tmp_path) -> None:
    java_calls = 0
    cli_calls = 0
    seen_caches: list[CeilingCache] = []

    def counted_java() -> str:
        nonlocal java_calls
        java_calls += 1
        return "/usr/bin/java"

    def counted_cli(override: str | None) -> Path:
        nonlocal cli_calls
        cli_calls += 1
        return tmp_path / "morphe-cli.jar"

    def stub_public(package: str, timeout: int = 45) -> fm.PublicProbe:
        return fm.PublicProbe(
            version="10.0.0",
            sources=(fm.SourceProbe(name="stub", url="https://example.test", status=200, version="10.0.0"),),
            agreement=1,
        )

    def stub_ceiling(package: str, **kwargs) -> fm.Ceiling:
        seen_caches.append(kwargs["cache"])
        return fm.Ceiling(
            bundle=fm.Bundle(
                source="stub/patches",
                channel="stable",
                tag="v1",
                url="https://example.test/p.mpp",
                sha256="0" * 64,
                path="/tmp/p.mpp",
            ),
            versions=("10.0.0",),
            raw_excerpt="stub",
        )

    monkeypatch.setattr(cli, "find_java", counted_java)
    monkeypatch.setattr(cli, "_cli_path", counted_cli)
    monkeypatch.setattr(cli, "resolve_public", stub_public)
    monkeypatch.setattr(cli, "resolve_ceiling", stub_ceiling)
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())

    prev = tmp_path / "previous.json"
    prev.write_text(json.dumps({"schema": "alwayslatest/freshness@1", "apps": []}), encoding="utf-8")
    out = tmp_path / "freshness.json"

    assert cli.main(["freshness", "--out", str(out), "--previous", str(prev)]) == 0
    assert java_calls == 1
    assert cli_calls == 1
    assert len(seen_caches) == 28
    assert isinstance(seen_caches[0], CeilingCache)
    assert all(c is seen_caches[0] for c in seen_caches)


def test_cmd_freshness_does_not_reprobe_when_java_is_missing(monkeypatch, tmp_path) -> None:
    java_calls = 0

    def missing_java() -> None:
        nonlocal java_calls
        java_calls += 1
        return None

    monkeypatch.setattr(cli, "find_java", missing_java)
    monkeypatch.setattr(pc, "find_java", missing_java)
    monkeypatch.setattr(
        cli,
        "resolve_public",
        lambda package, timeout=45: fm.PublicProbe(version="1.0.0"),
    )
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())

    prev = tmp_path / "previous.json"
    prev.write_text(json.dumps({"schema": "alwayslatest/freshness@1", "apps": []}), encoding="utf-8")
    out = tmp_path / "freshness.json"

    assert cli.main(["freshness", "--apps", "youtube", "youtube-music", "--out", str(out), "--previous", str(prev)]) == 0
    assert java_calls == 1


def test_shared_repo_fetches_releases_once_and_caches_errors(monkeypatch, tmp_path) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    cache_dir = tmp_path / "bundles"
    dev_bytes = b"dev-bundle-bytes"
    stable_bytes = b"stable-bundle-bytes"

    release_calls: list[str] = []

    def fake_list_releases(repo: str = pc.DEFAULT_BUNDLE_REPO, limit: int = 20) -> list[dict]:
        release_calls.append(repo)
        if repo == "broken/repo":
            raise RuntimeError("HTTP 403 Forbidden")
        return _make_releases(repo, dev_bytes, stable_bytes)

    def fake_download(url: str, destination: Path, timeout: int = 120, attempts: int = 3):
        content = dev_bytes if "-dev." in url else stable_bytes
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination, hashlib.sha256(content).hexdigest()

    monkeypatch.setattr(pc, "list_releases", fake_list_releases)
    monkeypatch.setattr(pc, "download_bundle", fake_download)
    monkeypatch.setattr(pc, "run_list_patches", lambda *a, **k: (MULTI_PACKAGE_PATCHES, 0))

    cache = CeilingCache()
    c1 = resolve_ceiling(
        "com.google.android.youtube",
        repo="MorpheApp/morphe-patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache_dir=cache_dir,
        cache=cache,
    )
    c2 = resolve_ceiling(
        "com.google.android.apps.youtube.music",
        repo="MorpheApp/morphe-patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache_dir=cache_dir,
        cache=cache,
    )
    c3 = resolve_ceiling(
        "com.reddit.frontpage",
        repo="MorpheApp/morphe-patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache_dir=cache_dir,
        cache=cache,
    )

    assert c1.max_version == "21.35.448"
    assert c2.max_version == "8.12.53"
    assert c3.max_version == "2026.40.0"
    assert release_calls == ["MorpheApp/morphe-patches"]

    # Errors from a failing repo are also cached for the run.
    e1 = resolve_ceiling("com.a", repo="broken/repo", cli=fake_cli, java="/usr/bin/java", cache_dir=cache_dir, cache=cache)
    e2 = resolve_ceiling("com.b", repo="broken/repo", cli=fake_cli, java="/usr/bin/java", cache_dir=cache_dir, cache=cache)
    assert e1.bundle is None and "403" in (e1.error or "")
    assert e2.bundle is None and "403" in (e2.error or "")
    assert release_calls == ["MorpheApp/morphe-patches", "broken/repo"]


def test_cold_run_seeds_sha256_and_warm_run_caches_with_stat_invalidation(monkeypatch, tmp_path) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    cache_dir = tmp_path / "bundles"
    dev_bytes = b"dev-bundle-v1"
    stable_bytes = b"stable-bundle-v1"
    real_sha256 = hashlib.sha256
    rehash_count = 0

    def counted_sha256(data: bytes = b""):
        nonlocal rehash_count
        rehash_count += 1
        return real_sha256(data)

    def fake_download(url: str, destination: Path, timeout: int = 120, attempts: int = 3):
        content = dev_bytes if "-dev." in url else stable_bytes
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination, real_sha256(content).hexdigest()

    monkeypatch.setattr(pc, "list_releases", lambda repo, limit=20: _make_releases(repo, dev_bytes, stable_bytes))
    monkeypatch.setattr(pc, "download_bundle", fake_download)
    monkeypatch.setattr(pc.hashlib, "sha256", counted_sha256)
    monkeypatch.setattr(pc, "run_list_patches", lambda *a, **k: (MULTI_PACKAGE_PATCHES, 0))

    # Cold run: download_bundle seeds CeilingCache, so zero re-hashes across shared apps.
    cold_cache = CeilingCache()
    for pkg in ("com.google.android.youtube", "com.google.android.apps.youtube.music", "com.reddit.frontpage"):
        res = resolve_ceiling(
            pkg,
            repo="MorpheApp/morphe-patches",
            cli=fake_cli,
            java="/usr/bin/java",
            cache_dir=cache_dir,
            cache=cold_cache,
        )
        assert res.bundle is not None
        assert res.bundle.sha256 == real_sha256(stable_bytes).hexdigest()
    assert rehash_count == 0

    # Warm run with fresh run-scoped cache: each unique .mpp is hashed once, never re-hashed.
    warm_cache = CeilingCache()
    for pkg in ("com.google.android.youtube", "com.google.android.apps.youtube.music", "com.reddit.frontpage"):
        resolve_ceiling(
            pkg,
            repo="MorpheApp/morphe-patches",
            cli=fake_cli,
            java="/usr/bin/java",
            cache_dir=cache_dir,
            cache=warm_cache,
        )
    assert rehash_count == 2  # 1 for dev.mpp + 1 for stable.mpp

    # Mutate mtime_ns on stable.mpp -> cache key (path, size, mtime_ns) must miss and re-hash once.
    stable_path = cache_dir / "MorpheApp__morphe-patches-stable.mpp"
    st = stable_path.stat()
    os.utime(stable_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    resolve_ceiling(
        "com.google.android.youtube",
        repo="MorpheApp/morphe-patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache_dir=cache_dir,
        cache=warm_cache,
    )
    assert rehash_count == 3


def test_bundle_indexed_once_via_unfiltered_list_patches_across_shared_apps(monkeypatch, tmp_path) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    cache_dir = tmp_path / "bundles"
    dev_bytes = b"shared-dev"
    stable_bytes = b"shared-stable"

    patch_calls: list[tuple[str, str | None]] = []
    version_calls: list[tuple[str, str]] = []

    def fake_download(url: str, destination: Path, timeout: int = 120, attempts: int = 3):
        content = dev_bytes if "-dev." in url else stable_bytes
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination, hashlib.sha256(content).hexdigest()

    def fake_list_patches(java, cli_path, bundle, package=None, timeout=300, prerelease=False):
        patch_calls.append((Path(bundle).name, package))
        return MULTI_PACKAGE_PATCHES, 0

    def fake_list_versions(java, cli_path, bundle, package, timeout=300, prerelease=False):
        version_calls.append((Path(bundle).name, package))
        return "", 0

    monkeypatch.setattr(pc, "list_releases", lambda repo, limit=20: _make_releases(repo, dev_bytes, stable_bytes))
    monkeypatch.setattr(pc, "download_bundle", fake_download)
    monkeypatch.setattr(pc, "run_list_patches", fake_list_patches)
    monkeypatch.setattr(pc, "run_list_versions", fake_list_versions)

    cache = CeilingCache()
    for pkg in ("com.google.android.youtube", "com.google.android.apps.youtube.music", "com.reddit.frontpage"):
        resolve_ceiling(
            pkg,
            repo="MorpheApp/morphe-patches",
            cli=fake_cli,
            java="/usr/bin/java",
            cache_dir=cache_dir,
            cache=cache,
        )

    # Exactly 2 unfiltered JVM calls (1 dev bundle + 1 stable bundle), 0 list-versions calls.
    assert len(patch_calls) == 2
    assert all(pkg is None for _, pkg in patch_calls)
    assert version_calls == []


def test_fallback_to_run_list_versions_when_index_empty_or_list_patches_fails(monkeypatch, tmp_path) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    cache_dir = tmp_path / "bundles"
    dev_bytes = b"netflix-dev"
    stable_bytes = b"netflix-stable"

    def fake_download(url: str, destination: Path, timeout: int = 120, attempts: int = 3):
        content = dev_bytes if "-dev." in url else stable_bytes
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination, hashlib.sha256(content).hexdigest()

    monkeypatch.setattr(pc, "list_releases", lambda repo, limit=20: _make_releases(repo, dev_bytes, stable_bytes))
    monkeypatch.setattr(pc, "download_bundle", fake_download)

    # Case 1: unfiltered list-patches succeeds but has no _VERSION_ONLY match for Netflix's build suffix.
    fallback_calls: list[str] = []

    def fake_list_versions(java, cli_path, bundle, package, timeout=300, prerelease=False):
        fallback_calls.append(package)
        return (
            "INFO: Package name: com.netflix.mediaclient\n"
            "Most common compatible versions:\n"
            "\t9.95.0 build 3 74836 (69 patches)\n",
            0,
        )

    monkeypatch.setattr(pc, "run_list_patches", lambda *a, **k: (MULTI_PACKAGE_PATCHES, 0))
    monkeypatch.setattr(pc, "run_list_versions", fake_list_versions)

    cache = CeilingCache()
    res = resolve_ceiling(
        "com.netflix.mediaclient",
        repo="k4z3x0r/kazexor-patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache_dir=cache_dir,
        cache=cache,
    )
    assert res.max_version == "9.95.0"
    assert res.bundle is not None and res.bundle.channel == "stable"
    assert len(fallback_calls) == 2

    # Case 2: unfiltered list-patches raises SubprocessError -> falls back cleanly to run_list_versions.
    def failing_list_patches(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="java", timeout=300)

    fallback_calls.clear()
    monkeypatch.setattr(pc, "run_list_patches", failing_list_patches)
    cache2 = CeilingCache()
    res2 = resolve_ceiling(
        "com.netflix.mediaclient",
        repo="k4z3x0r/kazexor-patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache_dir=cache_dir,
        cache=cache2,
    )
    assert res2.max_version == "9.95.0"
    assert len(fallback_calls) == 2


def test_channel_precedence_and_bundle_provenance(monkeypatch, tmp_path) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    cache_dir = tmp_path / "bundles"
    dev_bytes = b"prov-dev"
    stable_bytes = b"prov-stable"

    dev_output = (
        "Index: 0\n"
        "Compatible packages:\n"
        "\tPackage name: com.tied.app\n"
        "\tCompatible versions:\n"
        "\t\t5.0.0\n"
        "\tPackage name: com.devhigher.app\n"
        "\tCompatible versions:\n"
        "\t\t6.1.0\n"
    )
    stable_output = (
        "Index: 0\n"
        "Compatible packages:\n"
        "\tPackage name: com.tied.app\n"
        "\tCompatible versions:\n"
        "\t\t5.0.0\n"
        "\tPackage name: com.devhigher.app\n"
        "\tCompatible versions:\n"
        "\t\t6.0.0\n"
    )

    def fake_download(url: str, destination: Path, timeout: int = 120, attempts: int = 3):
        content = dev_bytes if "-dev." in url else stable_bytes
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination, hashlib.sha256(content).hexdigest()

    def fake_list_patches(java, cli_path, bundle, package=None, timeout=300, prerelease=False):
        return (dev_output, 0) if "-dev." in str(bundle) else (stable_output, 0)

    monkeypatch.setattr(pc, "list_releases", lambda repo, limit=20: _make_releases(repo, dev_bytes, stable_bytes))
    monkeypatch.setattr(pc, "download_bundle", fake_download)
    monkeypatch.setattr(pc, "run_list_patches", fake_list_patches)

    cache = CeilingCache()
    tied = resolve_ceiling(
        "com.tied.app",
        repo="org/patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache_dir=cache_dir,
        cache=cache,
    )
    assert tied.max_version == "5.0.0"
    assert tied.bundle is not None
    assert tied.bundle.source == "org/patches"
    assert tied.bundle.channel == "stable"
    assert tied.bundle.tag == "v1.0.0"
    assert tied.bundle.url == "https://example.test/org__patches-stable.mpp"
    assert tied.bundle.sha256 == hashlib.sha256(stable_bytes).hexdigest()
    assert tied.bundle.path == str(cache_dir / "org__patches-stable.mpp")

    higher = resolve_ceiling(
        "com.devhigher.app",
        repo="org/patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache_dir=cache_dir,
        cache=cache,
    )
    assert higher.max_version == "6.1.0"
    assert higher.bundle is not None
    assert higher.bundle.channel == "dev"
    assert higher.bundle.tag == "v2.0.0-dev.1"
    assert higher.bundle.sha256 == hashlib.sha256(dev_bytes).hexdigest()


def test_url_ceiling_uses_list_patches_and_falls_back_cleanly(monkeypatch, tmp_path) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")

    patch_calls = 0
    version_calls = 0

    def fake_list_patches(java, cli_path, bundle, package=None, timeout=300, prerelease=False):
        nonlocal patch_calls
        patch_calls += 1
        assert package == "eu.darken.sdmse"
        return (
            "Index: 0\n"
            "Compatible packages:\n"
            "\tPackage name: eu.darken.sdmse\n"
            "\tCompatible versions:\n"
            "\t\t1.5.0\n",
            0,
        )

    def fake_list_versions(*args, **kwargs):
        nonlocal version_calls
        version_calls += 1
        return "", 0

    monkeypatch.setattr(pc, "run_list_patches", fake_list_patches)
    monkeypatch.setattr(pc, "run_list_versions", fake_list_versions)

    res = resolve_ceiling(
        "eu.darken.sdmse",
        repo="gitlab:Paresh-Maheshwari/paresh-patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache=CeilingCache(),
    )
    assert res.max_version == "1.5.0"
    assert res.bundle is not None and res.bundle.channel == "stable"
    assert patch_calls == 2
    assert version_calls == 0

    # Empty list-patches output falls back to run_list_versions.
    monkeypatch.setattr(pc, "run_list_patches", lambda *a, **k: ("", 0))
    monkeypatch.setattr(
        pc,
        "run_list_versions",
        lambda *a, **k: ("Most common compatible versions:\n\t1.6.0 (5 patches)\n", 0),
    )
    res_fallback = resolve_ceiling(
        "eu.darken.sdmse",
        repo="gitlab:Paresh-Maheshwari/paresh-patches",
        cli=fake_cli,
        java="/usr/bin/java",
    )
    assert res_fallback.max_version == "1.6.0"
    assert res_fallback.bundle is not None and res_fallback.bundle.channel == "stable"


def test_resolve_ceiling_backward_compatible_without_cache(monkeypatch, tmp_path) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    cache_dir = tmp_path / "bundles"
    dev_bytes = b"nocache-dev"
    stable_bytes = b"nocache-stable"

    def fake_download(url: str, destination: Path, timeout: int = 120, attempts: int = 3):
        content = dev_bytes if "-dev." in url else stable_bytes
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination, hashlib.sha256(content).hexdigest()

    monkeypatch.setattr(pc, "list_releases", lambda repo, limit=20: _make_releases(repo, dev_bytes, stable_bytes))
    monkeypatch.setattr(pc, "download_bundle", fake_download)
    monkeypatch.setattr(pc, "run_list_patches", lambda *a, **k: (MULTI_PACKAGE_PATCHES, 0))

    # Calling without `cache` argument must continue to work identically.
    res = resolve_ceiling(
        "com.google.android.youtube",
        repo="MorpheApp/morphe-patches",
        cli=fake_cli,
        java="/usr/bin/java",
        cache_dir=cache_dir,
    )
    assert res.max_version == "21.35.448"
    assert res.bundle is not None
    assert res.bundle.channel == "stable"
