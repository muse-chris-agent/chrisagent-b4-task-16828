#!/usr/bin/env python3
"""Negative controls: partial or shortcut variants must fail the suite.

Each variant starts from the repaired reference tree and breaks one
contract area, except the naive starter variant which is the unmodified
starter workspace. A control passes when the suite rejects the variant.
"""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_REL = pathlib.Path("workspace/verify-tenant-migration")
PKG = "workspace/verify-tenant-migration/tenant_service"

VARIANTS = {
    "migrate_everything_no_blocking": [
        (PKG + "/cutover_gate.py",
         'if status == "suspended":', 'if status == "never":'),
        (PKG + "/cutover_gate.py",
         "return trial_end <= parse_timestamp(now)", "return False"),
        (PKG + "/cutover_gate.py",
         "if seats > seats_limit or storage_gb > storage_limit:",
         "if False:"),
    ],
    "constant_checksum": [
        (PKG + "/reconciler.py",
         'return hashlib.sha256(canonical.encode("utf-8")).hexdigest()',
         'return "0" * 64'),
    ],
    "no_duplicate_detection": [
        (PKG + "/engine.py", 'if item["id"] in seen_ids:', "if False:"),
        (PKG + "/engine.py", 'if item["slug"] in seen_slugs:', "if False:"),
    ],
    "v1_only_partial": [
        (PKG + "/catalog.py", "STORAGE_DIVISOR = 1024",
         "STORAGE_DIVISOR = 1000"),
        (PKG + "/catalog.py", '2: ["v2_to_v3"]',
         '2: ["v1_to_v2", "v2_to_v3"]'),
    ],
    "checkpoint_ignored": [
        (PKG + "/engine.py", "if rid and rid in done_before:", "if False:"),
    ],
    "api_no_cache_write": [
        (PKG + "/api_server.py",
         "self.cache.put_tenant(record)", "pass"),
    ],
    "health_always_ok": [
        (PKG + "/api_server.py",
         '"database": database', '"database": "ok"'),
    ],
}


def build_tree(tmp, name, edits):
    work = pathlib.Path(tmp) / name
    shutil.copytree(ROOT / "workspace", work / "workspace")
    shutil.copytree(ROOT / "fixtures", work / "fixtures")
    shutil.copytree(ROOT / "db", work / "db")
    if edits is not None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "solution" / "apply_patch.py"),
             "--root", str(work),
             str(ROOT / "solution" / "reference.patch")],
            capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError("reference patch failed: " + proc.stderr)
        for rel, old, new in edits:
            target = work / rel
            text = target.read_text(encoding="utf-8")
            if old not in text:
                raise RuntimeError(
                    "negative control anchor missing: {} {}".format(rel, old))
            target.write_text(text.replace(old, new, 1), encoding="utf-8")
    return work


def run_suite(work, tmp, label):
    env = dict(os.environ)
    env["APP_DIR"] = str(work / APP_REL)
    env["FIXTURES_DIR"] = str(work / "fixtures")
    env["DB_INIT_DIR"] = str(work / "db" / "init")
    for name in ("REQUIRE_LIVE_INFRA", "PGHOST", "REDIS_HOST",
                 "API_BASE_URL"):
        env.pop(name, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPYCACHEPREFIX"] = str(pathlib.Path(tmp) / ("pyc-" + label))
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s",
         str(ROOT / "tests")],
        capture_output=True, text=True, env=env, timeout=180)
    return proc


def main():
    failures = 0
    cases = list(VARIANTS.items()) + [("naive_starter", None)]
    with tempfile.TemporaryDirectory() as tmp:
        for name, edits in cases:
            work = build_tree(tmp, name, edits)
            proc = run_suite(work, tmp, name)
            rejected = proc.returncode != 0
            tail = [line for line in proc.stderr.splitlines() if line.strip()]
            print("{}: {} ({})".format(
                name, "REJECTED" if rejected else "ACCEPTED-BAD",
                tail[-1] if tail else "no output"))
            if not rejected:
                failures += 1
    print("negative_controls rejected={}/{}".format(
        len(cases) - failures, len(cases)))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
