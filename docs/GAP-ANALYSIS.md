# Gap analysis

Eight defects found in the imported tree. Each row names a behaviour that can
be observed, the fix, and the test or command that proves the fix. No row says
"refactor for clarity".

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

## Tests that exist because of this table

| Test | Defect | What it asserts |
|---|---|---|
| `tests/unit/test_decide.py` | D3 | all five statuses, numeric ordering, `REGRESSION` never publishes, rollback only when authorised |
| `tests/unit/test_version_parse.py` | D3 | `1.10.0 > 1.9.9`, four-part build numbers, Discord's `351.11.-.Stable`, channel and ABI suffixes |
| `tests/unit/test_freshness_contract.py` | D8 | schema, counts, and a monotonic comparison between two snapshots |
| `tests/unit/test_asset_prune.py` | D4 | identity matching deletes the old version and never the current one |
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
