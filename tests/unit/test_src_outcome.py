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


def test_a_build_that_applies_no_patch_at_all_is_refused() -> None:
    """--continue-on-error exits 0 with an output file when every patch missed.

    Without this guard a mirror serving the wrong variant produced a stock APK
    that the audit would label BUILD.
    """
    reason = src._none_applied(0, 12)
    assert reason is not None
    assert "12 failed patch" in reason
    assert "unpatched" in reason


def test_one_applied_patch_clears_the_zero_patch_guard() -> None:
    """The floor is one applied patch, not a quality judgement."""
    assert src._none_applied(1, 200) is None


def test_no_patch_lines_is_not_a_zero_patch_build() -> None:
    assert src._none_applied(0, 0) is None


def test_the_download_plan_keeps_the_latest_retry() -> None:
    """The retry was documented and unreachable: the downgrade guard cut it.

    Without it, an app whose exact release is not mirrored is skipped even
    though APKPure serves a slightly older one (pinterest: Play 14.35.0,
    APKPure 14.25.0). That older build is published as PATCH_GAP, never BUILD.
    """
    assert src._download_plan("14.35.0") == ["14.35.0", None]
    assert src._download_plan(None) == [None]


def test_a_bundle_that_moved_backwards_is_not_built() -> None:
    """paresh's sdmse bundle tops out at 1.7.3-rc0; the release holds 2.2.3-rc0.

    Publishing the older build would replace a newer one in the release, and the
    old guard raised SystemExit, which reached the workflow as exit 1 and turned
    a fact about the bundle into a red job.
    """
    assert src._below_published("1.7.3-rc0", "2.2.3-rc0")
    assert src._below_published("1.7.3", "2.2.3")


def test_a_suffixed_release_is_the_same_version_not_older() -> None:
    """The built APK reports 4.10.36-googleplay for the target 4.10.36."""
    assert not src._below_published("4.10.36-googleplay", "4.10.36")
    assert not src._below_published("4.10.36", "4.10.36")


def test_no_previous_build_is_never_a_downgrade() -> None:
    assert not src._below_published("2.2.3", None)
    assert not src._below_published(None, "2.2.3")


def test_a_release_name_with_spaces_becomes_a_filename() -> None:
    """Discord and Netflix versions carry spaces; release assets may not.

    Run 48924196086 uploaded both, GitHub rewrote the spaces to dots, and the
    prune step deleted them as unmatched, so the release body advertised 24
    APKs while the release held 22.
    """
    assert src._artifact_version("351.11 - Stable") == "351.11_-_Stable"
    assert src._artifact_version("9.95.0 build 3 74836") == "9.95.0_build_3_74836"
    assert " " not in src._artifact_version("9.95.0 build 3 74836")
    assert " " not in src._artifact_version("351.11 - Stable")


def test_an_ordinary_version_is_left_alone() -> None:
    assert src._artifact_version("2026.49.0") == "2026.49.0"
    assert src._artifact_version("4.10.36-googleplay") == "4.10.36-googleplay"
    assert src._artifact_version("18.8.3.1022711984-release-arm64-v8a") == (
        "18.8.3.1022711984-release"
    )


def _telemetry_output(applied: int, failed: int) -> str:
    lines = [f"INFO: Applied: Patch{i}" for i in range(applied)]
    lines += [f"ERROR: Failed: Patch{i}" for i in range(failed)]
    return "\n".join(lines)


def test_the_abort_path_counts_and_refuses(monkeypatch, tmp_path) -> None:
    """The 2026-12-11 forced run aborted, and the old code never saw its counts.

    ``run_process`` raises before returning, so counting only after a clean
    call left the guard unreachable on the one path it exists for.
    """
    monkeypatch.setenv("ALWAYSLATEST_FORCE", "1")
    monkeypatch.setenv("ALWAYSLATEST_OUTCOME", str(tmp_path / "outcome.json"))
    monkeypatch.chdir(tmp_path)
    input_apk = tmp_path / "in.apk"
    output_apk = tmp_path / "out.apk"
    input_apk.write_bytes(b"in")
    output_apk.write_bytes(b"out")

    with pytest.raises(SystemExit) as exc:
        src._review_patch_telemetry(
            "youtube",
            _telemetry_output(8, 126),
            "21.49.127",
            input_apk,
            output_apk,
        )

    assert exc.value.code == 4
    written = json.loads((tmp_path / "outcome.json").read_text(encoding="utf-8"))
    assert written["status"] == "PATCH_FAILED"
    assert written["status"] != "BUILT"
    assert (written["patches_applied"], written["patches_total"]) == (8, 134)
    assert "8 of 134" in written["reason"]
    assert not input_apk.exists(), "a refused artifact must not survive"
    assert not output_apk.exists()


def test_a_healthy_forced_abort_records_counts_and_does_not_refuse(monkeypatch, tmp_path) -> None:
    """A real patch failure at 51% applied is still just a patch failure."""
    monkeypatch.setenv("ALWAYSLATEST_FORCE", "1")
    monkeypatch.setenv("ALWAYSLATEST_OUTCOME", str(tmp_path / "outcome.json"))
    monkeypatch.chdir(tmp_path)

    src._review_patch_telemetry(
        "youtube",
        _telemetry_output(132, 126),
        "21.35.448",
        tmp_path / "in.apk",
        tmp_path / "out.apk",
    )

    written = json.loads((tmp_path / "outcome.json").read_text(encoding="utf-8"))
    assert written.get("status") == "FAILED", "the caller decides the status"
    assert written["patches_applied"] == 132


def test_the_abort_reason_is_one_line_not_a_stack_trace_tail() -> None:
    """The published gap said 'nitialized / Caused by: kotlin...'."""
    output = (
        "INFO: Applied: Seekbar\n"
        "ERROR: Patching aborted: Rebuilding APK failed: at res/values/arrays.xml [line = 263]\n"
        "Unexpected array value: <item>@string/morphe_double_tap_length_3s</item>\n"
        "Caused by: kotlin.UninitializedPropertyAccessException: lateinit property locales\n"
    )
    reason = src._abort_reason(output, RuntimeError("exit 1"))
    assert reason.startswith("the patcher aborted: Rebuilding APK failed")
    assert "\n" not in reason


def test_a_failed_run_without_an_abort_line_uses_the_first_error() -> None:
    output = "INFO: Applied: Seekbar\nERROR: Unsupported version 21.49.127\nnoise\n"
    assert src._abort_reason(output, "x") == "ERROR: Unsupported version 21.49.127"
