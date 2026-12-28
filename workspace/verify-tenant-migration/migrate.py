"""Naive first draft of the tenant migration. Known to be incomplete."""

import hashlib


def normalize_slug(raw):
    return str(raw).strip().lower().replace(" ", "-")


def migrate_tenant(record, now="2026-01-01T00:00:00Z"):
    plan = str(record.get("plan", "free")).lower()
    out = {
        "id": str(record.get("tenant_id", record.get("id", ""))).lower(),
        "slug": normalize_slug(record.get("name", record.get("slug", ""))),
        "display_name": str(record.get("name", record.get("display_name", ""))).strip(),
        "plan": plan,
        "region": str(record.get("region", "")).lower(),
        "schema_version": 3,
        "seats_used": record.get("users", record.get("seats_used", 0)),
        "seats_limit": 50,
        "storage_gb": round(record.get("storage_mb", 0) / 1000, 3),
        "storage_limit_gb": 500,
        "features": list(record.get("addons", record.get("features", []))),
        "status": str(record.get("status", "active")).lower(),
        "created_at": record.get("created_at", ""),
        "owner_email": str(record.get("owner_email", "")).lower(),
    }
    out["migration"] = {
        "from_version": record.get("schema", 3),
        "steps": ["v1_to_v2", "v2_to_v3"],
        "checksum": hashlib.sha256(repr(out).encode()).hexdigest(),
    }
    return out


def migrate_batch(records, now="2026-01-01T00:00:00Z", checkpoint=None):
    migrated = [migrate_tenant(r, now=now) for r in records]
    return {
        "migrated": migrated,
        "blocked": [],
        "quarantined": [],
        "summary": {
            "total": len(records),
            "migrated": len(migrated),
            "blocked": 0,
            "quarantined": 0,
            "noop": 0,
            "skipped_checkpoint": 0,
        },
        "checkpoint": {"completed_ids": sorted(r["id"] for r in migrated)},
    }


def rollback_plan(migrated):
    return [
        {"id": r["id"], "steps": ["v3_to_v2"], "target_version": 2}
        for r in migrated
    ]


def plan_migration(records, now="2026-01-01T00:00:00Z"):
    result = migrate_batch(records, now=now)
    result["dry_run"] = True
    return result
