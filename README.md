# SaaS multi-tenant migration, Harbor task 16828

A verification-first Harbor task. The acceptance behaviors are stated in
instruction.md as exact, offline-checkable rules, and the verifier proves
them with a behavior test suite: the unmodified starter (nop) fails, the
reference patch passes, and a second, structurally different implementation
also passes. That oracle and nop contrast is the point of the layout.

The domain is a synthetic SaaS tenant fleet migrating from schema v1 and v2
to v3. The hard parts interlock: slug normalization feeds duplicate
detection, plan aliases feed quota limits and batch ordering, trial and
suspension state feed blocking, blocked records must not claim slugs, and
checkpoint resume must skip finished tenants without losing unknown ids.
Rollback inverts the recorded steps in reverse order.

Layout:

- instruction.md states the full contract and reason codes.
- workspace/verify-tenant-migration holds the starter code and seed fleet.
- tests holds the behavior suite and anti-cheat checks, stdlib unittest.
- solution holds solve.sh, reference.patch, and alt_impl.patch.
- milestones and checkpoints hold the M1 to M4 dependency graph and replay
  expectations.
- audit holds verify_all.sh plus mutation, negative control, milestone,
  and SPDX scripts with their recorded outputs.

Verify offline in a sandbox with no Docker and no network:

    bash audit/verify_all.sh

That runs nop, oracle, and alt cases, five negative controls, the mutation
suite, milestone replay, and the SPDX scan, then rebuilds and checks
audit/SHA256SUMS. Containerized runs use the pinned Dockerfile and
docker-compose.yml, where the solve service mounts only the workspace and
cannot see tests, solution, checkpoints, or audit. Tests for this delivery
were run offline in the author sandbox; no Docker build timing is claimed.

Everything is MIT licensed, synthetic, and standard library only. See
LICENSE_AND_PROVENANCE.md for the SPDX table and the AI training and
evaluation grant.
