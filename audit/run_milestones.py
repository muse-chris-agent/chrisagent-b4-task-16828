#!/usr/bin/env python3
"""Replay milestone checkpoints M1 to M4 against the reference solution.

Writes audit/milestones_report.json and milestones/trace.jsonl with real
measured durations from this run.
"""

import datetime
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
MILESTONES = [
    ("m1", "Slug and validation contract", ["SlugTests"]),
    ("m2", "Single tenant migration and checksum", ["SingleTenantTests"]),
    ("m3", "Batch ordering duplicates and checkpoint resume", ["BatchTests"]),
    ("m4", "Rollback and anti-cheat", ["RollbackTests", "AntiCheatTests"]),
]


def check_dag():
    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text())
    nodes = {node["id"]: node.get("depends_on", []) for node in dag["nodes"]}
    visiting, done = set(), set()

    def visit(node):
        if node in visiting:
            return False
        if node in done:
            return True
        visiting.add(node)
        ok = all(visit(dep) for dep in nodes.get(node, []))
        visiting.discard(node)
        done.add(node)
        return ok

    return all(visit(node) for node in nodes) and len(nodes) == 4


def main():
    dag_ok = check_dag()
    trace = []
    report = {"dag_acyclic": dag_ok, "milestones": []}
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp) / "ref"
        shutil.copytree(ROOT / "workspace", work / "workspace")
        subprocess.run(["patch", "-p1", "-i",
                        str(ROOT / "solution" / "reference.patch")],
                       cwd=work, check=True, capture_output=True, text=True)
        app_dir = work / "workspace" / "verify-tenant-migration"
        env = dict(os.environ, APP_DIR=str(app_dir))
        for mid, title, patterns in MILESTONES:
            checkpoint = ROOT / "checkpoints" / mid
            expected = json.loads(
                (checkpoint / "expected.json").read_text(encoding="utf-8"))
            started = time.time()
            stamp = datetime.datetime.now(
                datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            codes = []
            for pattern in patterns:
                proc = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s",
                     str(ROOT / "tests"), "-k", pattern],
                    capture_output=True, text=True, env=env, timeout=120)
                codes.append(proc.returncode)
            duration = round(time.time() - started, 3)
            passed = all(code == 0 for code in codes)
            entry = {
                "id": mid, "title": title, "passed": passed,
                "expected": expected, "duration_seconds": duration,
                "timestamp_utc": stamp,
            }
            report["milestones"].append(entry)
            trace.append({
                "milestone": mid, "timestamp_utc": stamp,
                "duration_seconds": duration, "steps": len(patterns),
                "tokens": "not metered in offline sandbox",
                "result": "pass" if passed else "fail",
            })
            print("{} {} passed={} duration={}s".format(
                mid, title, passed, duration))
    report["all_passed"] = dag_ok and all(
        item["passed"] for item in report["milestones"])
    (ROOT / "audit" / "milestones_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (ROOT / "milestones" / "trace.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in trace), encoding="utf-8")
    print("milestones all_passed={} dag_acyclic={}".format(
        report["all_passed"], dag_ok))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
