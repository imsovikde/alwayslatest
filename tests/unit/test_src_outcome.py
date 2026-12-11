"""The exit codes the build workflow branches on.

``build.yml`` distinguishes four outcomes and only one of them is an error:
0 built, 3 nothing obtainable, 4 patches did not apply, anything else failed.
If those numbers drift, the fallback stops firing and a forced build that
failed silently becomes a red job with no explanation.
"""

from __future__ import annotations

import json

import pytest

from src import __main__ as src


@pytest.fixture(autouse=True)
def _isolated_outcome(monkeypatch, tmp_path):
    path = tmp_path / "outcome.json"
    monkeypatch.setenv("ALWAYSLATEST_OUTCOME", str(path))
    monkeypatch.setenv("APP_NAME", "youtube")
    monkeypatch.delenv("ALWAYSLATEST_FORCE", raising=False)
    src._OUTCOME.clear()
    src._OUTCOME.update({"status": "FAILED", "reason": "no attempt recorded", "app": "youtube"})
    yield path
    src._OUTCOME.clear()
    src._OUTCOME.update({"status": "FAILED", "reason": "no attempt recorded", "app": "youtube"})


def test_built_is_zero() -> None:
    src._set_outcome(status="BUILT")
    assert src._outcome_exit_code() == 0


def test_patch_gap_is_zero_because_an_apk_was_published() -> None:
    src._set_outcome(status="PATCH_GAP")
    assert src._outcome_exit_code() == 0


def test_skip_is_three_and_spends_nothing() -> None:
    src._set_outcome(status="SKIP", reason="no mirror served 21.49.127")
    assert src._outcome_exit_code() == 3


def test_patch_failed_is_four_and_triggers_the_fallback() -> None:
    src._set_outcome(status="PATCH_FAILED", reason="Failed to apply patch: Hide ads")
    assert src._outcome_exit_code() == 4


def test_unrecognised_status_is_one() -> None:
    src._set_outcome(status="FAILED")
    assert src._outcome_exit_code() == 1


def test_the_outcome_file_is_what_the_workflow_reads(_isolated_outcome) -> None:
    src._set_outcome(status="PATCH_FAILED", target="21.49.127", reason="boom")
    src._write_outcome()
    written = json.loads(_isolated_outcome.read_text(encoding="utf-8"))
    assert written["status"] == "PATCH_FAILED"
    assert written["target"] == "21.49.127"
    assert written["app"] == "youtube"


def test_both_bundles_reporting_the_same_patch_counts_once() -> None:
    """The CLI is handed two bundles; each prints its own Applied:/Failed: line."""
    output = (
        "INFO: Applied: Seekbar\n"
        "ERROR: Failed: Hide ads\n"
        "INFO: Applied: Seekbar\n"
        "ERROR: Failed: Hide ads\n"
    )
    applied, failed = src._patch_results(output)
    assert applied == ["Seekbar"]
    assert failed == ["Hide ads"]


def test_a_lowercase_failed_line_is_still_a_failure() -> None:
    output = "ERROR: Failed: Theme\nFailed to apply patch: Wide search bar\n"
    assert set(src._patch_results(output)[1]) == {"Theme", "Wide search bar"}


def test_a_forced_run_that_applies_a_handful_is_refused() -> None:
    """YouTube 21.49.127 applied 8 of 134 on 2026-12-11; that is not patched."""
    shortfall = src._forced_shortfall(8, 126)
    assert shortfall is not None
    assert "8 of 134" in shortfall
    assert "6%" in shortfall


def test_a_forced_run_that_applies_most_patches_is_allowed() -> None:
    """The bundle's own ceiling applied 132 of 258 (51%) and built fine."""
    assert src._forced_shortfall(132, 126) is None


def test_silence_is_not_judged() -> None:
    """A CLI that prints no per-patch lines is not evidence of a bad build."""
    assert src._forced_shortfall(0, 0) is None
