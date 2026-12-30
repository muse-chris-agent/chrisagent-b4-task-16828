# Checkpoint m2

Single tenant migration and checksum.

Acceptance for this checkpoint:
1. v1 v2 and v3 records render the exact v3 shape.
2. checksum is canonical JSON sha256.
3. blocking reasons split from validation reasons.

Run `sh checkpoints/m2/verify.sh` from the repository root, or pass `--out-dir <tmp>` to keep the log in a chosen directory. The script runs the checkpoint test classes against the current workspace and exits with the test status.
