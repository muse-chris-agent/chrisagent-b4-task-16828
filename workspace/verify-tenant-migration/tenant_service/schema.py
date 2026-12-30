"""Record layouts for schema v1, v2, and v3 plus DDL rendering.

The layout table is the single source for which fields each input version
must carry and which field feeds each canonical slot. The engine, the
validator, and the SQL migration scripts all read from here so a field
rename cannot silently split the fleet into two shapes.
"""

LAYOUTS = {
    1: {
        "required": ["tenant_id", "name", "plan", "region", "users",
                     "storage_mb", "addons", "status", "created_at",
                     "owner_email"],
        "id_key": "tenant_id",
        "slug_key": "name",
        "display_key": "name",
        "seats_key": "users",
        "storage_key": "storage_mb",
        "features_key": "addons",
    },
    2: {
        "required": ["tenant_id", "slug", "display_name", "plan", "region",
                     "seats_used", "storage_gb", "features", "status",
                     "created_at", "owner_email"],
        "id_key": "tenant_id",
        "slug_key": "slug",
        "display_key": "display_name",
        "seats_key": "seats_used",
        "storage_key": "storage_gb",
        "features_key": "features",
    },
    3: {
        "required": ["id", "slug", "display_name", "plan", "region",
                     "seats_used", "storage_gb", "features", "status",
                     "created_at", "owner_email"],
        "id_key": "id",
        "slug_key": "slug",
        "display_key": "display_name",
        "seats_key": "seats_used",
        "storage_key": "storage_gb",
        "features_key": "features",
    },
}

OUTPUT_KEYS = [
    "id", "slug", "display_name", "plan", "region", "schema_version",
    "seats_used", "seats_limit", "storage_gb", "storage_limit_gb",
    "features", "status", "created_at", "owner_email", "migration",
]

MIGRATION_KEYS = ["from_version", "steps", "checksum"]


def version_of(record):
    """Return 1, 2, or 3 for a record dict, else None."""
    if not isinstance(record, dict):
        return None
    if record.get("schema_version") == 3:
        return 3
    if record.get("schema") in (1, 2):
        return record["schema"]
    return None


def layout(version):
    return LAYOUTS[version]


def required_fields(version):
    return list(LAYOUTS[version]["required"])


def extract(record, version):
    lay = LAYOUTS[version]
    return {
        "id": record.get(lay["id_key"]),
        "slug_source": record.get(lay["slug_key"]),
        "display": record.get(lay["display_key"]),
        "seats": record.get(lay["seats_key"]),
        "storage_raw": record.get(lay["storage_key"]),
        "features_raw": record.get(lay["features_key"]),
    }


def record_id(record):
    if not isinstance(record, dict):
        return ""
    raw = record.get("tenant_id", record.get("id", ""))
    return raw.strip().lower() if isinstance(raw, str) else ""


def v3_table_ddl():
    return (
        "CREATE TABLE IF NOT EXISTS tenants_v3 (\n"
        "  id TEXT PRIMARY KEY,\n"
        "  slug TEXT NOT NULL UNIQUE,\n"
        "  display_name TEXT NOT NULL,\n"
        "  plan TEXT NOT NULL CHECK (plan IN ('free', 'pro', 'enterprise')),\n"
        "  region TEXT NOT NULL CHECK (region IN ('eu-west', 'us-east', 'ap-south')),\n"
        "  schema_version INTEGER NOT NULL DEFAULT 3,\n"
        "  seats_used INTEGER NOT NULL CHECK (seats_used >= 0),\n"
        "  seats_limit INTEGER NOT NULL,\n"
        "  storage_gb NUMERIC(12, 3) NOT NULL CHECK (storage_gb >= 0),\n"
        "  storage_limit_gb INTEGER NOT NULL,\n"
        "  features JSONB NOT NULL DEFAULT '[]'::jsonb,\n"
        "  status TEXT NOT NULL CHECK (status IN ('active', 'trial', 'suspended')),\n"
        "  created_at TIMESTAMPTZ NOT NULL,\n"
        "  owner_email TEXT NOT NULL,\n"
        "  migration JSONB NOT NULL DEFAULT '{}'::jsonb\n"
        ");"
    )


def rls_policy_ddl():
    return (
        "ALTER TABLE tenants_v3 ENABLE ROW LEVEL SECURITY;\n"
        "ALTER TABLE tenants_v3 FORCE ROW LEVEL SECURITY;\n"
        "DROP POLICY IF EXISTS tenant_isolation ON tenants_v3;\n"
        "CREATE POLICY tenant_isolation ON tenants_v3\n"
        "  USING (id = current_setting('app.tenant_id', true))\n"
        "  WITH CHECK (id = current_setting('app.tenant_id', true));"
    )
