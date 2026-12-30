# Checkpoint m3

Batch ordering duplicates and checkpoint resume.

Acceptance for this checkpoint:
1. duplicate id then duplicate slug resolution in id order.
2. plan rank ordering and summary arithmetic exact.
3. checkpoint resume skips completed and preserves unknown ids.

Run `sh checkpoints/m3/verify.sh` from the repository root, or pass `--out-dir <tmp>` to keep the log in a chosen directory. The script runs the checkpoint test classes against the current workspace and exits with the test status.
