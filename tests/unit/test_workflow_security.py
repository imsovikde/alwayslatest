"""Static security checks for GitHub Actions workflows and APK signing.

All checks run 100% offline using only the Python standard library.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from src import __main__ as src
from src import utils

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"

_EXPRESSION_RE = re.compile(r"\$\{\{.*?\}\}")
_USES_RE = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)")
_SHA_PIN_RE = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
_KEY_VAL_RE = re.compile(r"^(\s*)(?:-\s+)?([A-Za-z0-9_-]+):\s*(.*?)\s*$")


def _workflow_files() -> list[Path]:
    files = sorted(WORKFLOWS_DIR.glob("*.yml"))
    assert files, f"No workflow files found under {WORKFLOWS_DIR}"
    return files


def _extract_run_blocks(text: str) -> list[tuple[int, str]]:
    """Return (1-based start line, script text) for every `run:` block in YAML."""
    lines = text.splitlines()
    blocks: list[tuple[int, str]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", line)
        if not m:
            i += 1
            continue
        base_indent = len(m.group(1))
        if line.lstrip().startswith("- "):
            # `- run:` aligns the key at base_indent + 2
            key_indent = base_indent + 2
        else:
            key_indent = base_indent
        rest = m.group(2).strip()
        start_line = i + 1
        if rest and not rest.startswith(("|", ">")):
            # Single-line run command
            blocks.append((start_line, rest))
            i += 1
            continue
        # Block scalar (`|` or `>`): collect all subsequent indented or blank lines
        i += 1
        body_lines: list[str] = []
        while i < len(lines):
            cur = lines[i]
            if cur.strip() == "":
                body_lines.append("")
                i += 1
                continue
            cur_indent = len(cur) - len(cur.lstrip(" "))
            if cur_indent <= key_indent:
                break
            body_lines.append(cur)
            i += 1
        blocks.append((start_line, "\n".join(body_lines)))
    return blocks


def _parse_permissions(text: str) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """Extract top-level permissions and per-job permissions using stdlib only."""
    lines = text.splitlines()
    top_perms: dict[str, str] = {}
    job_perms: dict[str, dict[str, str]] = {}

    def _read_mapping(start_idx: int, parent_indent: int) -> tuple[dict[str, str], int]:
        mapping: dict[str, str] = {}
        idx = start_idx
        while idx < len(lines):
            raw = lines[idx]
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                idx += 1
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if indent <= parent_indent:
                break
            m = re.match(r"^\s*([A-Za-z0-9_-]+):\s*([^\s#]+)", raw)
            if m:
                mapping[m.group(1)] = m.group(2)
            idx += 1
        return mapping, idx

    in_jobs = False
    current_job: str | None = None
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0:
            if stripped.startswith("permissions:"):
                val = stripped.split(":", 1)[1].strip()
                if val:
                    top_perms["*"] = val
                    i += 1
                else:
                    top_perms, i = _read_mapping(i + 1, 0)
                continue
            in_jobs = stripped == "jobs:"
            current_job = None
            i += 1
            continue
        if in_jobs and indent == 2:
            m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", raw)
            if m:
                current_job = m.group(1)
            i += 1
            continue
        if in_jobs and current_job and indent == 4 and stripped.startswith("permissions:"):
            val = stripped.split(":", 1)[1].strip()
            if val:
                job_perms[current_job] = {"*": val}
                i += 1
            else:
                job_perms[current_job], i = _read_mapping(i + 1, 4)
            continue
        i += 1
    return top_perms, job_perms


def _extract_job_sections(text: str) -> dict[str, str]:
    """Split a workflow file's `jobs:` block into `{job_id: raw_text}`."""
    lines = text.splitlines()
    jobs: dict[str, list[str]] = {}
    in_jobs = False
    current_job: str | None = None
    for line in lines:
        if line and not line.startswith(" ") and not line.startswith("#"):
            in_jobs = line.strip() == "jobs:"
            current_job = None
            continue
        if in_jobs:
            m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
            if m:
                current_job = m.group(1)
                jobs[current_job] = [line]
                continue
            if current_job is not None:
                jobs[current_job].append(line)
    return {name: "\n".join(body) for name, body in jobs.items()}


def _extract_steps(job_text: str) -> list[dict[str, str]]:
    """Extract raw step text and name for each step in a job section."""
    lines = job_text.splitlines()
    steps: list[dict[str, str]] = []
    in_steps = False
    current: list[str] | None = None
    for line in lines:
        if re.match(r"^    steps:\s*$", line):
            in_steps = True
            continue
        if not in_steps:
            continue
        if re.match(r"^    [A-Za-z0-9_-]+:", line):
            break
        if re.match(r"^      - ", line):
            if current is not None:
                steps.append(_summarize_step(current))
            current = [line]
        elif current is not None:
            current.append(line)
    if current is not None:
        steps.append(_summarize_step(current))
    return steps


def _summarize_step(step_lines: list[str]) -> dict[str, str]:
    raw = "\n".join(step_lines)
    name = ""
    uses = ""
    for line in step_lines:
        m_name = re.match(r"^\s*(?:-\s+)?name:\s*(.+?)\s*$", line)
        if m_name and not name:
            name = m_name.group(1)
        m_uses = _USES_RE.match(line)
        if m_uses and not uses:
            uses = m_uses.group(1)
    return {"name": name, "uses": uses, "raw": raw}


def test_zero_expressions_in_run_blocks() -> None:
    """No workflow `run:` block may interpolate `${{ ... }}` directly into shell."""
    violations: list[str] = []
    for wf in _workflow_files():
        text = wf.read_text(encoding="utf-8")
        for line_no, script in _extract_run_blocks(text):
            for match in _EXPRESSION_RE.finditer(script):
                violations.append(f"{wf.name}:L{line_no}: {match.group(0)}")
    assert violations == [], "Found expression interpolation in run blocks:\n" + "\n".join(violations)


def test_all_actions_pinned_to_commit_sha() -> None:
    """Every `uses:` reference across all workflows must pin to a 40-char commit SHA."""
    unpinned: list[str] = []
    total_uses = 0
    for wf in _workflow_files():
        for line_no, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), start=1):
            m = _USES_RE.match(line)
            if not m:
                continue
            ref = m.group(1)
            if ref.startswith("./"):
                continue
            total_uses += 1
            if not _SHA_PIN_RE.match(ref):
                unpinned.append(f"{wf.name}:L{line_no}: {ref}")
    assert total_uses >= 20, f"Expected at least 20 action references, found {total_uses}"
    assert unpinned == [], "Found unpinned action references:\n" + "\n".join(unpinned)


def test_least_privilege_permissions() -> None:
    """Every workflow declares explicit top-level permissions with no unused write scopes."""
    expected_workflows = {"build.yml", "tests.yml", "watchdog.yml"}
    actual_workflows = {wf.name for wf in _workflow_files()}
    assert expected_workflows.issubset(actual_workflows)

    for wf in _workflow_files():
        text = wf.read_text(encoding="utf-8")
        top_perms, job_perms = _parse_permissions(text)
        assert top_perms, f"{wf.name} is missing an explicit top-level permissions block"
        assert top_perms.get("issues") != "write", f"{wf.name} must not grant issues: write"
        for job_name, perms in job_perms.items():
            assert perms.get("issues") != "write", f"{wf.name}:{job_name} must not grant issues: write"

        if wf.name == "build.yml":
            assert top_perms == {"contents": "read"}, f"build.yml top-level perms: {top_perms}"
            write_jobs = {j for j, p in job_perms.items() if p.get("contents") == "write"}
            assert write_jobs == {"publish", "keepalive"}, (
                f"Only publish and keepalive may grant contents: write; got {write_jobs}"
            )
        elif wf.name == "tests.yml":
            assert top_perms == {"contents": "read"}, f"tests.yml top-level perms: {top_perms}"
            assert not job_perms, f"tests.yml jobs should not elevate permissions: {job_perms}"
        elif wf.name == "watchdog.yml":
            assert top_perms == {"actions": "write", "contents": "read"}, (
                f"watchdog.yml top-level perms: {top_perms}"
            )


def test_signing_keystore_secret_scoped_and_cleaned_up() -> None:
    """SIGNING_KEYSTORE_B64 is step-scoped, written with 077 umask, and deleted with if: always()."""
    build_text = (WORKFLOWS_DIR / "build.yml").read_text(encoding="utf-8")
    jobs = _extract_job_sections(build_text)
    build_job = jobs["build"]

    # Job header (before `steps:`) must not declare SIGNING_KEYSTORE_B64.
    job_header = build_job.split("    steps:", 1)[0]
    assert "SIGNING_KEYSTORE_B64" not in job_header, (
        "SIGNING_KEYSTORE_B64 must not be declared at build job env scope"
    )

    steps = _extract_steps(build_job)
    restore_steps = [s for s in steps if s["name"] == "Restore signing key"]
    assert len(restore_steps) == 1
    restore_raw = restore_steps[0]["raw"]
    assert "SIGNING_KEYSTORE_B64: ${{ secrets.SIGNING_KEYSTORE_B64 }}" in restore_raw
    assert "umask 077" in restore_raw
    assert "release.jks" in restore_raw

    build_idx = next(i for i, s in enumerate(steps) if s["name"] == "Build")
    cleanup_steps = [
        (i, s)
        for i, s in enumerate(steps)
        if i > build_idx and "rm -f release.jks" in s["raw"]
    ]
    assert cleanup_steps, "Missing cleanup step after Build to remove release.jks"
    _, cleanup = cleanup_steps[0]
    assert re.search(r"^\s*if:\s*always\(\)\s*$", cleanup["raw"], re.MULTILINE), (
        "Keystore cleanup step must run with `if: always()`"
    )


def test_build_invariants_preserved() -> None:
    """Monotonic version floor stays wired and core steps never add continue-on-error."""
    build_text = (WORKFLOWS_DIR / "build.yml").read_text(encoding="utf-8")
    jobs = _extract_job_sections(build_text)

    # ALWAYSLATEST_PREVIOUS_VERSION must remain set on the Build step.
    build_steps = _extract_steps(jobs["build"])
    build_step = next(s for s in build_steps if s["name"] == "Build")
    assert "ALWAYSLATEST_PREVIOUS_VERSION: ${{ matrix.previous }}" in build_step["raw"]

    # No continue-on-error on core resolve, build, or publish steps.
    # (The pre-existing `outcome-*` download-artifact step in publish is allowed
    # because all-skip runs produce no outcome artifacts.)
    for job_name in ("resolve", "build", "publish"):
        for step in _extract_steps(jobs[job_name]):
            if "continue-on-error" not in step["raw"]:
                continue
            if (
                job_name == "publish"
                and step["uses"].startswith("actions/download-artifact@")
                and "pattern: outcome-*" in step["raw"]
            ):
                continue
            pytest.fail(
                f"Unexpected continue-on-error in build.yml:{job_name} step {step['name'] or step['uses']}"
            )


def test_apksigner_uses_env_password_references(monkeypatch, tmp_path) -> None:
    """_sign_apk passes env:KEYSTORE_PASS and env:KEY_PASS rather than CLI pass: arguments."""
    captured: dict[str, object] = {}

    def fake_run_process(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return ""

    monkeypatch.setattr(utils, "run_process", fake_run_process)

    src._sign_apk(
        apksigner="/usr/bin/apksigner",
        keystore_path=tmp_path / "release.jks",
        keystore_pass="super-secret-store-pass",
        key_alias="release-alias",
        key_pass="super-secret-key-pass",
        input_apk=tmp_path / "in.apk",
        output_apk=tmp_path / "out.apk",
        extra=["--min-sdk-version", "21"],
    )

    cmd = captured["command"]
    assert isinstance(cmd, list)
    assert "--ks-pass" in cmd
    assert cmd[cmd.index("--ks-pass") + 1] == "env:KEYSTORE_PASS"
    assert "--key-pass" in cmd
    assert cmd[cmd.index("--key-pass") + 1] == "env:KEY_PASS"
    assert all("super-secret-store-pass" not in arg for arg in cmd)
    assert all("super-secret-key-pass" not in arg for arg in cmd)
    assert all(not arg.startswith("pass:") for arg in cmd)

    kwargs = captured["kwargs"]
    assert isinstance(kwargs, dict)
    env = kwargs["env"]
    assert env["KEYSTORE_PASS"] == "super-secret-store-pass"
    assert env["KEY_PASS"] == "super-secret-key-pass"


def test_run_process_env_and_no_password_leak_on_failure(tmp_path) -> None:
    """Failing _sign_apk passes env passwords to apksigner and leaks no password in CalledProcessError."""
    secret_store = "StorePass!999"
    secret_key = "KeyPass!888"
    marker = tmp_path / "seen_env.txt"
    fake_signer = tmp_path / "fake_apksigner.py"
    fake_signer.write_text(
        f"#!{sys.executable}\n"
        "import os, pathlib, sys\n"
        f"pathlib.Path({str(marker)!r}).write_text(\n"
        "    f\"{os.environ.get('KEYSTORE_PASS')}|{os.environ.get('KEY_PASS')}\",\n"
        "    encoding='utf-8',\n"
        ")\n"
        "print('simulated apksigner failure')\n"
        "sys.exit(2)\n",
        encoding="utf-8",
    )
    fake_signer.chmod(0o755)

    with pytest.raises(subprocess.CalledProcessError) as exc_info:
        src._sign_apk(
            apksigner=fake_signer,
            keystore_path=tmp_path / "release.jks",
            keystore_pass=secret_store,
            key_alias="release",
            key_pass=secret_key,
            input_apk=tmp_path / "in.apk",
            output_apk=tmp_path / "out.apk",
        )
    assert exc_info.value.returncode == 2
    assert marker.read_text(encoding="utf-8") == f"{secret_store}|{secret_key}"
    rendered = f"{exc_info.value} {exc_info.value.cmd} {exc_info.value.output}"
    assert secret_store not in rendered
    assert secret_key not in rendered
