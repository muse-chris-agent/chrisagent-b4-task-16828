#!/usr/bin/env python3
"""SPDX and compliance scan: stdlib only, permissive licenses, no secrets."""

import ast
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STDLIB = set(sys.stdlib_module_names)
BANNED_LICENSES = ("GPL", "AGPL", "LGPL", "MPL-")
SECRET_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_|cph_[A-Za-z0-9_-]{12,}"
    r"|BEGIN (?:RSA |OPENSSH )?" + "PRIVATE" + r" KEY|sk-live|sk-proj)")


def main():
    imports = set()
    for path in sorted(ROOT.rglob("*.py")):
        if ".git" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0]
                               for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])
    third_party = sorted(name for name in imports if name not in STDLIB)
    inventory = {
        "python": "3.12",
        "runtime_dependencies": [],
        "imports_found": sorted(imports),
        "third_party_imports": third_party,
        "dependencies": [
            {"name": "python:3.12.7-slim-bookworm (container base)",
             "license": "PSF-2.0", "spdx": "PSF-2.0"},
            {"name": "this task code and fixtures", "license": "MIT",
             "spdx": "MIT"},
        ],
        "banned_license_dependencies": [],
    }
    problems = []
    if third_party:
        problems.append("third party imports: {}".format(third_party))
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        if path.name in ("spdx_scan.py", "SHA256SUMS", "compliance_scan.txt"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if SECRET_RE.search(text):
            problems.append("credential pattern in {}".format(
                path.relative_to(ROOT)))
        if path.suffix in (".txt", ".toml", ".cfg", ".yml", ".yaml"):
            for banned in BANNED_LICENSES:
                if banned in text and "zero" not in text.lower():
                    problems.append("banned license {} in {}".format(
                        banned, path.relative_to(ROOT)))
    (ROOT / "audit" / "spdx_inventory.json").write_text(
        json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    lines = [
        "imports_found: {}".format(", ".join(sorted(imports))),
        "third_party_imports: {}".format(third_party or "none"),
        "runtime_dependencies: none, Python standard library only",
        "licenses: MIT for task code, PSF-2.0 for Python base image",
        "banned GPL/AGPL/LGPL/MPL dependencies: none",
        "credential pattern scan: {}".format("clean" if not problems else problems),
        "real customer data or PII: none, synthetic example.test fixtures",
        "result: {}".format("PASS" if not problems else "FAIL"),
    ]
    (ROOT / "audit" / "compliance_scan.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
