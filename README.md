# SaaS multi-tenant migration, Harbor task 16828

A verification first Harbor task. The acceptance behaviors are stated in
instruction.md as exact, offline checkable rules, and the verifier proves
them with a behavior test suite: the unmodified starter (nop) fails, the
reference repair passes, and a second, structurally different
implementation also passes. That oracle and nop contrast is the point of
the layout.

The domain is a synthetic SaaS tenant fleet migrating from schema v1 and
v2 to v3. The starter is a real service package, not a single file: the
migrate.py facade delegates to tenant_service modules for catalog and
schema data, normalization, validation, the cutover gate, reconciliation,
legacy and target stores, dual write with an outbox, checkpointed
backfill, tenant context isolation, an API layer, a CLI, and a database
adapter, plus SQL scripts for the Postgres schema, row level security
policy, outbox, and seed data. The hard parts interlock: slug
normalization feeds duplicate detection, plan aliases feed quota limits
and batch ordering, trial and suspension state feed blocking, blocked
records must not claim slugs, and checkpoint resume must skip finished
tenants without losing unknown ids. Rollback inverts the recorded steps
in reverse order. The starter defects sit in that coupling, in
normalization, validation, the cutover gate, the checksum, and the batch
layer.

The two shipped solutions use different strategies. The reference patch
repairs the coupled modules in place. The alternative patch replaces the
facade with a self contained table driven engine and leaves the service
package untouched. Both pass the same suite, which is the evidence that
the tests pin the contract rather than one implementation shape.

Layout:

1. instruction.md states the full contract and reason codes.
2. workspace/verify-tenant-migration holds the starter service, seed
   fleet, and SQL scripts.
3. tests holds the behavior suite, integrity checks, and service layer
   tests, stdlib unittest only.
4. solution holds solve.sh, apply_patch.py, reference.patch, and
   alt_impl.patch. Set ALT=1 to apply the alternative implementation.
5. milestones and checkpoints hold the M1 to M4 dependency graph, replay
   expectations, and the measured trace.
6. audit holds verify_all.sh plus mutation, negative control, milestone,
   and SPDX scripts with their recorded outputs.

Verify offline in a sandbox with no Docker and no network:

    bash audit/verify_all.sh

That runs nop, oracle, and alt cases, six negative controls, the
mutation suite, milestone replay, and the SPDX scan, then rebuilds and
checks audit/SHA256SUMS. Patch application is pure Python, so no patch
or git binary is required. Containerized runs use the pinned Dockerfile
and docker-compose.yml: Postgres and cache services with health checks
and init scripts sit beside the solve service, which mounts only the
workspace and the instruction, so a solver cannot see tests, solution,
checkpoints, or audit. The Dockerfile likewise copies only the starter
workspace and instruction.md into the solver image. Tests for this
delivery were run offline in the author sandbox; no Docker build timing
is claimed.

Everything is synthetic and standard library only, with permissive
licenses throughout. See LICENSE_AND_PROVENANCE.md for the SPDX table
and the AI training and evaluation grant.
