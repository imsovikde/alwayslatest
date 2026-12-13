# Status

What this repository does, what it was observed to do, and what has not been
observed. It is written from run logs, release assets and downloaded artifacts.

Last updated: 2026-12-13, after run `49122512935` (commit `43e74db`).

---

## 1. The claim, and its current measurement

> Every APK published here was built from the newest version of that app that
> could be patched at the time of the run, and the distance to the public
> release is published alongside it.

From the release's own `freshness.json` for run `49122512935`, generated
`2026-12-13T14:41:35Z`:

| App | Status | Target | Built |
|---|---|---|---|
| 1-1-1-1 | `BUILD` | 6.38.12 | 6.38.12 |
| adm | `PATCH_GAP` | 14.0.44 | 14.0.39 |
| brave | `PATCH_GAP` | 1.101.63 | 1.99.57 |
| chess | `BUILD` | 4.10.36 | 4.10.36-googleplay |
| depthwallpaper | `BUILD` | 3.1.06 | 3.1.06 |
| discord | `PATCH_GAP` | 357.17 | 351.11 - Stable |
| duolingo | `FAILED` | - | - |
| facebook | `BUILD` | 590.1.0.55.111 | 590.1.0.55.111 |
| gboard | `BUILD` | 18.8.3.1022711984 | 18.8.3.1022711984-release-arm64-v8a |
| google-maps | `BUILD` | 26.49.00.1032234246 | 26.49.00.1032234246 |
| google-photos | `BUILD` | 8.4.0.1038368332 | 8.4.0.1038368332 |
| instagram | `BUILD` | 458.0.0.58.163 | 458.0.0.58.163 |
| minimalwidgets | `SKIP` | 2.2.11 | - |
| netflix | `BUILD` | 9.96.0 | 9.96.0 build 14 74904 |
| oddmar | `BUILD` | 0.111 | 0.111 |
| pinterest | `PATCH_GAP` | 14.35.0 | 14.25.0 |
| pocketcasts | `BUILD` | 8.26.3 | 8.26.3 |
| red-ball-4 | `BUILD` | 1.17.03 | 1.17.03 |
| reddit | `BUILD` | 2026.49.0 | 2026.49.0 |
| sdmaidse | `BUILD` | 2.2.3 | 2.2.3-rc0 |
| spotify | `PATCH_GAP` | 9.2.8.2987 | 9.2.8.2987 |
| telegram | `BUILD` | 13.4.6 | 13.4.6 |
| threads | `BUILD` | 458.0.0.54.164 | 458.0.0.54.164 |
| tiktok | `PATCH_GAP` | 48.2.3 | 48.2.1 |
| truecaller | `BUILD` | 26.48.7 | 26.48.7 |
| twitter | `BUILD` | 12.50.0 | 12.50.0-prod.01 |
| youtube | `PATCH_GAP` | 21.50.522 | 21.35.448 |
| youtube-music | `BUILD` | 9.50.51 | 9.50.51 |

Counts: `BUILD 19`, `PATCH_GAP 7`, `SKIP 1`, `FAILED 1`, `REGRESSION 0`. That
is 26 apps with a measured build out of 28.

`BUILD` means the newest public release was built. `PATCH_GAP` means the build
job produced something older than the public release, and the row names both
versions so the distance is visible. `SKIP` means nothing was spent, which is
not the same as the app being current. `FAILED` means no patch source exists for
the app at all.

Four rows explain themselves:

- `discord` 357.17 was forced and applied 1 of 79 patches. A build with the
  newest version number and almost none of the patches is a stock app wearing a
  new label, so the fallback `351.11` was built instead.
- `adm` 14.0.44 was forced and applied 1 of 4, so the fallback `14.0.39` was
  built.
- `brave` has its first APK. The target was `1.101.63` and the fallback
  `1.100.62`; APKPure serves nothing newer than `1.99.57`, which is what landed.
  The forced and fallback attempts both failed, and the downloader fell through
  to APKPure's newest. The row says `minor+2`.
- `sdmaidse` built `2.2.3-rc0` although its bundle tops out at `1.7.3`. One
  patch (`Unlock Pro`) reported failure, so the artifact is built but that
  feature is absent.

`twitter` and `netflix` are built at `12.50.0-prod.01` and `9.96.0 build 14
74904`. Those suffixes are the apps' own versionName strings. Only the leading
dotted-numeric run is compared, so a published build no longer looks newer than
the release it came from.

`1-1-1-1` is a plain `BUILD` at the exact public version `6.38.12`. It was one
of the three apps with no build, and it now comes from a source added the same
day: APKMirror carries it as a `.apkm` bundle, which the engine merges with
APKEditor before patching.

## 2. Artifacts that exist

Run `49122512935` attached 26 APKs. The release holds 28 assets in total:
those 26 APKs, `freshness.json`, and `RELEASE_NOTES.md`.

Each built row maps to exactly one APK, matched the way the publisher matches
them, by app-name prefix:

- built rows with no asset: none
- assets with no built row: none
- apps holding more than one asset: none

No APK has been installed or run. Signing, package name and versionName are
checked by `apksigner` and `aapt2` in the build job.

## 3. What a green run means now

Four guards decide it, and all four were observed in run `49122512935`.

A per-app anomaly is recorded instead of stopping the catalogue. `resolve`
writes the plan, names any `REGRESSION` or `FAILED` row on stdout, and exits 0.
Those rows carry no target, and the matrix builder refuses to build them. The
old behaviour returned 1, which skipped the whole build matrix: every scheduled
run so far (`48988699672`, `49117264966`) died that way and published nothing.

A skipped build has to say so. The verify step counts the APKs it produced with
`find`, and a zero count is only allowed when the job's own outcome file says
`SKIP`. Anything else fails the job.

A transient skip gets one more attempt. Exit code 3 means "nothing obtainable",
which cannot distinguish an app no mirror carries from a mirror that returned
429 or timed out. The build step now retries that version once before recording
the skip.

The release is checked against the audit after upload. `missing_from_release`
compares the APKs that arrived with the assets the release holds, canonically,
and publish fails if any build is absent. That closes the class of bug that let
run `48924196086` report 24 builds while holding 22.

Run `49122512935` exercised all four at once. `resolve` finished green with one
`FAILED` row (`duolingo`) and one `SKIP` row (`minimalwidgets`), and still
dispatched 27 builds. Every build job finished green. Publish printed
`built 26 apk(s); the release holds 28 asset(s)` and then
`every build is present in the release`.

A run can still be red, and should be:

- a `REGRESSION` row, reported by publish after the other apps are uploaded
- an APK that fails signature verification
- a build that exits 4 with no fallback
- a missing release asset
- any crash, or a publish step that fails

## 4. Run history

| Run | Trigger | Result | What it proved |
|---|---|---|---|
| `48774713337` | dispatch | success (34 s) | nothing: the patcher jar was not found, the matrix was empty |
| `48775392464` | dispatch | failure (21 s) | `--cli` had a `None` default; resolve died with `TypeError` |
| `48776594256` | dispatch | failure (2 m 52 s) | APKs were published unsigned, signed with the deleted `keystore/public.jks` |
| `48777671716` | dispatch | failure (2 m 28 s) | correctly signed; the verify step killed itself on `apksigner --print-certs \| grep` |
| `48779010147` | dispatch | success (3 m 34 s) | first end-to-end green |
| `48781437224` | dispatch | success (3 m 39 s) | body rendered from arrived artifacts |
| `48782183973` | dispatch | success (3 m 27 s) | failed rows stopped claiming a build |
| `48908110569` | dispatch | success (25.8 m) | first full-catalogue attempt: 27 jobs green, 11 APKs; `freshness.json` said `BUILD 0` because the build wrote `BUILT` and the publisher only knew `BUILD` |
| `48913642539` | dispatch | success (22.9 m) | 13 `BUILD` measured correctly, then no APKs attached: the verify step's `${APP_NAME}` was unset and its empty-dir guard counted the repository |
| `48924196086` | dispatch | success (29.1 m) | 24 apps built and audited; 22 attached, because prune deleted the two whose names contain spaces |
| `48934653158` | dispatch | failure (4.8 m) | resolve refused to start: `REGRESSION: twitter, netflix`, both false, from reading build metadata as version components |
| `48988699672` | **schedule** | failure | the same comparison, and the whole matrix was skipped |
| `49117264966` | **schedule** | failure (5.4 m) | `REGRESSION: twitter`; the same comparison, fixed in `f4f7e7f` |
| `49119129596` | dispatch | success (29.2 m) | 25 apps built, 25 assets attached, `brave`'s first APK, audit and release in 1:1 agreement |
| `49122512935` | dispatch | success (28.0 m) | 26 apps built and attached, `1-1-1-1` at the exact public `6.38.12`, resolve green while one row was `FAILED` and one was `SKIP` |

The two scheduled runs both failed in `resolve`, so no daily rebuild has ever
completed on its own. The cron is registered at `30 0 * * *`, and the next
scheduled run is the first one that will execute the repaired path.

## 5. Verified

- `python -m pytest tests/unit -q` gives 130 passed and exit 0.
- The workflow YAML parses, with jobs `resolve`, `build` and `publish`.
- Release `latest` for run `49122512935`: 26 built rows, 26 APK assets, none
  claimed and absent, none present and unclaimed, no app holding two assets.
- Publish's own log for that run: `built 26 apk(s); the release holds 28
  asset(s)` followed by `every build is present in the release`.
- `1-1-1-1` built `6.38.12`, the exact public version, into
  `1-1-1-1-arm64-v8a-morphe-patches-v6.38.12.apk`.
- APKMirror, live: `/apk/cloudflare/1-1-1-1-faster-safer-internet/` exists,
  `get_latest_version` returns `6.38.12`, and `get_download_link` resolves a
  `download.php` URL. All three releases tested (`6.38.12`, `6.38.11`,
  `6.38.10`) answer `content-type: application/vnd.apkm`.
- Uptodown, live: the app page advertises `6.38.12`, and the old code returned
  `6.38.9` because `max()` compared version strings. The new code returns
  `6.38.12`, and the test fails without the change.
- Aptoide, live: `app/get` answers 404 for `com.jndapp.minimal.widgets` and 200
  for `com.chess` and `com.instagram.android`, so the 404 is an absence rather
  than a broken call.
- APKCombo, from the Actions log of run `48924196086`: `curl: (28) Operation
  timed out after 8001 milliseconds`, so the block is the network, not the code.
- APKPure's signed list, live: 0 releases for `com.cloudflare.onedotonedotonedotone`
  and 0 for `com.jndapp.minimal.widgets`.
- `git log` shows every commit at `%G? = G` with empty trailers and a single
  author, `Souvik Dey <imsovikde@gmail.com>`.
- `LICENSE` is GPL-3.0 and `NOTICE` names the upstream commit
  `5ea78afd2cf845fa4c4a100a88861e14f554070c`.

## 6. Not verified

- **No APK has been installed or run.** Signing, package and versionName are
  checked. What the patched apps do is not.
- **No scheduled run has completed.** Both attempts failed in `resolve`, before
  the fix. The next one at `30 0 * * *` is the first live test of that path.
- **The `REGRESSION` gate has never fired live** at the publish stage, because
  no public release has been observed moving backwards.
- **`minimalwidgets` has no observed download path**, and `duolingo` has no
  patch bundle.

## 7. Known constraints

- `duolingo` has no patch source. All 20 bundles configured in `sources/` were
  asked with `morphe-cli list-versions -f com.duolingo --patches <bundle>`, and
  none lists the package. The only bundle that did, `hoo-dles/morphe-patches`,
  is disabled by GitHub Staff for a terms-of-service violation, which the API
  serves as `403 {"reason":"tos"}` from every address. A proxy cannot change a
  server-side block, and working around it would endanger the account that
  publishes this release.
- `minimalwidgets` is absent from every credential-free source. APKPure holds 0
  releases, APKMirror's own search returns no app page for the package or for
  "minimal widgets", Uptodown has no page under 28 name variants, and Aptoide
  answers 404 while its control calls succeed. The app is free, so a Google
  account in CI is the remaining route, and this repository configures none.
- Uptodown's download page now loads Cloudflare Turnstile. Scripting past a
  CAPTCHA is not attempted, so Uptodown can only report versions, not serve
  files.
- APKMirror answers 429 to CI runners in bursts and rotates browser profiles
  before giving up. It is used where it works, with a per-process cooldown.
- `api.pureapk.com` needs the `APKPure/3.20.14` client headers and answers with a
  protobuf. The release list is read from the signed `download.pureapk.com` URLs
  inside it, whose `_fn` parameter is base64 of the vendor's filename. The older
  `?pkg=` plus JSON path returned `None` for every app and made every CDN attempt
  a 403.
- APKPure lags Play for some apps (`brave` 1.99.57 against 1.100.62, `pinterest`
  14.25.0 against 14.35.0). The download plan tries the exact target, then the
  vendor's newest, and an older result is published as `PATCH_GAP`.
- A bundle can move backwards. `paresh`'s sdmse bundle tops out at `1.7.3-rc0`
  while the release holds `2.2.3-rc0`, so the older fallback is refused and the
  published build is kept.
- Version strings carry build metadata that is not part of the version. Only the
  leading dotted-numeric run is compared, so `9.96.0 build 14 74904` equals
  `9.96.0`. Two builds of the same base version with different build counters
  therefore compare equal.
- Signatures are APK Signature Scheme v2/v3 with a key from CI secrets. Rotating
  the key forces every installed user to reinstall; see `docs/RUNBOOK.md`.
- The repository redistributes patched builds of proprietary applications. That
  licensing risk is taken on by publishing them.

## 8. What would close the last two apps

`1-1-1-1` is closed. `apps/apkmirror/1-1-1-1.json` resolved the version and the
download link, and run `49122512935` published `6.38.12`.

`duolingo` needs a patch bundle that lists `com.duolingo`. None of the 23
sources in `sources/` does.

`minimalwidgets` needs a source that carries it. The two candidates are a Google
account in CI, which would let `gplaydl` download the free app from Play, or a
mirror that starts carrying `com.jndapp.minimal.widgets`. Neither is a code
change.
