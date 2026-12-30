-- Legacy fleet tables, schema v1 and v2 shapes as they exist before cutover.
-- Synthetic data only. Applied by the Postgres init scripts in compose.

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
