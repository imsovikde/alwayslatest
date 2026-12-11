# Artifact evidence

Two artifacts, one input and one output, both inspected rather than trusted.

## Input — the stock APK

| | |
|---|---|
| Source | APKMirror, presigned Cloudflare R2 URL |
| File | `youtube-21.35.448.apk` |
| Bytes | 203,387,308 |
| SHA-256 | `c50a1b38130c2ba59e7672a9a9ccaa92d0d7fd49e495219f3d354a48bb5da4c6` |

```
$ aapt2 dump badging youtube-21.35.448.apk | head -3
package: name='com.google.android.youtube' versionCode='1561295329' versionName='21.35.448'
platformBuildVersionName='DEV' platformBuildVersionCode='37' compileSdkVersion='37'
minSdkVersion:'29'
```

```
$ apksigner verify --print-certs youtube-21.35.448.apk
Signer #1 certificate DN: CN=Android, OU=Android, O=Google Inc., L=Mountain View, ST=California, C=US
Signer #1 certificate SHA-1 digest: 24bb24c05e47e0aefa68a58a766179d9b613a600
```

Google-signed, not a repack. This matters: a repack would already carry
somebody's patch work and the build below would not prove anything.

## Output — the patched APK

Command:

```
java -Xms256m -Xmx4g -XX:+UseG1GC -jar tools/morphe-cli.jar patch \
  --continue-on-error \
  --patches tools/patches.mpp \
  -e "GmsCore support" \
  --out build/youtube-universal-patch-v21.35.448.apk \
  youtube-21.35.448.apk
```

Exit code **0**. Wall clock **88.6 s**.

```
INFO: Applying 131 patches...
INFO: Post-processing package name change
INFO: Encoding 3478 of 3478 values in 87 files...
INFO: Reusing 16780 unchanged archive entries, rebuilding 1396 entries
INFO: Signing APK
INFO: Patching took 88.6 seconds
```

Re-signed with this repository's key:

```
$ apksigner sign --ks release.jks --ks-key-alias alwayslatest ...
$ echo $LASTEXITCODE
0

$ apksigner verify --verbose --print-certs youtube-universal-alwayslatest-v21.35.448.apk
Verifies
Verified using v1 scheme (JAR signing): false
Verified using v2 scheme (APK Signature Scheme v2): false
Verified using v3 scheme (APK Signature Scheme v3): true
Verified using v3.1 scheme (APK Signature Scheme v3.1): false
Signer #1 certificate DN: CN=alwayslatest, O=alwayslatest, C=IN
Signer #1 certificate SHA-256 digest: cd5fd87fa436d16afeda54bb550f806a567e0161c7a62e70ed9ac6821bf90f24
```

```
$ aapt2 dump badging youtube-universal-alwayslatest-v21.35.448.apk
package: name='app.morphe.android.youtube' versionCode='1561295329' versionName='21.35.448'
application-label:'YouTube Morphe'
native-code: 'arm64-v8a' 'armeabi-v7a' 'x86' 'x86_64'
```

| | |
|---|---|
| Bytes | 223,224,127 (input +9.8 %, consistent with patch classes and resources) |
| Package | `app.morphe.android.youtube` — the patched id, side-by-side install |
| versionName | `21.35.448` — read from inside the artifact, not the filename |
| Signer | this repository's key, not Google's |

## What this proves and what it does not

Proves: the newest patchable YouTube version at the time of the run can be
downloaded, patched with 131 patches, signed with a key we control, and its
identity read back from the manifest.

Does not prove: that the patched app runs. Static inspection shows the package
id, version, signer and patch count; it does not show runtime behaviour, and no
emulator or device was involved in this run.

Does not prove: that 21.49.127 is buildable. It is not. No Morphe bundle —
stable `v2.5.0` or dev `v2.6.0-dev.10` — accepts a version above 21.35.448.
