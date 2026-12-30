#!/usr/bin/env python3
"""Mutation testing against the reference repair.

Each mutant is one semantic edit to one module of the repaired package.
A mutant is detected when the full test suite fails on the mutated tree.
The reference tree is built by applying solution/reference.patch to a
copy of the starter workspace with the pure Python patch applier, so no
patch or git binary is needed. Writes audit/mutation_report.json.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_REL = pathlib.Path("workspace/verify-tenant-migration")
PKG = "workspace/verify-tenant-migration/tenant_service"

MUTANTS = [
    ("free_seat_limit", PKG + "/catalog.py",
     '"free": (5, 10)', '"free": (6, 10)'),
    ("pro_storage_limit", PKG + "/catalog.py",
     '"pro": (50, 500)', '"pro": (50, 501)'),
    ("enterprise_seat_limit", PKG + "/catalog.py",
     '"enterprise": (1000, 10000)', '"enterprise": (999, 10000)'),
    ("enterprise_rank", PKG + "/catalog.py",
     '"enterprise": 0', '"enterprise": 2'),
    ("free_rank", PKG + "/catalog.py", '"free": 2', '"free": 0'),
    ("slug_max_len", PKG + "/catalog.py", "SLUG_MAX = 40", "SLUG_MAX = 41"),
    ("storage_divisor", PKG + "/catalog.py",
     "STORAGE_DIVISOR = 1024", "STORAGE_DIVISOR = 1000"),
    ("audit_feature_map", PKG + "/catalog.py",
     '"audit": "audit_log"', '"audit": "audit"'),
    ("api_feature_map", PKG + "/catalog.py",
     '"api": "api_access"', '"api": "api"'),
    ("custom_domain_map", PKG + "/catalog.py",
     '"custom-domain": "custom_domain"',
     '"custom-domain": "custom-domain"'),
    ("starter_alias", PKG + "/catalog.py",
     '"starter": "free"', '"starter": "pro"'),
    ("business_alias", PKG + "/catalog.py",
     '"business": "pro"', '"business": "free"'),
    ("ent_alias", PKG + "/catalog.py",
     '"ent": "enterprise"', '"ent": "pro"'),
    ("region_allowlist", PKG + "/catalog.py",
     '"ap-south"', '"ap-north"'),
    ("v1_steps", PKG + "/catalog.py",
     '1: ["v1_to_v2", "v2_to_v3"]', '1: ["v2_to_v3"]'),
    ("noop_steps", PKG + "/catalog.py", "3: []", '3: ["v2_to_v3"]'),
    ("slug_truncation_hyphen", PKG + "/normalization.py",
     'slug[:SLUG_MAX].rstrip("-")', "slug[:SLUG_MAX]"),
    ("display_collapse", PKG + "/normalization.py",
     'return collapse_whitespace(raw)', "return raw.strip()"),
    ("email_lowercase", PKG + "/normalization.py",
     "email = raw.strip().lower()", "email = raw.strip()"),
    ("email_domain_dot", PKG + "/normalization.py",
     r'EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")',
     r'EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+$")'),
    ("feature_sort_order", PKG + "/normalization.py",
     "return sorted(features)", "return sorted(features, reverse=True)"),
    ("unknown_feature", PKG + "/normalization.py",
     'raise MigrationError("unknown_feature")', "continue"),
    ("timestamp_utc_suffix", PKG + "/normalization.py",
     '"%Y-%m-%dT%H:%M:%SZ"', '"%Y-%m-%dT%H:%M:%S"'),
    ("blank_required_field", PKG + "/validation.py",
     'if isinstance(value, str) and not value.strip():',
     "if False:"),
    ("region_validation", PKG + "/validation.py",
     'raise MigrationError("invalid_region")', "pass"),
    ("status_validation", PKG + "/validation.py",
     'raise MigrationError("invalid_status")', "pass"),
    ("bool_seats", PKG + "/validation.py",
     "isinstance(seats, bool) or ", ""),
    ("negative_storage", PKG + "/validation.py",
     "raw < 0", "raw < -999"),
    ("suspended_block", PKG + "/cutover_gate.py",
     'if status == "suspended":', 'if status == "never":'),
    ("trial_boundary", PKG + "/cutover_gate.py",
     "trial_end <= parse_timestamp(now)",
     "trial_end < parse_timestamp(now)"),
    ("seat_quota_boundary", PKG + "/cutover_gate.py",
     "seats > seats_limit", "seats >= seats_limit"),
    ("storage_quota_boundary", PKG + "/cutover_gate.py",
     "storage_gb > storage_limit", "storage_gb >= storage_limit"),
    ("checksum_separators", PKG + "/reconciler.py",
     'separators=(",", ":")', 'separators=(", ", ": ")'),
    ("checksum_sort_keys", PKG + "/reconciler.py",
     "sort_keys=True", "sort_keys=False"),
    ("storage_round_v1", PKG + "/engine.py",
     "round(storage_raw / STORAGE_DIVISOR, 3)",
     "round(storage_raw / STORAGE_DIVISOR, 2)"),
    ("storage_round_v2", PKG + "/engine.py",
     "round(float(storage_raw), 3)", "round(float(storage_raw), 2)"),
    ("duplicate_slug_reason", PKG + "/engine.py",
     '"reason": "duplicate_slug"', '"reason": "duplicate_id"'),
    ("checkpoint_skip", PKG + "/engine.py",
     "if rid and rid in done_before:", "if False:"),
    ("rollback_order", PKG + "/engine.py",
     "for record in reversed(list(migrated)):",
     "for record in list(migrated):"),
    ("cache_key_prefix", PKG + "/cache_store.py",
     'key_prefix = "tenant:"', 'key_prefix = "tenantx:"'),
    ("cache_index_key", PKG + "/cache_store.py",
     'index_key = "tenants:index"', 'index_key = "tenant:index"'),
    ("pg_tenant_setting", PKG + "/tenant_context.py",
     "set_config('app.tenant_id'", "set_config('app.tenant'"),
    ("api_health_database", PKG + "/api_server.py",
     '"database": database', '"database": "ok"'),
    ("config_pg_host_env", PKG + "/config.py",
     'env.get("PGHOST", "")', 'env.get("PG_HOST", "")'),
    ("http_status_code", PKG + "/api_server.py",
     "self.send_response(status)", "self.send_response(200)"),
]


def build_reference(tmp):
    work = pathlib.Path(tmp) / "ref"
    shutil.copytree(ROOT / "workspace", work / "workspace")
    shutil.copytree(ROOT / "fixtures", work / "fixtures")
    shutil.copytree(ROOT / "db", work / "db")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "solution" / "apply_patch.py"),
         "--root", str(work), str(ROOT / "solution" / "reference.patch")],
        capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError("reference patch failed: " + proc.stderr)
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
    return proc.returncode


def main():
    started = time.time()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        reference = build_reference(tmp)
        for name, rel, old, new in MUTANTS:
            work = pathlib.Path(tmp) / ("mut-" + name)
            shutil.copytree(reference, work)
            target = work / rel
            text = target.read_text(encoding="utf-8")
            if old not in text:
                results.append({"mutant": name, "file": rel,
                                "status": "not_applied"})
                continue
            target.write_text(text.replace(old, new, 1), encoding="utf-8")
            code = run_suite(work, tmp, name)
            results.append({
                "mutant": name, "file": rel,
                "status": "detected" if code != 0 else "survived",
            })
            shutil.rmtree(work)
    detected = sum(1 for row in results if row["status"] == "detected")
    total = len(results)
    report = {
        "total_mutants": total,
        "detected": detected,
        "killed": detected,
        "survived": [row["mutant"] for row in results
                     if row["status"] != "detected"],
        "kill_rate": round(detected / total, 4) if total else 0,
        "detection_rate": round(detected / total, 4) if total else 0,
        "duration_seconds": round(time.time() - started, 3),
        "results": results,
    }
    (ROOT / "audit" / "mutation_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("mutants total={} detected={} kill_rate={} survived={}".format(
        total, detected, report["kill_rate"], report["survived"]))
    return 0 if report["kill_rate"] >= 0.95 and total >= 30 else 1


if __name__ == "__main__":
    raise SystemExit(main())
