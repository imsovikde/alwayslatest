# Status

What this repository does, what it was observed to do, and what has not been
observed. Written from run logs, release assets and downloaded artifacts, not
from intent.

Last updated: 2026-12-12, after workflow run `48924196086` (commit `cd5ea94`).

---

## 1. The claim, and its current measurement

> Every APK published here was built from the newest version of that app that
> could be patched at the time of the run, and the distance to the public
> release is published alongside it.

From the `freshness.json` and release body of run `48924196086`, generated
`2026-12-12T03:21:18Z`:

| App | Status | Public latest | Bundle supports | Built | Behind |
|---|---|---|---|---|---|
| adm | `PATCH_GAP` | 14.0.44 | 14.0.39 | 14.0.39 | patch+5 |
| brave | `SKIP` | 1.100.62 | 1.100.59 | — | — |
| chess | `BUILD` | 4.10.36 | 4.10.29 | 4.10.36-googleplay | 0 |
| depthwallpaper | `BUILD` | 3.1.06 | 2.1.07 | 3.1.06 | 0 |
| discord | `PATCH_GAP` | 357.17 | 351.11 | 351.11 - Stable | major+6 |
| duolingo | `FAILED` | 6.108.3 | — | — | — |
| facebook | `BUILD` | 590.1.0.55.111 | 589.0.0.103.55 | 590.1.0.55.111 | 0 |
| gboard | `BUILD` | 18.8.3.1022711984 | 18.8.3.1022711984 | 18.8.3.1022711984 | 0 |
| google-maps | `BUILD` | 26.49.00.1032234246 | 26.49.00.1032234246 | 26.49.00.1032234246 | 0 |
| google-photos | `BUILD` | 8.4.0.1038368332 | 7.92.0.977185651 | 8.4.0.1038368332 | 0 |
| instagram | `BUILD` | 458.0.0.58.163 | 457.0.0.55.73 | 458.0.0.58.163 | 0 |
| minimalwidgets | `SKIP` | 2.2.11 | — | — | — |
| netflix | `BUILD` | 9.95.0 | 9.95.0 | 9.95.0 build 3 74836 | 0 |
| oddmar | `BUILD` | 0.111 | 0.111 | 0.111 | 0 |
| pinterest | `PATCH_GAP` | 14.35.0 | 14.46.0 | 14.25.0 | minor+10 |
| pocketcasts | `BUILD` | 8.26.3 | 8.16 | 8.26.3 | 0 |
| red-ball-4 | `BUILD` | 1.17.03 | 1.17.03 | 1.17.03 | 0 |
| reddit | `BUILD` | 2026.49.0 | 2026.40.0 | 2026.49.0 | 0 |
| sdmaidse | `BUILD` | 2.2.3 | 1.7.3 | 2.2.3-rc0 | 0 |
| spotify | `PATCH_GAP` | 9.2.8.2987 | 9.2.4.2644 | 9.2.8.2987 | 0 |
| telegram | `PATCH_GAP` | 13.4.6 | 13.4.4 | 13.4.4 | patch+2 |
| threads | `BUILD` | 458.0.0.54.164 | 457.0.0.57.74 | 458.0.0.54.164 | 0 |
| tiktok | `PATCH_GAP` | 48.2.3 | 48.1.3 | 48.1.3 | minor+1 |
| truecaller | `BUILD` | 26.48.7 | 26.48.7 | 26.48.7 | 0 |
| twitter | `BUILD` | 12.50.0 | 12.41.0 | 12.50.0-prod.01 | 0 |
| youtube | `PATCH_GAP` | 21.50.522 | 21.35.448 | 21.35.448 | minor+15 |
| youtube-music | `BUILD` | 9.50.51 | 9.35.54 | 9.50.51 | 0 |

Counts: `BUILD 17`, `PATCH_GAP 7`, `SKIP 3`, `FAILED 1`, `REGRESSION 0`.

`BUILD` means the newest public release was built. `PATCH_GAP` means the
newest release the bundle declares support for was built and the distance to
the public release is stated. `forced` in the release body means the patcher
was told to ignore its version check because the public release is newer than
the bundle's range.

Two `PATCH_GAP` rows are worth reading twice, because they are the honest
version of "newest":

- `pinterest`: the bundle declares support up to `14.46.0`, which is *newer*
  than the public `14.35.0`, but no reachable mirror serves anything above
  `14.25.0`. The build is real; the gap is a mirror lag, and it says so.
- `discord` and `adm`: the forced build was refused because it applied 1 of 79
  and 1 of 4 patches. A build with the newest version number and almost none of
  the patches is an unpatched stock app wearing a new label, so the fallback was
  built instead and the distance is stated.

### Three apps have no build, for three different reasons

**`duolingo`** — no patch source exists. All 20 bundles configured in
`sources/` were asked directly with
`morphe-cli list-versions -f com.duolingo --patches <bundle>`; none lists the
package. The only bundle that did, `hoo-dles/morphe-patches`, is gone: its
GitHub page reads *"This repository has been disabled. Access to this
repository has been disabled by GitHub Staff due to a violation of GitHub's
terms of service."* That is a staff action served identically from every
address, so a VPN or proxy cannot change it, and working around it would
endanger the account that publishes this release. Nothing is built, and the
row says `FAILED` rather than pretending otherwise.

**`brave`** — the app had a Play Store config marked `exclusive: true`, so it
was the only mirror ever tried, and `gplaydl` cannot download anonymously
(`rc=1`, then `rc=1` again for arm64). No other source was reached by design.
The exclusivity is removed and an APKPure config exists, which was verified to
serve `1.99.57` (HTTP 200, 176,294,293 bytes). The public release is `1.100.62`,
so the next run should publish a `PATCH_GAP` at `1.99.57` — APKPure's newest.

**`1-1-1-1` and `minimalwidgets`** — neither is carried by a reachable mirror.
`api.pureapk.com` answers `INVALID_COMMAND` for
`com.cloudflare.onedotonedotonedotone` and `com.jndapp.minimal.widgets`.
Uptodown has no page for `minimalwidgets`, and for `1-1-1-1` it lists the
version `5.9.27.29` but its download button carries only `data-app-id` /
`data-file-id`; the real URL is produced by page JavaScript, so the scraper
finds no link. APKCombo times out. These are recorded as `SKIP`, which means
nothing was spent, not that the app is current.

## 2. Artifacts that exist

Run `48924196086` attached 24 APKs. Sizes, SHA-256 digests and versions are in
the release body and in `freshness.json`; both are rendered from one payload so
they cannot disagree.

**The release held 22, not 24, when the run finished.** The two missing files
were `discord` and `netflix`, whose version strings contain spaces
(`351.11 - Stable`, `9.95.0 build 3 74836`). GitHub rewrote those spaces to
dots on upload; the prune step compared its stored name against the local one,
found no match, and deleted both assets it had just uploaded. Fixed in
`_artifact_version()` (no whitespace ever reaches an artifact name) and in
`plan_prune()` (a host-renamed upload is still this run's upload). The audit now
also demotes any row that claims a build whose file never arrived, which is what
prevented a silent permanent loss: `netflix` would have been skipped as
"already published" on every future run.

## 3. Run history

| Run | Result | What it proved |
|---|---|---|
| `48774713337` | success (34 s) | nothing: the patcher jar was not found, the matrix was empty |
| `48775392464` | failure (21 s) | `--cli` had a `None` default; resolve died with `TypeError` |
| `48776594256` | failure (2 m 52 s) | APKs were published **unsigned**, signed with the deleted `keystore/public.jks` |
| `48777671716` | failure (2 m 28 s) | correctly signed; the verify step killed itself on `apksigner --print-certs \| grep` |
| `48779010147` | success (3 m 34 s) | first end-to-end green |
| `48781437224` | success (3 m 39 s) | body rendered from arrived artifacts |
| `48782183973` | success (3 m 27 s) | failed rows stopped claiming a build |
| `48908110569` | success (25.8 m) | first full-catalogue attempt: 27 jobs green, 11 APKs; `freshness.json` said `BUILD 0` because the build wrote `BUILT` and the publisher only knew `BUILD` |
| `48913642539` | success (22.9 m) | 13 `BUILD` measured correctly, then **zero** APKs attached: the verify step's `${APP_NAME}` was unset and its empty-dir guard counted the repository |
| `48924196086` | success (29.1 m) | 24 apps built and audited; 22 attached, because the prune deleted the two whose names had spaces |
| `48934653158` | failure (4 m) | resolve refused to start: `REGRESSION: twitter, netflix`. Both were false — the *published* strings `12.50.0-prod.01` and `9.95.0 build 3 74836` were being read as newer than the public `12.50.0` / `9.95.0`. Fixed in `version.parse`, which now keeps only the leading dotted-numeric run |

The `tests` workflow (unit + live) ran on every push and finished `success`
each time.

## 4. Verified

- `python -m pytest tests/unit -q` → 118 passed, exit 0.
- The workflow YAML parses (`yaml.safe_load`), jobs `resolve`, `build`,
  `publish`.
- APKPure's signed list, live: `com.discord` `357.17` → HTTP 200,
  254,201,803 bytes, `application/xapk-package-archive`; `com.brave.browser`
  `1.99.57` → 176,294,293 bytes; `com.spotify.music` `9.2.8.2987` →
  161,356,927; `com.pinterest` `14.25.0` → 112,866,375. All four are ZIP
  (`PK\x03\x04`).
- Bundle ceilings, live: gboard `18.8.3.1022711984-release-arm64-v8a`,
  piko-newx `12.41.0-prod.01`, chess `4.10.29-googleplay`, sdmaidse
  `1.7.3-rc0` all parse with `error: None`.
- 20 configured bundles asked for `com.duolingo`: none lists it.
- Release body and `freshness.json` are generated from one payload.
- `git log` → every commit is `%G? = G`, trailers empty, single author
  `Souvik Dey <imsovikde@gmail.com>`.
- No `.jks`, `.apk`, `.jar` or patch bundle is tracked.
- `LICENSE` is GPL-3.0 and `NOTICE` names the upstream commit
  `5ea78afd2cf845fa4c4a100a88861e14f554070c`.

## 5. Not verified

- **No APK has been installed or run.** Signing, package and versionName are
  verified; the behaviour of the patched apps is not.
- **No 24-hour cycle has completed on its own yet.** The cron is registered;
  every run so far was a `workflow_dispatch` or a push.
- **The space-in-filename fix has not completed a live run.** It is covered by
  unit tests and by the exact log line from `48924196086`
  (`pruning: ['discord-...-351.11.-.Stable.apk', ...]`), but the next dispatch
  is the proof that discord and netflix land and stay.
- **`brave` has not yet produced an APK.** The exclusivity removal and its
  APKPure config are untested end to end.
- **A `REGRESSION` stop** has never fired live; no ceiling has moved backwards
  while a build was published above it.
- **`1-1-1-1` and `minimalwidgets`** have no observed download path. Closing
  them means reverse-engineering Uptodown's JavaScript download endpoint or
  adding a mirror that carries them, not a configuration change.

## 6. Known constraints

- APKMirror answers a Cloudflare challenge to plain HTTP and was observed
  rotating through 8 browser profiles without success in every run. It is
  configured but effectively unavailable from CI.
- `api.pureapk.com` requires the `APKPure/3.20.14` client headers and answers
  with a protobuf; the release list is read from the signed
  `download.pureapk.com` URLs embedded in it, whose `_fn` parameter is the
  base64 of the vendor's own filename. The older `?pkg=` + JSON path returned
  `None` for every app and made every CDN attempt a `403`.
- APKPure lags Play for some apps (`brave` 1.99.57 vs 1.100.62, `pinterest`
  14.25.0 vs 14.35.0). The download plan therefore tries the exact target and
  then the vendor's newest; a result older than the public release is published
  as `PATCH_GAP`, never as `BUILD`.
- A patch bundle can move backwards. `paresh`'s sdmse bundle tops out at
  `1.7.3-rc0` while the release holds `2.2.3-rc0`; the build refuses the older
  fallback and keeps the newer published build rather than downgrading it.
- Version names carry build metadata that is not part of the version. Only the
  leading dotted-numeric run is compared, so `9.95.0 build 3 74836` and
  `12.50.0-prod.01` equal `9.95.0` and `12.50.0`. Without that, a published
  build looks newer than the release it came from and `resolve` refuses the run
  with a `REGRESSION` that is not real. The cost: two builds of the same base
  version with different build counters compare equal.
- APK Signature Scheme v2/v3 only, key from CI secrets. Rotating the key forces
  every installed user to uninstall first; see `docs/RUNBOOK.md`.
- The repository redistributes patched builds of proprietary applications. That
  is a licensing risk taken on by publishing them, not something the code can
  fix; it is stated here rather than omitted.
