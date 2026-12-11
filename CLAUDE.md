# CLAUDE.md

Working notes for Claude Code in this repository. `AGENTS.md` is the full
contract; this file is the short version plus the commands that are easy to get
wrong.

## The one claim

Every published APK was built from the newest *patchable* version at run time,
and the gap to the newest *public* version is published with it. Anything that
weakens that is a regression.

## Commands

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
python -m engine doctor                          # env + source reachability
python -m engine freshness --apps youtube youtube-music duolingo
python -m engine verify                          # no version moved backwards
pytest tests/unit -q                             # offline, must stay green
pytest tests/live -q -m live                     # network, daily job only
```

Java 21+ is required by the patcher (class file version 65). `engine doctor`
prints which runtime it found; on Windows that is usually
`C:\Program Files\Android\Android Studio\jbr\bin\java.exe`.

## Rules that have already been broken once

- **Never fall back to an older app version to make a build pass.** The upstream
  did exactly that and shipped stale APKs with a green check
  (`src/__main__.py`, pre-1.0). `decide()` now returns `REGRESSION` and refuses
  to publish.
- **Never infer a version from a filename.** Use
  `aapt2 dump badging <apk> | Select-String "package:"`.
- **Never ask the wrong repository for a patch ceiling.** The bundle repo comes
  from `sources/<source>.json` via `engine.config.bundle_repo_for`. Duolingo
  builds from `hoo-dles/morphe-patches`, which currently returns HTTP 403.
- **Never commit a keystore.** `keystore/` and `*.jks` are ignored, deliberately.

## Commit style

Signed commits only (`git commit -S`), author `Souvik Dey <imsovikde@gmail.com>`,
no trailers, one concern per commit, body carries the diagnosis and the
verification command with its result.

## Where the numbers live

- `freshness.json` — the machine-readable audit, one row per app
- `docs/STATUS.md` — the rolling human log
- `docs/GAP-ANALYSIS.md` — defects found at import, and how each is proven fixed

## Licence

GPL-3.0. Do not remove `LICENSE` or `NOTICE`.
