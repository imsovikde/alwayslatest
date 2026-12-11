# alwayslatest

Nightly APKs built from the newest app version that can actually be patched,
plus a published audit of the distance between that version and the one users
can download today.

The engine in this repository answers one question before anything is
downloaded or patched:

> What is the newest version of this app that exists **and** can be patched
> right now?

Everything else — the release notes, the freshness JSON, the tests — exists to
make that answer inspectable by someone who does not trust it.

---

## Why this exists

A build pipeline that reports "success" while shipping a three-week-old APK is
worse than one that fails loudly. The engine this repository grew out of walked
its list of patch-supported versions newest-first and, when the newest one
failed a fingerprint check, quietly moved to the next older entry and shipped
that with exit code 0 (`src/__main__.py`, pre-1.0). Users installed a stale
build believing it was today's.

This engine replaces that walk with a single decision function. It refuses to
emit a version older than the one already published, and when the patch stack
lags the public release it says so in the release note instead of hiding it.

## What it produces

| Asset | Content |
|---|---|
| `freshness.json` | per-app `public_version`, `patch_ceiling`, `built_version`, `status`, `behind`, and the probes that produced them |
| release notes | four tables: built this run, already current, patch gap, failed |
| APKs | one per `(app, arch)`, signed, with `sha256` recorded |

Statuses, and what each one means:

| Status | Meaning | Publishes? |
|---|---|---|
| `BUILD` | the newest public version is patchable | yes |
| `PATCH_GAP` | patches lag the public release; the newest patchable version is built and the gap is published | yes |
| `UP_TO_DATE` | already built at the newest patchable version | no upload, freshness refreshed |
| `REGRESSION` | the newest buildable version is older than what is published | never |
| `FAILED` | no ceiling, no public version, or no previous build to fall back to | never |

## Live state, 2026-12-11

Measured on this machine, not estimated:

```
app             status       public        patches<=     built
youtube         PATCH_GAP    21.49.127     21.35.448     21.35.448
youtube-music   PATCH_GAP    9.49.53       9.35.54       9.35.54
duolingo        FAILED       6.108.3       -             -
```

Duolingo's `built` column is empty on purpose: `hoo-dles/morphe-patches`
returns HTTP 403 (`reason: tos`), so nothing can be built from it. The version
6.98.4 that earlier runs printed there was the *previously published* build,
recorded in a field named `built_version`. It now lives in `previous_version`,
and a failed row claims no build.

Three things that number set tells you:

1. YouTube's public release is **21.49.127**. No patch bundle in the Morphe
   ecosystem can patch it: `morphe-patches` v2.5.0 (stable) and
   v2.6.0-dev.10 (dev, published 2026-12-11) both ceiling at 21.35.448. A
   build claiming to run 21.49.127 today would be lying.
2. The gap is therefore published, not hidden. The engine will adopt 21.49.127
   on the first run after the patches support it — no code change, no manual
   bump.
3. Duolingo's patch source, `hoo-dles/morphe-patches`, returns
   **HTTP 403 — repository access blocked**. Nothing can be built from it until
   it returns, so `FAILED` is the honest status.

## How a version is chosen

```
public   = max(apkpure_api, aptoide_api, playstore_html)     # what users can get
ceiling  = max(versions the patch bundle accepts)            # what can be patched
target   = min(public, ceiling)
```

Then `engine/freshness/decide.py` applies the policy:

- target older than the published version → `REGRESSION`, publish nothing
- ceiling older than public → `PATCH_GAP`, publish the ceiling build and the gap
- equal to the published version and the bundle unchanged → `UP_TO_DATE`
- otherwise → `BUILD`

There is no code path that publishes a downgrade. The only way down is an
explicit `--rollback-to <version> --rollback-authorized` invocation, and it is
recorded in the release note.

## Running it

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
python -m engine doctor                       # environment + source reachability
python -m engine freshness --apps youtube youtube-music duolingo
python -m engine build --app youtube --dry-run
python -m engine verify                       # no published version moved backwards
```

The patcher needs Java 21 or newer; the CLI is compiled to class file version
65, so Java 17 cannot load it. `engine doctor` reports which runtime it found.

Tests:

```bash
pytest tests/unit -q                           # no network, runs on every push
pytest tests/live -q -m live                   # hits mirrors, runs in the daily job
```

## Where to turn a knob

| Lever | File | Effect |
|---|---|---|
| add an app | `patch-config.json`, `arch-config.json`, `apps/<mirror>/<app>.json`, `patches/<app>-<source>.txt` | joins the 24 h loop |
| add a patch source | `sources/<source>.json` with owner/repo | ceiling is read from that bundle |
| add a mirror | `engine/freshness/public_version.py` resolver + one entry in `_RESOLVERS` | extra corroboration |
| add an arch | `arch-config.json` | one more asset per app |
| throughput | `max-parallel` in `.github/workflows/build.yml` | linear fan-out |
| tighter freshness | `cron` in `build.yml` | sub-daily allowed; 24 h is the contract floor |

## Licence

GPL-3.0. This repository began as a copy of `yashrajrocxx/Mophe-AutoBuilds` at
commit `5ea78afd2cf845fa4c4a100a88861e14f554070c` and carries the licence it was
published under; the provenance file records the exact tree. Patch bundles are
the work of their own authors — `MorpheApp`, `hoo-dles`, `k4z3x0r`,
`SysAdminDoc`, `legendsciber`, `piko-newx`, `heval99`, `venus`, `noam`,
`jasonwu`, `rookie`, `rushiranpise`, `paresh`, `hushfeed`, `hushthreads`,
`hushpinterest`, `hushtelegram`, `miguel-morphe-patches`,
`spicetify-morphe-patches`, `oyasumi-patches`, `prathxm-patches`, `kveld9`,
`MorpheApp/morphe-cli`.

## A thing to understand before deploying this

Rebuilding and redistributing modified builds of proprietary applications
(YouTube, Duolingo, Instagram, …) breaches those vendors' terms and, in several
jurisdictions, their copyright — independently of the open-source licences on
the tooling. The engine here can be legally clean while the artifacts it
produces are not. That risk belongs to whoever publishes them.
