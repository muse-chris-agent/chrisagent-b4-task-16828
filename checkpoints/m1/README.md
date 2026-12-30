# Checkpoint m1

Slug and validation contract.

Acceptance for this checkpoint:
1. slug normalization exact including unicode and truncation.
2. every validation reason code exact and in precedence order.

Replay with `python3 audit/run_milestones.py`, which runs this milestone test subset against the reference repair and records the measured wait time and text token counts in milestones/trace.jsonl.
