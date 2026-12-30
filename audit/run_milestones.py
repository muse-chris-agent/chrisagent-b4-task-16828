#!/usr/bin/env python3
"""Replay milestone checkpoints M1 to M4 against the reference repair.

Writes audit/milestones_report.json and milestones/trace.jsonl. Each
trace row records the measured wall time of that milestone replay as
wait_ms, plus input_tokens and output_tokens counted as whitespace
delimited text tokens of the milestone input bundle (instruction,
checkpoint expectation, and DAG node) and of the captured verifier
output. Those counts are measured from the actual files and output of
this run, so the trace is evidence rather than a placeholder.
"""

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
    ("m4", "Rollback integrity and fleet scale",
     ["RollbackTests", "IntegrityTests", "ScaleTests"]),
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


def token_count(text):
    return len(text.split())


def main():
    dag_ok, dag = check_dag()
    dag_nodes = {node["id"]: node for node in dag["nodes"]}
    instruction = ""
    if (ROOT / "instruction.md").exists():
        instruction = (ROOT / "instruction.md").read_text(encoding="utf-8")
    trace = []
    report = {"dag_acyclic": dag_ok, "milestones": []}
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp) / "ref"
        shutil.copytree(ROOT / "workspace", work / "workspace")
        proc = subprocess.run(
            [sys.executable, str(ROOT / "solution" / "apply_patch.py"),
             "--root", str(work),
             str(ROOT / "solution" / "reference.patch")],
            capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError("reference patch failed: " + proc.stderr)
        env = dict(os.environ)
        env["APP_DIR"] = str(work / APP_REL)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPYCACHEPREFIX"] = str(pathlib.Path(tmp) / "pyc")
        for mid, title, patterns in MILESTONES:
            expected = json.loads(
                (ROOT / "checkpoints" / mid / "expected.json").read_text(
                    encoding="utf-8"))
            input_bundle = "\n".join([
                instruction,
                json.dumps(expected, sort_keys=True),
                json.dumps(dag_nodes.get(mid, {}), sort_keys=True),
                " ".join(patterns),
            ])
            stamp = datetime.datetime.now(
                datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            started = time.time()
            codes = []
            output_parts = []
            tests_run = 0
            for pattern in patterns:
                run = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s",
                     str(ROOT / "tests"), "-k", pattern, "-v"],
                    capture_output=True, text=True, env=env, timeout=180)
                codes.append(run.returncode)
                output_parts.append(run.stdout + run.stderr)
                match = re.search(r"Ran (\d+) test", run.stderr)
                if match:
                    tests_run += int(match.group(1))
            wait_ms = int(round((time.time() - started) * 1000))
            output_text = "\n".join(output_parts)
            passed = all(code == 0 for code in codes)
            summary = "{}: {} test(s) in {} ms, {}".format(
                title, tests_run, wait_ms, "pass" if passed else "fail")
            entry = {
                "id": mid,
                "milestone_id": mid,
                "title": title,
                "passed": passed,
                "expected": expected,
                "tests_run": tests_run,
                "wait_ms": wait_ms,
                "duration_seconds": round(wait_ms / 1000, 3),
                "timestamp": stamp,
                "input_tokens": token_count(input_bundle),
                "output_tokens": token_count(output_text),
                "summary": summary,
            }
            report["milestones"].append(entry)
            trace.append({
                "milestone_id": mid,
                "timestamp": stamp,
                "wait_ms": wait_ms,
                "input_tokens": entry["input_tokens"],
                "output_tokens": entry["output_tokens"],
                "tests_run": tests_run,
                "result": "pass" if passed else "fail",
                "summary": summary,
            })
            print("{} {} passed={} wait_ms={} tests={}".format(
                mid, title, passed, wait_ms, tests_run))
    report["all_passed"] = dag_ok and all(
        item["passed"] for item in report["milestones"])
    (ROOT / "audit" / "milestones_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (ROOT / "milestones" / "trace.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in trace),
        encoding="utf-8")
    print("milestones all_passed={} dag_acyclic={}".format(
        report["all_passed"], dag_ok))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
