#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
ROOT=$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)
OUT_DIR=""
if [ "${1:-}" = "--out-dir" ]; then
  OUT_DIR=${2:?missing out dir}
  mkdir -p "$OUT_DIR"
  LOG="$OUT_DIR/m4.log"
else
  LOG=$(mktemp)
  trap 'rm -f "$LOG"' EXIT
fi
cd "$ROOT"
: > "$LOG"
status=0
for pattern in RollbackTests IntegrityTests ScaleTests StoreTests ApiAndCliTests AdapterAndSeedTests HttpServerTests StackTests LiveIntegrationTests OfflineReconcileTests; do
  if APP_DIR="$ROOT/workspace/verify-tenant-migration" FIXTURES_DIR="$ROOT/fixtures" DB_INIT_DIR="$ROOT/db/init" python3 -B -m unittest discover -s tests -k "$pattern" -v >> "$LOG" 2>&1; then
    echo "$pattern pass" >> "$LOG"
  else
    code=$?
    echo "$pattern fail exit=$code" >> "$LOG"
    status=1
  fi
done
cat "$LOG"
exit "$status"
