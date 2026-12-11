# Gap analysis

Defects found in the imported tree. Each row names a behaviour that can be
observed, the fix, and the test or command that proves the fix. No row says
"refactor for clarity".

The first eight were found on import. D15 is the one that mattered: the engine
was carefully, honestly, and consistently building something that was not the
newest release.


| # | Defect | Root cause | Blast radius | Fix | Proof |
|---|---|---|---|---|---|
| D1 | builds every 48 h, not 24 | `patch.yml` cron `30 0 */2 * *` | worst-case staleness 2 days while the README claimed daily | `.github/workflows/build.yml` cron `30 0 * * *` | cron line in the workflow; `docs/STATUS.md` records run timestamps |
| D2 | README advertised "Daily Build" | badge copied from an earlier schedule | a false freshness claim on the front page | README rewritten; cadence stated once, next to the measured table | `grep -n "Daily Build" README.md` returns nothing |
| D3 | **silent downgrade** | retry branch advanced to the next older supported version and returned success | users installed a build weeks older than the page implied; no signal anywhere | `engine/freshness/decide.py` returns `REGRESSION`; `src/__main__.py` refuses to descend unless `ALWAYSLATEST_ALLOW_DOWNGRADE=1`, and adds a monotonic guard before patching | `tests/unit/test_decide.py::test_regression_never_publishes`, `::test_regression_survives_force` |
| D4 | superseded APKs accumulate | cleanup matched on exact filename, and the filename embeds the version, so an old version never matched | 717.2 MB of dead weight on a release page readers use to pick a download | delete-by-identity in the publish job: same `(app, arch)`, different version | `tests/unit/test_asset_prune.py` |
| D5 | signing keystore committed | `keystore/public.jks` tracked in git | anyone can sign an APK Android accepts as an update over yours | deleted at import, `keystore/` gitignored, CI signs from repository secrets | `git ls-files keystore` returns only `keystore/readme` |
| D6 | asset-list clutter | per-app reports uploaded beside the merged report | a reader cannot tell state from byproduct | only `freshness.json`, `manifest.json`, APKs and the release body are published | publish step's asset list |
| D7 | dead job referencing the wrong toolchain | `download-tools` job is `if: ${{ false }}` and still curls `revanced-cli` jars in a Morphe-only pipeline | misleading, costs nothing, teaches the wrong thing | job deleted | workflow has no `download-tools` job |
| D8 | no test proves the freshness claim | `tests/` covered parsers and helpers, never "is the thing we shipped the newest patched thing" | the product's only claim was untested | `engine` unit suite + live suite below | `pytest tests/unit -q`; `pytest tests/live -q -m live` |

## Defects found in the second pass: the engine was honest about the wrong version

| # | Defect | Root cause | Blast radius | Fix | Proof |
|---|---|---|---|---|---|
| D15 | **the newest release was never built** | `target = min(public, ceiling)`; `morphe patch` was invoked without `--force`, and `src/__main__.py` carried a comment explaining that force was deliberately withheld so the version-retry loop could descend | every app was published one or more releases behind the version its users can install — YouTube by 14, YouTube Music by 14 — while the release page called itself `alwayslatest`. The engine measured the gap accurately and then treated the measurement as the product | `engine/freshness/decide.py` targets `public`; `src/__main__.py` appends `--force` when `ALWAYSLATEST_FORCE=1`, which `engine build` and the workflow both set from `decision.mode`; the ceiling becomes `fallback_version` | `tests/unit/test_decide.py::test_a_newer_public_release_is_built_forced_not_skipped`; the workflow's two-attempt build step; `docs/STATUS.md` records the first forced build |
| D16 | the daily loop covered 3 of the 21 apps upstream shipped | `PRIORITY_APPS = ("youtube", "youtube-music", "duolingo")` was the default for `engine freshness`, and the workflow hardcoded the same three | 24 of 28 catalogued apps were never resolved, let alone built; the release page could not have covered the catalogue it implied | default is now every app in `patch-config.json`; the workflow passes `--apps` only when a dispatch names apps | `tests/unit/test_cli_smoke.py::test_freshness_without_an_app_list_covers_the_whole_catalogue` |
| D17 | 7 apps the sources support were absent from the build list | upstream's `patch-config.json` listed 21 apps although the tree contains patch sources for more; nothing cross-checked descriptors against the build list | `1-1-1-1`, `adm`, `facebook`, `netflix`, `red-ball-4`, `spotify` and `tiktok` had a patch source and a package but were never built | both `patch-config.json` and `arch-config.json` extended to 28; `bundle_repo_for()` resolves every one | `python -c "from engine.config import load_catalog; ..."` reports 28 entries, none missing a package or a bundle |
| D18 | one app was permanently `FAILED` for a parsing reason | `bundle_repo_for()` only understood GitHub `user/repo` references; `sdmaidse`'s bundle is on **GitLab**, described by `project` | `eu.darken.sdmse` could never be resolved no matter how healthy its source was, and the failure looked like an upstream outage | non-GitHub providers are returned as `provider:reference` and handed to the patcher as a repository URL it fetches itself | `load_catalog()` shows `sdmaidse -> gitlab:Paresh-Maheshwari/paresh-patches` |
| D19 | `built_version` held a plan, not a fact | `resolve` wrote the intended version into `built_version`; a row whose build job never ran still read as built | the release body could advertise a version no artifact contained, and did: a planned 21.49.127 would have been printed beside a 21.35.448 file | `FreshnessRecord` gains `target` (the plan); only a build job writes `built_version`; `engine apply-outcomes` merges the jobs' outcome files and demotes a planned build with no artifact to `FAILED` | `tests/unit/test_outcomes.py`, all five tests |
| D20 | the default freshness path crashed on its first real run | `catalog` is a dict in `cmd_freshness`, so `[entry.app for entry in catalog]` iterated strings and raised `AttributeError` | the moment the default changed from three apps to all of them, the resolve job would have died before probing anything — and no test executed that path | `list(catalog)`; a test runs `freshness` with no `--apps` and asserts it covers exactly the catalogue | `test_freshness_without_an_app_list_covers_the_whole_catalogue` |
| D21 | a blocked bundle was indistinguishable from a missing one | `resolve_ceiling` reported every failure as "no bundle could be read" | `duolingo`'s HTTP 403 `{"reason":"tos"}` read like a network blip, so the run looked retryable when it is not | the source error is carried into the reason verbatim, and `FAILED` publishes nothing | `engine freshness` prints `bundle source hoo-dles/morphe-patches unreadable: HTTP 403 Forbidden: {"reason":"tos"}` |
| D22 | six healthy bundles were reported unreadable | `_VERSION_LINE` accepted only `x.y.z` with a three-digit-or-shorter major, so Reddit's `2026.40.0` (four-digit year) and Instagram's `457.0.0.55.73` (five segments) matched nothing; the second listing was parsed with a `major <= 60` heuristic that rejected the same strings | reddit, instagram, threads, facebook, discord, oddmar and pocketcasts were reported "CLI returned no versions" — the failure blamed upstream for a local regex, and hid seven apps from the whole pipeline | segments are `1,5` digits wide, up to five of them, and the second listing is matched as a whole indented line so a version quoted in a description cannot be counted | `tests/unit/test_ceiling_parse.py`, six tests built from the real CLI output of both apps |
| D23 | the same shape blindness hid the *public* version | three separate bugs in `public_version.py`: `_plausible` capped the major at 60; the APKPure byte scan matched exactly three segments with no word boundary, so `2026.49.0` became `026.49.0`; the Play resolver requested `hl=en_IN&gl=IN`, which returns **404** for part of the catalogue, and then looked for `[[["x"]]]`, a shape Play no longer emits | reddit read as major 26 (older than a bundle supporting 2026), facebook/instagram fell back to Aptoide's stale build, and `1-1-1-1`/`minimalwidgets` could not be resolved at all — each one became `FAILED` or a build of a version that was not the newest | the scan accepts 2–5 segments with digit/dot boundaries; the major bound is 0–9999; Play tries `en-US` before `en-IN` and extracts quoted versions with three or more segments, which excludes ratings and the Android level | `tests/unit/test_public_version_scan.py`, eight tests; a live probe returns facebook `589.0.0.103.55`, instagram `458.0.0.58.163`, discord `357.17`, `1-1-1-1` `6.38.12`, minimalwidgets `2.2.11` |

## Tests that exist because of this table

| Test | Defect | What it asserts |
|---|---|---|
| `tests/unit/test_decide.py` | D3, D15 | every status, that the target is the public release, that a newer public release is `BUILD`/`forced` and not `PATCH_GAP`, that `REGRESSION` never publishes, that rollback needs authorisation, that a missing bundle still fails |
| `tests/unit/test_outcomes.py` | D19 | the outcome file wins over the plan: a forced build that fell back publishes the gap, a skip records no build, a planned build with no outcome is demoted to `FAILED`, counts follow the merged rows |
| `tests/unit/test_version_parse.py` | D3 | `1.10.0 > 1.9.9`, four-part build numbers, Discord's `351.11.-.Stable`, channel and ABI suffixes |
| `tests/unit/test_freshness_contract.py` | D8 | schema, counts, and a monotonic comparison between two snapshots |
| `tests/unit/test_asset_prune.py` | D4 | identity matching deletes the old version and never the current one |
| `tests/unit/test_cli_smoke.py` | D10, D16, D20 | `freshness`, `matrix`, `notes` and `apply-outcomes` execute end to end, the no-`--apps` default covers exactly the catalogue, and the matrix carries `target`, `fallback` and `mode` |
| `tests/unit/test_ceiling_parse.py` | D22 | the patcher's two listings parse real Reddit and Instagram version strings, a five-segment version is accepted, and a version quoted in prose is not |
| `tests/live/test_public_latest.py` | D8 | a live probe resolves a version from at least one HTTP 200 source |
| `tests/live/test_ceiling.py` | D8 | the real CLI returns a non-empty ceiling for each priority package |

## Defects found while deploying, not at import

Two bugs were introduced by this work and caught by running it, which is the
argument for running it.

| # | Defect | How it surfaced | Fix |
|---|---|---|---|
| D9 | the patcher jar was addressed as `tools/morphe-cli.jar` | first CI run: `morphe-cli jar not found`; the release asset is actually `morphe-desktop-2.6.3-all.jar` | `find_cli()` prefers the canonical name, then the newest `*all.jar`; workflows normalise the name after download |
| D10 | `--cli` gained a `None` default while one call site still wrapped it in `Path()` | second dispatched run: `TypeError: expected str, bytes or os.PathLike object, not NoneType` at `engine/__main__.py:143` | `tests/unit/test_cli_smoke.py` executes `freshness`, `matrix` and `notes` with the network stubbed |
| D11 | CI published **unsigned** APKs | `src` hardcoded `keystore/public.jks` with the password `public`; that file was deleted at import, signing failed, and the `-aligned.apk` intermediate was uploaded anyway because the verify step used `set -e` around an `apksigner verify` that was expected to fail | a user installing it gets `app not installed`; the release page claims a build exists | keystore path, password, alias and key pass now come from `KEYSTORE_PATH` / `KEYSTORE_PASS` / `KEY_ALIAS` / `KEY_PASS`; a missing keystore is a hard error; signature verification is fatal; only APKs that verify are copied into `dist/` and uploaded | third dispatched run: every published APK verifies, or the job fails |
| D12 | the verify step failed on a **correctly signed** APK | `apksigner verify --print-certs `` | grep -E ...` returns grep's status under `bash -e`; the cert block came back in a shape the pattern did not match, so grep exited 1 and killed the job after the APK had already been verified by `src` | every reader is now `|| true`; verification is decided by `apksigner verify`'s exit code alone, and the certificate block is captured to `certs.txt` and printed either way | fourth dispatched run: the step reports the signer and proceeds to publish |
| D13 | the release body said `BUILD 0` beside two attached APKs, with empty Size and SHA-256 columns | notes were rendered in `resolve`, before any build existed, from `freshness.json` alone; `freshness.json` never learns the build outputs | notes are rendered once, in `publish`, from a manifest the publish job builds by hashing the APKs that actually arrived; a resolved build with no attached file gets its own "Resolved a build, attached nothing" table instead of a blank cell | `test_attached_artifacts_carry_size_and_hash`; the fifth run's release body states 191.6 MB / 79.5 MB and the real digests |
| D14 | a `FAILED` row claimed `built_version 6.98.4` and `behind 0` for an app that cannot be built | `built_version` was filled from the previously published version whenever the decision did not publish, so an unreachable bundle produced a row that read like a successful build of a current app | a failed row now sets `built_version: null`; the old number moves to `previous_version`; `behind` is `null` when no ceiling was measurable, because `0` reads as "current"; `previous_versions()` falls back to `previous_version` so the no-downgrade guard still knows what the release page holds | `test_failed_app_never_claims_a_build`; the recorded run now prints `duolingo FAILED 6.108.3 - -` |D10 also exposed a third bug the smoke test caught on its first run: `notes.py`
did `a.get("notes", ["-"])[0]`, which raises `IndexError` whenever the key
exists with an empty list — exactly what a record with no notes produces.

Both defects share a cause worth naming: the unit suite tested pure functions
and never executed a command body, so wiring errors were invisible until CI
ran them.

## The defect that is not fixed by code

Duolingo's bundle source `hoo-dles/morphe-patches` returns **HTTP 403 —
repository access blocked**. Nothing can be built from it. The engine reports
`FAILED` with that reason rather than keeping the last successful artifact and
calling it current. That is deliberate: an unreachable source is not an
up-to-date source.
