"""Record layouts for schema v1, v2, and v3.

The layout table is the single source for which fields each input version
must carry and which field feeds each canonical slot. The engine, the
validator, and the database adapter read from here so a field rename
cannot silently split the fleet into two shapes.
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

CORE_KEYS = [key for key in OUTPUT_KEYS if key != "migration"]

MIGRATION_KEYS = ["from_version", "steps", "checksum"]

TABLE_COLUMNS = list(OUTPUT_KEYS)

JSON_COLUMNS = frozenset({"features", "migration"})


def version_of(record):
    """Return 1, 2, or 3 for a record dict, else None."""
    if not isinstance(record, dict):
        return None
    schema_version = record.get("schema_version")
    if schema_version == 3 and not isinstance(schema_version, bool):
        return 3
    schema = record.get("schema")
    if schema in (1, 2) and not isinstance(schema, bool):
        return schema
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


def output_keys():
    return list(OUTPUT_KEYS)


def core_keys():
    return list(CORE_KEYS)


def migration_keys():
    return list(MIGRATION_KEYS)


def table_columns():
    return list(TABLE_COLUMNS)


def schema_summary():
    return {
        "versions": {
            str(version): {
                "required": required_fields(version),
                "id_key": LAYOUTS[version]["id_key"],
                "slug_key": LAYOUTS[version]["slug_key"],
                "features_key": LAYOUTS[version]["features_key"],
            }
            for version in sorted(LAYOUTS)
        },
        "output_keys": output_keys(),
        "migration_keys": migration_keys(),
        "table_columns": table_columns(),
    }
