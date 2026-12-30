-- Tenant migration schema for PostgreSQL 16.
-- Synthetic fleet data only. This file is the single database init script.

CREATE TABLE IF NOT EXISTS tenants_v1 (
    tenant_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    plan TEXT NOT NULL,
    region TEXT NOT NULL,
    schema INTEGER NOT NULL DEFAULT 1,
    users INTEGER NOT NULL,
    storage_mb NUMERIC NOT NULL,
    addons JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    owner_email TEXT NOT NULL,
    trial_ends_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS tenants_v2 (
    tenant_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    display_name TEXT NOT NULL,
    plan TEXT NOT NULL,
    region TEXT NOT NULL,
    schema INTEGER NOT NULL DEFAULT 2,
    seats_used INTEGER NOT NULL,
    storage_gb NUMERIC(12, 3) NOT NULL,
    features JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    owner_email TEXT NOT NULL,
    trial_ends_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS tenants_v1_status_idx ON tenants_v1 (status);
CREATE INDEX IF NOT EXISTS tenants_v2_slug_idx ON tenants_v2 (slug);

CREATE TABLE IF NOT EXISTS tenants_v3 (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    plan TEXT NOT NULL CHECK (plan IN ('free', 'pro', 'enterprise')),
    region TEXT NOT NULL CHECK (region IN ('eu-west', 'us-east', 'ap-south')),
    schema_version INTEGER NOT NULL DEFAULT 3,
    seats_used INTEGER NOT NULL CHECK (seats_used >= 0),
    seats_limit INTEGER NOT NULL,
    storage_gb NUMERIC(12, 3) NOT NULL CHECK (storage_gb >= 0),
    storage_limit_gb INTEGER NOT NULL,
    features JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL CHECK (status IN ('active', 'trial', 'suspended')),
    created_at TIMESTAMPTZ NOT NULL,
    owner_email TEXT NOT NULL,
    migration JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS tenants_v3_plan_slug_idx
    ON tenants_v3 (plan, slug);
CREATE INDEX IF NOT EXISTS tenants_v3_region_idx ON tenants_v3 (region);

ALTER TABLE tenants_v3 ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants_v3 FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON tenants_v3;
CREATE POLICY tenant_isolation ON tenants_v3
    USING (id = current_setting('app.tenant_id', true))
    WITH CHECK (id = current_setting('app.tenant_id', true));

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

INSERT INTO tenants_v1
    (tenant_id, name, plan, region, schema, users, storage_mb, addons,
     status, created_at, owner_email)
VALUES
    ('T-100', 'Acme Corp', 'PRO', 'eu-west', 1, 12, 2048,
     '["SSO", " audit ", "sso"]'::jsonb, 'active',
     '2024-01-02T03:04:05Z', 'Ops@Example.Test'),
    ('T-102', 'Gamma Health', 'ent', 'ap-south', 1, 400, 1048576,
     '["custom-domain", "analytics"]'::jsonb, 'suspended',
     '2023-05-20T00:00:00Z', 'it@gamma.example.test')
ON CONFLICT (tenant_id) DO NOTHING;

INSERT INTO tenants_v1
    (tenant_id, name, plan, region, schema, users, storage_mb, addons,
     status, created_at, owner_email, trial_ends_at)
VALUES
    ('T-101', 'Beta Labs', 'starter', 'us-east', 1, 3, 512,
     '["api"]'::jsonb, 'trial', '2025-11-01T10:00:00+02:00',
     'team@beta.example.test', '2026-06-01T00:00:00Z')
ON CONFLICT (tenant_id) DO NOTHING;

-- Application role. It is deliberately not a superuser and cannot
-- bypass row level security, so the tenant_isolation policy binds
-- every application connection. The init superuser only provisions
-- schema and seed rows. The password is a local development value
-- for the isolated compose network.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenant_app') THEN
        CREATE ROLE tenant_app LOGIN PASSWORD 'tenant_local_dev'
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    ELSE
        ALTER ROLE tenant_app LOGIN PASSWORD 'tenant_local_dev'
            NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
END
$$;

GRANT CONNECT ON DATABASE tenants TO tenant_app;
GRANT USAGE ON SCHEMA public TO tenant_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public
    TO tenant_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tenant_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO tenant_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO tenant_app;
