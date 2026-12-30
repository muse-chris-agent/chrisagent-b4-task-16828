"""Postgres persistence for migrated tenant records.

The adapter uses the pg8000 DB-API driver whenever PGHOST or a tenant
database URL is configured. Each operation opens a real TCP
connection, runs inside a transaction, binds the row level security
tenant setting for tenant rows, and closes the cursor and connection
in finally blocks. When no database is configured the adapter reports
that state and the service layer keeps records in its in-memory target
store for offline contract checks.
"""

import json
from contextlib import contextmanager
from decimal import Decimal

import pg8000.dbapi

from .config import ServiceConfig
from .errors import PersistenceError
from .schema import JSON_COLUMNS, table_columns
from .tenant_context import TenantContext


class PostgresTenantDb:
    """Persist v3 tenants, outbox events, audit rows, and checkpoints."""

    def __init__(self, config=None, connect_factory=None):
        self.config = config or ServiceConfig()
        self._connect_factory = connect_factory

    @property
    def configured(self):
        return self.config.postgres_parts() is not None

    def describe(self):
        parts = self.config.postgres_parts()
        if parts is None:
            return {"configured": False, "driver": "pg8000"}
        return {
            "configured": True,
            "driver": "pg8000",
            "host": parts["host"],
            "port": parts["port"],
            "database": parts["database"],
            "user": parts["user"],
        }

    def _connect(self):
        parts = self.config.postgres_parts()
        if parts is None:
            raise PersistenceError("postgres is not configured")
        if self._connect_factory is not None:
            return self._connect_factory(parts)
        return pg8000.dbapi.connect(
            user=parts["user"],
            host=parts["host"],
            database=parts["database"],
            port=parts["port"],
            password=parts["password"],
        )

    @contextmanager
    def connection(self):
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _cursor(self, conn):
        cursor = conn.cursor()
        try:
            yield cursor
        finally:
            cursor.close()

    def _call(self, operation, func):
        try:
            return func()
        except PersistenceError:
            raise
        except Exception as exc:
            raise PersistenceError(
                "postgres {} failed: {}".format(operation, exc))

    def _read_one(self, operation, sql, params=(), tenant_id=None):
        def run():
            with self.connection() as conn:
                with self._cursor(conn) as cursor:
                    if tenant_id is not None:
                        set_sql, set_params = TenantContext(
                            tenant_id, actor="pg-adapter").set_config_sql()
                        cursor.execute(set_sql, set_params)
                    cursor.execute(sql, params)
                    row = cursor.fetchone()
                    description = cursor.description or []
                conn.rollback()
            return row, description
        return self._call(operation, run)

    def ping(self):
        if not self.configured:
            return False
        row, _description = self._read_one("ping", "SELECT 1")
        return bool(row and int(row[0]) == 1)

    def legacy_count(self):
        if not self.configured:
            return 0
        row, _description = self._read_one(
            "legacy count", "SELECT COUNT(*) FROM tenants_v1")
        return int(row[0]) if row else 0

    def table_names(self):
        if not self.configured:
            return []

        def run():
            with self.connection() as conn:
                with self._cursor(conn) as cursor:
                    cursor.execute(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' ORDER BY table_name")
                    rows = cursor.fetchall()
                conn.rollback()
            return [row[0] for row in rows]
        return self._call("table list", run)

    def get(self, tenant_id):
        if not self.configured:
            return None
        rid = str(tenant_id).strip().lower()
        columns = table_columns()
        sql = "SELECT {} FROM tenants_v3 WHERE id = %s".format(
            ", ".join(columns))
        row, description = self._read_one(
            "get", sql, (rid,), tenant_id=rid)
        if row is None:
            return None
        names = [item[0] for item in description] or columns
        record = {}
        for name, value in zip(names, row):
            if isinstance(value, Decimal):
                value = float(value)
            if name in JSON_COLUMNS and isinstance(value, str):
                value = json.loads(value)
            record[name] = value
        return record

    def checkpoint_ids(self, checkpoint_id="api"):
        if not self.configured:
            return []
        row, _description = self._read_one(
            "checkpoint read",
            "SELECT completed_ids FROM migration_checkpoints "
            "WHERE checkpoint_id = %s",
            (checkpoint_id,))
        if not row:
            return []
        value = row[0]
        if isinstance(value, str):
            value = json.loads(value)
        return sorted(str(item).strip().lower() for item in value)

    def upsert(self, record, checkpoint_ids=None, outbox_events=None,
               audit_entries=None):
        return self.upsert_many(
            [record], checkpoint_ids=checkpoint_ids,
            outbox_events=outbox_events, audit_entries=audit_entries)

    def _tenant_sql(self, columns):
        placeholders = [
            "%s::jsonb" if column in JSON_COLUMNS else "%s"
            for column in columns
        ]
        updates = ", ".join(
            "{0} = EXCLUDED.{0}".format(column)
            for column in columns if column != "id")
        return (
            "INSERT INTO tenants_v3 ({}) VALUES ({}) "
            "ON CONFLICT (id) DO UPDATE SET {}".format(
                ", ".join(columns), ", ".join(placeholders), updates))

    def _write_tenants(self, cursor, records, columns):
        tenant_sql = self._tenant_sql(columns)
        for record in records:
            rid = str(record["id"]).strip().lower()
            set_sql, set_params = TenantContext(
                rid, actor="pg-adapter").set_config_sql()
            cursor.execute(set_sql, set_params)
            values = []
            for column in columns:
                value = record[column]
                if column in JSON_COLUMNS:
                    value = json.dumps(value, sort_keys=True)
                values.append(value)
            cursor.execute(tenant_sql, tuple(values))

    def _write_outbox(self, cursor, outbox_events):
        for event in outbox_events or []:
            data = event.to_dict() if hasattr(event, "to_dict") else event
            cursor.execute(
                "INSERT INTO dual_write_outbox "
                "(event_id, tenant_id, kind, payload, applied, attempts) "
                "VALUES (%s, %s, %s, %s::jsonb, %s, %s) "
                "ON CONFLICT (event_id) DO UPDATE SET "
                "payload = EXCLUDED.payload, "
                "applied = EXCLUDED.applied, "
                "attempts = EXCLUDED.attempts",
                (data["event_id"], data["tenant_id"], data["kind"],
                 json.dumps(data["payload"], sort_keys=True),
                 bool(data.get("applied", False)),
                 int(data.get("attempts", 0))))

    def _write_audit(self, cursor, audit_entries):
        for entry in audit_entries or []:
            cursor.execute(
                "INSERT INTO migration_audit "
                "(tenant_id, action, actor, detail, at) "
                "VALUES (%s, %s, %s, %s::jsonb, %s)",
                (entry.get("tenant_id", ""),
                 entry.get("action", ""),
                 entry.get("actor", "system"),
                 json.dumps(entry.get("detail", {}), sort_keys=True),
                 entry.get("at")))

    def _write_checkpoint(self, cursor, checkpoint_id, checkpoint_ids):
        cursor.execute(
            "SELECT completed_ids FROM migration_checkpoints "
            "WHERE checkpoint_id = %s FOR UPDATE",
            (checkpoint_id,))
        row = cursor.fetchone()
        existing = []
        if row:
            existing = row[0]
            if isinstance(existing, str):
                existing = json.loads(existing)
        merged = sorted(
            {str(item).strip().lower()
             for item in list(existing) + list(checkpoint_ids)
             if str(item).strip()})
        cursor.execute(
            "INSERT INTO migration_checkpoints "
            "(checkpoint_id, completed_ids, updated_at) "
            "VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (checkpoint_id) DO UPDATE SET "
            "completed_ids = EXCLUDED.completed_ids, updated_at = now()",
            (checkpoint_id, json.dumps(merged, sort_keys=True)))

    def upsert_many(self, records, checkpoint_ids=None, outbox_events=None,
                    audit_entries=None, checkpoint_id="api"):
        if not self.configured:
            return 0
        records = list(records or [])
        columns = table_columns()

        def run():
            with self.connection() as conn:
                try:
                    with self._cursor(conn) as cursor:
                        self._write_tenants(cursor, records, columns)
                        self._write_outbox(cursor, outbox_events)
                        self._write_audit(cursor, audit_entries)
                        if checkpoint_ids is not None:
                            self._write_checkpoint(
                                cursor, checkpoint_id, checkpoint_ids)
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
            return len(records)
        return self._call("persistence", run)

    def close(self):
        """No persistent connection is held between operations."""
        return None
