"""Smoke tests for the CLI wiring.

Written after a real CI failure: ``cmd_freshness`` was still calling
``Path(args.cli)`` after ``--cli`` had gained a ``None`` default, so the whole
resolve job died with ``TypeError: expected str, bytes or os.PathLike object,
not NoneType`` — a bug no unit test could see because nothing executed the
command bodies.

These tests execute the commands with the network stubbed out.
"""

from __future__ import annotations

import json
from pathlib import Path

from engine import __main__ as cli
from engine.freshness import model as fm


def _stub_public(version: str):
    def _resolve(package: str, timeout: int = 45):
        return fmp(version)
    return _resolve


def fmp(version: str):
    from engine.freshness.model import PublicProbe, SourceProbe

    return PublicProbe(
        version=version,
        sources=(SourceProbe(name="stub", url="https://example.test", status=200, version=version),),
        agreement=1,
    )


def _stub_ceiling(version: str):
    from engine.freshness.model import Bundle, Ceiling

    def _resolve(package: str, **kwargs):
        return Ceiling(
            bundle=Bundle(
                source="stub/patches",
                channel="stable",
                tag="v1",
                url="https://example.test/p.mpp",
                sha256="0" * 64,
                path="/tmp/p.mpp",
            ),
            versions=(version,),
            raw_excerpt="stub",
        )

    return _resolve


def test_cli_default_is_none_and_resolves_to_a_path() -> None:
    args = cli.build_parser().parse_args(["freshness"])
    assert args.cli is None
    assert isinstance(cli._cli_path(None), Path)


def test_freshness_command_runs_with_the_default_cli(monkeypatch, tmp_path) -> None:
    from engine.freshness import patch_ceiling, public_version

    monkeypatch.setattr(public_version, "resolve_public", _stub_public("21.49.127"))
    monkeypatch.setattr(patch_ceiling, "resolve_ceiling", _stub_ceiling("21.35.448"))
    # cmd_freshness imports these into its own namespace.
    monkeypatch.setattr(cli, "resolve_public", _stub_public("21.49.127"))
    monkeypatch.setattr(cli, "resolve_ceiling", _stub_ceiling("21.35.448"))
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    out = tmp_path / "freshness.json"
    code = cli.main(["freshness", "--apps", "youtube", "--out", str(out)])

    assert code == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["schema"] == "alwayslatest/freshness@1"
    row = payload["apps"][0]
    assert row["status"] == fm.STATUS_BUILD
    assert row["target"] == "21.49.127", "the plan is the public release"
    assert row["built_version"] is None, "resolve has not built anything yet"
    assert row["mode"] == fm.MODE_FORCED
    assert row["fallback_version"] == "21.35.448"
    assert row["public"]["version"] == "21.49.127"


def test_freshness_without_an_app_list_covers_the_whole_catalogue(monkeypatch, tmp_path) -> None:
    """The default used to be three apps, and the code path was never executed.

    It crashed on the first run that asked for everything: ``catalog`` is a
    dict there, so ``for entry in catalog`` yielded strings and ``entry.app``
    raised AttributeError. This pins both the coverage and the shape.
    """
    from engine.config import load_catalog

    monkeypatch.setattr(cli, "resolve_public", _stub_public("1.2.3"))
    monkeypatch.setattr(cli, "resolve_ceiling", _stub_ceiling("1.2.3"))
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    out = tmp_path / "freshness.json"
    # An empty previous audit. Without it the fallback manifest of real
    # published builds makes a stub version of 1.2.3 look like a downgrade,
    # which is correct behaviour but not what this test is about.
    previous = tmp_path / "previous.json"
    previous.write_text(
        json.dumps({"schema": "alwayslatest/freshness@1", "apps": []}), encoding="utf-8"
    )
    assert cli.main(
        ["freshness", "--out", str(out), "--previous", str(previous)]
    ) == 0

    payload = json.loads(out.read_text(encoding="utf-8"))
    expected = {entry.app for entry in load_catalog()}
    got = {row["app"] for row in payload["apps"]}
    assert expected == got, f"missing from the default run: {sorted(expected - got)}"
    assert len(payload["apps"]) == len(expected)



def test_matrix_and_notes_run_off_the_same_payload(monkeypatch, tmp_path) -> None:
    from engine.freshness import to_json

    payload = to_json(
        [
            fm.FreshnessRecord(
                app="youtube",
                package="com.google.android.youtube",
                arch="universal",
                status=fm.STATUS_BUILD,
                public={"version": "21.49.127"},
                ceiling={"max_version": "21.35.448"},
                target="21.49.127",
                previous_version="21.35.448",
                mode=fm.MODE_FORCED,
                fallback_version="21.35.448",
            )
        ],
        generated_at="2026-12-11T00:00:00Z",
    )
    source = tmp_path / "freshness.json"
    source.write_text(json.dumps(payload), encoding="utf-8")

    matrix = tmp_path / "matrix.json"
    assert cli.main(["matrix", "--in", str(source), "--out", str(matrix)]) == 0
    include = json.loads(matrix.read_text(encoding="utf-8"))["include"]
    assert include[0]["app"] == "youtube"
    assert include[0]["target"] == "21.49.127"
    assert include[0]["fallback"] == "21.35.448"
    assert include[0]["previous"] == "21.35.448"
    assert include[0]["mode"] == "forced"

    notes = tmp_path / "notes.md"
    assert cli.main(["notes", "--in", str(source), "--out", str(notes)]) == 0
    body = notes.read_text(encoding="utf-8")
    assert "21.49.127" in body
    assert "## Attached in this run" in body

    # With an artifact present the body must state the mode and the bundle's
    # own ceiling, so "forced" is visible and not just claimed.
    assets = tmp_path / "assets.json"
    assets.write_text(
        json.dumps(
            [
                {
                    "app": "youtube",
                    "name": "youtube-universal-morphe-v21.49.127.apk",
                    "size_bytes": 200_000_000,
                    "sha256": "a" * 64,
                }
            ]
        ),
        encoding="utf-8",
    )
    assert cli.main(["notes", "--in", str(source), "--assets", str(assets), "--out", str(notes)]) == 0
    body = notes.read_text(encoding="utf-8")
    assert "`APKs 1`" in body
    assert "forced" in body
    assert "21.35.448" in body, "the bundle's own ceiling must be stated"


def test_a_regression_never_enters_the_build_matrix(monkeypatch, tmp_path) -> None:
    """Publish only from should_publish. A blocked app must not be rebuilt."""
    from engine.freshness import to_json

    payload = to_json(
        [
            fm.FreshnessRecord(
                app="youtube",
                package="com.google.android.youtube",
                arch="universal",
                status=fm.STATUS_REGRESSION,
                public={"version": "21.49.127"},
                ceiling={"max_version": "20.10.40"},
                built_version="21.35.448",
                behind="major+1",
            ),
            fm.FreshnessRecord(
                app="duolingo",
                package="com.duolingo",
                arch="arm64-v8a",
                status=fm.STATUS_FAILED,
                public={"version": "6.108.3"},
                ceiling={},
            ),
            fm.FreshnessRecord(
                app="reddit",
                package="com.reddit.frontpage",
                arch="universal",
                status=fm.STATUS_BUILD,
                public={"version": "2026.41.0"},
                ceiling={"max_version": "2026.41.0"},
                built_version="2026.41.0",
            ),
        ],
        generated_at="2026-12-11T00:00:00Z",
    )
    source = tmp_path / "freshness.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    matrix = tmp_path / "matrix.json"

    assert cli.main(["matrix", "--in", str(source), "--out", str(matrix)]) == 0
    include = json.loads(matrix.read_text(encoding="utf-8"))["include"]

    assert [row["app"] for row in include] == ["reddit"]
    assert include[0]["target"] == "2026.41.0"


def test_failed_app_never_claims_a_build(monkeypatch, tmp_path) -> None:
    """A FAILED row reported 'built 6.98.4, behind 0' for an unbuildable app."""
    from engine.freshness.model import Ceiling

    monkeypatch.setattr(cli, "resolve_public", _stub_public("6.108.3"))
    monkeypatch.setattr(
        cli,
        "resolve_ceiling",
        lambda package, **kwargs: Ceiling(
            bundle=None, error="bundle source hoo-dles/morphe-patches unreadable: HTTP 403"
        ),
    )
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    # Pretend the imported release page already holds duolingo 6.98.4.
    from engine.freshness import to_json

    prior = tmp_path / "prior.json"
    prior.write_text(
        json.dumps(
            to_json(
                [
                    fm.FreshnessRecord(
                        app="duolingo",
                        package="com.duolingo",
                        arch="arm64-v8a",
                        status="FAILED",
                        public={"version": "6.108.3"},
                        ceiling={},
                        built_version="6.98.4",
                    )
                ],
                generated_at="2026-12-10T00:00:00Z",
            )
        ),
        encoding="utf-8",
    )

    out = tmp_path / "freshness.json"
    code = cli.main(
        ["freshness", "--apps", "duolingo", "--previous", str(prior), "--out", str(out)]
    )
    assert code == 0
    row = json.loads(out.read_text(encoding="utf-8"))["apps"][0]

    assert row["status"] == fm.STATUS_FAILED
    assert row["built_version"] is None, "a FAILED row must not claim a built version"
    assert row["built_at"] is None
    assert row["previous_version"] == "6.98.4"
    assert row["behind"] is None, "no ceiling means no measured gap, not zero"


def test_existing_release_assets_use_the_shape_gh_returns(monkeypatch, tmp_path) -> None:
    """``gh release view --json assets`` calls the size ``size``.

    Passing it straight through rendered every held APK with a size of "-",
    and it also listed freshness.json and RELEASE_NOTES.md as if they were
    builds. The 2026-12-11 body announced "no APK was attached" above a release
    holding two, which is the same class of error.
    """
    from engine.freshness import to_json

    payload = to_json(
        [
            fm.FreshnessRecord(
                app="youtube",
                package="com.google.android.youtube",
                arch="universal",
                status=fm.STATUS_SKIP,
                public={"version": "21.49.127"},
                ceiling={"max_version": "21.35.448"},
            )
        ],
        generated_at="2026-12-12T00:00:00Z",
    )
    source = tmp_path / "freshness.json"
    source.write_text(json.dumps(payload), encoding="utf-8")

    existing = tmp_path / "existing.json"
    existing.write_text(
        json.dumps(
            {
                "assets": [
                    {"name": "youtube-universal-morphe-v21.35.448.apk", "size": 200_929_369},
                    {"name": "freshness.json", "size": 4096},
                    {"name": "RELEASE_NOTES.md", "size": 2048},
                ]
            }
        ),
        encoding="utf-8",
    )

    notes = tmp_path / "notes.md"
    assert cli.main(
        ["notes", "--in", str(source), "--existing", str(existing), "--out", str(notes)]
    ) == 0
    body = notes.read_text(encoding="utf-8")

    assert "## Held in the release, not rebuilt this run" in body
    assert "youtube-universal-morphe-v21.35.448.apk" in body
    assert "191.6 MB" in body, "the size comes from gh's `size`, not `size_bytes`"
    assert "freshness.json" not in body.split("## Held in the release")[1].split("## ")[0]


def _previous_audit(app: str, version: str, tmp_path) -> Path:
    from engine.freshness import to_json

    payload = to_json(
        [
            fm.FreshnessRecord(
                app=app,
                package="com.google.android.youtube",
                arch="universal",
                status=fm.STATUS_BUILD,
                public={"version": version},
                ceiling={"max_version": version},
                target=version,
                built_version=version,
            )
        ],
        generated_at="2026-12-12T00:00:00Z",
    )
    path = tmp_path / "previous.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_one_app_anomaly_does_not_withhold_the_other_apps(monkeypatch, tmp_path) -> None:
    """Three scheduled runs died here and the catalogue got nothing.

    Run 48934653158 wrote a complete 28-row plan and then returned 1 because
    twitter's *published* version string compared above its own public release.
    `needs: resolve` skipped the whole build matrix, so an anomaly about one row
    delivered nothing at all - twice in a row, plus a third run that died of the
    same comparison before it could be fixed.

    The row must still be recorded, and must still carry no target: that is what
    keeps `cmd_matrix` from building it.
    """
    monkeypatch.setattr(cli, "resolve_public", _stub_public("21.30.0"))
    monkeypatch.setattr(cli, "resolve_ceiling", _stub_ceiling("21.35.448"))
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    previous = _previous_audit("youtube", "21.35.448", tmp_path)
    out = tmp_path / "freshness.json"

    code = cli.main(
        ["freshness", "--apps", "youtube", "--previous", str(previous),
         "--out", str(out), "--force"]
    )

    assert code == 0, "one row's anomaly must not stop the run"
    row = json.loads(out.read_text(encoding="utf-8"))["apps"][0]
    assert row["status"] == fm.STATUS_REGRESSION
    assert row["target"] is None, "a refused row must never be planned"

    matrix = tmp_path / "matrix.json"
    assert cli.main(["matrix", "--in", str(out), "--out", str(matrix)]) == 0
    assert json.loads(matrix.read_text(encoding="utf-8"))["include"] == []


def test_strict_still_fails_a_manual_audit_on_the_same_rows(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(cli, "resolve_public", _stub_public("21.30.0"))
    monkeypatch.setattr(cli, "resolve_ceiling", _stub_ceiling("21.35.448"))
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    previous = _previous_audit("youtube", "21.35.448", tmp_path)
    out = tmp_path / "freshness.json"

    code = cli.main(
        ["freshness", "--apps", "youtube", "--previous", str(previous),
         "--out", str(out), "--force", "--strict"]
    )
    assert code == 1, "--strict is the opt-in audit gate"


def test_freshness_existing_assets_drops_deleted_apk_floor(monkeypatch, tmp_path) -> None:
    """Deleting a broken APK from the release clears its stale floor without editing freshness.json."""
    from engine.freshness import to_json

    prior_payload = to_json(
        [
            fm.FreshnessRecord(
                app="spotify",
                package="com.spotify.music",
                arch="arm64-v8a",
                status=fm.STATUS_BUILD,
                public={"version": "9.2.8.2987"},
                ceiling={"max_version": "9.2.8.2987"},
                target="9.2.8.2987",
                built_version="9.2.8.2987",
            ),
            fm.FreshnessRecord(
                app="youtube",
                package="com.google.android.youtube",
                arch="universal",
                status=fm.STATUS_BUILD,
                public={"version": "21.35.448"},
                ceiling={"max_version": "21.35.448"},
                target="21.35.448",
                built_version="21.35.448",
            ),
        ],
        generated_at="2026-12-16T00:00:00Z",
    )
    prior = tmp_path / "previous.json"
    prior.write_text(json.dumps(prior_payload), encoding="utf-8")

    # Live release still holds youtube, but spotify was deleted.
    existing_assets = tmp_path / "existing_assets.json"
    existing_assets.write_text(
        json.dumps(
            {
                "assets": [
                    {"name": "youtube-universal-morphe-v21.35.448.apk", "size": 200_000_000},
                    {"name": "freshness.json", "size": 4096},
                ]
            }
        ),
        encoding="utf-8",
    )

    versions = {
        "com.spotify.music": "9.2.4.2644",
        "com.google.android.youtube": "21.35.448",
    }
    monkeypatch.setattr(cli, "resolve_public", lambda pkg, timeout=45: fmp(versions[pkg]))
    monkeypatch.setattr(
        cli,
        "resolve_ceiling",
        lambda pkg, **kwargs: _stub_ceiling(versions[pkg])(pkg, **kwargs),
    )
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    out = tmp_path / "freshness.json"
    code = cli.main(
        [
            "freshness",
            "--apps",
            "spotify",
            "youtube",
            "--previous",
            str(prior),
            "--existing-assets",
            str(existing_assets),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    rows = {r["app"]: r for r in json.loads(out.read_text(encoding="utf-8"))["apps"]}
    assert rows["spotify"]["previous_version"] is None
    assert rows["spotify"]["status"] == fm.STATUS_BUILD
    assert rows["spotify"]["target"] == "9.2.4.2644"
    assert rows["youtube"]["previous_version"] == "21.35.448"
    assert rows["youtube"]["status"] == fm.STATUS_SKIP


def test_freshness_unreadable_existing_assets_preserves_floors(monkeypatch, tmp_path) -> None:
    """Missing or malformed --existing-assets must never wipe valid floors."""
    monkeypatch.setattr(cli, "resolve_public", _stub_public("9.2.4.2644"))
    monkeypatch.setattr(cli, "resolve_ceiling", _stub_ceiling("9.2.4.2644"))
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    prior = _previous_audit("spotify", "9.2.8.2987", tmp_path)
    out = tmp_path / "freshness.json"

    # Missing file
    code = cli.main(
        [
            "freshness",
            "--apps",
            "spotify",
            "--previous",
            str(prior),
            "--existing-assets",
            str(tmp_path / "missing.json"),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    row = json.loads(out.read_text(encoding="utf-8"))["apps"][0]
    assert row["previous_version"] == "9.2.8.2987"
    assert row["status"] == fm.STATUS_REGRESSION

    # Malformed JSON
    bad_assets = tmp_path / "bad.json"
    bad_assets.write_text("{not valid json", encoding="utf-8")
    code = cli.main(
        [
            "freshness",
            "--apps",
            "spotify",
            "--previous",
            str(prior),
            "--existing-assets",
            str(bad_assets),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    row = json.loads(out.read_text(encoding="utf-8"))["apps"][0]
    assert row["previous_version"] == "9.2.8.2987"
    assert row["status"] == fm.STATUS_REGRESSION


def test_default_bundle_repo_fallback_and_previous_version_propagation(monkeypatch, tmp_path) -> None:
    """DEFAULT_BUNDLE_REPO is used when CatalogEntry.bundle_repo is None, and previous floor propagates."""
    from types import SimpleNamespace
    from engine.config import CatalogEntry
    from engine.freshness import DEFAULT_BUNDLE_REPO

    entry = CatalogEntry(
        app="youtube",
        source="morphe",
        arches=("universal",),
        package="com.google.android.youtube",
        mirror="apkmirror",
        pinned_version=None,
        bundle_repo=None,
    )
    seen_repos: list[str] = []

    def _capture_ceiling(package: str, **kwargs):
        seen_repos.append(kwargs["repo"])
        return _stub_ceiling("21.49.127")(package, **kwargs)

    monkeypatch.setattr(cli, "load_catalog", lambda *a, **k: [entry])
    monkeypatch.setattr(cli, "resolve_public", _stub_public("21.49.127"))
    monkeypatch.setattr(cli, "resolve_ceiling", _capture_ceiling)
    monkeypatch.setattr(cli, "probe_mirrors", lambda *a, **k: ())
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    prior = _previous_audit("youtube", "21.35.448", tmp_path)
    out = tmp_path / "freshness.json"

    assert (
        cli.main(["freshness", "--apps", "youtube", "--previous", str(prior), "--out", str(out)])
        == 0
    )
    assert seen_repos == [DEFAULT_BUNDLE_REPO]

    # Verify cmd_matrix propagates previous floor unchanged.
    matrix = tmp_path / "matrix.json"
    assert cli.main(["matrix", "--in", str(out), "--out", str(matrix)]) == 0
    include = json.loads(matrix.read_text(encoding="utf-8"))["include"]
    assert include[0]["previous"] == "21.35.448"

    # Verify cmd_build uses DEFAULT_BUNDLE_REPO and propagates ALWAYSLATEST_PREVIOUS_VERSION.
    monkeypatch.setattr(cli, "DEFAULT_FRESHNESS", prior)
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    captured_env: dict[str, str] = {}

    def _fake_run(cmd, cwd=None, env=None, text=None):
        captured_env.update(env or {})
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(cli.subprocess, "run", _fake_run)
    assert cli.main(["build", "--app", "youtube"]) == 0
    assert seen_repos == [DEFAULT_BUNDLE_REPO, DEFAULT_BUNDLE_REPO]
    assert captured_env["ALWAYSLATEST_PREVIOUS_VERSION"] == "21.35.448"
    assert captured_env["ALWAYSLATEST_TARGET_VERSION"] == "21.49.127"


def test_doctor_fails_when_morphe_cli_missing(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")
    code = cli.main(
        ["--cli", str(tmp_path / "missing-morphe-cli.jar"), "doctor", "--offline", "--apps", "youtube"]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "morphe-cli    MISSING" in out
    assert "RESULT        BLOCKED" in out


def test_doctor_fails_on_unknown_requested_app(monkeypatch, tmp_path, capsys) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    code = cli.main(
        ["--cli", str(fake_cli), "doctor", "--offline", "--apps", "nonexistent-app"]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "nonexistent-app" in out
    assert "MISSING_PACKAGE" in out
    assert "RESULT        BLOCKED" in out


def test_doctor_reports_orphaned_sources_without_deleting_them(monkeypatch, tmp_path, capsys) -> None:
    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    code = cli.main(["--cli", str(fake_cli), "doctor", "--offline", "--apps", "youtube"])
    out = capsys.readouterr().out
    assert code == 0
    assert "sources/kveld9.json" in out
    assert "sources/prathxm-patches.json" in out
    assert (cli.ROOT / "sources" / "kveld9.json").exists()
    assert (cli.ROOT / "sources" / "prathxm-patches.json").exists()


def test_doctor_fails_when_configured_source_or_package_missing(monkeypatch, tmp_path, capsys) -> None:
    (tmp_path / "patch-config.json").write_text(
        json.dumps(
            {
                "patch_list": [
                    {"app_name": "alpha", "source": "missing-src"},
                    {"app_name": "beta", "source": "broken-src"},
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "arch-config.json").write_text("[]", encoding="utf-8")
    (tmp_path / "apps" / "apkmirror").mkdir(parents=True)
    (tmp_path / "apps" / "apkmirror" / "beta.json").write_text(
        json.dumps({"package": "com.example.beta"}), encoding="utf-8"
    )
    (tmp_path / "sources").mkdir(parents=True)
    # Only a CLI entry, no resolvable bundle_repo
    (tmp_path / "sources" / "broken-src.json").write_text(
        json.dumps([{"user": "MorpheApp", "repo": "morphe-cli"}]), encoding="utf-8"
    )
    (tmp_path / "sources" / "orphan.json").write_text("[]", encoding="utf-8")

    fake_cli = tmp_path / "morphe-cli.jar"
    fake_cli.write_bytes(b"jar")
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "find_java", lambda: "/usr/bin/java")

    code = cli.main(["--cli", str(fake_cli), "doctor", "--offline"])
    out = capsys.readouterr().out
    assert code == 1
    assert "alpha: missing package configuration" in out
    assert "alpha: missing sources/missing-src.json" in out
    assert "beta: sources/broken-src.json has no resolvable bundle_repo" in out
    assert "sources/orphan.json" in out
    assert "RESULT        BLOCKED" in out
