"""Offline unit tests for .github/scripts/watchdog.py."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

WATCHDOG_PATH = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "watchdog.py"


def _load_watchdog():
    spec = importlib.util.spec_from_file_location("watchdog", WATCHDOG_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


watchdog = _load_watchdog()

NOW = datetime(2026, 12, 17, 4, 30, tzinfo=timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _run(
    *,
    status: str = "completed",
    conclusion: str | None = "success",
    age_hours: float = 2.0,
    branch: str = "main",
    event: str = "workflow_dispatch",
    title: str = "build",
) -> dict:
    return {
        "status": status,
        "conclusion": conclusion,
        "createdAt": _iso(NOW - timedelta(hours=age_hours)),
        "headBranch": branch,
        "event": event,
        "displayTitle": title,
    }


def _mock_gh_runs(monkeypatch: pytest.MonkeyPatch, runs: list[dict]) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(cmd, *, capture_output, text, check):
        calls.append(list(cmd))
        if cmd[:3] == ["gh", "run", "list"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(runs), stderr="")
        if cmd[:3] == ["gh", "workflow", "run"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(watchdog.subprocess, "run", fake_run)
    monkeypatch.setattr(watchdog.time, "sleep", lambda _: None)
    monkeypatch.delenv("FORCE", raising=False)
    return calls


def test_branch_run_within_20h_does_not_suppress_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(monkeypatch, [_run(branch="feature/test", age_hours=2.0)])
    assert watchdog.main(now=lambda: NOW) == 0
    assert calls[0] == [
        "gh",
        "run",
        "list",
        "--workflow",
        "build.yml",
        "--branch",
        "main",
        "--limit",
        "20",
        "--json",
        "status,conclusion,createdAt,headBranch,event,displayTitle",
    ]
    assert calls[1] == ["gh", "workflow", "run", "build.yml", "--ref", "main"]


def test_dry_run_within_20h_does_not_suppress_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(monkeypatch, [_run(title="build [dry-run]", age_hours=2.0)])
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 2
    assert calls[1] == ["gh", "workflow", "run", "build.yml", "--ref", "main"]


def test_partial_run_within_20h_does_not_suppress_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(monkeypatch, [_run(title="build [partial]", age_hours=2.0)])
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 2
    assert calls[1] == ["gh", "workflow", "run", "build.yml", "--ref", "main"]


def test_dry_run_partial_combined_does_not_suppress_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(monkeypatch, [_run(title="build [dry-run] [partial]", age_hours=1.0)])
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 2


def test_active_partial_run_does_not_suppress_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(
        monkeypatch,
        [_run(status="in_progress", conclusion=None, title="build [partial]", age_hours=0.2)],
    )
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 2


def test_active_full_main_run_suppresses_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(
        monkeypatch,
        [_run(status="in_progress", conclusion=None, event="schedule", title="build", age_hours=0.5)],
    )
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 1


def test_recent_scheduled_main_run_suppresses_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(monkeypatch, [_run(event="schedule", title="build", age_hours=4.0)])
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 1


def test_recent_full_manual_main_run_suppresses_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(monkeypatch, [_run(event="workflow_dispatch", title="build", age_hours=3.0)])
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 1


def test_stale_full_main_run_triggers_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(monkeypatch, [_run(event="schedule", title="build", age_hours=24.0)])
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 2
    assert calls[1] == ["gh", "workflow", "run", "build.yml", "--ref", "main"]


def test_force_true_dispatches_despite_recent_full_run(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(monkeypatch, [_run(event="schedule", title="build", age_hours=2.0)])
    monkeypatch.setenv("FORCE", "true")
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 2
    assert calls[1] == ["gh", "workflow", "run", "build.yml", "--ref", "main"]


def test_force_true_still_respects_active_full_run(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _mock_gh_runs(
        monkeypatch,
        [_run(status="queued", conclusion=None, event="schedule", title="build", age_hours=0.1)],
    )
    monkeypatch.setenv("FORCE", "true")
    assert watchdog.main(now=lambda: NOW) == 0
    assert len(calls) == 1


def test_gh_retries_transient_error_and_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0
    sleeps: list[float] = []

    def flaky_run(cmd, *, capture_output, text, check):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise subprocess.CalledProcessError(1, cmd, stderr="HTTP 502: Bad Gateway")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(watchdog.subprocess, "run", flaky_run)
    out = watchdog.gh("run", "list", sleep=sleeps.append)
    assert out == "ok"
    assert attempts == 3
    assert sleeps == [10, 20]


def test_gh_raises_after_retry_exhaustion(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0
    sleeps: list[float] = []

    def always_fail(cmd, *, capture_output, text, check):
        nonlocal attempts
        attempts += 1
        raise subprocess.CalledProcessError(1, cmd, stderr="HTTP 502: Bad Gateway")

    monkeypatch.setattr(watchdog.subprocess, "run", always_fail)
    with pytest.raises(subprocess.CalledProcessError):
        watchdog.gh("run", "list", sleep=sleeps.append)

    assert attempts == 3
    assert sleeps == [10, 20]
