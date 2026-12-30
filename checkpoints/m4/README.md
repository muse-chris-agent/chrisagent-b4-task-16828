# Checkpoint m4

Rollback integrity fleet scale service and live infra.

Acceptance for this checkpoint:
1. rollback inverts steps in reverse order and skips noop.
2. starter imports stay inside the allowed library set with no fixture answers.
3. 1500 tenant checkpointed fleet and 400 record mixed fleet hold.
4. service stack runs through stores dual write backfill cache database adapter CLI and HTTP.
5. live compose suite proves real Postgres rows Redis keys and TTL and HTTP behavior.

Run `sh checkpoints/m4/verify.sh` from the repository root, or pass `--out-dir <tmp>` to keep the log in a chosen directory. The script runs the checkpoint test classes against the current workspace and exits with the test status.
