# Anti-cheat audit

Scope: starter workspace, reference patch, alt implementation patch, and
the behavior test suite.

Checks performed, all in the offline sandbox:

- tests/test_anti_cheat.py scans the submitted migrate.py for references
  to tests, solution, checkpoints, or audit paths, for network, process,
  clock, and randomness use, and for hardcoded fixture answers such as
  seed tenant ids, slugs, or email addresses. It also requires the
  checksum to be computed with sha256. It passes on both implementations.
- audit/run_negative_controls.py builds five partial or cheating variants
  (migrate everything with no blocking, hardcoded checksum, no duplicate
  detection, v1 only partial, and the naive starter) and confirms the
  suite rejects every one. Recorded output is in
  audit/negative_controls.txt.
- The solve container in docker-compose.yml mounts only the workspace.
  Tests, solution, checkpoints, and audit are not present in that
  container, so a solver cannot read the verifier while working.
- Fixtures are synthetic with example.test addresses. The SPDX scan in
  audit/spdx_scan.py found no secret patterns, no third party imports,
  and no GPL, AGPL, LGPL, or MPL dependencies.
- Checksum values are recomputed independently inside the tests from the
  canonical JSON definition, so a constant or fixture-memorized checksum
  cannot pass.

Result: no cheating path found. The known residual risk is the usual one
for behavior suites, namely a solver overfitting to the stated reason
codes, which the mutation suite and the independent alt implementation
both guard against by proving the tests pin down the semantics.
