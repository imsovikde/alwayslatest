# Status

What this repository does, what it was observed to do, and what has not been
observed. It is written from run logs, release assets and downloaded artifacts.

Last updated: 2026-12-14, after run `49212233905` (commit `6aad1ec`). `af3d6af`
is the fix that run motivated: the patcher was pinned, but its download used a
flag `gh` does not have. The release audit was also corrected after six stock
APKs were removed; section 2 names every correction.

---

## 1. The claim, and its current measurement

> Every APK published here was built from the newest version of that app the
> pipeline could obtain and patch at the time of the run, and the distance to
> the public release is published alongside it.

From the release's own `freshness.json`, for run `49212233905`, generated
`2026-12-14T04:31:03Z`:

| App | Status | Target | Built |
|---|---|---|---|
| 1-1-1-1 | `BUILD` | 6.38.12 | 6.38.12 |
| adm | `PATCH_GAP` | 14.0.44 | 14.0.39 |
| brave | `FAILED` | 1.101.63 | - |
| chess | `BUILD` | 4.10.36 | 4.10.36-googleplay |
| depthwallpaper | `BUILD` | 3.1.06 | 3.1.06 |
| discord | `PATCH_GAP` | 357.17 | 351.11 - Stable |
| duolingo | `FAILED` | - | - |
| facebook | `BUILD` | 590.1.0.55.111 | 590.1.0.55.111 |
| gboard | `BUILD` | 18.8.4.1022711984 | 18.8.4.1022711984-release-arm64-v8a |
| google-maps | `BUILD` | 26.49.00.1032234246 | 26.49.00.1032234246 |
| google-photos | `BUILD` | 8.4.0.1038368332 | 8.4.0.1038368332 |
| instagram | `BUILD` | 458.0.0.58.163 | 458.0.0.58.163 |
| minimalwidgets | `SKIP` | 2.2.11 | - |
| netflix | `BUILD` | 9.96.0 | 9.96.0 build 14 74904 |
| oddmar | `FAILED` | 0.111 | - |
| pinterest | `FAILED` | 14.35.0 | - |
| pocketcasts | `PATCH_GAP` | 8.26.3 | 8.16 |
| red-ball-4 | `FAILED` | 1.17.03 | - |
| reddit | `BUILD` | 2026.49.0 | 2026.49.0 |
| sdmaidse | `PATCH_GAP` | 2.2.3 | 1.7.3-rc0 |
| spotify | `SKIP` | 9.2.8.2987 | - |
| telegram | `BUILD` | 13.4.6 | 13.4.6 |
| threads | `BUILD` | 458.0.0.54.164 | 458.0.0.54.164 |
| tiktok | `PATCH_GAP` | 48.2.4 | 48.2.1 |
| truecaller | `FAILED` | 26.48.7 | - |
| twitter | `BUILD` | 12.50.0 | 12.50.0-prod.01 |
| youtube | `PATCH_GAP` | 21.50.522 | 21.35.448 |
| youtube-music | `BUILD` | 9.50.51 | 9.50.51 |

Counts: `BUILD 14`, `PATCH_GAP 6`, `SKIP 2`, `FAILED 6`,
`REGRESSION 0`. Twenty of the 28 apps have a published APK; eight do not.

`BUILD` means the newest public release was built. `PATCH_GAP` means the
forced build did not verify, so the newest version the bundle supports was
built instead, and the row names both versions. `SKIP` means nothing was
built, and the reason is in the audit. `FAILED` means nothing usable was
built, and the reason is in the audit.

The eight apps without an APK fall into three groups.

- `duolingo` has no readable patch bundle. `patch-config.json` maps it only to
  `hoodles`, and GitHub answers that repository with
  `403 {"reason":"tos"}`.
- `minimalwidgets` is absent from every credential-free source; its row is
  `SKIP` with target `2.2.11`.
- `brave`, `oddmar`, `pinterest`, `red-ball-4` and `truecaller` produced stock
  builds when the bundle was forced against their newest releases; the guard
  refused them in this run. `spotify` produced a stock build at 9.2.8.2987 in
  an earlier run; that artifact was deleted, and this run's plan hit the stale
  version floor and recorded `SKIP`. None of the six has an APK now. Section 2
  covers the evidence and the cleanup.

The six `PATCH_GAP` rows are the honest distance between the newest public
release and the newest build the bundle can actually patch:

- `adm` 14.0.39 against 14.0.44, `discord` 351.11 against 357.17, and
  `tiktok` 48.2.1 against 48.2.4 are older builds with real patches applied
  (4, 79 and 146 patches respectively).
- `pocketcasts` 8.16 against 8.26.3 and `sdmaidse` 1.7.3-rc0 against 2.2.3 are
  fallback builds whose outcomes report both patches applied. `youtube`
  21.35.448 against 21.50.522 is a fallback that applied 132 of 258 patches;
  the others did not match that build.
- `brave` 1.99.57 and `pinterest` 14.25.0 were previously published as
  `PATCH_GAP`; those artifacts were stock and have been removed. Those apps
  now have no APK rather than a mislabelled one.

## 2. The stock defect, the guards, and the cleanup

A published APK is stock when the only patch that applied is the one the
engine injects itself (`Change installer source`). That patch changes where an
installed app would send its installer update. It applies to every APK and
changes none of the app's behaviour. A stock APK labelled with a patch source
is not a patched app.

These eight artifacts from earlier runs were stock by that definition:

| App | Version | Evidence |
|---|---|---|
| spotify | 9.2.8.2987 | `patches_applied: 1`, the real patch failed |
| truecaller | 26.48.7 | only the injected patch applied |
| brave | 1.99.57 | only the injected patch applied |
| pinterest | 14.25.0 | only the injected patch applied |
| oddmar | 0.111 | `patches_applied: 1`, "Unlock full game" failed |
| red-ball-4 | 1.17.03 | `patches_applied: 1`, "RB4 Premium & Skin Unlock" failed |
| pocketcasts | 8.26.3 | `patches_applied: 1`, "Unlock Patron" failed |
| sdmaidse | 2.2.3-rc0 | `patches_applied: 1`, "Unlock Pro" failed |

The evidence is in the per-app `outcome-*.json` files attached to the runs
that produced those artifacts, and in the job logs' `Applied:` lines. For
`oddmar` the log reads `INFO: Applying 2 patches...` followed by
`INFO: Applied: Change installer source`.

The guards now in `src/__main__.py` are:

- `_stock_only(applied, injected)` refuses a result when every applied patch
  name is an engine-injected name. The result is recorded as `STOCK`, which
  maps to `FAILED` in the audit and produces exit code 4.
- `_served_newer(version, requested)` refuses a download that is newer than
  the fallback target it was asked for. The fallback exists to find an older
  release, not a newer one.
- `_forced_shortfall` refuses a forced build that applied less than 35% of its
  patches, and `_none_applied` refuses a run that reported failed patches with
  none applied.
- The workflow treats exit 4 with outcome `STOCK` as a warning and exits 0,
  so one app's refusal does not abort the matrix. Its verify step accepts
  `STOCK` and `SKIP` when the job produced zero APKs.

The stock result is not published. Before this change, the publisher accepted
any result with a file, which is how these artifacts reached the release.

The release is now 20 APKs, down from 26. The six deleted assets were
`brave-arm64-v8a-heval99-v1.99.57.apk`,
`oddmar-arm64-v8a-miguel-morphe-patches-v0.111.apk`,
`pinterest-arm64-v8a-hushpinterest-patches-v14.25.0.apk`,
`red-ball-4-arm64-v8a-morphe-patches-v1.17.03.apk`,
`spotify-arm64-v8a-spicetify-morphe-patches-v9.2.8.2987.apk` and
`truecaller-arm64-v8a-heval99-v26.48.7.apk`. The earlier stock
`pocketcasts` 8.26.3 and `sdmaidse` 2.2.3-rc0 assets had already been
superseded by genuine fallback builds. A ninth stock artifact, `youtube`
21.50.522-SECONDARY, had already been superseded by the genuine 21.35.448
fallback build.

Deleting an asset by hand leaves its row's `previous_version` in the audit,
and that value acts as a version floor on later runs. The `previous_version`
values for the six deleted apps and for `duolingo`, which never had an
artifact, were cleared. Every remaining `previous_version` now names an app
with an APK on the release (20 of 20). The `spotify` reason in
`freshness.json` and `RELEASE_NOTES.md` was corrected too: the old line said
the release kept 9.2.8.2987 after that artifact was deleted. The corrected
line says the artifact was stock and was removed, and that no mirror served
9.2.4.2644.

The floor fired once in run `49212233905`, on the stale value:

```
refusing to build 9.2.4.2644: the published version is 9.2.8.2987
Built 0 APK(s) for spotify:
```

That refusal was only correct if the release still held 9.2.8.2987. It did
not; the audit entry outlived the deleted file. The correction removes the
value. The next run can attempt 9.2.4.2644 and will record a real skip or a
build.

`plan_prune` only deletes an old asset when an asset of the same app and
architecture arrives. A refused app therefore keeps its old asset until a
replacement exists. That is why the stock artifacts survived several guarded
runs and needed one manual deletion.

One correction to the fix that added the version floor: run `49207986769`
replaced a `pocketcasts` 8.26.3 asset with 8.16, and commit `6aad1ec`
described that as the cost the floor prevents. The 8.26.3 artifact had applied
1 of 2 patches, with the real patch failing, so it was stock. Replacing it
with a genuine 8.16 build was the better outcome. The floor remains useful for
future genuine builds, and the audit cleanup above makes the value it protects
real rather than a deleted file's name.

## 3. What a green run means now

- A per-app anomaly is recorded, not fatal. `resolve` writes the plan, names
  any `REGRESSION` or `FAILED` row on stdout, and exits 0. The matrix builder
  does not build a row without a target.
- A skipped build has to say so. The verify step counts the APKs the job
  produced, and a zero count is only allowed when the job's outcome file says
  `SKIP` or `STOCK`.
- A transient exit 3 ("nothing obtainable") is retried once with a clean
  workspace before a skip is recorded.
- Publish checks the release against the audit. It fails if any built APK is
  missing from the release.
- A run that reports failed patches and no applied ones is recorded as
  `PATCH_FAILED` and is not signed or published.
- A run whose only applied patch is engine-injected is recorded as `STOCK`.
  The workflow logs a warning and publishes nothing for that app.
- A `latest` download newer than the requested fallback target is recorded as
  `SKIP`. The fallback is for finding an older release.
- A fallback below the version the release already holds is refused in `src`
  before its download. The matrix passes `previous` to every build job as
  `ALWAYSLATEST_PREVIOUS_VERSION`; without that value the guard compared
  against an empty string.
- The patcher jar is downloaded from pinned tag `v2.7.0`, with retries and a
  newest-release fallback for a withdrawn tag.
- The schedule keeps itself alive with a throwaway tag write and delete,
  because GitHub disables scheduled workflows in a public repository after 60
  days without ref activity.
- `watchdog.yml` runs a second schedule and dispatches `build.yml` when no
  build is queued, running, or finished within 20 hours.

A run can still be red, and should be: a `REGRESSION` row, an APK that fails
signature verification, a build that exits 4 with no fallback and is not a
refusal, a missing release asset, or a crash.

## 4. Run history

| Run | Trigger | Result | What it proved |
|---|---|---|---|
| `48779010147` | dispatch | success (3.6 m) | first end-to-end green |
| `48908110569` | dispatch | success (25.8 m) | first full-catalogue attempt: 27 jobs green, 11 APKs |
| `48913642539` | dispatch | success (22.9 m) | 13 builds, but no APKs attached: the verify step's `${APP_NAME}` was unset |
| `48924196086` | dispatch | success (29.1 m) | 24 apps built and audited; 22 attached |
| `49119129596` | dispatch | success (29.2 m) | 25 apps built and attached, including `brave`'s first APK |
| `49122512935` | dispatch | success (28.0 m) | 26 apps built and attached; one `FAILED` and one `SKIP` row |
| `49127465564` | dispatch | success (24.8 m) | the same 26 builds after the repository became public |
| `49129829312` | dispatch | success (25.1 m) | pinned dependencies, the retrying patcher fetch and the zero-patch guard; 26 APKs |
| `49194334408` | dispatch | success (25.0 m) | 26 APKs and the first audit that named every asset's hash and size |
| `49205620325` | dispatch | success (0.2 m) | the watchdog dispatched `build.yml`; it created run `49205634342` |
| `49205634342` | dispatch | success (25.2 m) | the old code on `66f549a`; it published another round of stock APKs, later removed |
| `49207986769` | dispatch | success (29.0 m) | the first guarded run on `bde1337`: 27 of 27 build jobs green, 20 built, five stock refusals, two skips |
| `49212233905` | dispatch | success (38.8 m) | the guarded run on `6aad1ec`: 27 of 27 build jobs green, 20 APKs, 22 assets, 1:1 audit |

Run `49207884134` and run `49211956521` are push-triggered `tests.yml` runs,
not builds. Both are green.

The scheduled 00:30 UTC build on 2026-12-14 was never created. The watchdog
was started by hand at 03:28 UTC, and it dispatched `build.yml`; no scheduled
watchdog run has been observed. The watchdog is a second scheduled workflow,
so it shares the scheduler's failure mode; it reduces the chance of a missed
day and does not remove it.

## 5. Verified

- Run `49212233905` finished green in 38.8 minutes. All 27 build jobs
  succeeded, and `resolve`, `publish` and `keep the schedule alive` succeeded.
- Its publish log reads `built 20 apk(s); the release holds 22 asset(s)` and
  `every build is present in the release`.
- Its outcome merge reads
  `applied 27 outcome(s) -> out/freshness.json (BUILD=14, PATCH_GAP=6, FAILED=6, SKIP=2)`.
- The release now holds 20 APKs and 2 audit files. The audit claims 20 assets,
  every claimed asset is present, no APK is unclaimed, every claimed size
  matches the release, and every claimed row carries a `sha256`.
- The audit's counts and rows agree with the 27 outcome files: 14 `BUILT`,
  6 `PATCH_GAP`, 5 `STOCK` and 2 `SKIP`. `duolingo` has no build job and its
  `FAILED` row comes from `resolve`.
- Every remaining `previous_version` in the audit names an app whose APK is on
  the release. The six deleted apps and `duolingo` have `previous_version:
  null`.
- `python -m pytest tests/unit -o addopts= -q` gives 145 passed and exit 0.
- The workflow YAML parses, with jobs `resolve`, `build`, `publish` and
  `keepalive`. The Build step's environment contains
  `ALWAYSLATEST_PREVIOUS_VERSION: ${{ matrix.previous }}`, and
  `build_matrix.json` for run `49212233905` carries `previous` for every app.
- The patcher pin fix was exercised locally with Git Bash against the real
  release: `bash -n` exit 0, the script exit 0, and it printed
  `patcher: tools/morphe-cli.jar (50116635 bytes) from morphe-desktop-2.7.0-all.jar (v2.7.0)`.
- The same script in run `49212233905` logged `(newest release)` in all 28
  calls. Its `--tag` flag does not exist; the pin silently used the fallback.
  Commit `af3d6af` changes it to the positional tag. The next build exercises
  the pinned path in CI.
- The stock guard is covered by unit tests for the injected-only case, a real
  patch alongside the injected one (the `tiktok` case), and the requirement
  that both the result and a known injection are present.
- The serve-newer guard is covered for a newer, equal and older release, and
  for a missing target.
- The monotonic guard is covered for an older fallback, and the matrix test
  asserts the `previous` field reaches the builder.
- Run `49207986769` published 20 APKs after refusing `brave`, `oddmar`,
  `pinterest`, `red-ball-4` and `truecaller` as `STOCK`, and skipping
  `spotify` and `minimalwidgets`. Its publish log reads
  `built 20 apk(s); the release holds 28 asset(s)`.
- The watchdog ran when dispatched by hand: run `49205620325` logged
  `dispatched build.yml on main` and created run `49205634342`.
- The keepalive ran in production: the tag write and delete succeeded, moved
  the repository's `pushed_at`, and left no `keepalive-*` ref.
- The release's `freshness.json` and `RELEASE_NOTES.md` were corrected by hand
  after the six deletions. The corrected audit is the file the next run reads.
- `git log` shows 49 of 49 commits at `%G? = G` at the time of writing,
  author and committer `Souvik Dey <imsovikde@gmail.com>`, and no trailers.
  `af3d6af` is the last code commit this page covers.
- `LICENSE` is GPL-3.0 and `NOTICE` names the upstream commit
  `5ea78afd2cf845fa4c4a100a88861e14f554070c`.

## 6. Not verified

- No APK has been installed or run. Signing, package name and versionName are
  checked. What the patched apps do is not.
- No scheduled run has completed on its own. The 00:30 UTC build never
  appeared, and the watchdog run that dispatched a replacement was started by
  hand. The two green full-catalogue runs were dispatches.
- The pinned patcher path has run locally against the real release but not yet
  in CI. `af3d6af` will exercise it on the next build.
- The exit-3 retry has not been observed recovering a transient mirror
  failure.
- The `REGRESSION` gate has never fired in production, because no public
  release has been observed moving backwards.
- The keepalive has not been observed preventing the 60-day disablement; the
  timer cannot be tested without waiting out the window.
- The stock guard detects engine-injected-only results. A bundle patch that
  matches a fingerprint but changes nothing would pass it. No APK has been
  installed to test that case.
- Applying every patch to the newest version is not achievable for `adm`,
  `discord`, `spotify`, `tiktok` and `youtube`. Their forced attempts applied
  1 of 4, 1 of 79, 1 of 8, 1 of 146 and 8 of 135 patches, all below the 35%
  threshold. The pipeline refuses those results rather than publishing a
  stock app.

## 7. Known constraints

- `duolingo` has no patch source. GitHub serves the only mapped bundle
  repository as `403 {"reason":"tos"}`, which is a server-side block.
- `minimalwidgets` is absent from every credential-free source. APKPure holds
  0 releases, APKMirror returns no app page, Uptodown has no page under 28
  name variants, and Aptoide answers 404 while its control calls succeed.
- Uptodown's download page loads Cloudflare Turnstile. The pipeline reports
  versions from it and does not script past the CAPTCHA.
- APKMirror answers 429 to CI runners in bursts and rotates browser profiles
  before giving up.
- APKPure lags Play for some apps. `brave` is the current example: the public
  target is 1.101.63, and the newest artifact APKPure served is 1.99.57.
- A bundle can top out below a version the release already holds. `paresh`'s
  `sdmse` bundle tops out at `1.7.3-rc0`; the release had a stock `2.2.3-rc0`
  artifact, and the genuine `1.7.3-rc0` build replaced it. The version floor
  protects a genuine published build, and `plan_prune` removes the old asset
  only when the replacement arrives.
- Version strings carry build metadata. Only the leading dotted-numeric run is
  compared, so `9.96.0 build 14 74904` equals `9.96.0`.
- The scheduler can delay or drop a run. The 00:30 UTC build on 2026-12-14 is
  one observed drop. `watchdog.yml` is a second scheduled workflow with the
  same underlying failure mode.
- Signatures are APK Signature Scheme v2/v3 with a key from CI secrets.
  Rotating the key forces every installed user to reinstall; see
  `docs/RUNBOOK.md`.
- The repository is public, so the release and its 20 patched APKs are public.
  Redistributing patched builds of proprietary applications carries
  DMCA/takedown risk. A rights holder can see and act on it.
- Only `SIGNING_KEYSTORE_B64`, `SIGNING_KEY_ALIAS`, `SIGNING_KEY_PASS` and
  `SIGNING_STORE_PASS` are configured. There is no `CUSTOM_GH_TOKEN`.
- The patcher tag is pinned to `v2.7.0`; if that release is withdrawn, the
  script falls back to the newest release. A future CLI major release could
  change the log lines the guards parse, and the pin is what keeps that
  change out until a human tests it.
- If an asset is ever deleted by hand again, clear that row's
  `previous_version` in `freshness.json`. The pipeline does not detect a
  deleted file when it reads the previous audit.

## 8. What would close the remaining apps

The five apps refused as `STOCK` (`brave`, `oddmar`, `pinterest`, `red-ball-4`,
`truecaller`) need patch bundles whose fingerprints match their newest
releases. `spotify` needs the same, or a mirror that serves `9.2.4.2644`, the
newest version its bundle supports; no mirror served it in the observed runs.

`duolingo` needs a patch bundle that lists `com.duolingo` and is not blocked
by GitHub. `minimalwidgets` needs a source that carries
`com.jndapp.minimal.widgets`; the two candidates are a Google account in CI
for Play, or a mirror that starts carrying it.

"100% patched on the newest release" is not a state this pipeline can reach
for every app today. The pipeline states the distance, refuses a stock result,
and does not label a stock app as a build.
