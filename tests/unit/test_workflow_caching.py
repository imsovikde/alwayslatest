"""Workflow contract tests for pip caching, morphe-cli sharing, and error guards."""

from __future__ import annotations

from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
BUILD_WORKFLOW = ROOT / ".github" / "workflows" / "build.yml"
TESTS_WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _strip_inline_comment(value: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(value):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double and (idx == 0 or value[idx - 1].isspace()):
            return value[:idx].rstrip()
    return value.rstrip()


def _parse_workflow_jobs(path: Path) -> dict[str, dict[str, Any]]:
    """Parse top-level jobs and their steps from a GitHub Actions workflow YAML.

    Uses only the Python standard library so offline unit tests never require
    PyYAML to be added to ``requirements.txt``.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    jobs: dict[str, dict[str, Any]] = {}

    # Locate the top-level `jobs:` section.
    i = 0
    while i < len(lines) and lines[i].rstrip() != "jobs:":
        i += 1
    assert i < len(lines), f"no top-level jobs: section in {path}"
    i += 1

    current_job: str | None = None
    in_steps = False
    steps_indent = -1
    current_step: dict[str, Any] | None = None
    step_field_indent = -1

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue

        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0:
            break

        # Job definition at indent 2 (e.g. `  resolve:`).
        if indent == 2 and stripped.endswith(":"):
            current_job = stripped[:-1].strip()
            jobs[current_job] = {"steps": [], "continue-on-error": None}
            in_steps = False
            current_step = None
            i += 1
            continue

        if current_job is None:
            i += 1
            continue

        # Job-level fields at indent 4.
        if indent == 4:
            if stripped == "steps:":
                in_steps = True
                steps_indent = 6
                current_step = None
                i += 1
                continue
            in_steps = False
            current_step = None
            if stripped.startswith("continue-on-error:"):
                val = _unquote(_strip_inline_comment(stripped.split(":", 1)[1]))
                jobs[current_job]["continue-on-error"] = val
            i += 1
            continue

        if not in_steps:
            i += 1
            continue

        # New step item at indent 6 (`      - ...`).
        if indent == steps_indent and stripped.startswith("- "):
            current_step = {}
            jobs[current_job]["steps"].append(current_step)
            step_field_indent = steps_indent + 2
            rest = stripped[2:].strip()
            if ":" in rest:
                key, val = rest.split(":", 1)
                key = key.strip()
                val = _strip_inline_comment(val).strip()
                if val in ("|", ">", "|-", ">-"):
                    block_lines: list[str] = []
                    i += 1
                    while i < len(lines):
                        b_raw = lines[i]
                        b_stripped = b_raw.strip()
                        if not b_stripped:
                            block_lines.append("")
                            i += 1
                            continue
                        b_indent = len(b_raw) - len(b_raw.lstrip(" "))
                        if b_indent <= step_field_indent:
                            break
                        block_lines.append(b_raw[step_field_indent + 2 :] if len(b_raw) >= step_field_indent + 2 else b_stripped)
                        i += 1
                    current_step[key] = "\n".join(block_lines)
                    continue
                current_step[key] = _unquote(val)
            i += 1
            continue

        # Step-level field at indent 8 (`        key: value`).
        if current_step is not None and indent == step_field_indent and ":" in stripped:
            key, val = stripped.split(":", 1)
            key = key.strip()
            val = _strip_inline_comment(val).strip()

            if val in ("|", ">", "|-", ">-"):
                block_lines = []
                i += 1
                while i < len(lines):
                    b_raw = lines[i]
                    b_stripped = b_raw.strip()
                    if not b_stripped:
                        block_lines.append("")
                        i += 1
                        continue
                    b_indent = len(b_raw) - len(b_raw.lstrip(" "))
                    if b_indent <= step_field_indent:
                        break
                    block_lines.append(b_raw[step_field_indent + 2 :] if len(b_raw) >= step_field_indent + 2 else b_stripped)
                    i += 1
                current_step[key] = "\n".join(block_lines)
                continue

            if val == "":
                # Nested mapping (e.g. `with:` or `env:`).
                nested: dict[str, str] = {}
                i += 1
                while i < len(lines):
                    n_raw = lines[i]
                    n_stripped = n_raw.strip()
                    if not n_stripped or n_stripped.startswith("#"):
                        i += 1
                        continue
                    n_indent = len(n_raw) - len(n_raw.lstrip(" "))
                    if n_indent <= step_field_indent:
                        break
                    if n_indent == step_field_indent + 2 and ":" in n_stripped:
                        nk, nv = n_stripped.split(":", 1)
                        nk = nk.strip()
                        nv = _strip_inline_comment(nv).strip()
                        if nv in ("|", ">", "|-", ">-"):
                            nb_lines: list[str] = []
                            i += 1
                            while i < len(lines):
                                nb_raw = lines[i]
                                nb_stripped = nb_raw.strip()
                                if not nb_stripped:
                                    nb_lines.append("")
                                    i += 1
                                    continue
                                nb_indent = len(nb_raw) - len(nb_raw.lstrip(" "))
                                if nb_indent <= n_indent:
                                    break
                                nb_lines.append(nb_stripped)
                                i += 1
                            nested[nk] = "\n".join(nb_lines)
                            continue
                        nested[nk] = _unquote(nv)
                    i += 1
                current_step[key] = nested
                continue

            current_step[key] = _unquote(val)
            i += 1
            continue

        i += 1

    return jobs


def _steps_using(job: dict[str, Any], action_prefix: str) -> list[dict[str, Any]]:
    return [s for s in job["steps"] if str(s.get("uses", "")).startswith(action_prefix)]


def test_pip_cache_enabled_on_all_pip_installing_jobs() -> None:
    expected_cached_jobs = {
        BUILD_WORKFLOW: {"build", "publish"},
        TESTS_WORKFLOW: {"unit", "live"},
    }

    for workflow_path, expected_jobs in expected_cached_jobs.items():
        jobs = _parse_workflow_jobs(workflow_path)
        pip_jobs = {
            name
            for name, job in jobs.items()
            if any("pip install" in str(step.get("run", "")) for step in job["steps"])
        }
        assert pip_jobs == expected_jobs, f"{workflow_path.name}: unexpected pip-installing jobs {pip_jobs}"

        for job_name in pip_jobs:
            setup_steps = _steps_using(jobs[job_name], "actions/setup-python@v5")
            assert len(setup_steps) == 1, f"{workflow_path.name}:{job_name} missing actions/setup-python@v5"
            with_cfg = setup_steps[0].get("with", {})
            assert with_cfg.get("cache") == "pip", f"{workflow_path.name}:{job_name} must set cache: 'pip'"
            assert (
                with_cfg.get("cache-dependency-path") == "requirements.txt"
            ), f"{workflow_path.name}:{job_name} must set cache-dependency-path: requirements.txt"


def test_resolve_job_does_not_install_pytest_or_pip_packages() -> None:
    jobs = _parse_workflow_jobs(BUILD_WORKFLOW)
    resolve_steps = jobs["resolve"]["steps"]
    for step in resolve_steps:
        run_cmd = str(step.get("run", ""))
        assert "pip install" not in run_cmd, f"resolve must not run pip install: {step}"
        assert "pytest" not in run_cmd, f"resolve must not install or invoke pytest: {step}"
        assert step.get("name") != "Install test dependencies"


def test_morphe_cli_cached_by_release_tag_in_resolve_and_live() -> None:
    targets = [
        (BUILD_WORKFLOW, "resolve"),
        (TESTS_WORKFLOW, "live"),
    ]
    for workflow_path, job_name in targets:
        job = _parse_workflow_jobs(workflow_path)[job_name]
        steps = job["steps"]

        tag_steps = [
            s
            for s in steps
            if "gh release view" in str(s.get("run", "")) and "MorpheApp/morphe-cli" in str(s.get("run", ""))
        ]
        assert len(tag_steps) == 1, f"{workflow_path.name}:{job_name} must resolve MorpheApp/morphe-cli tag"
        tag_step_id = tag_steps[0].get("id")
        assert tag_step_id, f"{workflow_path.name}:{job_name} tag lookup step must define an id"

        cache_steps = _steps_using(job, "actions/cache@v4")
        assert len(cache_steps) == 1, f"{workflow_path.name}:{job_name} must use actions/cache@v4"
        cache_step = cache_steps[0]
        cache_id = cache_step.get("id")
        assert cache_id, f"{workflow_path.name}:{job_name} cache step must define an id"
        cache_with = cache_step.get("with", {})
        assert cache_with.get("path") == "tools/morphe-cli.jar"
        assert cache_with.get("key") == f"morphe-cli-${{{{ steps.{tag_step_id}.outputs.tag }}}}"

        tag_ref = f"${{{{ steps.{tag_step_id}.outputs.tag }}}}"
        download_steps = [
            s
            for s in steps
            if (
                ("gh release download" in str(s.get("run", "")) and "MorpheApp/morphe-cli" in str(s.get("run", "")))
                or "fetch-patcher.sh" in str(s.get("run", ""))
            )
        ]
        assert len(download_steps) == 1, f"{workflow_path.name}:{job_name} must have conditional morphe-cli download"
        assert tag_ref in str(download_steps[0].get("run", "")), (
            f"{workflow_path.name}:{job_name} download step must pin resolved tag {tag_ref}"
        )
        cond = str(download_steps[0].get("if", ""))
        assert f"steps.{cache_id}.outputs.cache-hit != 'true'" in cond


def test_morphe_cli_shared_as_artifact_between_resolve_and_build() -> None:
    jobs = _parse_workflow_jobs(BUILD_WORKFLOW)

    # resolve uploads tools/morphe-cli.jar as `morphe-cli` and logs sha256sum unconditionally.
    resolve_steps = jobs["resolve"]["steps"]
    morphe_uploads = [
        s
        for s in _steps_using(jobs["resolve"], "actions/upload-artifact@v4")
        if s.get("with", {}).get("name") == "morphe-cli"
    ]
    assert len(morphe_uploads) == 1
    upload_with = morphe_uploads[0]["with"]
    assert upload_with.get("path") == "tools/morphe-cli.jar"
    assert upload_with.get("if-no-files-found") == "error"
    assert str(upload_with.get("retention-days")) == "1"

    resolve_sha_steps = [
        s
        for s in resolve_steps
        if "sha256sum tools/morphe-cli.jar" in str(s.get("run", "")) and "if" not in s
    ]
    assert len(resolve_sha_steps) == 1, "resolve must unconditionally log sha256sum tools/morphe-cli.jar"

    # build downloads `morphe-cli` artifact into `tools`, never calls `gh release download`, and logs sha256sum.
    build_steps = jobs["build"]["steps"]
    morphe_downloads = [
        s
        for s in _steps_using(jobs["build"], "actions/download-artifact@v4")
        if s.get("with", {}).get("name") == "morphe-cli"
    ]
    assert len(morphe_downloads) == 1
    assert morphe_downloads[0]["with"].get("path") == "tools"
    assert "continue-on-error" not in morphe_downloads[0]

    for step in build_steps:
        run_cmd = str(step.get("run", ""))
        assert "gh release download" not in run_cmd, "build must not call gh release download"
        assert "fetch-patcher.sh" not in run_cmd, "build must not call fetch-patcher.sh"

    build_sha_steps = [
        s for s in build_steps if "sha256sum tools/morphe-cli.jar" in str(s.get("run", ""))
    ]
    assert len(build_sha_steps) == 1, "build must log sha256sum tools/morphe-cli.jar"


def test_no_new_continue_on_error_entries() -> None:
    # tests.yml must have zero continue-on-error entries.
    tests_jobs = _parse_workflow_jobs(TESTS_WORKFLOW)
    for job_name, job in tests_jobs.items():
        assert job["continue-on-error"] is None, f"tests.yml:{job_name} must not set continue-on-error"
        for step in job["steps"]:
            assert "continue-on-error" not in step, f"tests.yml:{job_name} step must not set continue-on-error"

    # build.yml must have zero continue-on-error entries in resolve/build, only
    # the pre-existing outcome-* artifact download in publish, and only the
    # upstream keepalive tag step (outside the resolve -> verify -> publish path).
    build_jobs = _parse_workflow_jobs(BUILD_WORKFLOW)
    for job_name, job in build_jobs.items():
        assert job["continue-on-error"] is None, f"build.yml:{job_name} must not set continue-on-error"
        coe_steps = [s for s in job["steps"] if "continue-on-error" in s]
        if job_name == "publish":
            assert len(coe_steps) == 1
            assert coe_steps[0].get("uses") == "actions/download-artifact@v4"
            assert coe_steps[0].get("with", {}).get("pattern") == "outcome-*"
        elif job_name == "keepalive":
            assert len(coe_steps) == 1
            assert coe_steps[0].get("name") == "Write and remove a throwaway tag"
        else:
            assert coe_steps == [], f"build.yml:{job_name} must not have continue-on-error steps"
