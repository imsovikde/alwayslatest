import json
import logging
import re
from sys import exit
from pathlib import Path
from os import environ, getenv
import subprocess
from dotenv import load_dotenv

load_dotenv()

from src import (
    utils,
    downloader
)


def _sign_apk(
    apksigner: str | Path,
    keystore_path: str | Path,
    keystore_pass: str,
    key_alias: str,
    key_pass: str,
    input_apk: str | Path,
    output_apk: str | Path,
    extra: list[str] | None = None,
) -> str | None:
    """Sign an APK with apksigner, passing passwords via child process env."""
    sign_env = {
        **environ,
        "KEYSTORE_PASS": keystore_pass,
        "KEY_PASS": key_pass,
    }
    return utils.run_process(
        [
            str(apksigner), "sign", "--verbose",
            *(extra or []),
            "--ks", str(keystore_path),
            "--ks-pass", "env:KEYSTORE_PASS",
            "--key-pass", "env:KEY_PASS",
            "--ks-key-alias", key_alias,
            "--in", str(input_apk), "--out", str(output_apk),
        ],
        capture=True,
        stream=True,
        env=sign_env,
    )

def _should_retry_with_older_version(output: str | None) -> bool:
    """Detect common patterns that indicate the chosen app version is not
    actually compatible with the selected patches (fingerprint mismatch, etc.)."""
    if not output:
        return False
    t = output.lower()
    return (
        "failed to match the fingerprint" in t
        or "patch.patchexception" in t
        or ("fingerprint" in t and "failed" in t)
        or "patching aborted" in t
    )

# --- AlwaysLatest: machine-readable build outcome ------------------------
# The workflow has to tell three failures apart, and an exit code cannot carry
# it: the newest release could not be downloaded (skip, spend nothing), the
# patches did not apply to it (fall back to the newest supported version), or
# something else broke (fail). So the outcome is written to a file.
_OUTCOME: dict = {
    "status": "FAILED",
    "reason": "no attempt recorded",
    "app": getenv("APP_NAME"),
    "mode": "forced" if getenv("ALWAYSLATEST_FORCE") == "1" else "native",
}


def _set_outcome(**fields):
    _OUTCOME.update(fields)


def _write_outcome():
    path = getenv("ALWAYSLATEST_OUTCOME")
    if not path:
        return
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(_OUTCOME, indent=2), encoding="utf-8")


def _outcome_exit_code() -> int:
    # STOCK exits 4 like PATCH_FAILED: a fallback may still exist, and the
    # workflow decides what to do with a run that produced nothing usable.
    return {
        "BUILT": 0,
        "PATCH_GAP": 0,
        "SKIP": 3,
        "PATCH_FAILED": 4,
        "STOCK": 4,
    }.get(_OUTCOME.get("status"), 1)


def _failed_patch_names() -> list[str]:
    """Patches the CLI reported as failed for this app, from the build record."""
    record = Path("build_records/failed_patches.json")
    if not record.exists():
        return []
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return list(data.get(getenv("APP_NAME") or "", []))


#: What the patcher says about each patch: "INFO: Applied: Seekbar" and
#: "ERROR: Failed: Seekbar". Counting them is the only measured signal of
#: whether a run applied anything. The previous matcher looked for "FAILED:"
#: and therefore never matched the CLI's real wording.
_PATCH_APPLIED_RE = re.compile(r"INFO: Applied: (.+?)\s*$")
_PATCH_FAILED_RE = re.compile(
    r"(?:ERROR: Failed|FAILED|Failed to apply patch):\s*(.+?)\s*$", re.IGNORECASE
)

#: A forced run points the bundle's fingerprints at a release the bundle was
#: not written against, so some patches will miss. That is expected. Applying a
#: handful and losing the rest is not a patched app, it is an unpatched app with
#: a new version number.
#:
#: Measured on 2026-12-11, YouTube: 21.49.127 forced applied 8 of 134 patches
#: (6%) while its bundle ceiling 21.35.448 applied 132 of 258 (51%). That run
#: happened to abort while rebuilding resources a skipped patch was supposed to
#: add, so the fallback fired by luck. A slightly different failure would have
#: published a 6%-patched APK labelled BUILD at the newest version.
FORCE_MIN_APPLIED_RATIO = 0.35


def _patch_results(output: str) -> tuple[list[str], list[str]]:
    """Patches the CLI reported as applied and as failed, deduplicated.

    Both bundles passed on the command line contribute lines for the same
    patch, so a raw count would double every number.
    """
    applied: dict[str, None] = {}
    failed: dict[str, None] = {}
    for line in (output or "").splitlines():
        match = _PATCH_APPLIED_RE.search(line)
        if match:
            applied.setdefault(match.group(1).strip(), None)
            continue
        match = _PATCH_FAILED_RE.search(line)
        if match:
            failed.setdefault(match.group(1).strip(), None)
    return list(applied), list(failed)


def _forced_shortfall(applied: int, failed: int) -> str | None:
    """Why a forced result must not be published, or ``None`` if it may.

    Silence is not evidence of success and it is not evidence of failure: a CLI
    that prints no per-patch lines (a different patcher, a changed log format)
    yields ``None``, and the rebuild's own result decides.
    """
    total = applied + failed
    if total == 0:
        return None
    ratio = applied / total
    if ratio >= FORCE_MIN_APPLIED_RATIO:
        return None
    return (
        f"the forced build applied {applied} of {total} patches ({ratio:.0%}); "
        f"the bundle's fingerprints do not match this release, so the result "
        f"would be an unpatched app carrying the newest version number"
    )


def _none_applied(applied: int, failed: int) -> str | None:
    """A build that applied no patch at all is a stock app with a new label.

    This holds for every run, not only forced ones. A native build can be
    handed an APK the bundle does not recognise just as easily: a mirror can
    serve a different variant or a different app under the requested package,
    and ``--continue-on-error`` then skips every patch while still exiting 0
    with an output file. Silence (no per-patch lines) is not judged here;
    only a run that reported failures and applied none.
    """
    if applied == 0 and failed > 0:
        return (
            f"the patcher reported {failed} failed patch(es) and applied none; "
            f"the output would be an unpatched app"
        )
    return None


def _stock_only(applied: list[str], injected: list[str] | None) -> str | None:
    """Why a build that applied only the injected global patch is stock.

    Every app is handed at least one patch the engine injects by download
    source: "Change installer source", or "Disable Play Store updates" for a
    Play download. The bundle is supposed to contribute the rest.

    On 2026-12-14 pinterest, truecaller, brave, spotify and youtube each
    reported ``Applying 1 patches...`` and that one was the injected patch:
    every patch in their bundle had been filtered out as incompatible with the
    version that was obtained, ``--continue-on-error`` exited 0, and a stock
    APK was published. truecaller's row even said ``BUILD``. Changing the
    installer attribution is not patching an app, so there is nothing to
    publish and the job must say so instead.
    """
    if not applied or not injected:
        return None
    injected_names = {name.strip() for name in injected if name and name.strip()}
    if not injected_names:
        return None
    if {name.strip() for name in applied} <= injected_names:
        names = ", ".join(sorted(injected_names))
        return (
            f"the patch bundle has no patch that applies to this release; only "
            f"the engine-injected {names} would apply, which leaves a stock app"
        )
    return None


def _record_failed_patches(app_name: str, output: str):
    """Record the patches the CLI reported as failed for this app."""
    failed_patches = _patch_results(output)[1]
    if not failed_patches:
        return

    out_path = Path("build_records/failed_patches.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if out_path.exists():
        try:
            data = json.loads(out_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data[app_name] = failed_patches
    out_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _review_patch_telemetry(
    app_name,
    output,
    version,
    input_apk,
    output_apk,
    injected: list[str] | None = None,
) -> None:
    """Count what the CLI reported and refuse a run that did almost nothing.

    Runs on both the clean-exit and the abort path. The abort path is the one
    that matters: ``run_process`` raises before returning, so counting only
    after a successful call meant the guard never saw the run it was written
    for — the 2026-12-11 forced YouTube attempt aborted during the rebuild and
    the numbers were lost.

    ``injected`` is the list of patches the engine adds itself. A result whose
    applied set is contained in that list is a stock app, whatever the exit
    code says.
    """
    applied, failed = _patch_results(output)
    _record_failed_patches(app_name, output)
    _set_outcome(
        patches_applied=len(applied),
        patches_failed=len(failed),
        patches_total=len(applied) + len(failed),
    )
    # Durable now, not at process exit: the refusal below is a fact the release
    # page reads, and it must survive a caller that swallows SystemExit.
    _write_outcome()

    stock = _stock_only(applied, injected)
    if stock:
        shortfall = stock
    elif getenv("ALWAYSLATEST_FORCE") != "1":
        shortfall = _none_applied(len(applied), len(failed))
    else:
        shortfall = _none_applied(len(applied), len(failed)) or _forced_shortfall(
            len(applied), len(failed)
        )
    if not shortfall:
        return

    logging.error(f"[alwayslatest] refusing result: {shortfall}")
    for path in (input_apk, output_apk):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    _set_outcome(
        status="STOCK" if stock else "PATCH_FAILED",
        target=version,
        reason=shortfall,
    )
    _write_outcome()
    raise SystemExit(4)
            

def _abort_reason(output: str, fallback: object = "patching failed") -> str:
    """A single-line reason for a failed patch run, not the tail of a stack trace.

    The previous code took the last 600 characters of the CLI output, so the
    published gap read ``nitialized / Caused by: kotlin...`` — mid-word, several
    lines, and inside a Markdown table cell.
    """
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]

    for line in lines:
        if "patching aborted" in line.lower():
            detail = line.split("Patching aborted:", 1)[-1].strip()
            return f"the patcher aborted: {detail}"[:400]

    for line in lines:
        if line.startswith("ERROR:") and len(line) > len("ERROR:"):
            return line[:400]

    return str(fallback or "patching failed")[:400]


def _download_plan(target: str | None) -> list[str | None]:
    """Which versions to ask the mirrors for, in order.

    The exact target comes first. The vendor's own "latest" is a second
    attempt, because APKPure lags Play by a release for some apps: pinterest is
    14.35.0 on Play and 14.25.0 on APKPure. Without that second attempt the app
    is skipped even though a buildable release exists.

    A "latest" result older than the target cannot be published as fresh:
    ``apply_outcomes`` compares the built version with the public release and
    records PATCH_GAP with the measured distance when it is behind.

    The guard against descending used to truncate this list to one entry, so
    the retry described in the comments never actually ran.
    """
    if not target:
        return [None]
    return [target, None]


def _artifact_version(version: str) -> str:
    """The version as it may appear in an artifact filename.

    Discord's versionName is ``351.11 - Stable`` and Netflix's is
    ``9.95.0 build 3 74836``. Spaces are not safe in a release asset name:
    GitHub rewrote them to dots on upload, the prune step compared its dotted
    name against the local one, and deleted the asset the run had just
    uploaded. One asset per app, and the name on disk is the name on the
    release.
    """
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", utils.strip_arch_suffix(version))
    return cleaned.strip("_") or "unknown"


def _below_published(version: str | None, previous: str | None) -> bool:
    """True when ``version`` is older than the build the release already holds.

    Two real cases from 2026-12-12: paresh's sdmse bundle tops out at
    ``1.7.3-rc0`` while the release holds ``2.2.3-rc0``, and a mirror can serve
    an older APK than the version it was asked for. Neither may overwrite a
    newer build, and neither is an infrastructure failure.
    """
    if not version or not previous:
        return False
    from engine.freshness.version import lt

    return lt(utils.strip_arch_suffix(version), previous)


def _served_newer(version: str | None, requested: str | None) -> bool:
    """True when a mirror served a release above the one that was asked for.

    The download plan's second entry is the vendor's "latest", and it exists
    only for mirror lag: APKPure can be a release behind Play, and an older
    build is published as a ``PATCH_GAP``. A *newer* one is never the version
    that was asked for. On 2026-12-14 spotify's fallback asked for the bundle's
    ceiling ``9.2.4.2644``, every mirror refused it, "latest" returned
    ``9.2.8.2987``, and the patcher applied the one injected installer patch to
    a release the bundle does not know. YouTube's ``21.35.448`` fallback did
    the same with ``21.50.522-SECONDARY``. Both were published as if built.
    """
    if not version or not requested:
        return False
    from engine.freshness.version import lt

    try:
        return lt(utils.strip_arch_suffix(requested), version)
    except Exception:
        return False



def run_build(app_name: str, source: str, arch: str = "universal", report: dict = None) -> str:
    """Build APK for specific architecture"""
    from src import apkmirror
    apkmirror.reset_cloudflare_block()

    download_files, name = downloader.download_required(source)

    # Log downloaded files for debugging
    logging.info(f"Downloaded {len(download_files)} files for {source}:")
    for file in download_files:
        logging.info(f"  - {file.name} ({file.stat().st_size} bytes)")

    # DETECT SOURCE TYPE BASED ON DOWNLOADED FILES
    is_morphe = False
    is_revanced = False

    # Check file contents to determine source type
    for file in download_files:
        if "morphe-cli" in file.name.lower():
            is_morphe = True
            break
        elif "revanced-cli" in file.name.lower():
            is_revanced = True
            break

    # If not detected by CLI name, check patch file extension
    if not is_morphe and not is_revanced:
        for file in download_files:
            if file.suffix == ".mpp":
                is_morphe = True
                break
            elif file.suffix in [".rvp", ".jar"] and "patches" in file.name.lower():
                is_revanced = True
                break

    # If still not detected, fallback to source name
    integrations = None
    if not is_morphe and not is_revanced:
        is_morphe = "morphe" in source.lower() or "custom" in source.lower()
        is_revanced = not is_morphe  # Default to ReVanced if not Morphe

    logging.info(f"Detected: {'Morphe' if is_morphe else 'ReVanced'} source type")

    # FIND FILES BASED ON DETECTED TYPE
    if is_morphe:
        # Find Morphe files - prefer non-dev version
        cli = utils.find_file(download_files, contains="morphe-cli", suffix=".jar", exclude=["dev"])
        if not cli:
            # Fallback to any Morphe CLI
            cli = utils.find_file(download_files, contains="morphe", suffix=".jar")
        
        if not cli:
            cli = utils.find_file(download_files, suffix=".jar")
        patches = utils.find_files(download_files, contains="patches", suffix=".mpp")
        if not patches:
            # Fallback to any .mpp file
            patches = utils.find_files(download_files, suffix=".mpp")

        # Ensure universal/global patches bundle is loaded if not already present
        has_morphe_global = any("morphe-patches" in p.name.lower() for p in patches)
        if not has_morphe_global:
            global_mpp = downloader.download_global_morphe_patches()
            if global_mpp and global_mpp not in patches:
                patches.append(global_mpp)
                logging.info(f"Loaded global Morphe patches bundle: {global_mpp.name}")
    else:
        # Find ReVanced files
        cli = utils.find_file(download_files, contains="revanced-cli", suffix=".jar")
        patches = utils.find_files(download_files, contains="patches", suffix=".rvp")
        
        if not patches:
            # Try .jar extension for patches
            patches = utils.find_files(download_files, contains="patches", suffix=".jar")
            
        integrations = utils.find_file(download_files, contains="integrations", suffix=".apk")

    # Validate tools
    if not cli:
        logging.error(f"CLI not found for source: {source}")
        logging.error(f"Available files: {[f.name for f in download_files]}")
        return None
    if not patches:
        logging.error(f"Patches not found for source: {source}")
        logging.error(f"Available files: {[f.name for f in download_files]}")
        return None

    logging.info(f"Using CLI: {cli.name}")
    logging.info(f"Using patches: {[p.name for p in patches]}")

    download_methods = [
        downloader.download_direct,    # 0. Manual direct URL (apps/direct/<app>.json) — wins when configured
        downloader.download_playstore,   # 1. Google Play (Canonical split fallback via gplaydl)
        downloader.download_apkmirror,   # 2. APKMirror (Fastest scraper, high availability of universal packages)
        downloader.download_uptodown,    # 3. Uptodown (Robust scraper alternative)
        downloader.download_apkpure,     # 4. APKPure (direct CDN + mobile API)
        downloader.download_apkcombo,   # 5. APKCombo (Cloudflare R2, no CF challenges)
        downloader.download_aptoide,     # 6. Aptoide
        downloader.download_github,      # 7. GitHub releases
    ]

    # 1. Fetch package name
    package_name = None
    for platform in ["playstore", "apkmirror", "uptodown", "apkpure"]:
        config_path = Path("apps") / platform / f"{app_name}.json"
        if config_path.exists():
            with config_path.open() as f:
                package_name = json.load(f).get("package")
            if package_name:
                break
    
    # 2. Get supported versions from CLI
    supported_versions = utils.get_supported_versions(package_name, str(cli), patches) if package_name else []
    if not supported_versions:
        # Fallback to a single attempt with latest
        supported_versions = [None]
        logging.warning("No supported versions found, will attempt to fetch latest.")

    # --- AlwaysLatest: the target is chosen by engine.freshness.decide() ----
    # The loop below used to walk this list newest-first and descend to an
    # older version on a fingerprint failure. That behaviour is what shipped
    # three-week-old APKs with a green checkmark. When the engine supplies a
    # target, only that target is attempted, plus the vendor's "latest" as a
    # mirror-lag fallback that apply-outcomes turns into PATCH_GAP when older.
    target_override = (getenv("ALWAYSLATEST_TARGET_VERSION") or "").strip()
    allow_downgrade = getenv("ALWAYSLATEST_ALLOW_DOWNGRADE") == "1"
    previous_version = (getenv("ALWAYSLATEST_PREVIOUS_VERSION") or "").strip()
    requested_target = target_override or None
    if target_override:
        logging.info(f"[alwayslatest] engine target: {target_override}")
        supported_versions = _download_plan(target_override)
    elif not allow_downgrade and len(supported_versions) > 1:
        logging.info(
            "[alwayslatest] downgrade disabled: only the newest supported "
            f"version {supported_versions[0]} will be attempted"
        )
        supported_versions = supported_versions[:1]

    exclude_patches = []
    include_patches = []

    patches_path = Path("patches") / f"{app_name}-{source}.txt"
    if patches_path.exists():
        with patches_path.open('r') as patches_file:
            for line in patches_file:
                line = line.strip()
                if line.startswith('-'):
                    exclude_patches.append(line[1:].strip())
                elif line.startswith('+'):
                    include_patches.append(line[1:].strip())

    # Start the grand loop!
    for attempt_idx, ver in enumerate(supported_versions):
        if ver:
            logging.info(f"Targeting version: {ver}")

        # --- AlwaysLatest: monotonic guard, before any download --------------
        # A patch bundle can move *backwards*: on 2026-12-12 jasonwu's gboard
        # bundle went from 18.8.3.1022711984 to printing a suffixed line, and
        # paresh's sdmse bundle tops out at 1.7.3-rc0 while the release already
        # holds 2.2.3-rc0. Asking for the older fallback and then refusing it
        # wasted a 200 MB download, and the refusal used to be a SystemExit that
        # turned a fact about the bundle into a red job. Refusing here keeps the
        # published build and records why.
        if previous_version and not allow_downgrade and _below_published(ver, previous_version):
            logging.warning(
                f"[alwayslatest] refusing to build {ver}: the published "
                f"version is {previous_version}"
            )
            _set_outcome(
                status="SKIP",
                target=ver,
                reason=(
                    f"the patch bundle tops out below the published "
                    f"{previous_version}; the release keeps the newer build"
                ),
            )
            return None

        input_apk = None
        version = None
        
        # Source fallback loop (or exclusive platform if configured)
        exclusive_method = None
        for m in download_methods:
            p_name = m.__name__.replace("download_", "")
            cfg_p = Path("apps") / p_name / f"{app_name}.json"
            if cfg_p.exists():
                try:
                    with cfg_p.open(encoding="utf-8") as f:
                        if json.load(f).get("exclusive"):
                            exclusive_method = m
                            logging.info(f"{app_name} is marked exclusive to {p_name}; bypassing third-party scraper fallbacks")
                            break
                except Exception:
                    pass

        active_methods = [exclusive_method] if exclusive_method else download_methods
        dl_method_name = None
        for method in active_methods:
            try:
                input_apk, dl_ver, _ = method(app_name, str(cli), patches, arch, override_version=ver)
                if input_apk:
                    version = dl_ver
                    dl_method_name = method.__name__
                    break
            except Exception as e:
                logging.debug(f"{method.__name__} failed: {e}")
                continue
                
        if not input_apk or not version:
            logging.warning(f"Failed to download version {ver or 'latest'} from all sources.")
            if report is not None:
                report["error"] = f"Failed to download version {ver or 'latest'}"
            _set_outcome(
                status="SKIP",
                target=ver,
                reason=f"no mirror served {ver or 'latest'}",
            )
            continue # Try next version

        # --- AlwaysLatest: "latest" may be older, never newer ----------------
        # See _served_newer. A fallback exists to find an *older* release the
        # bundle can patch; when every mirror refuses that release and the
        # vendor's "latest" comes back newer than the bundle's ceiling, patching
        # it produces a stock app that the audit would still call built.
        if ver is None and _served_newer(version, requested_target):
            logging.warning(
                f"[alwayslatest] refusing {version}: it is newer than the "
                f"requested {requested_target}"
            )
            _set_outcome(
                status="SKIP",
                target=requested_target,
                reason=(
                    f"no mirror served {requested_target}, the newest version the "
                    f"bundle supports; the only obtainable release ({version}) is "
                    f"newer than that"
                ),
            )
            input_apk.unlink(missing_ok=True)
            continue

        # --- AlwaysLatest: monotonic guard ---------------------------------
        # A build below the already-published version is never produced by
        # accident here. decide() refuses it upstream; this second check
        # catches a downloader that served an older APK than the version it
        # was asked for.
        if previous_version and not allow_downgrade and _below_published(version, previous_version):
            # The mirror served an older APK than the version that was asked
            # for. Refuse it, but as a measured skip: the release already holds
            # something newer.
            logging.warning(
                f"[alwayslatest] refusing to build {version}: a mirror served "
                f"it for target {ver or 'latest'}, and the published version "
                f"is {previous_version}"
            )
            _set_outcome(
                status="SKIP",
                target=ver,
                reason=(
                    f"the mirror served {version}, older than the published "
                    f"{previous_version}; keeping the release's build"
                ),
            )
            return None

        # --- Normalize/merge input into .apk when needed ---
        if input_apk.suffix != ".apk":
            logging.warning("Input file is not .apk, using APKEditor to merge")
            apk_editor = downloader.download_apkeditor()

            merged_apk = input_apk.with_suffix(".apk")

            utils.run_process([
                "java", "-Xms256m", "-Xmx4g", "-jar", apk_editor, "m",
                "-i", str(input_apk),
                "-o", str(merged_apk)
            ], silent=True)

            input_apk.unlink(missing_ok=True)

            if not merged_apk.exists():
                logging.error("Merged APK file not found")
                raise RuntimeError("Merged APK file not found")

            # Clean up filename: remove build number like (1575420) and -1575420.
            # Only strip 6+ digit build-number tokens so legitimate short version
            # segments (e.g. "app-2_0") are not mangled.
            clean_name = re.sub(r'\(\d+\)', '', merged_apk.name)  # Remove (1575420)
            clean_name = re.sub(r'-\d{6,}_', '_', clean_name)  # Remove -1575420_ -> _
            if clean_name != merged_apk.name:
                clean_apk = merged_apk.with_name(clean_name)
                merged_apk.rename(clean_apk)
                merged_apk = clean_apk

            input_apk = merged_apk
            logging.info(f"Merged APK file generated: {input_apk}")

        # Verify real APK manifest version and adopt canonical versionName
        apk_manifest = utils.get_apk_manifest_info(input_apk)
        actual_vn = apk_manifest.get("versionName")
        if actual_vn:
            if ver and not utils.is_version_compatible(actual_vn, ver):
                logging.error(
                    f"APK manifest version '{actual_vn}' is not compatible with target version '{ver}'. Rejecting."
                )
                input_apk.unlink(missing_ok=True)
                continue
            version = actual_vn
            logging.info(f"Verified APK manifest version: {version}")

        # --- ARCHITECTURE-SPECIFIC PROCESSING ---
        # Keeping a single ABI is the biggest size win in the pipeline and it
        # also cuts down the work the patcher has to do on the archive.
        if arch == "arm64-v8a":
            keep_abis = {"arm64-v8a"}
        elif arch == "armeabi-v7a":
            keep_abis = {"armeabi-v7a", "armeabi"}
        elif arch == "universal":
            # For universal mobile builds, keep arm64-v8a and armeabi-v7a, drop desktop x86/x86_64 bloat
            keep_abis = {"arm64-v8a", "armeabi-v7a", "armeabi"}
        else:
            keep_abis = {"arm64-v8a", "armeabi-v7a", "armeabi"}
        logging.info(f"Processing APK for {arch} architecture (keeping {', '.join(keep_abis)})...")
        utils.strip_apk_abis(input_apk, keep_abis)

        # FIX: Repair corrupted APK (e.g. from Uptodown) ONLY when integrity check fails.
        # Previously this ran on every build and could silently alter healthy APKs.
        logging.info("Checking APK integrity...")
        try:
            integrity = subprocess.run(
                ["zip", "-T", str(input_apk)],
                check=False, capture_output=True, text=True,
            )
            if integrity.returncode != 0:
                logging.warning(f"APK integrity check failed; attempting repair: {integrity.stdout.strip()}")
                fixed_apk = Path(f"{app_name}-fixed-v{version}.apk")
                subprocess.run([
                    "zip", "-FF", str(input_apk), "--out", str(fixed_apk)
                ], check=False, capture_output=True)

                if fixed_apk.exists() and fixed_apk.stat().st_size > 0:
                    input_apk.unlink(missing_ok=True)
                    fixed_apk.rename(input_apk)
                    logging.info("APK fixed successfully")
                else:
                    logging.warning("Repair produced no usable file; keeping original APK")
            else:
                logging.info("APK integrity OK; no repair needed")
        except Exception as e:
            logging.warning(f"Could not check/fix APK: {e}")
            
        # Inject dynamic global patches based on download source
        # Note: In morphe-cli, -e stands for --enable (not exclude)
        dynamic_includes = []
        
        # Determine correct patch names based on CLI type
        patch_playstore = "Disable Play Store updates" if is_morphe else "disable-play-store-updates"
        patch_installer = "Change installer source" if is_morphe else "change-installer-source"
        
        if dl_method_name == "download_playstore":
            if patch_playstore not in include_patches and patch_playstore not in exclude_patches:
                dynamic_includes.append(patch_playstore)
        elif dl_method_name:
            if patch_installer not in include_patches and patch_installer not in exclude_patches:
                dynamic_includes.append(patch_installer)
        
        current_include_patches = include_patches + dynamic_includes

        if report is not None:
            report["version"] = utils.strip_arch_suffix(version)
            report["dl_method"] = dl_method_name
            report["patches"] = current_include_patches

        if dynamic_includes:
            logging.info(f"Dynamically injected global patches: {dynamic_includes}")

        # Filenames/reports use the ABI-stripped version so trackers read a
        # clean version (the full CLI string stays in use for downloads above).
        safe_version = _artifact_version(version)

        # Include architecture in output filename
        output_apk = Path(f"{app_name}-{arch}-patch-v{safe_version}.apk")

        try:
            # USE DIFFERENT COMMANDS BASED ON SOURCE TYPE
            if is_morphe:
                logging.info("Using Morphe patching system...")
                # --continue-on-error: skip individual patch failures instead of aborting.
                # Do NOT pass -f (force): we want Morphe to reject APKs whose version is
                # not supported by the patches so the outer version-retry loop can fall
                # back to an older, compatible version automatically.
                morphe_cmd = [
                    "java", "-Xms256m", "-Xmx4g", "-XX:+UseG1GC",
                    "-jar", str(cli),
                    "patch", "--continue-on-error",
                ]
                # --force is "don't check for compatibility with the supplied
                # APK's version". It is the only way to reach a release newer
                # than the bundle's ceiling, and the whole point of the engine.
                if getenv("ALWAYSLATEST_FORCE") == "1":
                    morphe_cmd.append("--force")
                for p in patches:
                    morphe_cmd.extend(["--patches", str(p)])

                for p in exclude_patches:
                    morphe_cmd.extend(["-d", str(p)])
                for p in current_include_patches:
                    morphe_cmd.extend(["-e", str(p)])

                morphe_cmd.extend([
                    "--out", str(output_apk), str(input_apk)
                ])
                # `run_process` raises on a non-zero exit before returning, so
                # the counts must be read from the exception's output too. The
                # forced guard is most needed exactly there.
                try:
                    output = utils.run_process(morphe_cmd, capture=True, stream=True)
                except subprocess.CalledProcessError as exc:
                    _review_patch_telemetry(
                        app_name,
                        getattr(exc, "output", None) or "",
                        ver,
                        input_apk,
                        output_apk,
                        dynamic_includes,
                    )
                    raise
                _review_patch_telemetry(
                    app_name, output, ver, input_apk, output_apk, dynamic_includes
                )
            else:
                logging.info("Using ReVanced patching system...")
                cli_name = Path(cli).name.lower()
                is_revanced_v6_or_newer = (
                    'revanced-cli-6' in cli_name or 'revanced-cli-7' in cli_name or 'revanced-cli-8' in cli_name
                )

                if is_revanced_v6_or_newer:
                    cmd = [
                        "java", "-Xms256m", "-Xmx4g", "-XX:+UseG1GC",
                        "-jar", str(cli),
                        "patch"
                    ]
                    for p in patches:
                        cmd.extend(["-p", str(p)])
                    cmd.extend([
                        "-b",
                        "--out", str(output_apk), str(input_apk)
                    ])
                    for p in exclude_patches:
                        cmd.extend(["-e", str(p)])
                    for p in current_include_patches:
                        cmd.extend(["-i", str(p)])
                    output = utils.run_process(cmd, capture=True, stream=True)
                    _record_failed_patches(app_name, output)
                else:
                    cmd = [
                        "java", "-Xms256m", "-Xmx4g", "-XX:+UseG1GC",
                        "-jar", str(cli),
                        "-m", str(integrations)
                    ]
                    for p in patches:
                        cmd.extend(["-b", str(p)])
                    cmd.extend([
                        "-a", str(input_apk),
                        "-o", str(output_apk)
                    ])
                    for p in exclude_patches:
                        cmd.extend(["-e", str(p)])
                    for p in current_include_patches:
                        cmd.extend(["-i", str(p)])
                    output = utils.run_process(cmd, capture=True, stream=True)
                    _record_failed_patches(app_name, output)

        except subprocess.CalledProcessError as e:
            # Remove temp input apk; we'll re-download if retrying.
            input_apk.unlink(missing_ok=True)
            output_apk.unlink(missing_ok=True)

            if (
                allow_downgrade
                and attempt_idx < len(supported_versions) - 1
                and _should_retry_with_older_version(getattr(e, "output", None))
            ):
                logging.warning(
                    "[alwayslatest] explicit downgrade authorised; trying an older version"
                )
                continue
            if _should_retry_with_older_version(getattr(e, "output", None)):
                logging.error(
                    "[alwayslatest] newest patchable version failed; refusing to "
                    "descend to an older build (set ALWAYSLATEST_ALLOW_DOWNGRADE=1 "
                    "to authorise a downgrade)"
                )
            _set_outcome(
                status="PATCH_FAILED",
                target=ver,
                reason=_abort_reason(getattr(e, "output", None), e),
            )
            raise

        # Patch succeeded -> cleanup input, trim stray native libraries, align
        # the archive, then sign.
        input_apk.unlink(missing_ok=True)

        # Patches can add their own native code, so check the final archive even
        # though the input was already trimmed above.
        utils.strip_apk_abis(output_apk, keep_abis)

        # zipalign must run after the archive stops changing and before
        # apksigner: signing first would invalidate the signature. "-P 16"
        # aligns uncompressed .so entries to 16 KB so Android 15+ devices with
        # 16 KB memory pages can mmap them, and it restores the 4-byte alignment
        # that zip --delete breaks.
        zipalign = utils.find_zipalign()
        if zipalign:
            aligned_apk = output_apk.with_name(f"{output_apk.stem}-aligned{output_apk.suffix}")
            try:
                utils.run_process(
                    [zipalign, "-f", "-P", "16", "4", str(output_apk), str(aligned_apk)],
                    capture=True,
                )
                output_apk.unlink(missing_ok=True)
                output_apk = aligned_apk
            except subprocess.CalledProcessError as e:
                logging.warning(f"zipalign failed; continuing with the unaligned APK: {e}")
                aligned_apk.unlink(missing_ok=True)
        else:
            logging.warning("zipalign not found; native libraries may not be page-aligned")

        signed_apk = Path(f"{app_name}-{arch}-{name}-v{safe_version}.apk")

        apksigner = utils.find_apksigner()
        if not apksigner:
            raise RuntimeError("apksigner not found")

        # --- AlwaysLatest: signing material comes from the environment ------
        # Upstream hardcoded keystore/public.jks with the password "public".
        # That file was deleted at import because a published signing key lets
        # anyone ship an update Android will accept. The key now arrives from
        # CI secrets; a missing one is a hard error, not a warning followed by
        # an unsigned APK on a release page.
        keystore_path = getenv("KEYSTORE_PATH", "keystore/public.jks")
        keystore_pass = getenv("KEYSTORE_PASS", "public")
        key_alias = getenv("KEY_ALIAS", "public")
        key_pass = getenv("KEY_PASS", keystore_pass)
        if not Path(keystore_path).exists():
            raise RuntimeError(
                f"signing keystore not found at {keystore_path}; set KEYSTORE_PATH "
                "to the .jks restored from SIGNING_KEYSTORE_B64. Refusing to "
                "produce an unsigned APK."
            )

        def _sign(extra: list[str] | None = None) -> None:
            _sign_apk(
                apksigner=apksigner,
                keystore_path=keystore_path,
                keystore_pass=keystore_pass,
                key_alias=key_alias,
                key_pass=key_pass,
                input_apk=output_apk,
                output_apk=signed_apk,
                extra=extra,
            )

        try:
            _sign()
        except Exception as e:
            logging.warning(f"Standard signing failed: {e}")
            logging.info("Trying alternative signing method...")
            _sign(["--min-sdk-version", "21"])

        output_apk.unlink(missing_ok=True)

        # Verification is fatal. Upstream logged a warning here, which is how an
        # unsigned build could reach a release page.
        utils.run_process([
            str(apksigner), "verify", "--verbose", str(signed_apk)
        ], capture=True, silent=True)
        logging.info(f"Signature verified successfully for {signed_apk.name}")

        print(f"APK built: {signed_apk.name}")
        _set_outcome(
            status=getenv("ALWAYSLATEST_SUCCESS_STATUS") or "BUILT",
            # The audit records the versionName as the app reports it; only the
            # filename is sanitized. Storing the filename form here made
            # freshness.json say `9.95.0_build_3_74836` for a release whose
            # version is `9.95.0 build 3 74836`.
            version=version,
            file=signed_apk.name,
            arch=arch,
            failed_patches=_failed_patch_names(),
        )
        return str(signed_apk)

    # If we got here, every candidate version failed for the requested architecture.
    # If the requested architecture was not universal (e.g. arm64-v8a), automatically fall back to universal.
    if arch != "universal":
        logging.warning(
            f"Build failed for {app_name} on {arch} across all sources and versions. "
            f"Falling back to universal architecture..."
        )
        if report is not None:
            report["arch"] = "universal"
        return run_build(app_name, source, arch="universal", report=report)

    return None

def main():
    app_name = getenv("APP_NAME")
    source = getenv("SOURCE")

    if not app_name or not source:
        logging.error("APP_NAME and SOURCE environment variables must be set")
        exit(1)

    built_apks = []

    # Read arch-config.json
    arch_config_path = Path("arch-config.json")
    if arch_config_path.exists():
        with open(arch_config_path) as f:
            arch_config = json.load(f)
        
        # Find arches for this app
        arches = [(getenv("ARCH") or "universal").strip()]
        for config in arch_config:
            if not getenv("ARCH") and config["app_name"] == app_name and config["source"] == source:
                arches = config["arches"]
                break
        
        # Build for each architecture
        build_reports = []
        for arch in arches:
            logging.info(f"Building {app_name} for {arch} architecture...")
            report = {"app": app_name, "arch": arch, "source": source, "status": "failed", "version": None, "patches": []}
            try:
                apk_path = run_build(app_name, source, arch, report=report)
            except Exception as e:
                logging.error(f"Error building {app_name} for {arch}: {e}")
                apk_path = None
                if arch != "universal":
                    logging.warning(f"{arch} build failed for {app_name}. Retrying with universal architecture...")
                    try:
                        universal_report = {"app": app_name, "arch": "universal", "source": source, "status": "failed", "version": None, "patches": []}
                        apk_path = run_build(app_name, source, "universal", report=universal_report)
                        if apk_path:
                            report = universal_report
                    except Exception as e2:
                        logging.error(f"Error building universal fallback for {app_name}: {e2}")
                        apk_path = None
            if apk_path:
                built_apks.append(apk_path)
                report["status"] = "success"
                report["apk"] = Path(apk_path).name
            build_reports.append(report)
            if apk_path:
                actual_arch = report.get("arch", arch)
                print(f"Built {actual_arch} version: {Path(apk_path).name}")
        
        Path("build_records").mkdir(exist_ok=True)
        with open(f"build_records/build_report_{app_name}.json", "w") as f:
            json.dump(build_reports, f)
        
        # Summary
        print(f"\nBuilt {len(built_apks)} APK(s) for {app_name}:")
        for apk in built_apks:
            print(f"  {Path(apk).name}")
        
    else:
        # Fallback to single universal build
        logging.warning("arch-config.json not found, building universal only")
        report = {"app": app_name, "arch": "universal", "source": source, "status": "failed", "version": None, "patches": []}
        apk_path = run_build(app_name, source, "universal", report=report)
        if apk_path:
            built_apks.append(apk_path)
            report["status"] = "success"
            report["apk"] = Path(apk_path).name
            print(f"Final APK path: {apk_path}")
            
        Path("build_records").mkdir(exist_ok=True)
        with open(f"build_records/build_report_{app_name}.json", "w") as f:
            json.dump([report], f)

    # Interactive/manual builds set FAIL_ON_NO_APK so a missing artifact fails
    # the build step with a clear error instead of a later "no APK found" check.
    # Scheduled matrix builds keep exiting 0 so one unavailable app does not
    # mark the whole pipeline red; the release step carries the old APK over.
    if getenv("FAIL_ON_NO_APK", "").lower() in ("1", "true", "yes") and not built_apks:
        logging.error(f"No APK was produced for {app_name} ({source}).")
        _write_outcome()
        exit(1)

    if built_apks:
        _set_outcome(
            status=(
                _OUTCOME["status"]
                if _OUTCOME.get("status") in ("PATCH_GAP",)
                else "BUILT"
            ),
            # A success has no failure reason. Leaving the placeholder in made
            # the audit file read "BUILT / no attempt recorded".
            reason=None,
            file=Path(built_apks[-1]).name,
            built=[Path(p).name for p in built_apks],
        )
    _write_outcome()
    # 0 built, 3 skipped (nothing obtainable), 4 patches did not apply.
    # The workflow branches on these; it does not treat 3 or 4 as a crash.
    raise SystemExit(_outcome_exit_code())

if __name__ == "__main__":
    # The outcome file is how the workflow tells "the newest release was not
    # obtainable" (skip, spend nothing) from "the patches did not apply"
    # (fall back to the bundle's ceiling). An exception unwinding out of
    # main() must still leave that file behind, otherwise a patch failure
    # reaches the workflow as a bare exit 1 and the fallback never runs.
    try:
        main()
    except SystemExit:
        _write_outcome()
        raise
    except BaseException as exc:
        if _OUTCOME.get("status") not in (
            "PATCH_FAILED",
            "STOCK",
            "BUILT",
            "PATCH_GAP",
            "SKIP",
        ):
            _set_outcome(
                status="FAILED",
                reason=f"{type(exc).__name__}: {exc}"[-600:],
            )
        _write_outcome()
        if _OUTCOME.get("status") == "PATCH_FAILED":
            logging.error(f"patching failed: {exc}")
            raise SystemExit(4)
        raise
