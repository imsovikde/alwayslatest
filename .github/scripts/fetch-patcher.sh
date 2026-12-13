#!/usr/bin/env bash
# Download the newest Morphe CLI and leave it at tools/morphe-cli.jar.
#
# Resolve and each build job call this. Before it existed the two jobs each
# ran a single `gh release download --pattern '*all.jar'`: one 502 from
# api.github.com, or an upstream rename of that asset, and all 29 jobs died
# before doing any work.
#
# The download is retried because the failure that matters is transient. The
# `*.jar` fallback exists because the asset name is upstream's to change; if
# it does, the pipeline logs a warning and keeps building instead of turning
# the whole catalogue red. The newest jar wins, so a stray older asset in the
# same release cannot shadow the current one.
set -euo pipefail

REPO="MorpheApp/morphe-cli"
DEST="tools/morphe-cli.jar"
TAG="${1:-}"

mkdir -p tools
rm -f tools/*.jar

download() {
  if [ -n "$TAG" ]; then
    gh release download "$TAG" --repo "$REPO" --pattern "$1" --dir tools --clobber
  else
    gh release download --repo "$REPO" --pattern "$1" --dir tools --clobber
  fi
}

ok=0
for attempt in 1 2 3; do
  if download '*all.jar'; then ok=1; break; fi
  echo "::warning::morphe-cli download failed (attempt $attempt of 3)"
  sleep $((attempt * 15))
done

if [ "$ok" -ne 1 ]; then
  echo "::warning::no *all.jar asset; falling back to the newest *.jar in the release"
  download '*.jar'
fi

jar=$(ls -t tools/*all.jar 2>/dev/null | head -n 1 || true)
if [ -z "$jar" ]; then
  jar=$(ls -t tools/*.jar 2>/dev/null | head -n 1 || true)
fi
if [ -z "$jar" ]; then
  echo "::error::the Morphe CLI release carries no jar"
  exit 1
fi

mv "$jar" "$DEST"
echo "patcher: $DEST ($(stat -c %s "$DEST") bytes) from $(basename "$jar" 2>/dev/null || echo release)"
ls -la tools
