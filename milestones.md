# Milestones

The task decomposes into four dependent milestones. Each one is a
checkpoint with stated acceptance behaviors, replayed against the
reference repair by audit/run_milestones.py.

1. m1, slug and validation contract. Slug normalization is exact,
   including unicode folding and truncation, and every validation reason
   code is exact and reported in contract precedence order.
2. m2, single tenant migration and checksum. Depends on m1. V1, v2, and
   v3 records render the exact v3 shape, the checksum is the canonical
   JSON SHA-256, and blocking reasons split from validation reasons.
3. m3, batch ordering, duplicates, and checkpoint resume. Depends on m2.
   Duplicate id then duplicate slug resolution runs in ascending id
   order, plan rank ordering and summary arithmetic are exact, and
   checkpoint resume skips completed tenants while preserving unknown
   checkpoint ids.
4. m4, rollback, integrity, and fleet scale. Depends on m3. Rollback
   inverts steps in reverse order and skips no-op records, the migration
   core stays offline with no fixture answers, and the generated fleet
   checks hold at 1500 and 400 records.

milestones/DAG.json holds the dependency graph. milestones/trace.jsonl
holds one row per milestone from the latest replay, with the measured
wait_ms of that replay and input_tokens and output_tokens counted as
whitespace delimited text tokens of the milestone input bundle and the
captured verifier output. Those are measured counts from the run that
produced the file, recorded so a reviewer can see the replay actually
happened and how long each stage took.
