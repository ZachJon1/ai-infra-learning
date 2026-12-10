#!/usr/bin/env bash
# Safe local cache-recovery simulation; uses only a freshly created temp directory.
set -euo pipefail
ROOT="${HOME}/ai-infra"
mkdir -p "$ROOT"
SIM_DIR="$(mktemp -d "$ROOT/day73-cache-XXXXXX")"
mkdir -p "$SIM_DIR/durable" "$SIM_DIR/cache"
printf 'educational-model-version-1\n' > "$SIM_DIR/durable/model.txt"
cp "$SIM_DIR/durable/model.txt" "$SIM_DIR/cache/model.txt"
cmp "$SIM_DIR/durable/model.txt" "$SIM_DIR/cache/model.txt"
# Deliberately leave the original aside for local teaching safety. Real instance
# store data lost on EC2 stop/start is not recoverable in this manner.
mv "$SIM_DIR/cache" "$SIM_DIR/old-cache-disconnected"
mkdir -p "$SIM_DIR/cache"
cp "$SIM_DIR/durable/model.txt" "$SIM_DIR/cache/model.txt.part"
if cmp -s "$SIM_DIR/durable/model.txt" "$SIM_DIR/cache/model.txt.part"; then
  mv "$SIM_DIR/cache/model.txt.part" "$SIM_DIR/cache/model.txt"
  echo 'RESTORE_OK'
else
  echo 'RESTORE_FAILED' >&2
  exit 1
fi
printf 'Workspace: %s\n' "$SIM_DIR"
printf 'Digest: '
sha256sum "$SIM_DIR/cache/model.txt"
