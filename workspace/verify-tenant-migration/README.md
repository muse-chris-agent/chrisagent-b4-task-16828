# verify-tenant-migration

Starter workspace for the SaaS multi-tenant migration task. The public
contract lives in the task instruction. The entry point is migrate.py,
a facade over the tenant_service package and the service bootstrap for
the HTTP API, Postgres persistence, and Redis cache.

Package layout, by responsibility:

1. catalog, schema, models, and errors hold the shared contract data.
2. normalization and validation turn raw v1, v2, and v3 records into
   canonical values and exact reason codes.
3. cutover_gate decides whether a valid tenant may migrate at a given
   injected time, and reconciler proves stored rows match their
   checksum.
4. engine orchestrates single tenant migration, batch duplicates,
   ordering, summary counts, checkpoint resume, and rollback planning.
5. legacy_store, v2_store, dual_write_coordinator, and
   backfill_worker move rows between the legacy fleet and the target
   store under tenant context isolation.
6. pg_adapter persists migrated tenants to Postgres through pg8000
   when PGHOST is configured, cache_store caches tenant JSON in Redis
   through redis-py when REDIS_HOST is configured, and api_server
   serves the routes through ThreadingHTTPServer.
7. cli exposes plan, migrate, rollback-plan, reconcile,
   describe-config, stack-check, and serve commands. seed_data loads
   the synthetic fixture and generates deterministic fleets.

Seed data is generated deterministically in code by seed_data, so
this workspace is self-contained and needs no external seed or
database setup files while solving.
The migration contract functions are deterministic and read no clock;
the injected now argument is the only migration time source. Service
persistence and caching activate only when their environment settings
are present.
