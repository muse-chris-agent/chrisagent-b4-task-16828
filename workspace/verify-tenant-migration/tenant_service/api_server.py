"""Real HTTP API over the tenant migration service.

TenantApi holds the route logic so unit tests can call it directly.
make_server binds that logic to a ThreadingHTTPServer listening on a
TCP port. Migration behavior comes from an injected callback object,
normally the migrate facade module passed by the main entry point.
When no callback is injected, the facade is imported lazily at call
time, so the HTTP layer always runs the current public contract
implementation rather than a private copy of the rules.
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

from .audit_log import AuditLog
from .backfill_worker import BackfillWorker
from .cache_store import TenantCache
from .catalog import catalog_summary
from .config import ServiceConfig
from .dual_write_coordinator import DualWriteCoordinator
from .errors import IsolationError, MigrationError, StoreError
from .legacy_store import LegacyStore
from .models import Checkpoint
from .pg_adapter import PostgresTenantDb
from .reconciler import Reconciler
from .schema import record_id, schema_summary
from .tenant_context import tenant_scope
from .v2_store import TargetStore

DEFAULT_NOW = "2026-01-01T00:00:00Z"


class TenantApi:
    def __init__(self, config=None, legacy=None, target=None, audit=None,
                 migration=None, db=None, cache=None,
                 persistence_enabled=True):
        self.config = config or ServiceConfig()
        self.legacy = legacy or LegacyStore()
        self.target = target or TargetStore()
        self.audit = audit or AuditLog()
        self.migration = migration
        self.db = db or PostgresTenantDb(self.config)
        self.cache = cache or TenantCache(self.config)
        self.persistence_enabled = persistence_enabled
        self.dual_write = DualWriteCoordinator(
            self.legacy, self.target, audit=self.audit,
            enabled=self.config.dual_write_enabled)

    def _migration(self):
        if self.migration is not None:
            return self.migration
        import migrate as facade
        self.migration = facade
        return facade

    def handle(self, method, path, payload=None):
        payload = payload or {}
        if not isinstance(payload, dict):
            return 400, {"error": "invalid_json_object"}
        now = payload.get("now", DEFAULT_NOW)
        try:
            if method == "GET" and path == "/health":
                return self._health()
            if method == "GET" and path == "/catalog":
                return 200, {
                    "catalog": catalog_summary(),
                    "schema": schema_summary(),
                }
            if method == "POST" and path == "/plan":
                records = payload.get("records", [])
                if not isinstance(records, list):
                    return 422, {"error": "invalid_record"}
                return 200, self._migration().plan_migration(
                    records, now=now)
            if method == "POST" and path == "/migrate":
                return self._migrate(payload, now)
            if method == "POST" and path == "/rollback-plan":
                migrated = payload.get("migrated", [])
                if not isinstance(migrated, list):
                    return 422, {"error": "invalid_record"}
                return 200, {"plan": self._migration().rollback_plan(migrated)}
            if method == "GET" and path.startswith("/tenants/"):
                return self._get_tenant(unquote(path[len("/tenants/"):]))
            if method == "POST" and path == "/reconcile":
                migrated = payload.get("migrated", [])
                if not isinstance(migrated, list):
                    return 422, {"error": "invalid_record"}
                return 200, Reconciler(self.target).reconcile(migrated)
            return 404, {"error": "not_found", "path": path}
        except MigrationError as exc:
            return 422, {"error": exc.code}
        except IsolationError as exc:
            return 403, {"error": "tenant_isolation", "detail": str(exc)}
        except StoreError as exc:
            return 409, {"error": "store_conflict", "detail": str(exc)}

    def _infra_status(self):
        database = "not_configured"
        cache = "not_configured"
        healthy = True
        if self.db.configured:
            try:
                database = "ok" if self.db.ping() else "error"
            except Exception:
                database = "error"
            healthy = healthy and database == "ok"
        if self.cache.configured:
            try:
                cache = "ok" if self.cache.ping() else "error"
            except Exception:
                cache = "error"
            healthy = healthy and cache == "ok"
        return healthy, database, cache

    def _health(self):
        healthy, database, cache = self._infra_status()
        body = {
            "status": "ok" if healthy else "error",
            "database": database,
            "cache": cache,
            "config": self.config.describe(),
            "legacy_tenants": len(self.legacy),
            "target_tenants": len(self.target),
            "audit_entries": len(self.audit),
        }
        return (200 if healthy else 503), body

    def _migrate(self, payload, now):
        records = payload.get("records", [])
        if not isinstance(records, list):
            return 422, {"error": "invalid_record"}
        originals = {}
        for record in records:
            rid = record_id(record)
            if rid and rid not in originals:
                originals[rid] = record
            try:
                self.legacy.put(record)
            except StoreError:
                pass
        audit_start = len(self.audit)
        worker = BackfillWorker(
            self.legacy, self.target, self._migration(),
            audit=self.audit, batch_size=self.config.batch_size)
        checkpoint = Checkpoint.from_dict(payload.get("checkpoint"))
        result = worker.run_page(records, now, checkpoint, actor="api")
        events = []
        for record in result["migrated"]:
            event = self.dual_write.mirror_migrated(
                record, at=now,
                legacy_record=originals.get(record["id"]), actor="api")
            events.append(event)
        self.dual_write.replay_pending(at=now, actor="api")
        self.audit.record(
            "", "api_migrate", now,
            {"migrated": result["summary"]["migrated"],
             "blocked": result["summary"]["blocked"],
             "quarantined": result["summary"]["quarantined"]},
            actor="api")
        if self.persistence_enabled:
            try:
                if self.db.configured:
                    self.db.upsert_many(
                        result["migrated"],
                        checkpoint_ids=result["checkpoint"]["completed_ids"],
                        outbox_events=events,
                        audit_entries=self.audit.since(audit_start))
                for record in result["migrated"]:
                    self.cache.put_tenant(record)
            except Exception as exc:
                return 503, {
                    "error": "persistence_failed",
                    "detail": str(exc),
                    "summary": result["summary"],
                }
        return 200, result

    def _get_tenant(self, tenant_id):
        rid = tenant_id.strip().lower()
        with tenant_scope(rid, actor="api"):
            record = self.target.get(rid)
        if record is not None:
            return 200, record
        if self.persistence_enabled:
            try:
                cached = self.cache.get_tenant(rid)
            except Exception:
                cached = None
            if cached is not None:
                with tenant_scope(rid, actor="api"):
                    self.target.put(cached)
                return 200, cached
            try:
                stored = self.db.get(rid) if self.db.configured else None
            except Exception:
                stored = None
            if stored is not None:
                with tenant_scope(rid, actor="api"):
                    self.target.put(stored)
                self.cache.put_tenant(stored)
                return 200, stored
        return 404, {"error": "tenant_not_found", "id": rid}


def make_handler(api):
    class TenantRequestHandler(BaseHTTPRequestHandler):
        server_version = "TenantMigration/3.0"

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def _dispatch(self, method):
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            payload = {}
            if raw:
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    self._send(400, {"error": "invalid_json"})
                    return
            status, body = api.handle(method, parsed.path, payload)
            self._send(status, body)

        def _send(self, status, body):
            data = json.dumps(body, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format, *args):
            return

    return TenantRequestHandler


def make_server(host, port, api=None, config=None, migration=None):
    config = config or ServiceConfig()
    api = api or TenantApi(config=config, migration=migration)
    server = ThreadingHTTPServer((host, int(port)), make_handler(api))
    server.daemon_threads = True
    server.tenant_api = api
    return server


def serve(host, port, api=None, config=None, migration=None):
    server = make_server(host, port, api=api, config=config,
                         migration=migration)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
