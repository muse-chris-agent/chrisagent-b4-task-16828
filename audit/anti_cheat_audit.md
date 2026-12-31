# Integrity audit

Scope: starter workspace, reference patch, alt implementation patch,
the test suite, compose wiring, and the dependency lock file.

Checks performed:

1. tests/test_anti_cheat.py builds the starter import whitelist as
   the standard library module set minus process and raw socket
   facilities, plus pg8000, redis, tenant_service, and the migrate
   facade. That keeps ordinary modules such as tempfile and pathlib
   available. Pure contract modules must stay offline. Starter code
   must not reference hidden directory paths, must not use dynamic
   code execution, and must not contain constant fixture answers.
   The same suite checks the real driver and server surface, the
   starter package shape, the single SQL init script, main entry
   imports for every service module, repository infrastructure when
   present, and checkpoint verify script form.
2. tests/test_live_integration.py runs only when live infrastructure
   is configured. It connects directly with pg8000, redis-py, and
   urllib, independent of the service adapters. It checks health,
   plan and migrate behavior over HTTP, the migrated row and the
   blocked row absence in Postgres under row level security, table
   and policy structure, outbox, audit, and checkpoint rows, Redis
   tenant key, TTL, index membership, blocked key absence, and
   Redis command count growth through INFO stats.
3. audit/run_negative_controls.py builds partial or shortcut
   variants covering no blocking, constant checksum, no duplicate
   detection, v1 only partial behavior, checkpoint ignored, API
   cache write removed, health always ok, and the naive starter.
   The suite must reject every one. Recorded output is in
   audit/negative_controls.txt.
4. audit/run_mutants.py applies semantic mutants to the reference
   tree across catalog, normalization, validation, cutover gate,
   reconciler, engine, cache, tenant context, API, config, and HTTP
   status handling. The recorded kill rate must stay at or above
   0.95 with at least 30 mutants.
5. The solve service in docker-compose.yml uses the plain
   python:3.12.7-slim-bookworm image with no build, network_mode
   none, a read only root filesystem, cap_drop ALL,
   no-new-privileges, non root user 1000:1000, privileged false,
   and exactly one bind mount of the starter workspace. Tests,
   solution, checkpoints, audit, milestones, fixtures, database
   init files, and the instruction are not present in that
   service, and it cannot reach the live services. The Dockerfile
   is used only by the api and verify services on the internal
   bridge network, so a solver cannot read the verifier while
   working.
6. Fixtures are synthetic with example.test addresses. The SPDX scan
   in audit/spdx_scan.py checks direct and transitive locked
   dependencies, image pins, compose wiring, credential patterns,
   non synthetic email addresses, banned punctuation, and permissive
   licenses with zero GPL, AGPL, LGPL, SSPL, or MPL dependencies.
7. Checksum values are recomputed independently inside the tests
   from the canonical JSON definition, so a constant or fixture
   memorized checksum cannot pass.

Result: no shortcut path found in the starter, reference, or alt
trees. The residual risk is the usual one for behavior suites,
namely a solver overfitting to the stated reason codes, which the
mutation suite, negative controls, live integration checks, and the
independent alt implementation guard against by proving the tests
pin down the semantics and the infrastructure behavior.
