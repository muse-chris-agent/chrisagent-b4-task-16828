# Checkpoint m4

Rollback integrity and fleet scale.

Acceptance for this checkpoint:
1. rollback inverts steps in reverse order and skips noop.
2. core modules stay offline with no fixture answers.
3. 1500 tenant checkpointed fleet and 400 record mixed fleet hold.

Replay with `python3 audit/run_milestones.py`, which runs this milestone test subset against the reference repair and records the measured wait time and text token counts in milestones/trace.jsonl.
