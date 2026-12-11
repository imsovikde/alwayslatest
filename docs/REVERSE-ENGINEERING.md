# Reverse engineering report

Written from the tree at `5ea78afd2cf845fa4c4a100a88861e14f554070c`, before any
of it was changed. Every claim below names a path.

## 1. Shape of the imported tree

| Path | Files | Role |
|---|---|---|
| `src/` | 11 | mirror scrapers (`apkcombo`, `apkmirror`, `apkpure`, `aptoide`, `playstore`, `uptodown`, `direct`, `github`), `downloader.py`, `utils.py`, `__main__.py` |
| `scripts/` | 14 | update check, manifest merge, release-note generation, obtainium links, downloads page, cleanup, Telegram report |
| `patches/` | 28 | per-app patch selection: `+` includes, `-` excludes |
| `sources/` | 22 | patch-source descriptors: a source name plus GitHub refs for the CLI and the bundle |
| `apps/` | 6 dirs, 100+ JSON | per-mirror per-app config: `package`, `slug`/`org`+`name`, `arch`, `version` |
| `pages/` | 20 | Vite + React storefront, reads `manifest.json` |
| `tests/` | 7 | parser and helper tests only |
| `.github/workflows/` | 4 | `patch.yml` (build), `manual-patch.yml`, `pages.yml`, `request-app.yml` |

## 2. Data flow

```
patch-config.json ─┐
arch-config.json ──┼─> scripts/check_app_updates.py ──> build_matrix.json
manifest.json ─────┘                                        │
                                                            v
                                   .github/workflows/patch.yml  (matrix job)
                                                            │
        src/__main__.py  ──> utils.get_supported_versions()  │  java -jar morphe-cli
                │                                            │       list-versions
                │  choose version (newest first, may descend)
                v
        downloader.download_<mirror>()  ──> APK
                │
                ├──> morphe-cli patch  ──> unsigned APK
                ├──> utils.strip_apk_abis / align / sign
                └──> record_build.py ──> build_records/*.json
                                            │
                    merge_manifest.py ──────┴──> manifest.json
                    generate_release_notes.py ─> release body
                    gh release upload / edit
```

## 3. Where a version is actually decided

This is the whole point of the exercise, so it is traced end to end.

1. `src/__main__.py` reads `apps/<platform>/<app>.json` for `package`
   (first match across `playstore`, `apkmirror`, `uptodown`, `apkpure`).
2. `utils.get_supported_versions(package, cli, patches)` (`src/utils.py:453`)
   shells `java -jar <cli> list-versions -f <package> --patches <bundle>` and
   parses the "Most common compatible versions" block.
3. The result becomes `supported_versions`; if empty, it becomes `[None]` and
   the pipeline "attempts latest".
4. `src/__main__.py` iterates `supported_versions` newest-first.
5. `downloader.download_platform()` prefers a pinned `version` from the app
   config; an empty string means "resolve latest now" (`src/downloader.py:166`).
6. Download chain: `direct → playstore → apkmirror → uptodown → apkpure →
   apkcombo → aptoide → github`, unless an app config sets `"exclusive": true`.
7. On patching failure, the retry branch tests
   `_should_retry_with_older_version(output)` and, if true, `continue`s to the
   next entry — an older version — and can finish the run successfully.

Step 7 is the defect. Steps 2–3 are not: a patch bundle genuinely defines a
ceiling, and no engine can patch a version the patches do not recognise.

## 4. What the release page showed

`releases/tag/latest`, `updated_at 2026-12-11T01:00:23Z`, 40 assets:

- 28 APKs, **3,695.1 MB** total
- superseded APKs still present: `chess 4.10.18` **and** `4.10.29`;
  `gboard 18.5.4…` **and** `18.8.3…`; `discord 350.8` **and** `351.11`;
  `twitter 12.39.0`, `12.40.1`, `12.41.0` — **717.2 MB** of dead weight
- 5 per-app `build_report_<app>.json` beside the merged `build_report.json`
- 4 per-app `<app>__<source>__<arch>.json`

## 5. Measured facts that drove the redesign

| Measurement | Value | How |
|---|---|---|
| YouTube public release | `21.49.127` | `api.pureapk.com` protobuf, 306 version strings |
| YouTube ceiling, `morphe-patches` v2.5.0 | `21.35.448` | `morphe-cli list-versions` |
| YouTube ceiling, `morphe-patches` v2.6.0-dev.10 | `21.35.448` | same, dev channel |
| YouTube Music public / ceiling | `9.49.53` / `9.35.54` | same |
| Duolingo public | `6.108.3` | same |
| Duolingo patch source | **HTTP 403, repository access blocked** | `hoo-dles/morphe-patches` |

The dev channel matters and is the reason `patch_ceiling.py` reads both
channels by default: `gh release view` returns the *stable* release as "latest",
so a pipeline that asks for "latest" cannot see `v2.6.0-dev.10` at all. Here
both channels happen to ceiling at 21.35.448, which is exactly the kind of
thing worth being able to check rather than assume.

## 6. Unverified at the time of writing

- Whether any non-Morphe patch stack patches above 21.35.448. `inotia00`'s last
  release is 2025-12-31; `anddea` publishes a new bundle format
  (`rvx-patches.reseam`) that the inherited ReVanced path does not read.
- Whether the Play Store advertises `21.49.127` directly. The details page is
  client-rendered; the resolver probes it and records the miss.
