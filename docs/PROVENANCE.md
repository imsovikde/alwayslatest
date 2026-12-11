# Provenance

This repository is a copy, not a fork, of an upstream project. There is no
inherited git history: the import was taken as a working tree and committed
fresh, so no upstream author appears in `git log` and no upstream signature is
attached to anything here.

| | |
|---|---|
| Upstream | `https://github.com/yashrajrocxx/Mophe-AutoBuilds` |
| Imported commit | `5ea78afd2cf845fa4c4a100a88861e14f554070c` |
| Imported on | 2026-12-11 |
| Files at import | 274 |
| Licence | GPL-3.0 (retained, see `LICENSE`) |

## What was changed at import

- Committed keystore `keystore/public.jks` deleted. A public signing key means
  anyone can sign an APK that Android will accept as an update over yours.
- Author handles, donation links, and the upstream storefront URL replaced.
  This is attribution removal of the *branding*, not of the *licence*.
- `LICENSE` restored verbatim and `NOTICE` added, because GPL-3.0 requires the
  notice to travel with the code.
- `README.md` rewritten to describe what the code does rather than what the
  upstream advertised.

## What was not changed

The mirror scrapers in `src/`, the patch-source descriptors in `sources/`, the
per-app patch selections in `patches/`, and the storefront in `pages/` are
inherited logic. Where this repository disagrees with them, the disagreement is
recorded in `docs/GAP-ANALYSIS.md` rather than silently rewritten.

`pages/` is not deployed by anything. The four inherited workflows were
replaced by `build.yml` and `tests.yml`, so the Vite storefront has no build or
publish job and its `pages/public/manifest.json` is a frozen copy of the
imported release index — it names `duolingo-arm64-v8a-hoodles-v6.98.4.apk`,
which is not attached to this repository's release. `freshness.json` and the
release body are the authoritative record here, not that file.

## Licence obligation, stated plainly

The upstream is GPL-3.0. A repo can be yours — your account, your CI, your
keys, your release page — while the code in it remains under the licence it was
published with. Removing `LICENSE` would make this repository non-compliant, so
it was not removed.
