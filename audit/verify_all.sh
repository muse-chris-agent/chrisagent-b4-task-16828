#!/usr/bin/env bash
# Offline verification. Local mode needs only python3 and patch.
# Container mode: bash audit/verify_all.sh --docker (needs Docker).
set -u
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
if [ "${1:-}" = "--docker" ]; then
  docker compose run --rm verifier
  exit $?
fi
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fail=0
run_case() {
  name="$1"; patch_file="$2"; expect="$3"
  mkdir -p "$TMP/$name"
  cp -r workspace tests "$TMP/$name/"
  if [ -n "$patch_file" ]; then
    (cd "$TMP/$name" && patch -p1 -s -i "$ROOT/$patch_file") || fail=1
  fi
  APP_DIR="$TMP/$name/workspace/verify-tenant-migration" \
    python3 -m unittest discover -s "$TMP/$name/tests" -v \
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
python3 audit/run_negative_controls.py > audit/negative_controls.txt 2>&1 || fail=1
cat audit/negative_controls.txt
python3 audit/run_mutants.py || fail=1
python3 audit/run_milestones.py || fail=1
python3 audit/spdx_scan.py || fail=1
python3 - <<'PY'
import hashlib, pathlib
root = pathlib.Path(".")
entries = []
for path in sorted(root.rglob("*")):
    if not path.is_file():
        continue
    rel = path.relative_to(root).as_posix()
    if rel.startswith(".git/") or rel == "audit/SHA256SUMS":
        continue
    if "__pycache__" in rel or rel.endswith(".pyc"):
        continue
    entries.append("{}  {}".format(hashlib.sha256(path.read_bytes()).hexdigest(), rel))
pathlib.Path("audit/SHA256SUMS").write_text("\n".join(entries) + "\n")
print("SHA256SUMS entries={}".format(len(entries)))
PY
sha256sum -c audit/SHA256SUMS > /tmp/sha_check_16828.txt && echo "sha256sum check OK" || fail=1
if [ "$fail" -eq 0 ]; then echo "VERIFY_ALL PASS"; else echo "VERIFY_ALL FAIL"; fi
exit "$fail"
