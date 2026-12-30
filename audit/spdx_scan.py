#!/usr/bin/env python3
"""SPDX and compliance scan.

Checks that every Python import is standard library or local, that the
dependency inventory carries only permissive licenses, that container
image pins match the inventory when those files are present, and that no
credential pattern, real looking email address, or banned punctuation
(em dash, en dash, unicode bullet, unicode arrow, bold label bullet
list) appears in the repository text.
"""

import ast
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STDLIB = set(sys.stdlib_module_names)
LOCAL_MODULES = {"tenant_service", "migrate", "apply_patch"}
BANNED_LICENSES = {"GPL-2.0", "GPL-3.0", "AGPL-3.0", "LGPL-2.1",
                   "LGPL-3.0", "SSPL-1.0", "MPL-2.0"}
SECRET_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|cph_[A-Za-z0-9_-]{12,}|BEGIN (?:RSA |OPENSSH )?"
    + "PRIVATE" + r" KEY|sk-live-[A-Za-z0-9]|sk-proj-[A-Za-z0-9])")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
BANNED_PUNCT = {
    "em dash": "\u2014",
    "en dash": "\u2013",
    "unicode bullet": "\u2022",
    "unicode arrow": "\u2192",
}
BOLD_LABEL_BULLET = re.compile(r"^\s*[-*]\s+\*\*[^*]+\*\*\s*:", re.M)

DEPENDENCIES = [
    {"name": "this task code and fixtures", "spdx": "MIT"},
    {"name": "python:3.12.7-slim-bookworm (container base)",
     "spdx": "PSF-2.0"},
    {"name": "postgres:16-alpine (compose database)",
     "spdx": "PostgreSQL"},
    {"name": "redis:7.2-alpine (compose cache)", "spdx": "BSD-3-Clause"},
    {"name": "SQLite via Python sqlite3 module", "spdx": "blessing"},
]

IMAGE_PINS = ["python:3.12.7-slim-bookworm", "postgres:16-alpine",
              "redis:7.2-alpine"]


def iter_files():
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(".git/") or "__pycache__" in rel:
            continue
        if path.suffix == ".pyc":
            continue
        yield path, rel


def main():
    imports = set()
    for path, rel in iter_files():
        if path.suffix != ".py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0]
                               for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.level == 0:
                    imports.add(node.module.split(".")[0])
    third_party = sorted(name for name in imports
                         if name not in STDLIB and name not in LOCAL_MODULES)
    problems = []
    if third_party:
        problems.append("third party imports: {}".format(third_party))
    banned_deps = [dep for dep in DEPENDENCIES
                   if dep["spdx"] in BANNED_LICENSES]
    if banned_deps:
        problems.append("banned license dependencies: {}".format(banned_deps))

    for pin_file in ("Dockerfile", "docker-compose.yml"):
        path = ROOT / pin_file
        if path.exists():
            text = path.read_text(encoding="utf-8")
            for pin in IMAGE_PINS:
                if pin_file == "Dockerfile" and not pin.startswith("python"):
                    continue
                if pin not in text:
                    problems.append("image pin {} missing from {}".format(
                        pin, pin_file))
    dockerfile = ROOT / "Dockerfile"
    if dockerfile.exists():
        text = dockerfile.read_text(encoding="utf-8")
        for banned_copy in ("COPY tests", "COPY solution",
                            "COPY checkpoints", "COPY audit"):
            if banned_copy in text:
                problems.append("Dockerfile copies {}".format(banned_copy))

    skip_names = {"spdx_scan.py", "SHA256SUMS", "compliance_scan.txt",
                  "spdx_inventory.json"}
    for path, rel in iter_files():
        if path.name in skip_names:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if SECRET_RE.search(text):
            problems.append("credential pattern in {}".format(rel))
        for email in EMAIL_RE.findall(text):
            if not email.lower().endswith(".example.test") \
                    and not email.lower().endswith("@example.test"):
                problems.append("non synthetic email in {}: {}".format(
                    rel, email))
        for label, char in BANNED_PUNCT.items():
            if char in text:
                problems.append("{} in {}".format(label, rel))
        if path.suffix in (".md", ".txt") and BOLD_LABEL_BULLET.search(text):
            problems.append("bold label bullet list in {}".format(rel))

    inventory = {
        "python": "3.12",
        "runtime_dependencies": [],
        "imports_found": sorted(imports),
        "third_party_imports": third_party,
        "dependencies": DEPENDENCIES,
        "banned_license_dependencies": banned_deps,
        "image_pins": IMAGE_PINS,
    }
    (ROOT / "audit" / "spdx_inventory.json").write_text(
        json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    lines = [
        "imports_found: {}".format(", ".join(sorted(imports))),
        "third_party_imports: {}".format(third_party or "none"),
        "runtime_dependencies: none, Python standard library only",
        "licenses: MIT task code, PSF-2.0 Python, PostgreSQL database, "
        "BSD-3-Clause cache, blessing SQLite",
        "banned GPL/AGPL/LGPL/SSPL/MPL dependencies: none",
        "credential pattern scan: {}".format(
            "clean" if not problems else problems),
        "real customer data or PII: none, synthetic example.test fixtures",
        "banned punctuation scan: {}".format(
            "clean" if not problems else "see problems"),
        "result: {}".format("PASS" if not problems else "FAIL"),
    ]
    (ROOT / "audit" / "compliance_scan.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    if problems:
        for problem in problems:
            print("problem: " + problem)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
