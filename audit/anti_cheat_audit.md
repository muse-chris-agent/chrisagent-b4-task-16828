# Integrity audit

Scope: starter workspace, reference patch, alt implementation patch, and
the test suite.

Checks performed, all in the offline sandbox:

1. tests/test_anti_cheat.py scans the migration core modules, meaning
   the facade plus engine, normalization, validation, cutover gate,
   reconciler, catalog, and schema, for references to test, solution,
   checkpoint, or audit paths, for network, process, clock, and entropy
   facilities, for imports of the database adapter or API layer, and for
   constant fixture answers such as seed tenant ids, slugs, or email
   addresses. It also requires the checksum to be computed with sha256
   and checks the starter package shape. It passes on both shipped
   implementations.
2. audit/run_negative_controls.py builds six partial or shortcut
   variants (no blocking, constant checksum, no duplicate detection, v1
   only partial, checkpoint ignored, and the naive starter) and confirms
   the suite rejects every one. Recorded output is in
   audit/negative_controls.txt.
3. The solve container in docker-compose.yml mounts only the workspace
   and the instruction. Tests, solution, checkpoints, and audit are not
   present in that container, and the Dockerfile copies only the starter
   workspace and instruction.md, so a solver cannot read the verifier
   while working.
4. Fixtures are synthetic with example.test addresses. The SPDX scan in
   audit/spdx_scan.py found no credential patterns, no non synthetic
   email addresses, no third party imports, and no GPL, AGPL, LGPL,
   SSPL, or MPL dependencies.
5. Checksum values are recomputed independently inside the tests from
   the canonical JSON definition, so a constant or fixture memorized
   checksum cannot pass.

Result: no shortcut path found. The known residual risk is the usual one
for behavior suites, namely a solver overfitting to the stated reason
codes, which the mutation suite and the independent alt implementation
both guard against by proving the tests pin down the semantics.
