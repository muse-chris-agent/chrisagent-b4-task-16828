"""Command line entry point for operators running a fleet migration.

Commands mirror the API routes: plan a dry run over a seed file, migrate
it into the SQLite target database, print a rollback plan, and reconcile
the target table against a migrated payload. The ``now`` value is an
explicit flag with the contract default, so a run is reproducible from
its command line alone.
"""

import argparse
import json
import pathlib
import sys

from . import engine
from .config import ServiceConfig
from .legacy_store import LegacyStore
from .pg_adapter import SqliteTenantDb
from .reconciler import Reconciler
from .v2_store import TargetStore


def load_records(path):
    text = pathlib.Path(path).read_text(encoding="utf-8")
    data = json.loads(text)
    if isinstance(data, dict):
        return data.get("records", [])
    return data


def build_parser():
    parser = argparse.ArgumentParser(prog="tenant-migrate")
    parser.add_argument("--now", default=engine.DEFAULT_NOW)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("seed")
    migrate = sub.add_parser("migrate")
    migrate.add_argument("seed")
    migrate.add_argument("--db", default=":memory:")
    migrate.add_argument("--checkpoint", default="")
    rollback = sub.add_parser("rollback-plan")
    rollback.add_argument("migrated")
    reconcile = sub.add_parser("reconcile")
    reconcile.add_argument("migrated")
    sub.add_parser("describe-config")
    return parser


def main(argv=None, out=None):
    args = build_parser().parse_args(argv)
    stream = out if out is not None else sys.stdout
    if args.command == "describe-config":
        payload = ServiceConfig.from_environ().describe()
    elif args.command == "plan":
        payload = engine.plan_migration(load_records(args.seed), now=args.now)
    elif args.command == "migrate":
        records = load_records(args.seed)
        legacy = LegacyStore()
        for record in records:
            try:
                legacy.put(record)
            except Exception:
                pass
        checkpoint = None
        if args.checkpoint:
            checkpoint = json.loads(
                pathlib.Path(args.checkpoint).read_text(encoding="utf-8"))
        result = engine.migrate_batch(records, now=args.now,
                                      checkpoint=checkpoint)
        db = SqliteTenantDb(args.db)
        db.init_schema()
        for record in result["migrated"]:
            db.upsert(record)
        payload = {"summary": result["summary"],
                   "blocked": result["blocked"],
                   "quarantined": result["quarantined"],
                   "checkpoint": result["checkpoint"],
                   "stored_rows": db.count()}
        db.close()
    elif args.command == "rollback-plan":
        payload = {"plan": engine.rollback_plan(load_records(args.migrated))}
    elif args.command == "reconcile":
        migrated = load_records(args.migrated)
        target = TargetStore()
        for record in migrated:
            target.put(record)
        payload = Reconciler(target).reconcile(migrated)
    else:
        payload = {"error": "unknown_command"}
    stream.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
