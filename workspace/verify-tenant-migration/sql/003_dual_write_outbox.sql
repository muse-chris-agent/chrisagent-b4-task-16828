-- Dual write outbox and migration checkpoint tables for the cutover window.
-- Event ids are deterministic hashes, so replaying the outbox is idempotent.

CREATE TABLE IF NOT EXISTS dual_write_outbox (
    event_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload JSONB NOT NULL,
    applied BOOLEAN NOT NULL DEFAULT FALSE,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS dual_write_outbox_pending_idx
    ON dual_write_outbox (applied, tenant_id);

CREATE TABLE IF NOT EXISTS migration_checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    completed_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS migration_audit (
    seq BIGSERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS migration_audit_tenant_idx
    ON migration_audit (tenant_id, seq);
