"""Offline security unit tests for tool checksum pinning and safe downloads."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import subprocess
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine.freshness import patch_ceiling
from src import downloader, playstore, utils

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class _FakeResponse:
    def __init__(
        self,
        body: bytes = b"payload",
        *,
        url: str = "https://example.com/files/app.apk",
        headers: dict[str, str] | None = None,
        status_code: int = 200,
    ):
        self._body = body
        self.url = url
        self.headers = headers or {}
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size: int = 8192):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]

    def json(self):
        return json.loads(self._body.decode("utf-8"))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


# ---------------------------------------------------------------------------
# 1. Filename sanitization & extract_filename traversal protection
# ---------------------------------------------------------------------------


def test_extract_filename_strips_content_disposition_traversal() -> None:
    resp = _FakeResponse(
        url="https://cdn.example.com/download",
        headers={"content-disposition": 'attachment; filename="../../outside.apk"'},
    )
    assert utils.extract_filename(resp) == "outside.apk"


def test_extract_filename_strips_response_content_disposition_traversal() -> None:
    resp = _FakeResponse(
        url=(
            "https://cdn.example.com/object?"
            "response-content-disposition=attachment%3B%20filename%3D%22..%2F..%2Fpwned.apk%22"
        ),
    )
    assert utils.extract_filename(resp) == "pwned.apk"


def test_extract_filename_strips_absolute_path_in_content_disposition() -> None:
    resp = _FakeResponse(
        url="https://cdn.example.com/download",
        headers={"content-disposition": 'attachment; filename="/tmp/overwritten.apk"'},
    )
    assert utils.extract_filename(resp) == "overwritten.apk"


def test_extract_filename_strips_rfc5987_and_fn_traversal() -> None:
    rfc_resp = _FakeResponse(
        url="https://cdn.example.com/download",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''..%2F..%2Frfc5987.apk"},
    )
    assert utils.extract_filename(rfc_resp) == "rfc5987.apk"

    encoded = base64.b64encode(b"../../evil/subdir/app.xapk").decode()
    fn_resp = _FakeResponse(url=f"https://download.pureapk.com/b/XAPK/tok?_fn={encoded}")
    assert utils.extract_filename(fn_resp) == "app.xapk"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../outside.apk", "outside.apk"),
        ("/tmp/overwritten.apk", "overwritten.apk"),
        (r"C:\Windows\System32\evil.apk", "evil.apk"),
        ("D:relative.apk", "relative.apk"),
        ("foo\x00bar.apk", "foobar.apk"),
        ("Discord_v357.17 - Stable_apkpure.com.xapk", "Discord_v357.17 - Stable_apkpure.com.xapk"),
    ],
)
def test_sanitize_filename_normalizes_valid_names(raw: str, expected: str) -> None:
    assert utils.sanitize_filename(raw) == expected


@pytest.mark.parametrize("bad", ["", "   ", ".", "..", "...", "/", "../../", r"C:\\", "\x00"])
def test_sanitize_filename_rejects_empty_and_dot_only(bad: str) -> None:
    with pytest.raises(ValueError):
        utils.sanitize_filename(bad)


# ---------------------------------------------------------------------------
# 2. HTTPS scheme allowlist & target directory containment
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://example.com/app.apk",
        "file:///etc/passwd",
        "ftp://example.com/app.apk",
        "javascript:alert(1)",
        "",
    ],
)
def test_download_resource_rejects_non_https_before_request(monkeypatch, bad_url: str) -> None:
    called = False

    def _fail_get(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("network request should not have been issued")

    monkeypatch.setattr(downloader.session, "get", _fail_get)
    with pytest.raises(ValueError, match="HTTPS|empty"):
        downloader.download_resource(bad_url)
    assert not called


def test_download_resource_rejects_non_https_redirect(monkeypatch, tmp_path: Path) -> None:
    calls: list[str] = []

    def _fake_get(url: str, **kwargs):
        calls.append(url)
        return _FakeResponse(
            b"",
            url=url,
            status_code=302,
            headers={"Location": "http://insecure.example.com/evil.apk"},
        )

    monkeypatch.setattr(downloader.session, "get", _fake_get)
    with pytest.raises(ValueError, match="non-HTTPS"):
        downloader.download_resource("https://example.com/start", target_dir=tmp_path)
    assert calls == ["https://example.com/start"]


def test_download_resource_enforces_target_dir_containment(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "downloads"
    target.mkdir()

    def _fake_get(url: str, **kwargs):
        return _FakeResponse(
            b"apk-bytes",
            url=url,
            headers={"content-disposition": 'attachment; filename="../../outside.apk"'},
        )

    monkeypatch.setattr(downloader.session, "get", _fake_get)

    # Header traversal is sanitized and contained inside target.
    saved = downloader.download_resource("https://example.com/dl", target_dir=target)
    assert saved.resolve().is_relative_to(target.resolve())
    assert saved.name == "outside.apk"
    assert not (tmp_path / "outside.apk").exists()

    # Explicit traversal in name argument is rejected before writing.
    with pytest.raises(ValueError, match="escapes target directory"):
        downloader.download_resource(
            "https://example.com/dl", name="../escaped.apk", target_dir=target
        )
    assert not (tmp_path / "escaped.apk").exists()

    # Explicit absolute path outside target is rejected.
    outside_abs = tmp_path / "abs_escape.apk"
    with pytest.raises(ValueError, match="escapes target directory"):
        downloader.download_resource(
            "https://example.com/dl", name=str(outside_abs), target_dir=target
        )
    assert not outside_abs.exists()


def test_safe_extract_zip_blocks_zip_slip(tmp_path: Path) -> None:
    archive = tmp_path / "malicious.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../../escaped.txt", "pwned")

    out_dir = tmp_path / "extracted"
    with pytest.raises(ValueError, match="parent-traversal"):
        utils.safe_extract_zip(archive, out_dir)
    assert not (tmp_path / "escaped.txt").exists()


# ---------------------------------------------------------------------------
# 3. Bundle cache containment, repo/tag isolation & HTTPS enforcement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_url", ["http://example.com/b.mpp", "file:///tmp/b.mpp", "ftp://x/b.mpp"])
def test_download_bundle_rejects_non_https_before_request(
    monkeypatch, tmp_path: Path, bad_url: str
) -> None:
    def _fail_opener(*args, **kwargs):
        raise AssertionError("opener should not be built for non-HTTPS URL")

    monkeypatch.setattr(urllib.request, "build_opener", _fail_opener)
    with pytest.raises(ValueError, match="non-HTTPS"):
        patch_ceiling.download_bundle(bad_url, tmp_path / "bundle.mpp")


def test_bundle_cache_path_contains_traversal_and_isolates_repos(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()

    escaped = patch_ceiling.bundle_cache_path(
        cache_dir, "MorpheApp/morphe-patches", "v1.2.3", "../escaped.mpp"
    )
    assert escaped.resolve().is_relative_to(cache_dir.resolve())
    assert escaped.name == "escaped.mpp"

    repo_a = patch_ceiling.bundle_cache_path(
        cache_dir, "MorpheApp/morphe-patches", "v1.0.0", "patches.mpp"
    )
    repo_b = patch_ceiling.bundle_cache_path(
        cache_dir, "OtherOrg/other-patches", "v1.0.0", "patches.mpp"
    )
    repo_a_v2 = patch_ceiling.bundle_cache_path(
        cache_dir, "MorpheApp/morphe-patches", "v2.0.0", "patches.mpp"
    )

    assert repo_a != repo_b
    assert repo_a != repo_a_v2
    assert repo_a.resolve().is_relative_to(cache_dir.resolve())
    assert repo_b.resolve().is_relative_to(cache_dir.resolve())


def test_resolve_ceiling_uses_contained_repo_scoped_cache(monkeypatch, tmp_path: Path) -> None:
    cache_dir = tmp_path / "bundle-cache"
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    downloaded_paths: list[Path] = []

    monkeypatch.setattr(
        patch_ceiling,
        "list_releases",
        lambda repo: [
            {
                "tag_name": "v2.0.0",
                "prerelease": False,
                "draft": False,
                "assets": [
                    {
                        "name": "../escaped.mpp",
                        "size": 10,
                        "browser_download_url": "https://github.com/example/repo/releases/download/v2.0.0/p.mpp",
                    }
                ],
            }
        ],
    )

    def _fake_download_bundle(url: str, destination: Path, **kwargs):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"0123456789")
        downloaded_paths.append(destination)
        return destination, hashlib.sha256(b"0123456789").hexdigest()

    monkeypatch.setattr(patch_ceiling, "download_bundle", _fake_download_bundle)
    monkeypatch.setattr(patch_ceiling, "run_list_versions", lambda *a, **kw: ("20.14.43 (5 patches)\n", 0))
    monkeypatch.setattr(patch_ceiling, "run_list_patches", lambda *a, **kw: ("", 0))

    ceiling = patch_ceiling.resolve_ceiling(
        "com.example.app",
        repo="ExampleOrg/custom-patches",
        cli=fake_cli,
        java="java",
        channels=("stable",),
        cache_dir=cache_dir,
    )

    assert ceiling.max_version == "20.14.43"
    assert len(downloaded_paths) == 1
    assert downloaded_paths[0].resolve().is_relative_to(cache_dir.resolve())
    assert not (tmp_path / "escaped.mpp").exists()


# ---------------------------------------------------------------------------
# 4. Tool manifest & JAR SHA-256 verification (Python + shell)
# ---------------------------------------------------------------------------


def test_tool_manifest_pins_required_tools() -> None:
    for tool_name, expected_repo in (
        ("morphe-cli", "MorpheApp/morphe-cli"),
        ("apkeditor", "REAndroid/APKEditor"),
        ("revanced-cli", "revanced/revanced-cli"),
    ):
        entry = utils.get_pinned_tool(tool_name)
        assert entry["repo"] == expected_repo
        assert entry["tag"] and entry["tag"] != "latest"
        assert entry["asset"].endswith(".jar")
        assert len(entry["sha256"]) == 64


def test_download_apkeditor_verifies_pinned_sha256_pass_and_fail(
    monkeypatch, tmp_path: Path
) -> None:
    good_bytes = b"valid-apkeditor-jar-bytes"
    good_sha = hashlib.sha256(good_bytes).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "tools": {
                    "apkeditor": {
                        "repo": "REAndroid/APKEditor",
                        "tag": "V1.4.9",
                        "asset": "APKEditor-1.4.9.jar",
                        "sha256": good_sha,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(utils, "TOOLS_MANIFEST_PATH", manifest)

    requested_tags: list[str] = []

    def _fake_detect(owner: str, repo: str, tag: str) -> dict:
        requested_tags.append(tag)
        return {
            "tag_name": tag,
            "assets": [
                {
                    "name": "APKEditor-1.4.9.jar",
                    "browser_download_url": "https://github.com/REAndroid/APKEditor/releases/download/V1.4.9/APKEditor-1.4.9.jar",
                }
            ],
        }

    monkeypatch.setattr(utils, "detect_github_release", _fake_detect)

    # Pass path
    monkeypatch.setattr(
        downloader.session,
        "get",
        lambda url, **kw: _FakeResponse(good_bytes, url=url),
    )
    out = downloader.download_apkeditor(target_dir=tmp_path)
    assert requested_tags == ["V1.4.9"]
    assert out == tmp_path / "APKEditor-1.4.9.jar"
    assert out.exists()

    # Fail-closed mismatch path
    tampered_bytes = b"tampered-apkeditor-jar-bytes"
    tampered_sha = hashlib.sha256(tampered_bytes).hexdigest()
    monkeypatch.setattr(
        downloader.session,
        "get",
        lambda url, **kw: _FakeResponse(tampered_bytes, url=url),
    )
    with pytest.raises(ValueError) as exc_info:
        downloader.download_apkeditor(target_dir=tmp_path)
    assert good_sha in str(exc_info.value)
    assert tampered_sha in str(exc_info.value)
    assert not (tmp_path / "APKEditor-1.4.9.jar").exists()


def test_playstore_find_or_download_apkeditor_verifies_local_and_fails_closed(
    monkeypatch, tmp_path: Path
) -> None:
    good_bytes = b"good-playstore-apkeditor"
    good_sha = hashlib.sha256(good_bytes).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "tools": {
                    "apkeditor": {
                        "repo": "REAndroid/APKEditor",
                        "tag": "V1.4.9",
                        "asset": "APKEditor-1.4.9.jar",
                        "sha256": good_sha,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(utils, "TOOLS_MANIFEST_PATH", manifest)
    monkeypatch.chdir(tmp_path)

    local_jar = tmp_path / "APKEditor-1.4.9.jar"
    local_jar.write_bytes(good_bytes)
    assert playstore._find_or_download_apkeditor() == Path("APKEditor-1.4.9.jar")

    # Tampered local JAR must fail closed and be removed.
    local_jar.write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        playstore._find_or_download_apkeditor()
    assert not local_jar.exists()


def test_download_from_bundle_verifies_pinned_revanced_cli(
    monkeypatch, tmp_path: Path
) -> None:
    good_bytes = b"good-revanced-cli"
    good_sha = hashlib.sha256(good_bytes).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "tools": {
                    "revanced-cli": {
                        "repo": "revanced/revanced-cli",
                        "tag": "v6.0.0",
                        "asset": "revanced-cli-6.0.0-all.jar",
                        "sha256": good_sha,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(utils, "TOOLS_MANIFEST_PATH", manifest)
    monkeypatch.chdir(tmp_path)

    monkeypatch.setattr(
        utils,
        "detect_github_release",
        lambda owner, repo, tag: {
            "tag_name": tag,
            "assets": [
                {
                    "name": "revanced-cli-6.0.0-all.jar",
                    "browser_download_url": "https://github.com/revanced/revanced-cli/releases/download/v6.0.0/revanced-cli-6.0.0-all.jar",
                }
            ],
        },
    )

    def _fake_get_bad(url: str, **kwargs):
        if url.endswith("bundle.json"):
            return _FakeResponse(b'{"patches": [], "integrations": []}', url=url)
        return _FakeResponse(b"evil-cli", url=url)

    monkeypatch.setattr(downloader.session, "get", _fake_get_bad)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        downloader.download_from_bundle({"bundle_url": "https://example.com/bundle.json"})


def test_tests_workflow_uses_fetch_patcher_script() -> None:
    workflow = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "bash .github/scripts/fetch-patcher.sh" in workflow
    assert "gh release download" not in workflow


def test_fetch_patcher_script_verifies_sha256_and_override_guard(tmp_path: Path) -> None:
    script = REPO_ROOT / ".github" / "scripts" / "fetch-patcher.sh"
    good_bytes = b"mock-morphe-cli-binary"
    good_sha = hashlib.sha256(good_bytes).hexdigest()

    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    manifest = tools_dir / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "tools": {
                    "morphe-cli": {
                        "repo": "MorpheApp/morphe-cli",
                        "tag": "v2.7.0",
                        "asset": "morphe-desktop-2.7.0-all.jar",
                        "sha256": good_sha,
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_gh = fake_bin / "gh"
    fake_gh.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "if [ \"${FAKE_GH_FAIL:-0}\" = \"1\" ]; then exit 1; fi\n"
        "printf '%s' \"${FAKE_GH_BODY}\" > \"tools/morphe-desktop-2.7.0-all.jar\"\n",
        encoding="utf-8",
    )
    fake_gh.chmod(fake_gh.stat().st_mode | stat.S_IEXEC)

    base_env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "FETCH_RETRY_SLEEP": "0",
    }

    # 1. Matching digest succeeds.
    ok_res = subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env={**base_env, "FAKE_GH_BODY": good_bytes.decode("utf-8")},
        capture_output=True,
        text=True,
    )
    assert ok_res.returncode == 0, ok_res.stdout + ok_res.stderr
    assert (tools_dir / "morphe-cli.jar").read_bytes() == good_bytes

    # 2. Mismatched digest fails closed and names both digests.
    bad_bytes = b"tampered-morphe-cli"
    bad_sha = hashlib.sha256(bad_bytes).hexdigest()
    bad_res = subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env={**base_env, "FAKE_GH_BODY": bad_bytes.decode("utf-8")},
        capture_output=True,
        text=True,
    )
    assert bad_res.returncode != 0
    combined = bad_res.stdout + bad_res.stderr
    assert good_sha in combined
    assert bad_sha in combined
    assert not (tools_dir / "morphe-cli.jar").exists()

    # 3. MORPHE_CLI_TAG override without MORPHE_CLI_SHA256 fails closed.
    override_res = subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env={**base_env, "MORPHE_CLI_TAG": "v9.9.9", "FAKE_GH_BODY": good_bytes.decode("utf-8")},
        capture_output=True,
        text=True,
    )
    assert override_res.returncode != 0
    assert "MORPHE_CLI_SHA256" in (override_res.stdout + override_res.stderr)

    # 4. Missing pinned asset fails closed with no fallback to latest.
    missing_res = subprocess.run(
        ["bash", str(script)],
        cwd=tmp_path,
        env={**base_env, "FAKE_GH_FAIL": "1"},
        capture_output=True,
        text=True,
    )
    assert missing_res.returncode != 0
    assert not (tools_dir / "morphe-cli.jar").exists()
