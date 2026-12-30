"""Command line entry point for operators running a fleet migration.

Commands mirror the API routes: plan a dry run over a seed file,
migrate it into the target store with database and cache persistence
when configured, print a rollback plan, reconcile the target store,
describe configuration, run a service stack check, and serve the HTTP
API. The ``now`` value is an explicit flag with the contract default,
so a run is reproducible from its command line alone.
"""

import argparse
import json
import pathlib
import sys

from .audit_log import AuditLog
from .backfill_worker import BackfillWorker
from .cache_store import TenantCache
from .config import ServiceConfig
from .dual_write_coordinator import DualWriteCoordinator
from .errors import StoreError
from .legacy_store import LegacyStore
from .models import Checkpoint
from .pg_adapter import PostgresTenantDb
from .reconciler import Reconciler
from .schema import record_id
from .v2_store import TargetStore

DEFAULT_NOW = "2026-01-01T00:00:00Z"


def load_records(path):
    text = pathlib.Path(path).read_text(encoding="utf-8")
    data = json.loads(text)
    if isinstance(data, dict):
        return data.get("records", [])
    return data


def build_parser():
    parser = argparse.ArgumentParser(prog="tenant-migrate")
    parser.add_argument("--now", default=DEFAULT_NOW)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("seed")
    migrate = sub.add_parser("migrate")
    migrate.add_argument("seed")
    migrate.add_argument("--checkpoint", default="")
    migrate.add_argument("--no-persist", action="store_true")
    rollback = sub.add_parser("rollback-plan")
    rollback.add_argument("migrated")
    reconcile = sub.add_parser("reconcile")
    reconcile.add_argument("migrated")
    sub.add_parser("describe-config")
    stack = sub.add_parser("stack-check")
    stack.add_argument("--seed", default="")
    stack.add_argument("--persist", action="store_true")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="")
    serve.add_argument("--port", type=int, default=0)
    return parser


def _migration_callback(migration):
    if migration is not None:
        return migration
    import migrate as facade
    return facade


def _run_migrate(records, now, checkpoint, migration, config, persist):
    legacy = LegacyStore()
    target = TargetStore()
    audit = AuditLog()
    originals = {}
    for record in records:
        rid = record_id(record)
        if rid and rid not in originals:
            originals[rid] = record
        try:
            legacy.put(record)
        except StoreError:
            pass
    audit_start = len(audit)
    worker = BackfillWorker(legacy, target, migration, audit=audit,
                            batch_size=config.batch_size)
    result = worker.run_page(
        records, now, Checkpoint.from_dict(checkpoint), actor="cli")
    coordinator = DualWriteCoordinator(
        legacy, target, audit=audit, enabled=config.dual_write_enabled)
    events = []
    for record in result["migrated"]:
        events.append(coordinator.mirror_migrated(
            record, at=now, legacy_record=originals.get(record["id"]),
            actor="cli"))
    coordinator.replay_pending(at=now, actor="cli")
    db = PostgresTenantDb(config)
    cache = TenantCache(config)
    persisted_rows = 0
    if persist:
        if db.configured:
            persisted_rows = db.upsert_many(
                result["migrated"],
                checkpoint_ids=result["checkpoint"]["completed_ids"],
                outbox_events=events,
                audit_entries=audit.since(audit_start))
        for record in result["migrated"]:
            cache.put_tenant(record)
    return {
        "summary": result["summary"],
        "blocked": result["blocked"],
        "quarantined": result["quarantined"],
        "checkpoint": result["checkpoint"],
        "stored_rows": len(target),
        "persisted_rows": persisted_rows,
        "cache_index": cache.index_ids() if persist else [],
        "audit_actions": audit.actions(),
    }


def main(argv=None, out=None, migration=None, config=None):
    args = build_parser().parse_args(argv)
    stream = out if out is not None else sys.stdout
    config = config or ServiceConfig.from_environ()
    callback = _migration_callback(migration)
    if args.command == "describe-config":
        payload = config.describe()
    elif args.command == "plan":
        payload = callback.plan_migration(load_records(args.seed), now=args.now)
    elif args.command == "migrate":
        records = load_records(args.seed)
        checkpoint = None
        if args.checkpoint:
            checkpoint = json.loads(
                pathlib.Path(args.checkpoint).read_text(encoding="utf-8"))
        payload = _run_migrate(
            records, args.now, checkpoint, callback, config,
            persist=not args.no_persist)
    elif args.command == "rollback-plan":
        payload = {"plan": callback.rollback_plan(load_records(args.migrated))}
    elif args.command == "reconcile":
        migrated = load_records(args.migrated)
        target = TargetStore()
        for record in migrated:
            target.put(record)
        payload = Reconciler(target).reconcile(migrated)
    elif args.command == "stack-check":
        records = load_records(args.seed) if args.seed else None
        payload = callback.run_service_stack(
            records=records, now=args.now, config=config,
            persist=args.persist)
        stream.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        health = payload.get("health", {})
        if config.require_live_infra and health.get("status") != "ok":
            return 1
        return 0
    elif args.command == "serve":
        host = args.host or config.api_host
        port = args.port or config.api_port
        return callback.serve(host=host, port=port, config=config)
    else:
        payload = {"error": "unknown_command"}
    stream.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
