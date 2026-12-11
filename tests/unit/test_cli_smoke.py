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
    assert row["status"] == fm.STATUS_PATCH_GAP
    assert row["built_version"] == "21.35.448"
    assert row["public"]["version"] == "21.49.127"


def test_matrix_and_notes_run_off_the_same_payload(monkeypatch, tmp_path) -> None:
    from engine.freshness import to_json

    payload = to_json(
        [
            fm.FreshnessRecord(
                app="youtube",
                package="com.google.android.youtube",
                arch="universal",
                status=fm.STATUS_PATCH_GAP,
                public={"version": "21.49.127"},
                ceiling={"max_version": "21.35.448"},
                built_version="21.35.448",
                behind="minor+14",
            )
        ],
        generated_at="2026-12-11T00:00:00Z",
    )
    source = tmp_path / "freshness.json"
    source.write_text(json.dumps(payload), encoding="utf-8")

    matrix = tmp_path / "matrix.json"
    assert cli.main(["matrix", "--in", str(source), "--out", str(matrix)]) == 0
    assert json.loads(matrix.read_text(encoding="utf-8"))["include"][0]["app"] == "youtube"

    notes = tmp_path / "notes.md"
    assert cli.main(["notes", "--in", str(source), "--out", str(notes)]) == 0
    body = notes.read_text(encoding="utf-8")
    assert "21.49.127" in body and "21.35.448" in body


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
