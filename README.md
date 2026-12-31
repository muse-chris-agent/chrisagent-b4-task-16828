# SaaS multi-tenant migration, Harbor task 16828

Version v3.0.0. A verification first Harbor task. The acceptance
behaviors are stated in instruction.md as exact contract rules, and
the verifier proves them with a behavior suite plus live
infrastructure checks: the unmodified starter fails, the reference
repair passes, and a second, structurally different implementation
also passes. That oracle and nop contrast is the point of the layout.

The domain is a synthetic SaaS tenant fleet migrating from schema v1
and v2 to v3. The starter is a service package, not a single file:
the migrate.py facade and entry point delegate to tenant_service
modules for catalog and schema data, normalization, validation, the
cutover gate, reconciliation, legacy and target stores, dual write
with an outbox, checkpointed backfill, tenant context isolation,
Postgres persistence through pg8000, Redis caching through redis-py,
an HTTP API on ThreadingHTTPServer, a CLI, and seed data. The hard
parts interlock: slug normalization feeds duplicate detection, plan
aliases feed quota limits and batch ordering, trial and suspension
state feed blocking, blocked records must not claim slugs, and
checkpoint resume must skip finished tenants without losing unknown
ids. Rollback inverts the recorded steps in reverse order. Live
migration writes migrated tenants to Postgres under row level
security, records outbox and audit rows, stores the checkpoint
union, and caches tenant JSON in Redis with a TTL and an index set.

The two shipped solutions use different strategies. The reference
patch repairs the coupled contract modules in place. The alternative
patch replaces the engine with a table driven checker chain while
the facade, service stack, HTTP callback, persistence, and cache
layers stay in place. Both pass the same offline suite and the same
live compose suite, which is the evidence that the tests pin the
contract rather than one implementation shape.

Layout:

1. instruction.md states the full contract, HTTP routes, and the
   database and cache behavior.
2. workspace/verify-tenant-migration holds the starter service.
3. db/init holds the single Postgres init script with legacy tables,
   the v3 target table, row level security, outbox, checkpoints,
   audit, and synthetic seed rows.
4. fixtures holds the synthetic seed fleet.
5. requirements.lock locks pg8000, redis, and their transitive
   dependencies.
6. tests holds the behavior suite, integrity checks, service layer
   tests, and live integration tests.
7. solution holds solve.sh, apply_patch.py, reference.patch, and
   alt_impl.patch. Set ALT=1 to apply the alternative implementation.
8. milestones and checkpoints hold the M1 to M4 dependency graph and
   replay expectations with per checkpoint verify scripts.
9. audit holds verify_all.sh plus mutation, negative control,
   milestone, and SPDX scripts with their recorded outputs.

Verify offline with the locked drivers installed:

    pip install --no-cache-dir -r requirements.lock
    bash audit/verify_all.sh

That runs nop, oracle, and alt cases, negative controls, the
mutation suite, milestone replay, and the SPDX scan, then rebuilds
and checks audit/SHA256SUMS. Patch application is pure Python, so no
patch or git binary is required for the offline audit.

Verify live with Docker Compose:

    docker compose up -d --build --force-recreate db cache api && docker compose run --rm --build verify

Compose starts Postgres 16.4, Redis 7.2, and the API service on an
internal bridge network, waits for their health checks, then runs
the full unittest suite in the verify service with
REQUIRE_LIVE_INFRA=1. The live tests connect directly with pg8000,
redis-py, and urllib to check database rows and table structure,
Redis keys, TTL, and command growth, and HTTP end to end behavior.
The solve service uses the plain python:3.12.7-slim-bookworm image
with no build, network_mode none, a read only root filesystem,
cap_drop ALL, no-new-privileges, non root user 1000:1000, and
exactly one bind mount of the starter workspace, so a solver
cannot see tests, solution, checkpoints, audit, milestones,
fixtures, database init files, or the instruction, and cannot
reach the live services while working. The Dockerfile, used only
by the api and verify services, packages requirements.lock, the
starter workspace, db/init, fixtures, and instruction.md.

Everything is synthetic, with permissive licenses throughout. See
LICENSE_AND_PROVENANCE.md for the dependency inventory and the AI
training and evaluation grant.
