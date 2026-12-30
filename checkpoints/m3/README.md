# Checkpoint m3

Batch ordering duplicates and checkpoint resume.

Acceptance for this checkpoint:
1. duplicate id then duplicate slug resolution in id order.
2. plan rank ordering and summary arithmetic exact.
3. checkpoint resume skips completed and preserves unknown ids.

Replay with `python3 audit/run_milestones.py`, which runs this milestone test subset against the reference repair and records the measured wait time and text token counts in milestones/trace.jsonl.
