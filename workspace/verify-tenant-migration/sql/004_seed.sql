-- Synthetic seed tenants matching seed.json. Example domain addresses only.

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
