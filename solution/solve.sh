#!/usr/bin/env bash
# Apply the reference repair, or the alternative implementation with ALT=1.
# Pure Python patch application: no patch or git binary is required, so
# this runs in the clean python slim image. Safe to run twice.
set -eu
cd "$(dirname "$0")/.."
if [ "${ALT:-0}" = "1" ]; then
  PATCH_FILE="solution/alt_impl.patch"
  LABEL="alt_impl"
else
  PATCH_FILE="solution/reference.patch"
  LABEL="reference"
fi
if python3 -B solution/apply_patch.py --check-applied "$PATCH_FILE" >/dev/null 2>&1; then
  echo "$LABEL already applied"
else
  python3 -B solution/apply_patch.py "$PATCH_FILE"
  echo "$LABEL applied"
fi
