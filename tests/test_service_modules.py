"""Service layer tests: stores, isolation, dual write, API, CLI, adapter.

These cover the plumbing around the migration contract. They run against
the starter package as shipped, so they must pass before and after the
contract defects are repaired. Contract behavior itself is pinned by
test_migration.py.
"""

import io
import json
import os
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = pathlib.Path(os.environ.get(
    "APP_DIR", ROOT / "workspace" / "verify-tenant-migration"))
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from tenant_service.api_server import TenantApi
from tenant_service.audit_log import AuditLog
from tenant_service.cli import main as cli_main
from tenant_service.config import ServiceConfig
from tenant_service.dual_write_coordinator import DualWriteCoordinator
from tenant_service.errors import IsolationError, StoreError
from tenant_service.legacy_store import LegacyStore
from tenant_service.models import Checkpoint
from tenant_service.pg_adapter import (SqliteTenantDb, scram_client_final,
                                       scram_client_first)
from tenant_service.seed_data import generate_fleet, load_seed
from tenant_service.tenant_context import tenant_scope
from tenant_service.v2_store import TargetStore

NOW = "2026-01-01T00:00:00Z"


def legacy_record(tenant_id="T-200", name="Delta Co"):
    return {
        "tenant_id": tenant_id, "name": name, "plan": "pro",
        "region": "eu-west", "schema": 1, "users": 4, "storage_mb": 1024,
        "addons": ["sso"], "status": "active",
        "created_at": "2024-01-02T03:04:05Z",
        "owner_email": "ops@delta.example.test",
    }


def target_record(tenant_id="t-200", slug="delta-co"):
    return {
        "id": tenant_id, "slug": slug, "display_name": "Delta Co",
        "plan": "pro", "region": "eu-west", "schema_version": 3,
        "seats_used": 4, "seats_limit": 50, "storage_gb": 1.0,
        "storage_limit_gb": 500, "features": ["sso"], "status": "active",
        "created_at": "2024-01-02T03:04:05Z",
        "owner_email": "ops@delta.example.test",
        "migration": {"from_version": 1,
                      "steps": ["v1_to_v2", "v2_to_v3"],
                      "checksum": "0" * 64},
    }


class StoreTests(unittest.TestCase):
    def test_legacy_store_scan_and_copy_isolation(self):
        store = LegacyStore([legacy_record("T-202", "B Co"),
                             legacy_record("T-201", "A Co")])
        self.assertEqual(store.ids(), ["t-201", "t-202"])
        page = store.scan(after_id="t-201")
        self.assertEqual([row["tenant_id"] for row in page], ["T-202"])
        page[0]["name"] = "Mutated"
        self.assertEqual(store.get("t-202")["name"], "B Co")
        self.assertEqual(store.counts_by_version(), {1: 2, 2: 0})
        with self.assertRaises(StoreError):
            store.put(target_record())

    def test_target_store_slug_uniqueness_and_context(self):
        store = TargetStore()
        store.put(target_record())
        self.assertEqual(store.get_by_slug("delta-co")["id"], "t-200")
        with self.assertRaises(StoreError):
            store.put(target_record("t-201", "delta-co"))
        with tenant_scope("t-999"):
            with self.assertRaises(IsolationError):
                store.put(target_record("t-200", "other-co"))
        with tenant_scope("t-200"):
            store.put(target_record("t-200", "delta-co"))
        self.assertEqual(store.row("t-200").slug, "delta-co")
        self.assertTrue(store.delete("t-200"))
        self.assertEqual(len(store), 0)

    def test_dual_write_outbox_replay_is_idempotent(self):
        legacy = LegacyStore()
        target = TargetStore()
        audit = AuditLog()
        coordinator = DualWriteCoordinator(legacy, target, audit=audit,
                                           enabled=False)
        event = coordinator.write_legacy(legacy_record(), target_record(),
                                         at=NOW)
        self.assertEqual(len(coordinator.pending()), 1)
        self.assertNotIn("t-200", target)
        self.assertEqual(coordinator.replay_pending(at=NOW), 1)
        self.assertIn("t-200", target)
        coordinator.apply_event(event, at=NOW)
        self.assertEqual(len(target), 1)
        self.assertTrue(coordinator.verify_mirror("t-200"))
        self.assertGreaterEqual(len(audit.for_tenant("t-200")), 2)


class ApiAndCliTests(unittest.TestCase):
    def test_api_health_plan_and_tenant_read(self):
        api = TenantApi()
        status, body = api.handle("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        status, body = api.handle(
            "POST", "/plan",
            {"records": [legacy_record()], "now": NOW})
        self.assertEqual(status, 200)
        self.assertTrue(body["dry_run"])
        api.target.put(target_record())
        status, body = api.handle("GET", "/tenants/T-200")
        self.assertEqual(status, 200)
        self.assertEqual(body["slug"], "delta-co")
        status, body = api.handle("GET", "/tenants/t-404")
        self.assertEqual(status, 404)
        status, body = api.handle("POST", "/rollback-plan",
                                  {"migrated": [target_record()]})
        self.assertEqual(status, 200)
        self.assertEqual(len(body["plan"]), 1)

    def test_cli_plan_and_config(self):
        seed_path = APP_DIR / "seed.json"
        out = io.StringIO()
        code = cli_main(["--now", NOW, "plan", str(seed_path)], out=out)
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["summary"]["total"], 3)
        out = io.StringIO()
        cli_main(["describe-config"], out=out)
        self.assertIn("backend", json.loads(out.getvalue()))

    def test_config_postgres_parts(self):
        config = ServiceConfig(
            database_url="postgres://tenant_app:secret@db:5433/tenants")
        parts = config.postgres_parts()
        self.assertEqual(parts["host"], "db")
        self.assertEqual(parts["port"], 5433)
        self.assertEqual(parts["database"], "tenants")
        self.assertIsNone(ServiceConfig().postgres_parts())
        self.assertEqual(ServiceConfig().sqlite_path(), ":memory:")


class AdapterAndSeedTests(unittest.TestCase):
    def test_sqlite_round_trip(self):
        db = SqliteTenantDb()
        db.init_schema()
        db.upsert(target_record())
        db.upsert(target_record())
        self.assertEqual(db.count(), 1)
        stored = db.get("T-200")
        self.assertEqual(stored["features"], ["sso"])
        self.assertEqual(stored["migration"]["from_version"], 1)
        db.close()

    def test_scram_rfc7677_vector(self):
        first, bare = scram_client_first(
            "user", "rOprNGfwEbeRWgbNEkqO")
        self.assertEqual(first, "n,,n=user,r=rOprNGfwEbeRWgbNEkqO")
        server_first = (
            "r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0,"
            "s=W22ZaJ0SNY7soEsUEjb6gQ==,i=4096")
        final = scram_client_final(
            "pencil", bare, server_first, "rOprNGfwEbeRWgbNEkqO")
        self.assertTrue(final.endswith(
            "p=dHzbZapWIk4jUhN+Ute9ytag9zjfMHgsqmmiz7AndVQ="))

    def test_seed_and_generated_fleet(self):
        seed = load_seed(APP_DIR / "seed.json")
        self.assertEqual(len(seed), 3)
        fleet = generate_fleet(9)
        self.assertEqual(len({row["tenant_id"] for row in fleet}), 9)
        self.assertEqual(fleet, generate_fleet(9))

    def test_checkpoint_model_normalizes(self):
        checkpoint = Checkpoint.from_dict(
            {"completed_ids": [" T-201 ", "t-200", "t-201"]})
        self.assertEqual(checkpoint.completed_ids, ["t-200", "t-201"])
        merged = checkpoint.merged(["t-202"])
        self.assertEqual(merged.to_dict(),
                         {"completed_ids": ["t-200", "t-201", "t-202"]})

    def test_sql_scripts_present_with_rls(self):
        sql_dir = APP_DIR / "sql"
        scripts = sorted(path.name for path in sql_dir.glob("*.sql"))
        self.assertGreaterEqual(len(scripts), 4)
        combined = "".join((sql_dir / name).read_text(encoding="utf-8")
                           for name in scripts)
        self.assertIn("ROW LEVEL SECURITY", combined)
        self.assertIn("tenants_v3", combined)
        self.assertIn("dual_write_outbox", combined)


if __name__ == "__main__":
    unittest.main()
