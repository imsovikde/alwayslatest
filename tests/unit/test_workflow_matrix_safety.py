"""Regression tests for workflow expression binding and matrix field validation.

Ensures `.github/workflows/build.yml` never interpolates `${{ ... }}` directly
into Bash `run:` blocks and that `engine/__main__.py:cmd_matrix` enforces a
strict character allowlist before writing `build_matrix.json`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from engine import __main__ as cli
from engine.config import ROOT, CatalogEntry
from engine.freshness import model as fm, to_json

BUILD_WORKFLOW = ROOT / ".github" / "workflows" / "build.yml"


def _extract_run_blocks(workflow_text: str) -> list[tuple[int, str]]:
    """Extract all `run:` script bodies from a GitHub Actions YAML file.

    Uses indentation-based parsing so the test runs offline without PyYAML.
    Returns `(start_line_1_indexed, script_body)` tuples.
    """
    lines = workflow_text.splitlines()
    blocks: list[tuple[int, str]] = []
    i = 0
    while i < len(lines):
        match = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", lines[i])
        if not match:
            i += 1
            continue
        indent = len(match.group(1))
        rest = match.group(2).strip()
        start_line = i + 1
        if rest and not rest.startswith(("|", ">")):
            blocks.append((start_line, rest))
            i += 1
            continue

        body_lines: list[str] = []
        i += 1
        while i < len(lines):
            line = lines[i]
            if line.strip() == "":
                body_lines.append("")
                i += 1
                continue
            line_indent = len(line) - len(line.lstrip(" "))
            if line_indent <= indent:
                break
            body_lines.append(line)
            i += 1
        blocks.append((start_line, "\n".join(body_lines)))
    return blocks


def test_build_workflow_has_no_expression_interpolation_in_run_blocks() -> None:
    text = BUILD_WORKFLOW.read_text(encoding="utf-8")
    run_blocks = _extract_run_blocks(text)
    assert len(run_blocks) >= 10, "expected to parse all run: blocks in build.yml"

    offenders: list[str] = []
    for line_no, body in run_blocks:
        for expr in re.findall(r"\$\{\{[^}]*\}\}", body):
            offenders.append(f"line {line_no}: {expr}")

    assert not offenders, (
        "build.yml must bind expressions via env: instead of interpolating into run:: "
        + ", ".join(offenders)
    )


def test_resolve_freshness_step_binds_inputs_and_splits_apps_safely() -> None:
    text = BUILD_WORKFLOW.read_text(encoding="utf-8")
    assert "APPS: ${{ github.event.inputs.apps }}" in text
    assert "FORCE_INPUT: ${{ github.event.inputs.force }}" in text
    assert "IFS=' ' read -r -a app_list <<< \"$APPS\"" in text
    assert '"${app_list[@]}"' in text


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
@pytest.mark.parametrize(
    ("apps", "force_input", "expected_args"),
    [
        ("", "", ["freshness", "--force"]),
        ("", "true", ["freshness", "--force"]),
        ("", "false", ["freshness"]),
        ("   ", "true", ["freshness", "--force"]),
        ("youtube youtube-music", "true", ["freshness", "--apps", "youtube", "youtube-music", "--force"]),
        ("youtube youtube-music", "false", ["freshness", "--apps", "youtube", "youtube-music"]),
        ("youtube*", "true", ["freshness", "--apps", "youtube*", "--force"]),
    ],
)
def test_resolve_freshness_bash_splitting_handles_edge_cases(
    tmp_path: Path, apps: str, force_input: str, expected_args: list[str]
) -> None:
    # Create a matching file in cwd to prove globs like `youtube*` are never expanded.
    (tmp_path / "youtube-canary-file").write_text("x", encoding="utf-8")
    recorded = tmp_path / "args.json"
    script = f"""
set -euo pipefail
capture() {{
  {json.dumps(sys.executable)} -c 'import json, sys; open(sys.argv[1], "w").write(json.dumps(sys.argv[2:]))' {json.dumps(str(recorded))} "$@"
}}
FORCE_ARGS=()
if [ "$FORCE_INPUT" = "false" ]; then
  echo "forced builds disabled for this dispatch"
else
  FORCE_ARGS=(--force)
fi
IFS=' ' read -r -a app_list <<< "$APPS"
if [ "${{#app_list[@]}}" -eq 0 ]; then
  capture freshness "${{FORCE_ARGS[@]}}"
else
  capture freshness --apps "${{app_list[@]}}" "${{FORCE_ARGS[@]}}"
fi
"""
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=str(tmp_path),
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "APPS": apps, "FORCE_INPUT": force_input},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.returncode == 0
    assert json.loads(recorded.read_text(encoding="utf-8")) == expected_args


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_env_bound_injection_payload_creates_no_canary(tmp_path: Path) -> None:
    canary = tmp_path / "canary-pwned"
    apps_payload = f'youtube"; touch "{canary}" #'
    target_payload = f'21.49.127"; touch "{canary}" #'

    script = """
set -euo pipefail
IFS=' ' read -r -a app_list <<< "$APPS"
printf '%s\n' "${app_list[@]}" > /dev/null
echo "plan: app=$APP_NAME target=$TARGET fallback=$FALLBACK mode=$MODE" > /dev/null
outcome="outcomes/outcome-$APP_NAME.json"
echo "::error::no verifiable APK produced for $APP_NAME" > /dev/null
"""
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=str(tmp_path),
        env={
            "PATH": "/usr/bin:/bin",
            "APPS": apps_payload,
            "APP_NAME": apps_payload,
            "TARGET": target_payload,
            "FALLBACK": target_payload,
            "MODE": "forced",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.returncode == 0
    assert not canary.exists(), "injection payload must never execute commands"


@pytest.mark.parametrize(
    ("target", "fallback"),
    [
        ("21.49.127", "21.35.448"),
        ("21.49.127-googleplay", "21.35.448-release"),
        ("6.108.3.Stable", None),
        ("2026.41.0+build", "2026.40.0+build.1"),
    ],
)
def test_cmd_matrix_allows_valid_android_version_suffixes(
    tmp_path: Path, target: str, fallback: str | None
) -> None:
    payload = to_json(
        [
            fm.FreshnessRecord(
                app="youtube",
                package="com.google.android.youtube",
                arch="universal",
                status=fm.STATUS_BUILD,
                public={"version": target},
                ceiling={"max_version": fallback or target},
                target=target,
                mode=fm.MODE_FORCED if fallback else fm.MODE_NATIVE,
                fallback_version=fallback,
            )
        ],
        generated_at="2026-12-11T00:00:00Z",
    )
    source = tmp_path / "freshness.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    out = tmp_path / "build_matrix.json"

    assert cli.main(["matrix", "--in", str(source), "--out", str(out)]) == 0
    include = json.loads(out.read_text(encoding="utf-8"))["include"]
    assert include[0]["target"] == target
    assert include[0]["fallback"] == fallback


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("app", 'youtube"; touch "/tmp/canary" #'),
        ("package", "com.google.youtube;id"),
        ("target", '21.49.127"; touch "/tmp/canary" #'),
        ("target", "21.49.127$(id)"),
        ("target", "21.49.127`id`"),
        ("target", "21.49.127\n21.49.128"),
        ("target", "21.49.127\n"),
        ("fallback", "21.35.448 && id"),
        ("previous", "21.35.448; id"),
        ("mode", "forced;id"),
        ("arch", "arm64-v8a | cat"),
    ],
)
def test_cmd_matrix_rejects_shell_metacharacters(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], field: str, bad_value: str
) -> None:
    row = {
        "app": "youtube",
        "package": "com.google.android.youtube",
        "arch": "universal",
        "status": fm.STATUS_BUILD,
        "target": "21.49.127",
        "fallback_version": "21.35.448",
        "previous_version": "21.35.448",
        "mode": fm.MODE_FORCED,
    }
    row_key = {"fallback": "fallback_version", "previous": "previous_version"}.get(field, field)
    row[row_key] = bad_value

    source = tmp_path / "freshness.json"
    source.write_text(json.dumps({"schema": "alwayslatest/freshness@1", "apps": [row]}), encoding="utf-8")
    out = tmp_path / "build_matrix.json"

    code = cli.main(["matrix", "--in", str(source), "--out", str(out)])
    assert code != 0
    assert not out.exists(), "invalid matrix must not be written to disk"
    assert field in capsys.readouterr().err


def test_cmd_matrix_rejects_invalid_source_from_catalog(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        cli,
        "load_catalog",
        lambda: [
            CatalogEntry(
                app="youtube",
                source="morphe;id",
                arches=("universal",),
                package="com.google.android.youtube",
                mirror="apkpure",
                pinned_version=None,
            )
        ],
    )
    payload = to_json(
        [
            fm.FreshnessRecord(
                app="youtube",
                package="com.google.android.youtube",
                arch="universal",
                status=fm.STATUS_BUILD,
                public={"version": "21.49.127"},
                ceiling={"max_version": "21.49.127"},
                target="21.49.127",
            )
        ],
        generated_at="2026-12-11T00:00:00Z",
    )
    source = tmp_path / "freshness.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    out = tmp_path / "build_matrix.json"

    code = cli.main(["matrix", "--in", str(source), "--out", str(out)])
    assert code != 0
    assert not out.exists()
    assert "source" in capsys.readouterr().err
