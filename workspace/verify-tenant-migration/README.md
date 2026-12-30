# verify-tenant-migration

Starter workspace for the SaaS multi-tenant migration task. The public
contract lives in the task instruction. The entry point is migrate.py, a
thin facade over the tenant_service package.

Package layout, by responsibility:

1. catalog, schema, models, and errors hold the shared contract data.
2. normalization and validation turn raw v1 and v2 records into canonical
   values and exact reason codes.
3. cutover_gate decides whether a valid tenant may migrate at a given
   injected time, and reconciler proves stored rows match their checksum.
4. engine orchestrates single tenant migration, batch duplicates,
   ordering, summary counts, checkpoint resume, and rollback planning.
5. legacy_store, v2_store, dual_write_coordinator, and backfill_worker
   move rows between the legacy fleet and the target store under tenant
   context isolation.
6. api_server and cli expose the service, pg_adapter talks to SQLite
   locally and to Postgres in the compose stack, and sql holds the
   Postgres schema, row level security policy, outbox, and seed scripts.

seed.json is a small synthetic fleet for manual checks. Standard library
only, deterministic output, and the migration core reads no clock and
opens no network connection. The starter is a first draft: several rules
in normalization, validation, the cutover gate, reconciliation, and the
batch layer do not yet meet the contract, and fixing them in place or
rewriting the facade are both acceptable solution strategies.
