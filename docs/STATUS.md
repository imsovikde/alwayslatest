# Status

What this repository does, what it was observed to do, and what has not been
observed. Written from run logs and downloaded artifacts, not from intent.

Last updated: 2026-12-11, after workflow run `48782183973`.

---

## 1. The claim, and its current measurement

> Every APK published here was built from the newest version of that app that
> could be patched at the time of the run, and the distance to the public
> release is published alongside it.

From the `freshness.json` attached to the `latest` release, generated
`2026-12-11T12:25:55Z`:

| App | Status | Public latest | Patches support | Built | Previous | Behind |
|---|---|---|---|---|---|---|
| youtube | `PATCH_GAP` | 21.49.127 | 21.35.448 | 21.35.448 | 21.35.448 | minor+14 |
| youtube-music | `PATCH_GAP` | 9.49.53 | 9.35.54 | 9.35.54 | 9.35.54 | minor+14 |
| duolingo | `FAILED` | 6.108.3 | — | — | 6.98.4 | — |

`PATCH_GAP` means the newest *patchable* version was built and the gap is
stated. No Morphe bundle published to date patches above YouTube `21.35.448`:
`morphe-patches` v2.5.0 (stable) and v2.6.0-dev.10 (dev, published
2026-12-11) were both measured at that ceiling. A build claiming
`21.49.127` would be a lie, so none is attempted.

`duolingo` has no `built` value because nothing was built. Its bundle source
`hoo-dles/morphe-patches` returns `HTTP 403` with `"reason":"tos"`, blocked
2026-11-18. `6.98.4` is what the imported release page held; it is recorded as
`previous_version`, not as a build.

## 2. Artifacts that exist

From `2026-12-11` runs, downloaded and re-verified locally with
`aapt2 dump badging` and `apksigner verify --print-certs`:

| File | Package | versionName | Size | SHA-256 | Signer |
|---|---|---|---|---|---|
| `youtube-universal-morphe-v21.35.448.apk` | `app.morphe.android.youtube` | 21.35.448 | 191.6 MB | `4d1934eec6175d49…` | `CN=alwayslatest`, cert `cd5fd87f…` |
| `youtube-music-arm64-v8a-morphe-v9.35.54.apk` | `app.morphe.android.apps.youtube.music` | 9.35.54 | 79.5 MB | `1618bd79195ff834…` | `CN=alwayslatest`, cert `cd5fd87f…` |

Both are signed with the repository key derived from
`SIGNING_KEYSTORE_B64`. Neither was installed on a device or opened. See
`docs/ARTIFACT-EVIDENCE.md` for the separate local build that produced a
223,224,127-byte YouTube APK from a 203,387,308-byte Google-signed input.

## 3. Run history

Every dispatched run, with its observed result:

| Run | Result | What it proved |
|---|---|---|
| `48774713337` | success (34 s) | nothing: the patcher jar was not found, the matrix was empty, nothing was built |
| `48775392464` | failure (21 s) | `--cli` had a `None` default and one call site wrapped it in `Path()`; resolve died with `TypeError` |
| `48776594256` | failure (2 m 52 s) | APKs were built and published **unsigned**, because `src` signed with the deleted `keystore/public.jks` |
| `48777671716` | failure (2 m 28 s) | APKs were signed correctly; the verify step killed itself on `apksigner --print-certs \| grep` |
| `48779010147` | success (3 m 34 s) | first end-to-end green: resolve, both builds, publish, signed assets |
| `48781437224` | success (3 m 39 s) | body rendered from arrived artifacts (`APKs 2`, real sizes and digests) |
| `48782183973` | success (3 m 27 s) | failed rows no longer claim a build; `duolingo built` is empty |

The `tests` workflow ran on every push and finished `success` each time,
including the `live (network)` job that probes the real mirrors and reads the
real patch bundles.

Four of the seven dispatched runs failed. That history is the record of what
was actually done, and it is kept because the failures are the evidence for
`docs/GAP-ANALYSIS.md` D9–D14.

## 4. Verified

- `python -m pytest tests/unit -q` → 51 passed, exit 0.
- `tests` workflow (`unit` + `live`) → success on every push.
- Published APKs carry `versionName` matching `freshness.json` and the
  repository signer; `apksigner verify` exits 0 for both.
- The release body and `freshness.json` are generated from one payload, so the
  numbers in prose and the numbers in JSON cannot drift.
- `git log` → every commit is `%G? = G`, trailers empty, single author
  `Souvik Dey <imsovikde@gmail.com>`.
- No `.jks`, `.apk`, `.jar` or patch bundle is tracked; `keystore/readme` is the
  only file left in that directory.
- `LICENSE` is GPL-3.0 and `NOTICE` names the upstream commit
  `5ea78afd2cf845fa4c4a100a88861e14f554070c`.

## 5. Not verified

- **No APK has been installed or run.** Signing and manifest identity are
  verified; behaviour of the patched apps is not.
- **Back-to-back scheduling.** The 24-hour cron `30 0 * * *` is configured and
  registered on `main`, but it has not yet fired; every run so far was a
  `workflow_dispatch`. The first unattended run is the proof, and it has not
  happened.
- **A `BUILD` status.** No app currently resolves to `BUILD`; only
  `PATCH_GAP` and `FAILED` have been exercised end to end. The `BUILD` path is
  covered by unit tests, not by a live run.
- **A `REGRESSION` stop.** The guard is unit-tested; it has never fired in a
  live workflow because no ceiling has moved backwards yet.
- **`UP_TO_DATE` short-circuit.** Unit-tested; not observed live.
- **Patch-ceiling adoption after an upstream bundle update.** The engine reads
  dev and stable each run and would adopt a higher ceiling automatically. That
  handover has not been observed because no bundle has raised its ceiling yet.

## 6. Known constraints

- The build jobs download stock APKs through the inherited `src/` scrapers.
  APKMirror answers Cloudflare `403` to plain HTTP; the working paths are
  `api.pureapk.com` (protobuf) and `ws75.aptoide.com` (JSON). APKPure does not
  host YouTube `21.35.448` — it tops out at `21.35.447`.
- APK Signature Scheme v2/v3 only, key from CI secrets. Rotating the key forces
  every installed user to uninstall first; see `docs/RUNBOOK.md`.
- The repository redistributes patched builds of proprietary applications. That
  is a licensing risk taken on by publishing them, not something the code can
  fix; it is stated here rather than omitted.
