# Runbook

## Daily behaviour

`build.yml` runs at `30 0 * * *` (06:00 IST). It:

1. resolves the public version and the patch ceiling for every app in the
   catalogue, writing `freshness.json`;
2. builds every app whose decision is `BUILD` or `PATCH_GAP`;
3. verifies each built artifact inside the artifact (manifest version, signer);
4. updates the single `latest` release in place: upload new, rewrite notes,
   delete superseded;
5. fails the run if any app is `REGRESSION`.

A `FAILED` app does not fail the run. It is a fact about the world — a blocked
bundle, a dead mirror — and the release page states it. `python -m engine
freshness --strict` is the opt-in that makes it fatal.

A run where nothing needs building still refreshes `freshness.json`, so the
release page shows liveness rather than silence.

## An app is stuck at `PATCH_GAP`

That is the normal state of a healthy pipeline when patches lag. Nothing is
broken. Check the size of the gap:

```bash
python -m engine freshness --apps <app>
```

If the ceiling has not moved in two weeks, watch the bundle repository:

```bash
gh release list --repo MorpheApp/morphe-patches --limit 5
```

The engine reads dev and stable by default, so a dev bundle that patches the
newer version will be adopted on the next run with no code change.

## An app is `FAILED`

Three causes, in order of frequency:

1. **bundle source unreachable.** Duolingo is the standing example:
   `hoo-dles/morphe-patches` returns `HTTP 403 — repository access blocked`.
   Nothing to do but wait or point `sources/hoodles.json` at a live fork.
2. **no public version resolved.** APKPure's API and Aptoide both failed. Re-run
   `python -m engine doctor`; the per-source table names the failing probe.
3. **target not downloadable.** The version exists and is patchable but no
   credential-free mirror serves it. APKMirror serves `21.35.448` through a
   presigned R2 URL that expires in an hour; APKPure tops out at `21.35.447`.

## An app is `REGRESSION`

Something reduced the ceiling below the published version — usually a bundle
that dropped support for the version we build. Do **not** publish. Either wait
for the bundle to catch up, or roll back deliberately:

```bash
python -m engine build --app <app> --rollback-to <version> --rollback-authorized
```

The release note records the rollback, who authorised it, and why.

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
