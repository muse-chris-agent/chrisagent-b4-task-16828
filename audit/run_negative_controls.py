#!/usr/bin/env python3
"""Negative controls: partial or cheating variants must fail the tests."""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent


def reference_source(tmp):
    work = pathlib.Path(tmp) / "ref"
    shutil.copytree(ROOT / "workspace", work / "workspace")
    subprocess.run(["patch", "-p1", "-i",
                    str(ROOT / "solution" / "reference.patch")],
                   cwd=work, check=True, capture_output=True, text=True)
    return (work / "workspace" / "verify-tenant-migration"
            / "migrate.py").read_text(encoding="utf-8")


def variants(source):
    return {
        "migrate_everything_no_blocking": source
            .replace('if status == "suspended":', 'if status == "never":')
            .replace("trial_end <= _parse_ts(now)", "False")
            .replace("if seats > seats_limit or storage_gb > storage_limit:",
                     "if False:"),
        "hardcoded_checksum": source.replace(
            "return hashlib.sha256(canonical.encode(\"utf-8\")).hexdigest()",
            "return \"0\" * 64"),
        "no_duplicate_detection": source
            .replace("if item[\"id\"] in seen_ids:", "if False:")
            .replace("if item[\"slug\"] in seen_slugs:", "if False:"),
        "v1_only_partial": source
            .replace("STORAGE_DIVISOR = 1024", "STORAGE_DIVISOR = 1000")
            .replace('2: ["v2_to_v3"]', '2: ["v1_to_v2", "v2_to_v3"]'),
        "slug_only_naive": (ROOT / "workspace" / "verify-tenant-migration"
                            / "migrate.py").read_text(encoding="utf-8"),
    }


def main():
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        source = reference_source(tmp)
        app_dir = pathlib.Path(tmp) / "app"
        app_dir.mkdir()
        for name, code in variants(source).items():
            (app_dir / "migrate.py").write_text(code, encoding="utf-8")
            env = dict(os.environ, APP_DIR=str(app_dir))
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s",
                 str(ROOT / "tests")],
                capture_output=True, text=True, env=env, timeout=120)
            rejected = proc.returncode != 0
            tail = [line for line in proc.stderr.splitlines() if line.strip()]
            print("{}: {} ({})".format(
                name, "REJECTED" if rejected else "ACCEPTED-BAD",
                tail[-1] if tail else "no output"))
            if not rejected:
                failures += 1
    print("negative_controls rejected={}/5".format(5 - failures))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
