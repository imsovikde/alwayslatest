"""Offline unit tests for freshness serialization sanitization and hygiene scanning."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine import __main__ as cli
from engine.freshness import patch_ceiling, to_json
from engine.freshness.model import Bundle, Ceiling, FreshnessRecord, STATUS_BUILD
from engine.publish.hygiene import normalize_bundle_path, sanitize_text, scan_text
from engine.publish.notes import render_release_notes

# Captured runner-path leak pattern from sdmaidse morphe-cli stdout (3 leaked paths).
SDMAIDSE_RUNNER_STDOUT = (
    "INFO: Morphe data root: /home/runner/work/alwayslatest/alwayslatest/tools/morphe-data (JAR-adjacent)\n"
    "INFO: Loading patches from /home/runner/work/alwayslatest/alwayslatest/cache/patches-sdmaidse.mpp\n"
    "WARN: Using fallback cache /home/runner/work/alwayslatest/alwayslatest/tools/morphe-cache\n"
    "INFO: Package name: eu.darken.sdmse\n"
    "Most common compatible versions:\n"
    "\t1.6.11-rc0 (4 patches)\n"
    "\t1.6.10-rc0 (4 patches)\n"
)


def test_bundle_to_dict_strips_local_temp_prefix_and_keeps_dataclass_path() -> None:
    bundle = Bundle(
        source="MorpheApp/morphe-patches",
        channel="stable",
        tag="v2.5.0",
        url="https://github.com/MorpheApp/morphe-patches/releases/download/v2.5.0/patches-2.5.0.mpp",
        sha256="a" * 64,
        path="/tmp/alwayslatest/bundles/patches-2.5.0.mpp",
    )
    serialized = bundle.to_dict()

    assert bundle.path == "/tmp/alwayslatest/bundles/patches-2.5.0.mpp"
    assert serialized["path"] == "patches-2.5.0.mpp"
    assert serialized["url"] == bundle.url


def test_bundle_to_dict_strips_windows_path_and_preserves_remote_refs() -> None:
    win_bundle = Bundle(
        source="MorpheApp/morphe-patches",
        channel="stable",
        tag="v2.5.0",
        url="https://example.test/patches-2.5.0.mpp",
        sha256="b" * 64,
        path=r"C:\Users\alice\AppData\Local\Temp\alwayslatest\bundles\patches-2.5.0.mpp",
    )
    assert win_bundle.to_dict()["path"] == "patches-2.5.0.mpp"

    for remote_ref in (
        "https://gitlab.com/example/patches",
        "http://example.test/patches.mpp",
        "gitlab:example/patches",
        "codeberg:example/patches",
    ):
        remote_bundle = Bundle(
            source=remote_ref,
            channel="stable",
            tag=f"{remote_ref}@stable",
            url=remote_ref,
            sha256="",
            path=remote_ref,
        )
        assert remote_bundle.to_dict()["path"] == remote_ref
        assert normalize_bundle_path(remote_ref) == remote_ref


def test_ceiling_to_dict_redacts_sdmaidse_runner_paths_and_keeps_versions() -> None:
    ceiling = Ceiling(
        bundle=Bundle(
            source="k4z3x0r/kazexor-patches",
            channel="stable",
            tag="v1.115.0",
            url="https://example.test/patches-1.115.0.mpp",
            sha256="c" * 64,
            path="/tmp/alwayslatest/bundles/patches-1.115.0.mpp",
        ),
        versions=("1.6.11", "1.6.10"),
        raw_excerpt=SDMAIDSE_RUNNER_STDOUT,
        error="failed reading /home/runner/work/alwayslatest/alwayslatest/tools/morphe-cli.jar",
    )
    data = ceiling.to_dict()

    assert "/home/runner/work/" not in data["raw_excerpt"]
    assert data["raw_excerpt"].count("<workspace>") == 3
    assert "1.6.11-rc0 (4 patches)" in data["raw_excerpt"]
    assert "1.6.10-rc0 (4 patches)" in data["raw_excerpt"]
    assert "/home/runner/work/" not in (data["error"] or "")
    assert "<workspace>" in (data["error"] or "")
    assert data["bundle"]["path"] == "patches-1.115.0.mpp"
    assert scan_text(json.dumps(data)) == []


def test_sanitize_text_redacts_all_host_path_families_and_keeps_urls() -> None:
    raw = "\n".join(
        [
            "runner: /home/runner/work/alwayslatest/alwayslatest/tools/morphe-data (JAR-adjacent)",
            "linux: /home/alice/dev/alwayslatest/out.json",
            "macos: /Users/bob/Library/Caches/morphe/data",
            "tmp: /tmp/alwayslatest/bundles/patches-2.5.0.mpp",
            "mac_tmp: /var/folders/ab/cdef1234/T/alwayslatest/p.mpp",
            r"win_user: C:\Users\charlie\repos\alwayslatest\tools\morphe-data",
            r"win_tmp: C:\Temp\alwayslatest\bundles\patches.mpp",
            "url_home: https://example.com/home/docs",
            "url_tmp: https://example.com/tmp/release.mpp",
        ]
    )
    cleaned = sanitize_text(raw)

    assert "/home/runner/work/" not in cleaned
    assert "/home/alice/" not in cleaned
    assert "/Users/bob/" not in cleaned
    assert "/tmp/alwayslatest/" not in cleaned
    assert "/var/folders/" not in cleaned
    assert r"C:\Users\charlie" not in cleaned
    assert r"C:\Temp\alwayslatest" not in cleaned
    assert "<workspace> (JAR-adjacent)" in cleaned
    assert "https://example.com/home/docs" in cleaned
    assert "https://example.com/tmp/release.mpp" in cleaned
    assert scan_text(cleaned) == []


def test_resolve_ceiling_sanitizes_raw_excerpt_and_errors(monkeypatch, tmp_path: Path) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    cache_dir = tmp_path / "bundles"
    cache_dir.mkdir()
    cached_bundle = cache_dir / "patches-2.5.0.mpp"
    cached_bundle.write_bytes(b"mpp")

    monkeypatch.setattr(
        patch_ceiling,
        "list_releases",
        lambda repo: [
            {
                "tag_name": "v2.5.0",
                "prerelease": False,
                "draft": False,
                "assets": [
                    {
                        "name": "patches-2.5.0.mpp",
                        "size": cached_bundle.stat().st_size,
                        "browser_download_url": "https://example.test/patches-2.5.0.mpp",
                    }
                ],
            }
        ],
    )
    monkeypatch.setattr(
        patch_ceiling,
        "run_list_versions",
        lambda *a, **k: (SDMAIDSE_RUNNER_STDOUT, 0),
    )
    monkeypatch.setattr(
        patch_ceiling,
        "run_list_patches",
        lambda *a, **k: ("", 0),
    )

    ceiling = patch_ceiling.resolve_ceiling(
        "eu.darken.sdmse",
        repo="MorpheApp/morphe-patches",
        cli=fake_cli,
        java="/usr/bin/java",
        channels=("stable",),
        cache_dir=cache_dir,
    )

    assert "/home/runner/work/" not in ceiling.raw_excerpt
    assert ceiling.raw_excerpt.count("<workspace>") == 3
    assert ceiling.bundle is not None
    assert ceiling.to_dict()["bundle"]["path"] == "patches-2.5.0.mpp"
    assert scan_text(json.dumps(ceiling.to_dict())) == []


def test_to_json_sanitizes_notes_and_preserves_schema() -> None:
    record = FreshnessRecord(
        app="sdmaidse",
        package="eu.darken.sdmse",
        arch="universal",
        status=STATUS_BUILD,
        public={"version": "1.6.11"},
        ceiling=Ceiling(
            bundle=Bundle(
                source="stub/patches",
                channel="stable",
                tag="v1",
                url="https://example.test/p.mpp",
                sha256="0" * 64,
                path="/tmp/alwayslatest/bundles/p.mpp",
            ),
            versions=("1.6.11",),
            raw_excerpt=SDMAIDSE_RUNNER_STDOUT,
        ).to_dict(),
        target="1.6.11",
        notes=[
            "read bundle from /tmp/alwayslatest/bundles/p.mpp",
            r"local cache C:\Users\alice\AppData\Local\Temp\p.mpp",
        ],
    )
    payload = to_json([record], generated_at="2026-12-17T06:28:35Z")

    assert payload["schema"] == "alwayslatest/freshness@1"
    row = payload["apps"][0]
    assert row["ceiling"]["bundle"]["path"] == "p.mpp"
    assert "/tmp/" not in row["notes"][0]
    assert r"C:\Users\alice" not in row["notes"][1]
    assert scan_text(json.dumps(payload, indent=2)) == []


def test_check_hygiene_exits_zero_on_clean_freshness_and_release_notes(tmp_path: Path, capsys) -> None:
    payload = to_json(
        [
            FreshnessRecord(
                app="sdmaidse",
                package="eu.darken.sdmse",
                arch="universal",
                status=STATUS_BUILD,
                public={"version": "1.6.11"},
                ceiling=Ceiling(
                    bundle=Bundle(
                        source="stub/patches",
                        channel="stable",
                        tag="v1.0.0",
                        url="https://example.test/patches-1.0.0.mpp",
                        sha256="a" * 64,
                        path="/tmp/alwayslatest/bundles/patches-1.0.0.mpp",
                    ),
                    versions=("1.6.11",),
                    raw_excerpt=SDMAIDSE_RUNNER_STDOUT,
                ).to_dict(),
                target="1.6.11",
                built_version="1.6.11",
                notes=["newest public release matches patch ceiling"],
            )
        ],
        generated_at="2026-12-17T06:28:35Z",
        run_url="https://github.com/imsovikde/alwayslatest/actions/runs/49991806690",
        engine_version="1.0.0",
    )
    freshness_file = tmp_path / "freshness.json"
    freshness_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    notes_body = render_release_notes(
        payload,
        artifacts=[
            {
                "app": "sdmaidse",
                "name": "sdmaidse-universal-morphe-v1.6.11.apk",
                "size_bytes": 12_345_678,
                "sha256": "b" * 64,
            }
        ],
    )
    notes_file = tmp_path / "RELEASE_NOTES.md"
    notes_file.write_text(notes_body, encoding="utf-8")

    code = cli.main(["check-hygiene", str(freshness_file), str(notes_file)])
    out = capsys.readouterr().out

    assert code == 0
    assert "hygiene OK" in out


@pytest.mark.parametrize(
    ("content", "expected_rule"),
    [
        ("path: /home/runner/work/alwayslatest/alwayslatest/tools/morphe-data", "host_path_runner"),
        ("path: /home/alice/projects/alwayslatest", "host_path_unix_home"),
        ("path: /Users/bob/Desktop/alwayslatest", "host_path_unix_home"),
        ("path: /tmp/alwayslatest/bundles/patches-2.5.0.mpp", "host_path_unix_tmp"),
        ("path: /var/folders/ab/cdef1234/T/patches.mpp", "host_path_unix_tmp"),
        (r'{"path": "C:\\Users\\alice\\AppData\\Local\\Temp\\p.mpp"}', "host_path_windows"),
        (r"C:\Temp\alwayslatest\p.mpp", "host_path_windows"),
        ("contact: alice.dev@example.com", "personal_email"),
        ("token: ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ123456", "secret_github_token"),
        ("token: ghs_ABCDEFGHIJKLMNOPQRSTUVWXYZ123456", "secret_github_token"),
        ("token: github_pat_11ABCDEFG0123456789_abcdef0123456789", "secret_github_token"),
        ("key: AIzaSyD-ExampleKey1234567890abcdef", "secret_google_api_key"),
        ("Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9", "secret_bearer_token"),
        ("-----BEGIN RSA PRIVATE KEY-----", "secret_private_key"),
    ],
)
def test_check_hygiene_rejects_leaks_and_prints_file_and_rule(
    tmp_path: Path, capsys, content: str, expected_rule: str
) -> None:
    target = tmp_path / "dirty.txt"
    target.write_text(content + "\n", encoding="utf-8")

    code = cli.main(["check-hygiene", str(target)])
    out = capsys.readouterr().out

    assert code != 0
    assert str(target) in out
    assert expected_rule in out


def test_check_hygiene_exits_nonzero_on_missing_file(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "does-not-exist.json"
    code = cli.main(["check-hygiene", str(missing)])
    out = capsys.readouterr().out

    assert code != 0
    assert str(missing) in out


def test_build_workflow_runs_hygiene_gate_before_upload_without_continue_on_error() -> None:
    workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "build.yml").read_text(
        encoding="utf-8"
    )
    hygiene_cmd = "python -m engine check-hygiene out/freshness.json out/RELEASE_NOTES.md"
    upload_cmd = "gh release upload latest"

    hygiene_idx = workflow.index(hygiene_cmd)
    upload_idx = workflow.index(upload_cmd)
    assert hygiene_idx < upload_idx

    step_block = workflow[hygiene_idx - 120 : upload_idx]
    assert "continue-on-error" not in step_block
