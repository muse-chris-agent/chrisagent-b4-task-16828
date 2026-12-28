#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
if patch -p1 -R --dry-run -s -i solution/reference.patch >/dev/null 2>&1; then
  echo "reference already applied"
else
  patch -p1 -i solution/reference.patch
fi
