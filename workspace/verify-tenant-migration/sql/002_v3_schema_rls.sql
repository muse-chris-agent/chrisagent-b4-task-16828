-- Target schema v3 table with tenant isolation by row level security.
-- The application sets app.tenant_id per transaction, mirroring
-- tenant_service.tenant_context in the Python service.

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
