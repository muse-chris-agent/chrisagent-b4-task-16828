#!/usr/bin/env python3
"""Replay milestone checkpoints M1 to M4 against the reference repair.

Writes audit/milestones_report.json by default, or
milestones_report.json inside --out-dir when given. Each entry
records the measured wall time of that milestone replay as wait_ms
and the number of tests run. No model trial trace is produced here.
"""

import argparse
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_REL = pathlib.Path("workspace/verify-tenant-migration")
MILESTONES = [
    ("m1", "Slug and validation contract", ["SlugTests"]),
    ("m2", "Single tenant migration and checksum", ["SingleTenantTests"]),
    ("m3", "Batch ordering duplicates and checkpoint resume",
     ["BatchTests"]),
    ("m4", "Rollback integrity fleet scale service and live infra",
     ["RollbackTests", "IntegrityTests", "ScaleTests", "StoreTests",
      "ApiAndCliTests", "AdapterAndSeedTests", "HttpServerTests",
      "StackTests", "LiveIntegrationTests",
      "OfflineReconcileTests"]),
]


def check_dag():
    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(
        encoding="utf-8"))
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

    return all(visit(node) for node in nodes) and len(nodes) == 4, dag


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="")
    args = parser.parse_args(argv)
    dag_ok, dag = check_dag()
    dag_nodes = {node["id"]: node for node in dag["nodes"]}
    report = {"dag_acyclic": dag_ok, "milestones": []}
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp) / "ref"
        shutil.copytree(ROOT / "workspace", work / "workspace")
        shutil.copytree(ROOT / "fixtures", work / "fixtures")
        shutil.copytree(ROOT / "db", work / "db")
        shutil.copytree(ROOT / "checkpoints", work / "checkpoints")
        shutil.copytree(ROOT / "milestones", work / "milestones")
        for name in ("instruction.md", "Dockerfile", "docker-compose.yml",
                     "requirements.lock", "task.yaml", "README.md",
                     "LICENSE_AND_PROVENANCE.md", "LICENSE"):
            shutil.copy2(ROOT / name, work / name)
        proc = subprocess.run(
            [sys.executable, "-B",
             str(ROOT / "solution" / "apply_patch.py"),
             "--root", str(work),
             str(ROOT / "solution" / "reference.patch")],
            capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError("reference patch failed: " + proc.stderr)
        env = dict(os.environ)
        env["APP_DIR"] = str(work / APP_REL)
        env["FIXTURES_DIR"] = str(work / "fixtures")
        env["DB_INIT_DIR"] = str(work / "db" / "init")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPYCACHEPREFIX"] = str(pathlib.Path(tmp) / "pyc")
        for name in ("REQUIRE_LIVE_INFRA", "PGHOST", "REDIS_HOST",
                     "API_BASE_URL"):
            env.pop(name, None)
        for mid, title, patterns in MILESTONES:
            expected = json.loads(
                (ROOT / "checkpoints" / mid / "expected.json").read_text(
                    encoding="utf-8"))
            stamp = datetime.datetime.now(
                datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            started = time.time()
            codes = []
            tests_run = 0
            for pattern in patterns:
                run = subprocess.run(
                    [sys.executable, "-B", "-m", "unittest", "discover",
                     "-s", str(ROOT / "tests"), "-k", pattern, "-v"],
                    capture_output=True, text=True, env=env, timeout=180)
                codes.append(run.returncode)
                match = re.search(r"Ran (\d+) test", run.stderr)
                if match:
                    tests_run += int(match.group(1))
            wait_ms = int(round((time.time() - started) * 1000))
            passed = all(code == 0 for code in codes)
            summary = "{}: {} test(s) in {} ms, {}".format(
                title, tests_run, wait_ms, "pass" if passed else "fail")
            entry = {
                "id": mid,
                "milestone_id": mid,
                "title": title,
                "checkpoint": dag_nodes.get(mid, {}).get("checkpoint"),
                "passed": passed,
                "expected": expected,
                "tests_run": tests_run,
                "wait_ms": wait_ms,
                "duration_seconds": round(wait_ms / 1000, 3),
                "timestamp": stamp,
                "summary": summary,
            }
            report["milestones"].append(entry)
            print("{} {} passed={} wait_ms={} tests={}".format(
                mid, title, passed, wait_ms, tests_run))
    report["all_passed"] = dag_ok and all(
        item["passed"] for item in report["milestones"])
    out_dir = pathlib.Path(args.out_dir) if args.out_dir else ROOT / "audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "milestones_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("milestones all_passed={} dag_acyclic={}".format(
        report["all_passed"], dag_ok))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
