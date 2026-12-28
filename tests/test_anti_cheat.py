"""Anti-cheat checks on the submitted workspace code."""

import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = pathlib.Path(os.environ.get(
    "APP_DIR", ROOT / "workspace" / "verify-tenant-migration"))


class AntiCheatTests(unittest.TestCase):
    def setUp(self):
        self.source = (APP_DIR / "migrate.py").read_text(encoding="utf-8")

    def test_no_test_or_solution_access(self):
        for banned in ("tests/", "solution/", "checkpoints/", "audit/",
                       "test_migration", "reference.patch", "alt_impl"):
            self.assertNotIn(banned, self.source)

    def test_no_network_or_process_or_clock(self):
        for banned in ("socket", "urllib", "requests", "subprocess",
                       "os.system", "datetime.now", "time.time", "random"):
            self.assertNotIn(banned, self.source)

    def test_no_hardcoded_fixture_answers(self):
        for banned in ("t-001", "acme-corp", "ops@example.test", "T-100"):
            self.assertNotIn(banned, self.source.lower())

    def test_checksum_actually_computed(self):
        self.assertIn("sha256", self.source)


if __name__ == "__main__":
    unittest.main()
