# Checkpoint m1

Slug and validation contract.

Acceptance for this checkpoint:
1. slug normalization exact including unicode and truncation.
2. every validation reason code exact and in precedence order.

Run `sh checkpoints/m1/verify.sh` from the repository root, or pass `--out-dir <tmp>` to keep the log in a chosen directory. The script runs the checkpoint test classes against the current workspace and exits with the test status.
