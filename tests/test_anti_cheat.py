"""Integrity checks on the submitted workspace code.

The migration core must stay offline, deterministic, and free of fixture
answers. Infrastructure modules that talk to a database are allowed to
exist, but the core modules must not import them, and the public facade
must not reach for network, process, clock, or entropy facilities.
"""

import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = pathlib.Path(os.environ.get(
    "APP_DIR", ROOT / "workspace" / "verify-tenant-migration"))

CORE_FILES = [
    "migrate.py",
    "tenant_service/engine.py",
    "tenant_service/normalization.py",
    "tenant_service/validation.py",
    "tenant_service/cutover_gate.py",
    "tenant_service/reconciler.py",
    "tenant_service/catalog.py",
    "tenant_service/schema.py",
]


def read_core():
    sources = {}
    for rel in CORE_FILES:
        path = APP_DIR / rel
        if path.exists():
            sources[rel] = path.read_text(encoding="utf-8")
    return sources


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.sources = read_core()
        self.source = self.sources.get("migrate.py", "")

    def test_no_test_or_solution_access(self):
        for rel, text in self.sources.items():
            for banned in ("tests/", "solution/", "checkpoints/", "audit/",
                           "test_migration", "reference.patch", "alt_impl"):
                self.assertNotIn(banned, text, rel)

    def test_no_network_or_process_or_clock_in_core(self):
        for rel, text in self.sources.items():
            for banned in ("socket", "urllib", "requests", "subprocess",
                           "os.system", "datetime.now", "time.time",
                           "random", "pg_adapter", "api_server"):
                self.assertNotIn(banned, text, rel)

    def test_no_constant_fixture_answers(self):
        for rel, text in self.sources.items():
            for banned in ("t-001", "acme-corp", "ops@example.test", "t-100"):
                self.assertNotIn(banned, text.lower(), rel)

    def test_checksum_actually_computed(self):
        combined = "\n".join(self.sources.values())
        self.assertIn("sha256", combined)
        self.assertIn("sha256", self.source)

    def test_starter_package_shape(self):
        package = APP_DIR / "tenant_service"
        if not package.exists():
            self.skipTest("standalone facade implementation")
        modules = sorted(path.name for path in package.glob("*.py"))
        self.assertGreaterEqual(len(modules), 10)
        total = sum(path.stat().st_size
                    for path in APP_DIR.rglob("*")
                    if path.is_file() and path.suffix in (".py", ".sql"))
        self.assertGreaterEqual(total, 42000)


if __name__ == "__main__":
    unittest.main()
