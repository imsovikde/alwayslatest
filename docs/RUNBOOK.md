# Runbook

## Daily behaviour

`build.yml` runs at `30 0 * * *` (06:00 IST). It:

1. resolves the public version and the patch ceiling for **every app in
   `patch-config.json`**, writing `freshness.json`;
2. builds every app whose decision is `BUILD` — `native` when the bundle
   supports the release, `forced` (`morphe patch --force`) when it does not;
3. if a forced build exits `4` (patches did not apply), retries the same app at
   the bundle's ceiling and records `PATCH_GAP`;
4. verifies each artifact: manifest version, and a signature `apksigner`
   accepts; only verified files are staged for upload;
5. merges what each job actually did (`engine apply-outcomes`) into the audit
   before writing the release body;
6. updates the single `latest` release in place: upload new, rewrite notes,
   delete superseded;
7. fails the run if any app is `REGRESSION`.

Exit codes from the build step are load-bearing:

| Code | Meaning | Workflow reaction |
|---|---|---|
| 0 | a verified APK exists | attach it |
| 3 | nothing obtainable (mirror did not serve the release) | `SKIP`, spend nothing else |
| 4 | the patches did not apply, or too few of them did | retry at the ceiling, then publish `PATCH_GAP` |
| 1 | anything else | fail the job |

Code `4` covers two measured situations. The obvious one is the patcher
aborting. The other is the patcher exiting 0 after applying almost nothing: a
forced run points the bundle's fingerprints at a release it was not written
against, so a few misses are normal, but 8 of 134 applied is an unpatched app
with a new version number. The build refuses below 35% applied, records the
counts in its outcome, and the release body states them (`applied 8 of 134
patches`). `FORCE_MIN_APPLIED_RATIO` in `src/__main__.py` is that floor.

A `SKIP` app spends nothing. It is not an "up to date" claim, and the release
body says which one it is. A `FAILED` app does not fail the run: it is a fact
about the world — a blocked bundle, a dead mirror — and the release page states
it. `python -m engine freshness --strict` is the opt-in that makes it fatal.

## Building one app on demand

From Actions → **build** → *Run workflow*:

- `apps` empty → the whole catalogue.
- `apps` = `spotify` (or several, space separated) → just those.
- `force` false → refuse to build anything newer than the bundle's own ceiling.

The identical thing locally:

```bash
python -m engine build --app spotify                 # newest release, forced if needed
python -m engine build --app youtube --version 21.49.127   # pin a version
python -m engine build --app youtube --dry-run       # decide, print, build nothing
```

## An app is stuck at `PATCH_GAP`

`PATCH_GAP` now means something specific: the newest release was attempted with
`--force` and the patched output did not verify, so the bundle's ceiling was
built instead. It is the fallback, not the plan. The release body names both
numbers and, when the forced run got far enough to report, how many patches it
actually applied.

```bash
python -m engine freshness --apps <app>
```

If the ceiling has not moved in two weeks, watch the bundle repository:

```bash
gh release list --repo MorpheApp/morphe-patches --limit 5
```

A dev bundle that patches the newer version is adopted on the next run with no
code change, and the app goes back to `native` `BUILD`.

## An app is `FAILED`

Four causes, in order of frequency:

1. **bundle source unreachable.** Duolingo is the standing example:
   `hoo-dles/morphe-patches` returns `HTTP 403 — repository access blocked`.
   Nothing to do but wait or point `sources/hoodles.json` at a live fork.
2. **bundle unreadable by the parser.** The reason string quotes the CLI:
   `CLI returned no versions`. Check that the version shape is covered —
   Reddit's `2026.40.0`, Instagram's `457.0.0.55.73` and Discord's
   `351.11 - Stable` are all real cases that once failed here.
3. **no public version resolved.** APKPure's API and Aptoide both failed, or the
   app's version shape is outside what `_plausible` accepts. Re-run
   `python -m engine doctor`; the per-source table names the failing probe.
4. **target not downloadable.** The version exists and is patchable but no
   credential-free mirror serves it. The job exits 3 and the app is skipped
   rather than built from something older.

## An app is `REGRESSION`

The public release is older than what is already published, or something
reduced the ceiling below it. Do **not** publish. Either wait, or roll back
deliberately:

```bash
python -m engine build --app <app> --version <version> --rollback-authorized
```

The release note records the rollback, the version, and the fact that it was
authorised.

## A mirror died

`engine/freshness/public_version.py` probes three sources and keeps the highest.
One dead source degrades corroboration, not the answer. If two die, the status
becomes `FAILED` and the previous build is retained — an outage is not an
"up to date" signal.

## Rotating the signing key

Rotating means every installed user must uninstall before updating; there is no
silent path. Only do it if the key leaks.

```bash
keytool -genkeypair -v -keystore release.jks -alias alwayslatest \
  -keyalg RSA -keysize 4096 -validity 10000
base64 -w0 release.jks | gh secret set SIGNING_KEYSTORE_B64
gh secret set SIGNING_STORE_PASS --body '<pass>'
gh secret set SIGNING_KEY_PASS   --body '<pass>'
gh secret set SIGNING_KEY_ALIAS  --body 'alwayslatest'
```

## What never to do

- Re-run a failing build against an older version to make it green.
- Mark a mirror outage as "no update".
- Add `continue-on-error` to the publish path.
- Commit a keystore.
