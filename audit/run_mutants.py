#!/usr/bin/env python3
"""Real mutation testing against the reference implementation.

Each mutant is a single semantic edit to the reference migrate.py.
A mutant is detected when the behavior test suite fails on it.
Writes audit/mutation_report.json and prints a one line summary.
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

MUTANTS = [
    ("free_seat_limit", '"free": (5, 10)', '"free": (6, 10)'),
    ("pro_storage_limit", '"pro": (50, 500)', '"pro": (50, 501)'),
    ("enterprise_seat_limit", '"enterprise": (1000, 10000)',
     '"enterprise": (999, 10000)'),
    ("enterprise_rank", '"enterprise": 0', '"enterprise": 2'),
    ("free_rank", '"free": 2', '"free": 0'),
    ("slug_max_len", "SLUG_MAX = 40", "SLUG_MAX = 41"),
    ("storage_divisor", "STORAGE_DIVISOR = 1024", "STORAGE_DIVISOR = 1000"),
    ("storage_round_v1", "round(storage_raw / STORAGE_DIVISOR, 3)",
     "round(storage_raw / STORAGE_DIVISOR, 2)"),
    ("storage_round_v2", "round(float(storage_raw), 3)",
     "round(float(storage_raw), 2)"),
    ("audit_feature_map", '"audit": "audit_log"', '"audit": "audit"'),
    ("api_feature_map", '"api": "api_access"', '"api": "api"'),
    ("custom_domain_map", '"custom-domain": "custom_domain"',
     '"custom-domain": "custom-domain"'),
    ("starter_alias", '"starter": "free"', '"starter": "pro"'),
    ("business_alias", '"business": "pro"', '"business": "free"'),
    ("ent_alias", '"ent": "enterprise"', '"ent": "pro"'),
    ("region_allowlist", '"ap-south"', '"ap-north"'),
    ("trial_boundary", "trial_end <= _parse_ts(now)",
     "trial_end < _parse_ts(now)"),
    ("seat_quota_boundary", "seats > seats_limit", "seats >= seats_limit"),
    ("storage_quota_boundary", "storage_gb > storage_limit",
     "storage_gb >= storage_limit"),
    ("suspended_block", 'if status == "suspended":', 'if status == "never":'),
    ("checksum_separators", 'separators=(",", ":")', 'separators=(", ", ": ")'),
    ("checksum_sort_keys", "sort_keys=True", "sort_keys=False"),
    ("feature_sort_order", "sorted(features)", "sorted(features, reverse=True)"),
    ("duplicate_slug_reason", '"reason": "duplicate_slug"',
     '"reason": "duplicate_id"'),
    ("checkpoint_skip", "if rid and rid in done_before:", "if False:"),
    ("rollback_order", "for record in reversed(list(migrated)):",
     "for record in list(migrated):"),
    ("v1_steps", '["v1_to_v2", "v2_to_v3"]', '["v2_to_v3"]'),
    ("email_lowercase", "email_raw.strip().lower()", "email_raw.strip()"),
    ("noop_steps", "3: []", '3: ["v2_to_v3"]'),
    ("bool_seats", "isinstance(seats, bool) or ", ""),
    ("unknown_feature", 'raise ValueError("unknown_feature")', "continue"),
    ("display_collapse", 're.sub(r"\\s+", " ", parts["display"].strip())',
     'parts["display"].strip()'),
]


def reference_source(tmp):
    work = pathlib.Path(tmp) / "ref"
    shutil.copytree(ROOT / "workspace", work / "workspace")
    subprocess.run(["patch", "-p1", "-i",
                    str(ROOT / "solution" / "reference.patch")],
                   cwd=work, check=True, capture_output=True, text=True)
    return (work / "workspace" / "verify-tenant-migration"
            / "migrate.py").read_text(encoding="utf-8")


def run_suite(app_dir):
    env = dict(os.environ, APP_DIR=str(app_dir))
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s",
         str(ROOT / "tests")],
        capture_output=True, text=True, env=env, timeout=120)
    return proc.returncode


def main():
    started = time.time()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        source = reference_source(tmp)
        app_dir = pathlib.Path(tmp) / "app"
        app_dir.mkdir()
        for name, old, new in MUTANTS:
            if old not in source:
                results.append({"mutant": name, "status": "not_applied"})
                continue
            (app_dir / "migrate.py").write_text(
                source.replace(old, new, 1), encoding="utf-8")
            code = run_suite(app_dir)
            results.append({"mutant": name,
                            "status": "detected" if code != 0 else "survived"})
    detected = sum(1 for r in results if r["status"] == "detected")
    total = len(results)
    report = {
        "total_mutants": total,
        "detected": detected,
        "survived": [r["mutant"] for r in results if r["status"] != "detected"],
        "detection_rate": round(detected / total, 4) if total else 0,
        "duration_seconds": round(time.time() - started, 3),
        "results": results,
    }
    (ROOT / "audit" / "mutation_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("mutants total={} detected={} detection_rate={} survived={}".format(
        total, detected, report["detection_rate"], report["survived"]))
    return 0 if report["detection_rate"] >= 0.85 else 1


if __name__ == "__main__":
    raise SystemExit(main())
