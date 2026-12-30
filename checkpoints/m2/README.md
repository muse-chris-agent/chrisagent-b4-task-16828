# Checkpoint m2

Single tenant migration and checksum.

Acceptance for this checkpoint:
1. v1 v2 and v3 records render the exact v3 shape.
2. checksum is canonical JSON sha256.
3. blocking reasons split from validation reasons.

Replay with `python3 audit/run_milestones.py`, which runs this milestone test subset against the reference repair and records the measured wait time and text token counts in milestones/trace.jsonl.
