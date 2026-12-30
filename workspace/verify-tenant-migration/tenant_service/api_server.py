"""HTTP shaped API layer over the migration service.

The handler is a plain WSGI callable, so it runs under any WSGI server in
the compose stack and directly in unit tests without opening a port.
Routes cover health, dry run planning, batch migration into the target
store, single tenant reads under tenant context, and rollback planning.
Every route takes its ``now`` from the payload or the app default, never
from a clock read, so responses stay deterministic in tests.
"""

import json

from . import engine
from .audit_log import AuditLog
from .backfill_worker import BackfillWorker
from .config import ServiceConfig
from .errors import IsolationError, MigrationError
from .legacy_store import LegacyStore
from .reconciler import Reconciler
from .tenant_context import tenant_scope
from .v2_store import TargetStore


class TenantApi:
    def __init__(self, config=None, legacy=None, target=None, audit=None):
        self.config = config or ServiceConfig()
        self.legacy = legacy or LegacyStore()
        self.target = target or TargetStore()
        self.audit = audit or AuditLog()

    def handle(self, method, path, payload=None):
        payload = payload or {}
        now = payload.get("now", engine.DEFAULT_NOW)
        try:
            if method == "GET" and path == "/health":
                return 200, {"status": "ok", "config": self.config.describe(),
                             "legacy_tenants": len(self.legacy),
                             "target_tenants": len(self.target)}
            if method == "POST" and path == "/plan":
                return 200, engine.plan_migration(
                    payload.get("records", []), now=now)
            if method == "POST" and path == "/migrate":
                return 200, self._migrate(payload, now)
            if method == "POST" and path == "/rollback-plan":
                return 200, {"plan": engine.rollback_plan(
                    payload.get("migrated", []))}
            if method == "GET" and path.startswith("/tenants/"):
                return self._get_tenant(path[len("/tenants/"):])
            if method == "POST" and path == "/reconcile":
                report = Reconciler(self.target).reconcile(
                    payload.get("migrated", []))
                return 200, report
            return 404, {"error": "not_found", "path": path}
        except MigrationError as exc:
            return 422, {"error": exc.code}
        except IsolationError as exc:
            return 403, {"error": "tenant_isolation", "detail": str(exc)}

    def _migrate(self, payload, now):
        records = payload.get("records", [])
        for record in records:
            try:
                self.legacy.put(record)
            except Exception:
                pass
        worker = BackfillWorker(self.legacy, self.target, engine,
                                audit=self.audit,
                                batch_size=self.config.batch_size)
        from .models import Checkpoint
        checkpoint = Checkpoint.from_dict(payload.get("checkpoint"))
        result = worker.run_page(records, now, checkpoint, actor="api")
        self.audit.record("", "api_migrate", now,
                          {"migrated": result["summary"]["migrated"]},
                          actor="api")
        return result

    def _get_tenant(self, tenant_id):
        rid = tenant_id.strip().lower()
        with tenant_scope(rid, actor="api"):
            record = self.target.get(rid)
        if record is None:
            return 404, {"error": "tenant_not_found", "id": rid}
        return 200, record

    def wsgi(self, environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET")
        path = environ.get("PATH_INFO", "/")
        length = int(environ.get("CONTENT_LENGTH") or 0)
        raw = environ["wsgi.input"].read(length) if length else b""
        payload = json.loads(raw.decode("utf-8")) if raw else {}
        status, body = self.handle(method, path, payload)
        data = json.dumps(body, sort_keys=True).encode("utf-8")
        start_response("{} {}".format(status, "OK" if status < 400 else "Error"),
                       [("Content-Type", "application/json"),
                        ("Content-Length", str(len(data)))])
        return [data]


def make_app(config=None):
    return TenantApi(config=config).wsgi
