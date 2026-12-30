"""Tenant isolation context and row level security helpers.

Every store operation runs inside a TenantContext. The context carries the
tenant id that the database session variable ``app.tenant_id`` is set to,
and the stores refuse to touch a row whose id does not match. That mirrors
the Postgres row level security policy in the SQL migration scripts, so
the in-memory stores, the SQLite adapter, and Postgres enforce the same
isolation rule.
"""

import contextvars
from contextlib import contextmanager

from .errors import IsolationError

_current = contextvars.ContextVar("tenant_context", default=None)


class TenantContext:
    def __init__(self, tenant_id, actor="system"):
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise IsolationError("tenant context needs a tenant id")
        self.tenant_id = tenant_id.strip().lower()
        self.actor = actor

    def check_row(self, row_id):
        if str(row_id).strip().lower() != self.tenant_id:
            raise IsolationError(
                "row {} is outside tenant context {}".format(
                    row_id, self.tenant_id))

    def session_sql(self):
        escaped = self.tenant_id.replace("'", "''")
        return "SET LOCAL app.tenant_id = '{}'".format(escaped)

    def __repr__(self):
        return "TenantContext({!r}, actor={!r})".format(
            self.tenant_id, self.actor)


def current_context():
    return _current.get()


def require_context():
    ctx = _current.get()
    if ctx is None:
        raise IsolationError("no tenant context is active")
    return ctx


@contextmanager
def tenant_scope(tenant_id, actor="system"):
    ctx = TenantContext(tenant_id, actor=actor)
    token = _current.set(ctx)
    try:
        yield ctx
    finally:
        _current.reset(token)


@contextmanager
def system_scope(actor="migration-worker"):
    """Scope for fleet jobs that iterate tenants one context at a time."""
    token = _current.set(None)
    try:
        yield actor
    finally:
        _current.reset(token)


def rls_policy_sql(table="tenants_v3"):
    return [
        "ALTER TABLE {} ENABLE ROW LEVEL SECURITY".format(table),
        "ALTER TABLE {} FORCE ROW LEVEL SECURITY".format(table),
        "DROP POLICY IF EXISTS tenant_isolation ON {}".format(table),
        ("CREATE POLICY tenant_isolation ON {} "
         "USING (id = current_setting('app.tenant_id', true)) "
         "WITH CHECK (id = current_setting('app.tenant_id', true))"
         ).format(table),
    ]
