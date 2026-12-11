# alwayslatest

Nightly APKs built from the **newest release that exists**, with `morphe patch
--force` used to carry the patches past the versions their authors declared, and
a published audit of exactly which version each artifact actually contains.

The engine answers one question before anything is downloaded or patched:

> What is the newest version of this app that a user can install today, and can
> I produce it?

The answer, the version string, and the signature on the result are all
recorded. Everything else — the release notes, `freshness.json`, the tests —
exists so that a reader who does not trust the claim can check it.

---

## Why this exists

The pipeline this repository grew out of walked its list of patch-supported
versions newest-first and, when the newest entry failed a fingerprint check,
quietly moved to the next older entry and shipped that with exit code 0
(`src/__main__.py`, pre-1.0). Users installed a three-week-old build labelled as
today's, and the release page could not tell them apart.

This engine inverts that. The target is the newest public release. The patch
bundle's own ceiling is a **fallback**, not a cap: it is what the job drops to
when a forced patch produces nothing that verifies, and that event is published
as `PATCH_GAP` with the distance stated. No run ever ships a version older than
the one already on the release page.

The mechanism that makes the newest release reachable is `morphe patch --force`
— literally "don't check for compatibility with the supplied APK's version".
The upstream engine never passed that flag, which is the whole reason it always
published a version behind.

## What it produces

| Asset | Content |
|---|---|
| `freshness.json` | per app: `public_version`, patch `ceiling`, planned `target`, the version actually `built`, `status`, `mode` (`native`/`forced`), `behind`, plus the probes that produced them |
| release notes | what was attached, what was resolved but unbuildable, what is skipped, what is ahead of the patches |
| APKs | one per `(app, arch)`, signed, `sha256` recorded, signature verified before upload |

Statuses:

| Status | Meaning | Publishes? |
|---|---|---|
| `BUILD` | newest public release is being built — `native` if the bundle supports it, `forced` if not | yes |
| `PATCH_GAP` | the forced patch produced no verifiable artifact, so the bundle's ceiling was built instead; the distance is published | yes |
| `SKIP` | nothing to do this run: already current, or the newest release could not be named or fetched | no upload, nothing spent |
| `UP_TO_DATE` | alias kept for stored audits; current code returns `SKIP` | no |
| `REGRESSION` | the public release is older than what is already published | never |
| `FAILED` | no patch bundle, no public version and no history, or the build job died | never |

`built_version` is only ever written by a build job that produced a verified
APK. A row that resolved a build but got no artifact is demoted to `FAILED` by
`engine apply-outcomes`, so the release body cannot advertise a plan.

## How a version is chosen

```
public   = max(apkpure_api, aptoide_api, playstore_html)   # what users can get
ceiling  = max(versions the patch bundle accepts)          # what its authors declared

target   = public                                          # the newest release
mode     = native if public <= ceiling else forced         # --force past the check
fallback = ceiling if forced else none                     # only if forced fails
```

Then `engine/freshness/decide.py` applies the policy:

- public older than the published version → `REGRESSION`, publish nothing
- public equals the published version and the bundle is unchanged → `SKIP`
- public unresolved, but a build exists → `SKIP` (an outage is not freshness)
- no patch bundle readable → `FAILED` (`--force` skips the version check, not
  the download of the patches)
- otherwise → `BUILD`, forced when needed

If the forced build then fails to produce a verifiable APK, the job re-runs
against `fallback` and reports `PATCH_GAP`. The release body says which version
the artifact contains. `forced` is never hidden.

## Running it

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
python -m engine doctor                       # environment + source reachability
python -m engine freshness                    # every app in the catalogue
python -m engine freshness --apps youtube     # one app
python -m engine build --app youtube --dry-run
python -m engine build --app youtube          # build the newest release of one app
python -m engine build --app youtube --version 21.49.127   # pin an exact version
python -m engine verify                       # no published version moved backwards
```

Build any app on demand from the Actions tab: **build → Run workflow**, leaving
`apps` empty for the whole catalogue or naming one app (`spotify`, `youtube`,
`tiktok`, …). The dispatch input `force` defaults to true; setting it false
restricts builds to the patch bundle's own supported versions.

The patcher needs Java 21 or newer; the CLI is compiled to class file version
65, so Java 17 cannot load it. `engine doctor` reports which runtime it found.

Tests:

```bash
pytest tests/unit -q                           # no network, runs on every push
pytest tests/live -q -m live                   # hits mirrors, runs in the daily job
```

## The catalogue

28 apps, listed in `patch-config.json` and `arch-config.json`. It is a superset
of the upstream list: everything `yashrajrocxx/Mophe-AutoBuilds` built, plus
seven apps whose patch sources are present in this tree but which upstream never
added to its own build list (`1-1-1-1`, `adm`, `facebook`, `netflix`,
`red-ball-4`, `spotify`, `tiktok`).

`engine freshness` with no `--apps` walks all 28. A source that cannot be read
(a blocked repository, a deleted release) makes that one app `FAILED` with the
HTTP status recorded; it does not stop the others and it does not consume build
minutes.

## Where to turn a knob

| Lever | File | Effect |
|---|---|---|
| add an app | `patch-config.json`, `arch-config.json`, `sources/<source>.json` | joins the 24 h loop |
| add a patch source | `sources/<source>.json` with owner/repo (GitHub, GitLab, Codeberg) | ceiling is read from that bundle |
| add a mirror | `engine/freshness/public_version.py` resolver + one entry in `_RESOLVERS` | extra corroboration |
| add an arch | `arch-config.json` | one more asset per app |
| throughput | `max-parallel` in `.github/workflows/build.yml` | linear fan-out |
| tighter freshness | `cron` in `build.yml` | sub-daily allowed; 24 h is the contract floor |

## Licence

GPL-3.0. This repository began as a copy of `yashrajrocxx/Mophe-AutoBuilds` at
commit `5ea78afd2cf845fa4c4a100a88861e14f554070c` and carries the licence it was
published under; `NOTICE` and `docs/PROVENANCE.md` record the exact tree. Patch
bundles are the work of their own authors — `MorpheApp`, `hoo-dles`, `k4z3x0r`,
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
