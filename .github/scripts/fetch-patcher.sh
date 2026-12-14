#!/usr/bin/env bash
# Download the Morphe CLI and leave it at tools/morphe-cli.jar.
#
# Resolve and each build job call this. Before it existed the two jobs each
# ran a single `gh release download --pattern '*all.jar'`: one 502 from
# api.github.com, or an upstream rename of that asset, and all 29 jobs died
# before doing any work.
#
# The tag is pinned. This pipeline's guards parse the CLI's log lines and its
# bundle reader depends on the current .mpp format; a surprise major release
# would break 28 build jobs at once, unattended, with no human in the loop.
# v2.7.0 is the release every observed run used. MORPHE_CLI_TAG overrides it.
# If the pinned tag disappears, the script falls back to the newest release
# instead of turning the whole catalogue red.
#
# Every download is retried because the failure that matters is transient. The
# `*.jar` fallback exists because the asset name is upstream's to change; if
# it does, the pipeline logs a warning and keeps building. The newest jar wins,
# so a stray older asset in the same release cannot shadow the current one.
set -euo pipefail

REPO="MorpheApp/morphe-cli"
DEST="tools/morphe-cli.jar"
TAG="${1:-${MORPHE_CLI_TAG:-v2.7.0}}"

mkdir -p tools
rm -f tools/*.jar

download_pinned() {
  # The tag is a positional argument. `gh release download` has no --tag flag;
  # the first version of this function used one and every download failed into
  # the newest-release fallback, which is why run 49212233905 logged
  # "(newest release)" for a pin that was supposed to be v2.7.0.
  gh release download "$TAG" --repo "$REPO" --pattern "$1" --dir tools --clobber
}

download_latest() {
  gh release download --repo "$REPO" --pattern "$1" --dir tools --clobber
}

ok=0
for attempt in 1 2 3; do
  if download_pinned '*all.jar'; then ok=1; break; fi
  echo "::warning::morphe-cli $TAG download failed (attempt $attempt of 3)"
  sleep $((attempt * 15))
done

# The asset can be renamed in the pinned release, or the tag can be withdrawn.
# Either way the newest release is a better outcome than a red catalogue, and
# the log says which release the jar came from.
if [ "$ok" -ne 1 ]; then
  echo "::warning::$TAG did not provide *all.jar; trying the newest release"
  for attempt in 1 2 3; do
    if download_latest '*all.jar'; then ok=1; TAG="newest release"; break; fi
    echo "::warning::newest release download failed (attempt $attempt of 3)"
    sleep $((attempt * 15))
  done
fi

if [ "$ok" -ne 1 ]; then
  echo "::warning::no *all.jar asset; falling back to the newest *.jar in the release"
  if download_latest '*.jar'; then TAG="newest release"; fi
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
echo "patcher: $DEST ($(stat -c %s "$DEST") bytes) from $(basename "$jar") ($TAG)"
ls -la tools
