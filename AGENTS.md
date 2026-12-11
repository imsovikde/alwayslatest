# AGENTS.md — working contract for this repository

Read this before your first tool call. It is binding for any agent, human or
otherwise, that edits this repository.

---

## 1. What this repository is for

One claim, and the machinery that either proves or breaks it:

> Every APK published here was built from the newest version of that app that
> could be patched at the time of the run, and the distance to the public
> release is published alongside it.

If a change makes that claim less verifiable, the change is wrong, no matter
how much code it deletes.

---

## 2. Non-negotiables

1. **No silent downgrade.** A published version never moves backwards without
   an explicit `--rollback-to <v> --rollback-authorized` and a recorded reason.
   `engine/freshness/decide.py` returns `REGRESSION` for anything else, and
   `REGRESSION` does not publish. If you find a code path that can ship an
   older version with exit 0, that is a P0 bug, not a convenience.
2. **No version inferred from a filename.** Read the artifact:
   `aapt2 dump badging` for `package` + `versionName`, `apksigner verify
   --print-certs` for the signer. A filename is a label; the manifest is the
   fact.
3. **No `continue-on-error` in the resolve → verify → publish path.** A red
   freshness check must block publication, not decorate the log.
4. **Every claim carries its evidence.** Command, exit code, output. "Tests
   pass" without pasted output is a failed task.
5. **Three boundaries in every report.** Verified: X. Unverified: Y. Unknown: Z.
   Omitting the last two is a lie by omission.
6. **Never commit a keystore, a token, or a `.env`.** `keystore/` and `*.jks`
   are gitignored. The upstream committed a public keystore; that is why this
   rule exists.
7. **GPL-3.0 stays.** `LICENSE` and `NOTICE` are not editable decoration. The
   code is under GPL-3.0 because it was published under GPL-3.0.

---

## 3. The engine's shape (do not fight it)

```
engine/freshness/
  version.py          numeric ordering; 1.10.0 > 1.9.9
  public_version.py   what users can download (apkpure / aptoide / playstore)
  patch_ceiling.py    what the bundle accepts (morphe-cli list-versions)
  availability.py     can the target be fetched at all
  decide.py           the only function allowed to pick a build target
  report.py           freshness.json + the terminal table
engine/config.py      catalogue: app -> package, source, bundle repo
engine/__main__.py    doctor / freshness / verify / build
src/                  inherited mirror scrapers and the patch invocation
```

Rules:

- `decide()` is pure. No network, no clock, no filesystem. Its unit tests must
  run offline and must stay green on every push.
- The ceiling is a fact about the bundle, not a policy. Never hardcode one.
- `sources/<source>.json` decides which repository supplies the bundle.
  Asking the wrong repo for a ceiling produces a confident wrong answer —
  Duolingo builds from `hoodles`, not from `MorpheApp/morphe-patches`.
- A stale mirror can only *understate* the public version, so
  `max(sources)` is safe. Record every probe anyway; disagreement is signal.

---

## 4. Before you change a version rule

1. Run `python -m engine freshness --apps youtube youtube-music duolingo` and
   paste the current table.
2. Write the failing unit test first, in `tests/unit/test_decide.py`.
3. Change `decide.py`. Nothing else owns target selection.
4. Re-run `pytest tests/unit -q`. Paste the count and exit code.
5. Re-run the live command from step 1. Paste both tables.

A version change with no before/after table is not reviewable.

---

## 5. Commits

- Author and committer: `Souvik Dey <imsovikde@gmail.com>`. No `Co-Authored-By`,
  no agent trailers, no "Generated with".
- Sign every commit (`git commit -S`). Verify with
  `git log -1 --format="%an <%ae> | %cn <%ce> | %G? | [%(trailers)]"` and
  require `G` and empty trailers.
- One logical concern per commit. The body states the defect, the change, and
  how it was verified — with the command and the result.
- Branch for anything non-trivial; do not push to `main` while the deterministic
  suite is red.

---

## 6. Where the scale is

| Lever | File | Cost |
|---|---|---|
| add an app | `patch-config.json`, `arch-config.json`, `apps/<mirror>/<app>.json`, `patches/<app>-<source>.txt` | one row per file |
| add a patch source | `sources/<source>.json` | one JSON file; the ceiling reader picks it up |
| add a mirror | resolver in `engine/freshness/public_version.py` + `_RESOLVERS` | ~40 lines |
| add an arch | `arch-config.json` | one asset per app per arch |
| throughput | `max-parallel` in `.github/workflows/build.yml` | linear fan-out, runner-minutes |
| tighter freshness | `cron` in `build.yml` | 24 h is the contract floor, not the ceiling |

---

## 7. Things that look like improvements and are not

- Retrying a failed patch against an older version. That is the original bug.
- Pinning `version` in `apps/*/<app>.json` for a priority app. It converts a
  freshness engine into a snapshot and the audit stops meaning anything.
- Treating a mirror outage as "no update available". It is a `FAILED` row, not
  an `UP_TO_DATE` row.
- Adding a `continue-on-error` to keep the release green.
- Removing the GPL notice to make the repository look self-contained.

---

## 8. Deployment reality

Rebuilding proprietary apps breaches their vendors' terms and possibly their
copyright, regardless of the licences on the tooling. State that in the PR body
once. Do not launder it into "for educational purposes".
