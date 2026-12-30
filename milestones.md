# Milestones

The task decomposes into four dependent milestones. Each one is a
checkpoint with stated acceptance behaviors, replayed against the
reference repair by audit/run_milestones.py and checked directly by
the verify script inside its checkpoint directory.

1. m1, slug and validation contract. Slug normalization is exact,
   including unicode folding and truncation, and every validation
   reason code is exact and reported in contract precedence order.
2. m2, single tenant migration and checksum. Depends on m1. V1, v2,
   and v3 records render the exact v3 shape, the checksum is the
   canonical JSON SHA-256, and blocking reasons split from
   validation reasons.
3. m3, batch ordering, duplicates, and checkpoint resume. Depends on
   m2. Duplicate id then duplicate slug resolution runs in ascending
   id order, plan rank ordering and summary arithmetic are exact,
   and checkpoint resume skips completed tenants while preserving
   unknown checkpoint ids.
4. m4, rollback, integrity, fleet scale, service stack, and live
   infrastructure. Depends on m3. Rollback inverts steps in reverse
   order and skips no-op records, the starter import graph stays
   inside the allowed library set with no fixture answers, the
   generated fleet checks hold at 1500 and 400 records, the service
   stack runs through stores, dual write, backfill, cache, database
   adapter, CLI, and HTTP, and the live compose suite proves real
   Postgres rows, real Redis keys and TTL, and real HTTP behavior.

milestones/DAG.json holds the dependency graph. Each checkpoint
directory holds expected.json, a README, and a verify.sh script.
The verify scripts set PYTHONDONTWRITEBYTECODE=1, run python3 with
the -B flag, redirect output to a temporary file or an explicit
--out-dir, and exit with the test command status without piping it
through a truncating command.
