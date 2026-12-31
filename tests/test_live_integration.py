"""Live Postgres, Redis, and HTTP integration checks.

These checks run when REQUIRE_LIVE_INFRA=1 or PGHOST is present, as
in docker compose run --rm verify. They connect directly with
pg8000, redis-py, and urllib, independent of the service adapters,
and prove that a migrated tenant lands in the real database, the
real cache, and the real HTTP API while a blocked tenant does not.
Offline runs skip this class.
"""

import hashlib
import json
import os
import unittest
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from decimal import Decimal

LIVE = os.environ.get("REQUIRE_LIVE_INFRA") == "1" or bool(
    os.environ.get("PGHOST"))
NOW = "2026-01-01T00:00:00Z"


@unittest.skipUnless(LIVE, "live infrastructure not configured")
class LiveIntegrationTests(unittest.TestCase):
    def setUp(self):
        import pg8000.dbapi
        import redis

        self.pg8000 = pg8000
        self.redis_module = redis
        self.api_base = os.environ.get(
            "API_BASE_URL", "http://api:8080").rstrip("/")
        self.pg_params = {
            "host": os.environ.get("PGHOST", "db"),
            "port": int(os.environ.get("PGPORT", "5432")),
            "database": os.environ.get("PGDATABASE", "tenants"),
            "user": os.environ.get("PGUSER", "tenant_app"),
            "password": os.environ.get("PGPASSWORD", ""),
        }
        self.redis_params = {
            "host": os.environ.get("REDIS_HOST", "cache"),
            "port": int(os.environ.get("REDIS_PORT", "6379")),
            "db": int(os.environ.get("REDIS_DB", "0")),
            "decode_responses": True,
            "socket_connect_timeout": 3,
            "socket_timeout": 3,
        }
        suffix = uuid.uuid4().hex[:12]
        self.suffix = suffix
        self.eligible_id = "live-" + suffix
        self.blocked_id = "live-blocked-" + suffix
        self.slug = "live-" + suffix
        self.records = [
            {
                "tenant_id": self.eligible_id.upper(),
                "name": "Live " + suffix,
                "plan": "business",
                "region": "US-EAST",
                "schema": 1,
                "users": 4,
                "storage_mb": 2048,
                "addons": ["audit", "api", "SSO"],
                "status": "active",
                "created_at": "2025-06-01T12:00:00+02:00",
                "owner_email": "Live@Example.Test",
            },
            {
                "tenant_id": self.blocked_id.upper(),
                "name": "Live " + suffix,
                "plan": "enterprise",
                "region": "eu-west",
                "schema": 1,
                "users": 400,
                "storage_mb": 1048576,
                "addons": ["analytics"],
                "status": "suspended",
                "created_at": "2024-01-02T03:04:05Z",
                "owner_email": "blocked@example.test",
            },
        ]

    @contextmanager
    def pg_cursor(self):
        conn = self.pg8000.dbapi.connect(**self.pg_params)
        cursor = conn.cursor()
        try:
            yield cursor
            conn.rollback()
        finally:
            cursor.close()
            conn.close()

    @contextmanager
    def redis_client(self):
        client = self.redis_module.Redis(**self.redis_params)
        try:
            yield client
        finally:
            client.close()

    def http_json(self, method, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.api_base + path, data=data, method=method,
            headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(
                    response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_live_postgres_redis_http_end_to_end(self):
        status, health = self.http_json("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["database"], "ok")
        self.assertEqual(health["cache"], "ok")

        probe_key = "live-probe:" + self.suffix
        with self.redis_client() as client:
            self.assertTrue(client.ping())
            before_info = client.info("stats")
            before_commands = int(before_info["total_commands_processed"])
            self.assertTrue(client.setex(probe_key, 60, "ready"))
            self.assertEqual(client.get(probe_key), "ready")
            self.assertGreater(client.ttl(probe_key), 0)
            self.assertEqual(client.sadd(probe_key + ":set", "member"), 1)
            self.assertEqual(client.delete(probe_key), 1)
            self.assertEqual(client.delete(probe_key + ":set"), 1)

        status, plan = self.http_json(
            "POST", "/plan", {"records": self.records, "now": NOW})
        self.assertEqual(status, 200)
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["summary"]["migrated"], 1)
        self.assertEqual(plan["summary"]["blocked"], 1)
        self.assertEqual(plan["summary"]["quarantined"], 0)

        status, result = self.http_json(
            "POST", "/migrate", {"records": self.records, "now": NOW})
        self.assertEqual(status, 200)
        self.assertEqual(result["summary"], {
            "total": 2,
            "migrated": 1,
            "blocked": 1,
            "quarantined": 0,
            "noop": 0,
            "skipped_checkpoint": 0,
        })
        self.assertEqual(len(result["migrated"]), 1)
        migrated = result["migrated"][0]
        self.assertEqual(migrated["id"], self.eligible_id)
        self.assertEqual(migrated["slug"], self.slug)
        self.assertEqual(migrated["plan"], "pro")
        self.assertEqual(migrated["region"], "us-east")
        self.assertEqual(migrated["storage_gb"], 2.0)
        self.assertEqual(migrated["features"],
                         ["api_access", "audit_log", "sso"])
        self.assertEqual(migrated["created_at"], "2025-06-01T10:00:00Z")
        self.assertEqual(result["blocked"], [{
            "id": self.blocked_id,
            "reason": "blocked_suspended",
        }])
        self.assertIn(self.eligible_id,
                      result["checkpoint"]["completed_ids"])
        self.assertNotIn(self.blocked_id,
                         result["checkpoint"]["completed_ids"])
        core = {key: value for key, value in migrated.items()
                if key != "migration"}
        expected_checksum = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":")).encode(
                "utf-8")).hexdigest()
        self.assertEqual(migrated["migration"]["checksum"],
                         expected_checksum)

        status, tenant = self.http_json(
            "GET", "/tenants/" + self.eligible_id)
        self.assertEqual(status, 200)
        self.assertEqual(tenant["slug"], self.slug)
        self.assertEqual(tenant["migration"]["checksum"],
                         expected_checksum)
        status, _missing = self.http_json(
            "GET", "/tenants/" + self.blocked_id)
        self.assertEqual(status, 404)

        status, rollback = self.http_json(
            "POST", "/rollback-plan", {"migrated": [migrated]})
        self.assertEqual(status, 200)
        self.assertEqual(rollback["plan"], [{
            "id": self.eligible_id,
            "steps": ["v3_to_v2", "v2_to_v1"],
            "target_version": 1,
        }])

        status, reconciled = self.http_json(
            "POST", "/reconcile", {"migrated": [migrated]})
        self.assertEqual(status, 200)
        self.assertIs(reconciled["clean"], True)
        self.assertEqual(reconciled["checksum_failures"], [])

        with self.pg_cursor() as cursor:
            cursor.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'")
            tables = {row[0] for row in cursor.fetchall()}
            self.assertTrue({
                "tenants_v1", "tenants_v2", "tenants_v3",
                "dual_write_outbox", "migration_checkpoints",
                "migration_audit",
            }.issubset(tables))
            cursor.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' "
                "AND table_name = 'tenants_v3'")
            columns = {row[0] for row in cursor.fetchall()}
            self.assertTrue({
                "id", "slug", "plan", "features", "migration",
                "storage_gb", "owner_email",
            }.issubset(columns))
            cursor.execute(
                "SELECT relrowsecurity, relforcerowsecurity "
                "FROM pg_class WHERE relname = 'tenants_v3'")
            rls = cursor.fetchone()
            self.assertEqual(tuple(rls), (True, True))
            cursor.execute(
                "SELECT policyname FROM pg_policies "
                "WHERE tablename = 'tenants_v3'")
            policies = {row[0] for row in cursor.fetchall()}
            self.assertIn("tenant_isolation", policies)
            cursor.execute(
                "SELECT rolsuper, rolbypassrls FROM pg_roles "
                "WHERE rolname = current_user")
            role_flags = cursor.fetchone()
            self.assertEqual(tuple(role_flags), (False, False))
            cursor.execute("SELECT COUNT(*) FROM tenants_v1")
            self.assertGreaterEqual(int(cursor.fetchone()[0]), 3)

            cursor.execute(
                "SELECT set_config('app.tenant_id', %s, true)",
                (self.eligible_id,))
            cursor.execute(
                "SELECT id, slug, plan, region, seats_used, "
                "storage_gb, features, status, owner_email, migration "
                "FROM tenants_v3 WHERE id = %s",
                (self.eligible_id,))
            row = cursor.fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], self.eligible_id)
            self.assertEqual(row[1], self.slug)
            self.assertEqual(row[2], "pro")
            self.assertEqual(row[3], "us-east")
            self.assertEqual(row[4], 4)
            self.assertEqual(float(Decimal(str(row[5]))), 2.0)
            features = row[6]
            if isinstance(features, str):
                features = json.loads(features)
            self.assertEqual(features, ["api_access", "audit_log", "sso"])
            self.assertEqual(row[7], "active")
            self.assertEqual(row[8], "live@example.test")
            migration = row[9]
            if isinstance(migration, str):
                migration = json.loads(migration)
            self.assertEqual(migration["checksum"], expected_checksum)
            self.assertEqual(migration["steps"],
                             ["v1_to_v2", "v2_to_v3"])

            cursor.execute(
                "SELECT set_config('app.tenant_id', %s, true)",
                (self.blocked_id,))
            cursor.execute(
                "SELECT id FROM tenants_v3 WHERE id = %s",
                (self.blocked_id,))
            self.assertIsNone(cursor.fetchone())

            cursor.execute(
                "SELECT set_config('app.tenant_id', %s, true)",
                (self.blocked_id,))
            cursor.execute(
                "SELECT id FROM tenants_v3 WHERE id = %s",
                (self.eligible_id,))
            self.assertIsNone(cursor.fetchone())

            cursor.execute(
                "SELECT COUNT(*) FROM dual_write_outbox "
                "WHERE tenant_id = %s AND applied = TRUE",
                (self.eligible_id,))
            self.assertGreaterEqual(int(cursor.fetchone()[0]), 1)
            cursor.execute(
                "SELECT COUNT(*) FROM migration_audit "
                "WHERE tenant_id = %s",
                (self.eligible_id,))
            self.assertGreaterEqual(int(cursor.fetchone()[0]), 1)
            cursor.execute(
                "SELECT completed_ids FROM migration_checkpoints "
                "WHERE checkpoint_id = 'api'")
            checkpoint_row = cursor.fetchone()
            self.assertIsNotNone(checkpoint_row)
            completed = checkpoint_row[0]
            if isinstance(completed, str):
                completed = json.loads(completed)
            self.assertIn(self.eligible_id, completed)

        with self.redis_client() as client:
            payload = client.get("tenant:" + self.eligible_id)
            self.assertIsNotNone(payload)
            cached = json.loads(payload)
            self.assertEqual(cached["id"], self.eligible_id)
            self.assertEqual(cached["slug"], self.slug)
            self.assertEqual(cached["migration"]["checksum"],
                             expected_checksum)
            ttl = client.ttl("tenant:" + self.eligible_id)
            self.assertGreater(ttl, 0)
            self.assertLessEqual(ttl, 3600)
            self.assertTrue(client.sismember(
                "tenants:index", self.eligible_id))
            self.assertIsNone(client.get("tenant:" + self.blocked_id))
            after_info = client.info("stats")
            after_commands = int(after_info["total_commands_processed"])
            self.assertGreater(after_commands, before_commands)



class OfflineReconcileTests(unittest.TestCase):
    """POST /migrate then POST /reconcile without live infra."""

    def test_migrate_then_reconcile_is_clean(self):
        import pathlib
        import sys
        root = pathlib.Path(__file__).resolve().parent.parent
        app_dir = pathlib.Path(os.environ.get(
            "APP_DIR", root / "workspace" / "verify-tenant-migration"))
        if str(app_dir) not in sys.path:
            sys.path.insert(0, str(app_dir))
        import migrate as facade
        from tenant_service.api_server import TenantApi
        api = TenantApi(migration=facade, persistence_enabled=False)
        records = [{
            "tenant_id": "T-100", "name": "Cafe\u0301 Labs",
            "plan": "business", "region": "US-EAST", "schema": 1,
            "users": 4, "storage_mb": 2048, "addons": ["sso"],
            "status": "active", "created_at": "2025-06-01T12:00:00+02:00",
            "owner_email": "Ops@Example.Test",
        }]
        status, result = api.handle(
            "POST", "/migrate", {"records": records, "now": NOW})
        self.assertEqual(status, 200)
        self.assertEqual(result["summary"]["migrated"], 1)
        status, reconciled = api.handle(
            "POST", "/reconcile", {"migrated": result["migrated"]})
        self.assertEqual(status, 200)
        self.assertIs(reconciled["clean"], True)
        self.assertEqual(reconciled["checksum_failures"], [])


if __name__ == "__main__":
    unittest.main()
