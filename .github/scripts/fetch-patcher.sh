#!/usr/bin/env bash
# Download the pinned Morphe CLI from tools/manifest.json, verify its SHA-256
# digest, and leave it at tools/morphe-cli.jar.
#
# Fail closed on missing pinned assets or digest mismatches: never fall back to
# unverified `latest` releases or wildcard `*.jar` downloads.
#
# Manual override: MORPHE_CLI_TAG is supported ONLY when paired with an explicit
# MORPHE_CLI_SHA256 digest (and optional MORPHE_CLI_ASSET).
set -euo pipefail

MANIFEST="${TOOLS_MANIFEST:-tools/manifest.json}"
DEST="tools/morphe-cli.jar"

if [ ! -f "$MANIFEST" ]; then
  echo "::error::tool manifest not found at $MANIFEST"
  exit 1
fi

mapfile -t MANIFEST_FIELDS < <(
  python3 - "$MANIFEST" <<'PY'
import json, sys

with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
entry = (data.get("tools") or {}).get("morphe-cli") or {}
for key in ("repo", "tag", "asset", "sha256"):
    val = (entry.get(key) or "").strip()
    if not val:
        raise SystemExit(f"missing tools.morphe-cli.{key} in {sys.argv[1]}")
    print(val)
PY
)

REPO="${MANIFEST_FIELDS[0]}"
TAG="${MANIFEST_FIELDS[1]}"
ASSET="${MANIFEST_FIELDS[2]}"
EXPECTED_SHA256="${MANIFEST_FIELDS[3]}"

if [ -n "${MORPHE_CLI_TAG:-}" ] || [ -n "${MORPHE_CLI_SHA256:-}" ]; then
  if [ -z "${MORPHE_CLI_TAG:-}" ] || [ -z "${MORPHE_CLI_SHA256:-}" ]; then
    echo "::error::MORPHE_CLI_TAG and MORPHE_CLI_SHA256 must both be set when overriding the pinned Morphe CLI release"
    exit 1
  fi
  TAG="$MORPHE_CLI_TAG"
  EXPECTED_SHA256="$MORPHE_CLI_SHA256"
  if [ -n "${MORPHE_CLI_ASSET:-}" ]; then
    ASSET="$MORPHE_CLI_ASSET"
  fi
fi

EXPECTED_SHA256="${EXPECTED_SHA256,,}"
if [[ ! "$EXPECTED_SHA256" =~ ^[0-9a-f]{64}$ ]]; then
  echo "::error::invalid expected SHA-256 digest for morphe-cli: '$EXPECTED_SHA256'"
  exit 1
fi

mkdir -p tools
rm -f tools/*.jar

download_pinned() {
  gh release download "$TAG" --repo "$REPO" --pattern "$ASSET" --dir tools --clobber
}

ok=0
for attempt in 1 2 3; do
  if download_pinned; then
    ok=1
    break
  fi
  echo "::warning::morphe-cli $TAG ($ASSET) download failed (attempt $attempt of 3)"
  if [ "$attempt" -lt 3 ]; then
    sleep "${FETCH_RETRY_SLEEP:-$((attempt * 15))}"
  fi
done

if [ "$ok" -ne 1 ]; then
  echo "::error::failed to download pinned morphe-cli asset '$ASSET' from $REPO@$TAG"
  exit 1
fi

jar="tools/$ASSET"
if [ ! -f "$jar" ]; then
  echo "::error::pinned morphe-cli asset '$ASSET' not found after download from $REPO@$TAG"
  rm -f tools/*.jar
  exit 1
fi

actual_sha256=$(sha256sum "$jar" | awk '{print tolower($1)}')
if [ "$actual_sha256" != "$EXPECTED_SHA256" ]; then
  echo "::error::SHA-256 mismatch for $REPO@$TAG ($ASSET): expected $EXPECTED_SHA256, got $actual_sha256"
  rm -f "$jar" "$DEST"
  exit 1
fi

mv "$jar" "$DEST"
echo "patcher: $DEST ($(stat -c %s "$DEST") bytes) from $ASSET ($TAG) sha256=$actual_sha256"
ls -la tools
