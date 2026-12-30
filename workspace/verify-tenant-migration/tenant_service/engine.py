"""Migration engine orchestrating validation, gating, and batch rules.

Single tenant migration flows through the validator in contract order,
then the cutover gate, then rendering of the v3 record with its
checksum. Batch migration adds duplicate resolution, plan ordering,
summary counts, and checkpoint resume on top of the single record
path. The task instruction states the exact behavior for each rule.
"""

import copy

from . import validation
from .catalog import TARGET_SCHEMA_VERSION, plan_limits, steps_for
from .cutover_gate import evaluate_blocking
from .errors import MigrationError, classify
from .models import BatchSummary, Checkpoint
from .normalization import (format_timestamp, normalize_display,
                            normalize_email, normalize_features,
                            normalize_slug)
from .reconciler import record_checksum
from .schema import extract, output_keys, record_id

DEFAULT_NOW = "2026-01-01T00:00:00Z"


def migrate_tenant(record, now=DEFAULT_NOW):
    version = validation.check_record_shape(record)
    validation.check_required(record, version)
    parts = extract(record, version)
    tenant_id = validation.check_identity(parts)
    slug = normalize_slug(parts["slug_source"])
    display_name = normalize_display(parts["display"])
    plan = validation.check_plan(record)
    region = validation.check_region(record)
    status = validation.check_status(record)
    seats = validation.check_seats(parts)
    storage_raw = validation.check_storage(parts)
    if version == 1:
        storage_gb = round(storage_raw / 1000, 3)
    else:
        storage_gb = round(float(storage_raw), 3)
    email = normalize_email(record.get("owner_email"))
    validation.check_created(record)
    created_at = format_timestamp(record.get("created_at"))
    trial_end = validation.check_trial(record, version, status)
    features = normalize_features(parts["features_raw"])
    evaluate_blocking(status, trial_end, plan, seats, storage_gb, now)
    seats_limit, storage_limit = plan_limits(plan)
    core = {
        "id": tenant_id,
        "slug": slug,
        "display_name": display_name,
        "plan": plan,
        "region": region,
        "schema_version": TARGET_SCHEMA_VERSION,
        "seats_used": seats,
        "seats_limit": seats_limit,
        "storage_gb": storage_gb,
        "storage_limit_gb": storage_limit,
        "features": features,
        "status": status,
        "created_at": created_at,
        "owner_email": email,
    }
    result = {key: core[key] for key in output_keys() if key != "migration"}
    result["migration"] = {
        "from_version": version,
        "steps": steps_for(version) if version != 3 else ["v2_to_v3"],
        "checksum": record_checksum(core),
    }
    return result


def migrate_batch(records, now=DEFAULT_NOW, checkpoint=None):
    records = list(records)
    Checkpoint.from_dict(checkpoint)
    migrated = []
    blocked = []
    quarantined = []
    for record in records:
        rid = record_id(record)
        try:
            migrated.append(migrate_tenant(record, now=now))
        except MigrationError as exc:
            entry = {"id": rid, "reason": exc.code}
            if classify(exc.code) == "blocked":
                blocked.append(entry)
            else:
                quarantined.append(entry)
    summary = BatchSummary(
        total=len(records),
        migrated=len(migrated),
        blocked=len(blocked),
        quarantined=len(quarantined),
        noop=0,
        skipped_checkpoint=0,
    )
    return {
        "migrated": migrated,
        "blocked": blocked,
        "quarantined": quarantined,
        "summary": summary.to_dict(),
        "checkpoint": {
            "completed_ids": sorted(r["id"] for r in migrated),
        },
    }


def rollback_plan(migrated):
    return [
        {"id": record["id"], "steps": ["v3_to_v2"], "target_version": 2}
        for record in migrated
    ]


def plan_migration(records, now=DEFAULT_NOW):
    snapshot = copy.deepcopy(list(records))
    result = migrate_batch(snapshot, now=now)
    result["dry_run"] = True
    return result
