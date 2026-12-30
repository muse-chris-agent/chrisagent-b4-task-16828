"""Public facade and service entry point for tenant migration.

The contract functions delegate to the tenant_service engine. The
service entry point builds the full stack around that contract:
legacy and target stores, dual write, backfill, audit, Postgres
persistence through pg8000, Redis caching, and a ThreadingHTTPServer
API whose migration callback is this facade module. Acceptance
behaviors are proven by the verifier: a migrated record carries a
sha256 checksum over its core, blocked and quarantined rows split by
reason code, duplicates resolve in id order, checkpoint resume skips
finished tenants, and live runs persist and cache migrated tenants.
"""

import hashlib
import io
import json
import pathlib
import sys
import threading
import urllib.error
import urllib.request

_HERE = str(pathlib.Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from tenant_service import api_server
from tenant_service import audit_log
from tenant_service import backfill_worker
from tenant_service import cache_store
from tenant_service import catalog
from tenant_service import cli
from tenant_service import config as config_module
from tenant_service import cutover_gate
from tenant_service import dual_write_coordinator
from tenant_service import engine
from tenant_service import errors
from tenant_service import legacy_store
from tenant_service import models
from tenant_service import normalization
from tenant_service import pg_adapter
from tenant_service import reconciler
from tenant_service import schema
from tenant_service import seed_data
from tenant_service import tenant_context
from tenant_service import v2_store
from tenant_service import validation

DEFAULT_NOW = engine.DEFAULT_NOW

SERVICE_MODULES = [
    "api_server",
    "audit_log",
    "backfill_worker",
    "cache_store",
    "catalog",
    "cli",
    "config",
    "cutover_gate",
    "dual_write_coordinator",
    "engine",
    "errors",
    "legacy_store",
    "models",
    "normalization",
    "pg_adapter",
    "reconciler",
    "schema",
    "seed_data",
    "tenant_context",
    "v2_store",
    "validation",
]


def normalize_slug(raw):
    return normalization.normalize_slug(raw)


def migrate_tenant(record, now=DEFAULT_NOW):
    return engine.migrate_tenant(record, now=now)


def migrate_batch(records, now=DEFAULT_NOW, checkpoint=None):
    return engine.migrate_batch(records, now=now, checkpoint=checkpoint)


def rollback_plan(migrated):
    return engine.rollback_plan(migrated)


def plan_migration(records, now=DEFAULT_NOW):
    return engine.plan_migration(records, now=now)


def record_fingerprint(record):
    """Stable fingerprint of a record core for operator comparisons."""
    core = {key: value for key, value in record.items()
            if key != "migration"}
    canonical = json.dumps(core, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _probe_record():
    return {
        "tenant_id": "stack-probe",
        "name": "Stack Probe",
        "plan": "pro",
        "region": "eu-west",
        "schema": 1,
        "users": 2,
        "storage_mb": 1024,
        "addons": ["sso"],
        "status": "active",
        "created_at": "2024-01-02T03:04:05Z",
        "owner_email": "probe@example.test",
    }


def _readiness(api, records, now):
    sample = _probe_record()
    version = validation.check_record_shape(sample)
    validation.check_required(sample, version)
    parts = schema.extract(sample, version)
    tenant_id = validation.check_identity(parts)
    plan = validation.check_plan(sample)
    region = validation.check_region(sample)
    status = validation.check_status(sample)
    seats = validation.check_seats(parts)
    storage = validation.check_storage(parts)
    validation.check_created(sample)
    trial_end = validation.check_trial(sample, version, status)
    gate = cutover_gate.CutoverGate(cutover_open=True)
    gate.require_open()
    gate_report = gate.describe(status, plan, seats, storage / 1024)
    checkpoint = models.Checkpoint.from_dict(
        {"completed_ids": [tenant_id]})
    summary = models.BatchSummary(total=1, migrated=1)
    row = models.TenantRow(
        tenant_id=tenant_id,
        slug=normalization.normalize_slug(sample["name"]),
        display_name=normalization.normalize_display(sample["name"]),
        plan=plan,
        region=region,
        schema_version=catalog.TARGET_SCHEMA_VERSION,
        seats_used=seats,
        seats_limit=catalog.plan_limits(plan)[0],
        storage_gb=storage / catalog.STORAGE_DIVISOR,
        storage_limit_gb=catalog.plan_limits(plan)[1],
        features=normalization.normalize_features(sample["addons"]),
        status=status,
        created_at=normalization.format_timestamp(sample["created_at"]),
        owner_email=normalization.normalize_email(sample["owner_email"]),
    )
    event = models.OutboxEvent(
        event_id="stack-probe-event",
        tenant_id=tenant_id,
        kind="tenant_mirrored",
        payload=row.core_dict(),
    )
    with tenant_context.system_scope(actor="readiness"):
        system_actor = "readiness"
    with tenant_context.tenant_scope(tenant_id, actor="readiness") as ctx:
        required = tenant_context.require_context()
        set_sql, set_params = ctx.set_config_sql()
    worker = backfill_worker.BackfillWorker(
        api.legacy, api.target, sys.modules[__name__], audit=api.audit,
        batch_size=api.config.batch_size)
    plan_result = plan_migration(records, now=now) if records else None
    return {
        "modules": list(SERVICE_MODULES),
        "catalog": catalog.catalog_summary(),
        "schema": schema.schema_summary(),
        "reasons": errors.reason_summary(),
        "validation": validation.validation_summary(),
        "sample": {
            "id": tenant_id,
            "slug": row.slug,
            "label": normalization.operator_label("  Stack   Probe  "),
            "plan": normalization.normalize_plan(sample["plan"]),
            "region": normalization.normalize_region(sample["region"]),
            "status": normalization.normalize_status(sample["status"]),
            "rank": catalog.plan_rank(plan),
            "steps": catalog.steps_for(version),
            "inverse_steps": catalog.inverse_steps(
                catalog.steps_for(version)),
            "gate": gate_report,
            "trial_expired": cutover_gate.trial_expired(trial_end, now),
            "over_quota": row.over_quota(),
            "checkpoint": checkpoint.to_dict(),
            "summary_balanced": summary.balanced(),
            "event": models.OutboxEvent.from_dict(event.to_dict()).to_dict(),
            "context_tenant": required.tenant_id,
            "system_actor": system_actor,
            "set_config_sql": set_sql,
            "set_config_params": list(set_params),
            "error_class": errors.classify(
                errors.MigrationError("invalid_record").code),
            "blocking_class": errors.classify("blocked_suspended"),
            "is_blocking": errors.is_blocking("blocked_suspended"),
        },
        "seed": {
            "records": len(records),
            "generated": len(seed_data.generate_fleet(3)),
            "mixed": len(seed_data.mixed_fleet(3)),
            "path": str(seed_data.default_seed_path()),
        },
        "stores": {
            "legacy_ids": api.legacy.ids(),
            "legacy_counts": {
                str(key): value
                for key, value in api.legacy.counts_by_version().items()
            },
            "target_ids": api.target.ids(),
            "target_slugs": api.target.slugs(),
            "remaining": worker.remaining(checkpoint),
            "dual_write_events": api.dual_write.events(),
            "audit_actions": api.audit.actions(),
        },
        "plan_summary": plan_result["summary"] if plan_result else None,
        "cli_prog": cli.build_parser().prog,
        "database": api.db.describe(),
        "cache": api.cache.describe(),
    }


def build_service(config=None, records=None, persistence_enabled=True,
                  now=DEFAULT_NOW):
    """Build the API service with stores, persistence, and readiness."""
    config = config or config_module.ServiceConfig.from_environ()
    if records is None:
        records = seed_data.load_seed()
    legacy = legacy_store.LegacyStore()
    for record in records:
        try:
            legacy.put(record)
        except errors.StoreError:
            pass
    target = v2_store.TargetStore()
    audit = audit_log.AuditLog()
    db = pg_adapter.PostgresTenantDb(config)
    cache = cache_store.TenantCache(config)
    api = api_server.TenantApi(
        config=config,
        legacy=legacy,
        target=target,
        audit=audit,
        migration=sys.modules[__name__],
        db=db,
        cache=cache,
        persistence_enabled=persistence_enabled,
    )
    api.readiness = _readiness(api, records, now)
    return api


def _http_health_probe(api, config):
    server = api_server.make_server(
        "127.0.0.1", 0, api=api, config=config,
        migration=sys.modules[__name__])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        url = "http://127.0.0.1:{}/health".format(port)
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                body = json.loads(response.read().decode("utf-8"))
                return {"status_code": response.status, "body": body}
        except urllib.error.HTTPError as exc:
            body = json.loads(exc.read().decode("utf-8"))
            return {"status_code": exc.code, "body": body}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def _cache_probe(api, migrated):
    if migrated:
        probe = dict(migrated[0])
        probe["id"] = "stack-probe"
        probe["slug"] = "stack-probe"
    else:
        probe = {
            "id": "stack-probe",
            "slug": "stack-probe",
            "display_name": "Stack Probe",
            "plan": "pro",
            "region": "eu-west",
            "schema_version": 3,
            "seats_used": 2,
            "seats_limit": 50,
            "storage_gb": 1.0,
            "storage_limit_gb": 500,
            "features": ["sso"],
            "status": "active",
            "created_at": "2024-01-02T03:04:05Z",
            "owner_email": "probe@example.test",
            "migration": {
                "from_version": 1,
                "steps": ["v1_to_v2", "v2_to_v3"],
                "checksum": record_fingerprint({"id": "stack-probe"}),
            },
        }
    changed = api.cache.put_tenant(probe)
    loaded = api.cache.get_tenant("stack-probe")
    ttl = api.cache.ttl("stack-probe")
    removed = api.cache.delete_tenant("stack-probe")
    return {
        "configured": api.cache.configured,
        "ping": api.cache.ping(),
        "changed": changed,
        "loaded_id": loaded["id"] if loaded else None,
        "ttl": ttl,
        "removed": removed,
        "index_ids": api.cache.index_ids(),
    }


def _database_probe(api):
    if not api.db.configured:
        return {"configured": False, "ping": False, "legacy_count": 0}
    return {
        "configured": True,
        "ping": api.db.ping(),
        "legacy_count": api.db.legacy_count(),
        "tables": api.db.table_names(),
        "checkpoint_ids": api.db.checkpoint_ids(),
    }


def run_service_stack(records=None, now=DEFAULT_NOW, config=None,
                      persist=False):
    """Run the full service stack once and return a sanitized report."""
    config = config or config_module.ServiceConfig.from_environ()
    if records is None:
        records = seed_data.load_seed()
    api = build_service(
        config=config, records=records, persistence_enabled=persist, now=now)
    plan_status, plan = api.handle(
        "POST", "/plan", {"records": records, "now": now})
    migrate_status, result = api.handle(
        "POST", "/migrate", {"records": records, "now": now})
    rollback_status, rollback = api.handle(
        "POST", "/rollback-plan", {"migrated": result.get("migrated", [])})
    reconcile_status, reconcile = api.handle(
        "POST", "/reconcile", {"migrated": result.get("migrated", [])})
    catalog_status, catalog_body = api.handle("GET", "/catalog")
    health_status, health = api.handle("GET", "/health")
    tenant_status = None
    tenant_id = None
    if result.get("migrated"):
        tenant_id = result["migrated"][0]["id"]
        tenant_status, _tenant = api.handle(
            "GET", "/tenants/" + tenant_id)
    http_probe = _http_health_probe(api, config)
    cli_out = io.StringIO()
    cli.main(["describe-config"], out=cli_out,
             migration=sys.modules[__name__], config=config)
    return {
        "modules": list(SERVICE_MODULES),
        "readiness": api.readiness,
        "plan_status": plan_status,
        "plan_summary": plan.get("summary"),
        "migrate_status": migrate_status,
        "summary": result.get("summary"),
        "blocked": result.get("blocked"),
        "quarantined": result.get("quarantined"),
        "checkpoint": result.get("checkpoint"),
        "rollback_status": rollback_status,
        "rollback_count": len(rollback.get("plan", [])),
        "reconcile_status": reconcile_status,
        "reconcile": reconcile,
        "catalog_status": catalog_status,
        "catalog_plans": sorted(
            catalog_body.get("catalog", {}).get("plans", {})),
        "health_status": health_status,
        "health": health,
        "tenant_status": tenant_status,
        "tenant_id": tenant_id,
        "http_probe": http_probe,
        "database_probe": _database_probe(api),
        "cache_probe": _cache_probe(api, result.get("migrated", [])),
        "cli_config": json.loads(cli_out.getvalue()),
        "audit_actions": api.audit.actions(),
        "audit_lines": len(api.audit.to_json_lines().splitlines()),
        "dual_write_pending": len(api.dual_write.pending()),
        "persist": persist,
    }


def serve(host=None, port=None, config=None):
    """Serve the HTTP API with this facade as migration callback."""
    config = config or config_module.ServiceConfig.from_environ()
    api = build_service(config=config, persistence_enabled=True)
    return api_server.serve(
        host or config.api_host,
        port or config.api_port,
        api=api,
        config=config,
        migration=sys.modules[__name__],
    )


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    return cli.main(argv or ["stack-check"],
                    migration=sys.modules[__name__])


if __name__ == "__main__":
    raise SystemExit(main())
