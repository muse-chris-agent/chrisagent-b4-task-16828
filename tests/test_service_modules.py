"""Service layer checks for stores, API, CLI, adapters, and stack.

These cover the plumbing around the migration contract. They run
against the starter package as shipped, so they must pass before and
after the contract repair. Contract behavior itself is pinned by the
behavior suite, and live infrastructure is pinned separately.
"""

import io
import json
import socket
import subprocess
import time
import os
import pathlib
import sys
import threading
import unittest
import urllib.error
import urllib.request
from decimal import Decimal

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = pathlib.Path(os.environ.get(
    "APP_DIR", ROOT / "workspace" / "verify-tenant-migration"))
FIXTURES_DIR = pathlib.Path(os.environ.get(
    "FIXTURES_DIR", ROOT / "fixtures"))
DB_INIT_DIR = pathlib.Path(os.environ.get(
    "DB_INIT_DIR", ROOT / "db" / "init"))
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import migrate as facade
from tenant_service.api_server import TenantApi, make_server
from tenant_service.audit_log import AuditLog
from tenant_service.cache_store import TenantCache
from tenant_service.cli import main as cli_main
from tenant_service.config import ServiceConfig
from tenant_service.dual_write_coordinator import DualWriteCoordinator
from tenant_service.errors import IsolationError, StoreError
from tenant_service.legacy_store import LegacyStore
from tenant_service.models import Checkpoint
from tenant_service.pg_adapter import PostgresTenantDb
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
        self.assertEqual(event.kind, "tenant_mirrored")
        self.assertGreaterEqual(len(audit.for_tenant("t-200")), 2)


class ApiAndCliTests(unittest.TestCase):
    def test_api_health_plan_migrate_and_tenant_read(self):
        api = TenantApi(migration=facade)
        status, body = api.handle("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["database"], "not_configured")
        self.assertEqual(body["cache"], "not_configured")
        status, body = api.handle("GET", "/catalog")
        self.assertEqual(status, 200)
        self.assertIn("pro", body["catalog"]["plans"])
        status, body = api.handle(
            "POST", "/plan",
            {"records": [legacy_record()], "now": NOW})
        self.assertEqual(status, 200)
        self.assertTrue(body["dry_run"])
        status, body = api.handle(
            "POST", "/migrate",
            {"records": [legacy_record()], "now": NOW})
        self.assertEqual(status, 200)
        self.assertEqual(body["summary"]["migrated"], 1)
        self.assertEqual(api.cache.index_ids(), ["t-200"])
        self.assertEqual(api.cache.get_tenant("t-200")["slug"], "delta-co")
        status, body = api.handle("GET", "/tenants/T-200")
        self.assertEqual(status, 200)
        self.assertEqual(body["slug"], "delta-co")
        status, body = api.handle("GET", "/tenants/t-404")
        self.assertEqual(status, 404)
        status, body = api.handle("POST", "/rollback-plan",
                                  {"migrated": [target_record()]})
        self.assertEqual(status, 200)
        self.assertEqual(len(body["plan"]), 1)

    def test_cli_plan_migrate_and_config(self):
        seed_path = FIXTURES_DIR / "seed.json"
        out = io.StringIO()
        code = cli_main(["--now", NOW, "plan", str(seed_path)],
                        out=out, migration=facade,
                        config=ServiceConfig())
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["summary"]["total"], 3)
        out = io.StringIO()
        code = cli_main(["--now", NOW, "migrate", str(seed_path)],
                        out=out, migration=facade,
                        config=ServiceConfig())
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["summary"]["total"], 3)
        self.assertGreaterEqual(payload["stored_rows"], 1)
        out = io.StringIO()
        cli_main(["describe-config"], out=out, migration=facade,
                 config=ServiceConfig())
        self.assertIn("backend", json.loads(out.getvalue()))

    def test_config_environment_parts(self):
        config = ServiceConfig.from_environ({
            "PGHOST": "db",
            "PGPORT": "5433",
            "PGDATABASE": "tenants",
            "PGUSER": "tenant_app",
            "PGPASSWORD": "local-only",
            "REDIS_HOST": "cache",
            "REDIS_PORT": "6380",
            "REDIS_DB": "2",
            "REQUIRE_LIVE_INFRA": "1",
        })
        pg = config.postgres_parts()
        self.assertEqual(pg["host"], "db")
        self.assertEqual(pg["port"], 5433)
        self.assertEqual(pg["database"], "tenants")
        cache = config.redis_parts()
        self.assertEqual(cache["host"], "cache")
        self.assertEqual(cache["port"], 6380)
        self.assertEqual(cache["db"], 2)
        described = config.describe()
        self.assertTrue(described["database_configured"])
        self.assertTrue(described["cache_configured"])
        self.assertNotIn("local-only", json.dumps(described))
        url_config = ServiceConfig(
            database_url="postgres://tenant_app:local@db:5432/tenants",
            redis_url="redis://cache:6379/0")
        self.assertEqual(url_config.postgres_parts()["host"], "db")
        self.assertEqual(url_config.redis_parts()["host"], "cache")
        self.assertIsNone(ServiceConfig().postgres_parts())
        self.assertIsNone(ServiceConfig().redis_parts())


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.description = []
        self.closed = False
        self._row = None
        self._rows = []

    def execute(self, sql, params=()):
        self.connection.calls.append((sql, params))
        self._row = None
        self._rows = []
        self.description = []
        if sql == "SELECT 1":
            self._row = (1,)
        elif "COUNT(*) FROM tenants_v1" in sql:
            self._row = (3,)
        elif "information_schema.tables" in sql:
            self._rows = [("tenants_v1",), ("tenants_v3",)]
        elif "FROM tenants_v3" in sql:
            record = target_record()
            columns = [
                "id", "slug", "display_name", "plan", "region",
                "schema_version", "seats_used", "seats_limit",
                "storage_gb", "storage_limit_gb", "features", "status",
                "created_at", "owner_email", "migration",
            ]
            self.description = [(name,) for name in columns]
            values = []
            for name in columns:
                value = record[name]
                if name == "storage_gb":
                    value = Decimal("1.000")
                if name in ("features", "migration"):
                    value = json.dumps(value)
                values.append(value)
            self._row = tuple(values)
        elif "FROM migration_checkpoints" in sql:
            self._row = (json.dumps(["t-200"]),)

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self):
        self.calls = []
        self.cursors = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self):
        cursor = FakeCursor(self)
        self.cursors.append(cursor)
        return cursor

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.sets = {}
        self.ttls = {}
        self.calls = []
        self.closed = 0

    def ping(self):
        self.calls.append(("ping",))
        return True

    def get(self, key):
        self.calls.append(("get", key))
        return self.values.get(key)

    def setex(self, key, ttl, payload):
        self.calls.append(("setex", key, ttl))
        self.values[key] = payload
        self.ttls[key] = ttl
        return True

    def delete(self, key):
        self.calls.append(("delete", key))
        return 1 if self.values.pop(key, None) is not None else 0

    def sadd(self, key, member):
        self.calls.append(("sadd", key, member))
        self.sets.setdefault(key, set()).add(member)
        return 1

    def srem(self, key, member):
        self.calls.append(("srem", key, member))
        self.sets.get(key, set()).discard(member)
        return 1

    def sismember(self, key, member):
        self.calls.append(("sismember", key, member))
        return member in self.sets.get(key, set())

    def smembers(self, key):
        self.calls.append(("smembers", key))
        return set(self.sets.get(key, set()))

    def ttl(self, key):
        self.calls.append(("ttl", key))
        return self.ttls.get(key, -2)

    def close(self):
        self.closed += 1


class AdapterAndSeedTests(unittest.TestCase):
    def test_postgres_adapter_sql_and_close(self):
        connections = []

        def factory(parts):
            self.assertEqual(parts["host"], "db")
            conn = FakeConnection()
            connections.append(conn)
            return conn

        db = PostgresTenantDb(
            ServiceConfig(pg_host="db", pg_password="local-only"),
            connect_factory=factory)
        self.assertTrue(db.configured)
        self.assertTrue(db.ping())
        self.assertEqual(db.legacy_count(), 3)
        self.assertEqual(db.table_names(), ["tenants_v1", "tenants_v3"])
        stored = db.get("T-200")
        self.assertEqual(stored["features"], ["sso"])
        self.assertEqual(stored["storage_gb"], 1.0)
        event = {
            "event_id": "event-1",
            "tenant_id": "t-200",
            "kind": "tenant_mirrored",
            "payload": target_record(),
            "applied": True,
            "attempts": 1,
        }
        audit = [{
            "tenant_id": "t-200",
            "action": "backfilled",
            "actor": "api",
            "detail": {"slug": "delta-co"},
            "at": NOW,
        }]
        self.assertEqual(
            db.upsert_many([target_record()], checkpoint_ids=["t-200"],
                           outbox_events=[event], audit_entries=audit), 1)
        self.assertEqual(db.checkpoint_ids(), ["t-200"])
        all_sql = "\n".join(
            sql for conn in connections for sql, _params in conn.calls)
        self.assertIn("set_config('app.tenant_id'", all_sql)
        self.assertIn("INSERT INTO tenants_v3", all_sql)
        self.assertIn("INSERT INTO dual_write_outbox", all_sql)
        self.assertIn("INSERT INTO migration_audit", all_sql)
        self.assertIn("INSERT INTO migration_checkpoints", all_sql)
        self.assertTrue(all(conn.closed for conn in connections))
        self.assertTrue(all(
            cursor.closed for conn in connections
            for cursor in conn.cursors))
        self.assertGreaterEqual(
            sum(conn.commits for conn in connections), 1)

    def test_redis_cache_live_branch_and_duplicate_guard(self):
        fake = FakeRedis()
        cache = TenantCache(
            ServiceConfig(redis_host="cache", cache_ttl_seconds=120),
            client_factory=lambda parts: fake)
        self.assertTrue(cache.configured)
        self.assertTrue(cache.ping())
        self.assertTrue(cache.put_tenant(target_record()))
        self.assertFalse(cache.put_tenant(target_record()))
        self.assertEqual(cache.get_tenant("t-200")["slug"], "delta-co")
        self.assertEqual(cache.ttl("t-200"), 120)
        self.assertEqual(cache.index_ids(), ["t-200"])
        self.assertEqual(cache.delete_tenant("t-200"), 1)
        self.assertEqual(cache.index_ids(), [])
        setex_calls = [call for call in fake.calls if call[0] == "setex"]
        self.assertEqual(len(setex_calls), 1)
        self.assertIn(("sadd", "tenants:index", "t-200"), fake.calls)
        self.assertIn(("setex", "tenant:t-200", 120), fake.calls)
        self.assertGreaterEqual(fake.closed, 5)

    def test_memory_cache_fallback(self):
        cache = TenantCache(ServiceConfig(cache_ttl_seconds=60))
        self.assertFalse(cache.configured)
        self.assertTrue(cache.ping())
        self.assertTrue(cache.put_tenant(target_record()))
        self.assertFalse(cache.put_tenant(target_record()))
        self.assertEqual(cache.write_count, 1)
        self.assertGreater(cache.ttl("t-200"), 0)
        self.assertEqual(cache.index_ids(), ["t-200"])
        self.assertEqual(cache.delete_tenant("t-200"), 1)
        self.assertIsNone(cache.get_tenant("t-200"))

    def test_seed_and_generated_fleet(self):
        seed = load_seed(FIXTURES_DIR / "seed.json")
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

    def test_single_sql_init_script_with_rls(self):
        scripts = sorted(DB_INIT_DIR.glob("*.sql"))
        self.assertEqual(len(scripts), 1)
        combined = scripts[0].read_text(encoding="utf-8")
        self.assertIn("ROW LEVEL SECURITY", combined)
        self.assertIn("tenants_v3", combined)
        self.assertIn("dual_write_outbox", combined)
        self.assertIn("migration_checkpoints", combined)
        self.assertIn("migration_audit", combined)


class HttpServerTests(unittest.TestCase):
    def test_threading_http_server_end_to_end(self):
        api = TenantApi(migration=facade)
        server = make_server("127.0.0.1", 0, api=api)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            base = "http://127.0.0.1:{}".format(port)
            with urllib.request.urlopen(base + "/health", timeout=3) as resp:
                health = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(health["status"], "ok")
            payload = json.dumps(
                {"records": [legacy_record()], "now": NOW}).encode("utf-8")
            request = urllib.request.Request(
                base + "/migrate", data=payload, method="POST",
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=3) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(result["summary"]["migrated"], 1)
            with urllib.request.urlopen(
                    base + "/tenants/t-200", timeout=3) as resp:
                tenant = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(tenant["slug"], "delta-co")
            try:
                urllib.request.urlopen(base + "/tenants/t-404", timeout=3)
                self.fail("missing tenant should return HTTP 404")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 404)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_script_serve_entrypoint_stays_up(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        env = dict(os.environ)
        for key in ("PGHOST", "REDIS_HOST", "REQUIRE_LIVE_INFRA"):
            env.pop(key, None)
        env["FIXTURES_DIR"] = str(FIXTURES_DIR)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.Popen(
            [sys.executable, "-B", "migrate.py", "serve",
             "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(APP_DIR), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            deadline = time.time() + 10
            health = None
            while time.time() < deadline:
                self.assertIsNone(
                    proc.poll(),
                    "serve entrypoint exited early with code {}".format(
                        proc.returncode))
                try:
                    with urllib.request.urlopen(
                            "http://127.0.0.1:{}/health".format(port),
                            timeout=2) as resp:
                        health = json.loads(resp.read().decode("utf-8"))
                    break
                except Exception:
                    time.sleep(0.2)
            self.assertIsNotNone(health, "serve entrypoint never answered")
            self.assertEqual(health["status"], "ok")
            self.assertIsNone(proc.poll(), "serve process must stay up")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            finally:
                if proc.stdout is not None:
                    proc.stdout.close()


class StackTests(unittest.TestCase):
    def test_run_service_stack_report(self):
        seed = load_seed(FIXTURES_DIR / "seed.json")
        report = facade.run_service_stack(
            records=seed, now=NOW, config=ServiceConfig(), persist=False)
        self.assertEqual(len(report["modules"]), 21)
        self.assertEqual(report["summary"]["total"], 3)
        self.assertEqual(report["health"]["status"], "ok")
        self.assertEqual(report["http_probe"]["status_code"], 200)
        self.assertEqual(report["cache_probe"]["loaded_id"], "stack-probe")
        self.assertEqual(report["cache_probe"]["removed"], 1)
        self.assertFalse(report["database_probe"]["configured"])
        self.assertEqual(report["catalog_status"], 200)
        self.assertGreaterEqual(report["audit_actions"].get("backfilled", 0), 1)


if __name__ == "__main__":
    unittest.main()
