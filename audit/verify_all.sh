#!/usr/bin/env bash
# Offline verification with the locked drivers installed.
# Patches are applied through solution/apply_patch.py, so neither the
# patch binary nor git is required. Live verification is separate:
# docker compose up -d --build --force-recreate db cache api && docker compose run --rm --build verify
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
if [ "${1:-}" = "--docker" ]; then
  docker compose up -d --build --force-recreate db cache api && docker compose run --rm --build verify
  exit $?
fi
export PYTHONDONTWRITEBYTECODE=1
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fail=0
run_case() {
  name="$1"; patch_file="$2"; expect="$3"
  mkdir -p "$TMP/$name"
  cp -r workspace tests fixtures db checkpoints milestones "$TMP/$name/"
  cp instruction.md Dockerfile docker-compose.yml requirements.lock \
    task.yaml README.md LICENSE_AND_PROVENANCE.md LICENSE "$TMP/$name/"
  if [ -n "$patch_file" ]; then
    python3 -B solution/apply_patch.py --root "$TMP/$name" \
      "$ROOT/$patch_file" || fail=1
  fi
  env -u REQUIRE_LIVE_INFRA -u PGHOST -u REDIS_HOST -u API_BASE_URL \
    APP_DIR="$TMP/$name/workspace/verify-tenant-migration" \
    FIXTURES_DIR="$TMP/$name/fixtures" \
    DB_INIT_DIR="$TMP/$name/db/init" \
    PYTHONPYCACHEPREFIX="$TMP/pyc-$name" \
    python3 -B -m unittest discover -s "$TMP/$name/tests" -v \
    > "audit/${name}_result.txt" 2>&1
  code=$?
  tail -3 "audit/${name}_result.txt"
  if [ "$expect" = "pass" ] && [ "$code" -ne 0 ]; then fail=1; fi
  if [ "$expect" = "fail" ] && [ "$code" -eq 0 ]; then fail=1; fi
  echo "$name exit=$code expected=$expect"
}
run_case nop "" fail
run_case oracle solution/reference.patch pass
run_case alt_impl solution/alt_impl.patch pass
python3 -B audit/run_negative_controls.py > audit/negative_controls.txt 2>&1 || fail=1
cat audit/negative_controls.txt
python3 -B audit/run_mutants.py || fail=1
python3 -B audit/run_milestones.py || fail=1
python3 -B audit/spdx_scan.py || fail=1
python3 -B - <<'PY' || fail=1
import hashlib
import pathlib
import sys

root = pathlib.Path(".")
full_repo = all((root / name).exists()
                for name in ("Dockerfile", "README.md", "LICENSE"))
if full_repo:
    entries = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel.startswith(".git/") or rel == "audit/SHA256SUMS":
            continue
        if "__pycache__" in rel or rel.endswith(".pyc"):
            continue
        if ".ruff_cache" in rel:
            continue
        entries.append("{}  {}".format(
            hashlib.sha256(path.read_bytes()).hexdigest(), rel))
    pathlib.Path("audit/SHA256SUMS").write_text("\n".join(entries) + "\n")
    print("SHA256SUMS entries={}".format(len(entries)))
else:
    print("partial tree, SHA256SUMS rebuild skipped")

bad = []
checked = 0
for line in pathlib.Path("audit/SHA256SUMS").read_text().splitlines():
    if not line.strip():
        continue
    digest, rel = line.split("  ", 1)
    path = root / rel
    if not path.exists():
        if full_repo:
            bad.append(rel + " missing")
        continue
    checked += 1
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        bad.append(rel + " digest mismatch")
print("sha256 check files={} bad={}".format(checked, bad))
sys.exit(1 if bad else 0)
PY
if [ "$fail" -eq 0 ]; then echo "VERIFY_ALL PASS"; else echo "VERIFY_ALL FAIL"; fi
exit "$fail"
