# SaaS multi-tenant large-scale migration and upgrade

You are migrating a synthetic SaaS tenant fleet from schema v1 and v2 to
schema v3. The starter workspace holds a small tenant service: the public
facade `workspace/verify-tenant-migration/migrate.py` delegates to the
`tenant_service` package, where normalization, validation, the cutover
gate, reconciliation, stores, dual write, backfill, API, and CLI modules
share state. The first draft migrates almost everything, loses
information, and breaks on real fleet edge cases because defects sit in
the coupling between those modules. Repair the package in place or
rewrite the facade, so every behavior below holds exactly. Work only
inside the workspace. Use the Python standard library only. Do not read
or depend on any test, solution, checkpoint, or audit directory; the
verifier proves behavior offline with its own fixtures.

The compose stack also provides a real Postgres with the SQL schema, row
level security policy, dual write outbox, and seed scripts from the
workspace `sql` directory, plus a cache service. The migration contract
itself is offline and deterministic; the database is there so the service
shape around the contract is real, not a requirement to open a connection
from the migration core.

## Public API

The module `migrate.py` must expose these functions:

- `normalize_slug(raw)` returns a slug string or raises `ValueError`.
- `migrate_tenant(record, now="2026-01-01T00:00:00Z")` returns one v3 record
  or raises `ValueError` whose message is exactly a reason code below.
- `migrate_batch(records, now="2026-01-01T00:00:00Z", checkpoint=None)`
  returns a dict with keys `migrated`, `blocked`, `quarantined`, `summary`,
  and `checkpoint`.
- `rollback_plan(migrated)` returns a list of rollback entries.
- `plan_migration(records, now="2026-01-01T00:00:00Z")` returns the batch
  result of a dry run plus a `dry_run` key set to `True`; it must not mutate
  its input records.

## Input shapes

A v1 record has `tenant_id`, `name`, `plan`, `region`, `schema` equal to 1,
`users`, `storage_mb`, `addons`, `status`, `created_at`, and `owner_email`.
Trial tenants also carry `trial_ends_at`.

A v2 record has `tenant_id`, `slug`, `display_name`, `plan`, `region`,
`schema` equal to 2, `seats_used`, `storage_gb`, `features`, `status`,
`created_at`, and `owner_email`. Trial tenants also carry `trial_ends_at`.

A v3 record has `schema_version` equal to 3 plus the output fields below.
Migrating a valid v3 record is a no-op apart from recomputing its checksum
and setting its migration steps to an empty list with `from_version` 3.

## Output shape

Each migrated record has exactly these keys: `id`, `slug`, `display_name`,
`plan`, `region`, `schema_version`, `seats_used`, `seats_limit`,
`storage_gb`, `storage_limit_gb`, `features`, `status`, `created_at`,
`owner_email`, and `migration`. The `migration` value has exactly
`from_version`, `steps`, and `checksum`. Steps are `["v1_to_v2",
"v2_to_v3"]` from v1, `["v2_to_v3"]` from v2, and `[]` from v3.
`schema_version` is 3. The checksum is the SHA-256 hex digest of the
canonical JSON encoding of the record without the `migration` key, using
sorted keys, separators `(",", ":")`, and UTF-8 encoding.

## Normalization rules

Slug: apply Unicode NFKD decomposition, drop non-ASCII marks, lowercase,
replace every run of characters outside `a-z0-9` with one hyphen, strip
leading and trailing hyphens, truncate to 40 characters, then strip any
trailing hyphen left by truncation. An empty result raises `ValueError`.
For v1 the slug comes from `name`; for v2 and v3 the supplied slug is
normalized the same way. `display_name` is the v1 `name` or the v2 and v3
`display_name`, stripped, with internal whitespace runs collapsed to one
space. The output `id` is the stripped lowercase `tenant_id` for v1 and v2,
and the stripped lowercase `id` for v3.

Plan: strip and lowercase. Aliases `starter` map to `free`, `business` maps
to `pro`, and `ent` maps to `enterprise`. Limits by plan, as
(seats_limit, storage_limit_gb), are free (5, 10), pro (50, 500), and
enterprise (1000, 10000).

Region: strip and lowercase. Only `eu-west`, `us-east`, and `ap-south` are
valid.

Status: strip and lowercase. Only `active`, `trial`, and `suspended` are
valid.

Seats: v1 `users` or v2 and v3 `seats_used` must be an integer (booleans do
not count) and at least 0. Storage: v1 `storage_mb` divided by 1024, or v2
and v3 `storage_gb` as given; either way it must be a number (booleans do
not count), at least 0, and the output `storage_gb` is rounded to 3 decimal
places.

Features: v1 reads `addons`, v2 and v3 read `features`. The value must be a
list of strings. Each entry is stripped and lowercased, then mapped:
`sso` to `sso`, `audit` and `audit_log` to `audit_log`, `api` and
`api_access` to `api_access`, `custom-domain` and `custom_domain` to
`custom_domain`, and `analytics` to `analytics`. Output features are
deduplicated and sorted. An unmapped entry is an error.

Email: strip, lowercase, and require one `@`, no whitespace, and a dot in
the domain part.

Dates: `created_at` and `trial_ends_at` are ISO 8601 timestamps. Accept a
trailing `Z` or a numeric offset, convert to UTC, and emit
`YYYY-MM-DDTHH:MM:SSZ` with second precision.

## Errors, blocking, and quarantine

`migrate_tenant` raises `ValueError` with exactly one of these reason codes,
checked in this precedence order: `invalid_record` (not a dict, or schema
not 1, 2, or 3), `missing_field` (a required field absent or, for strings,
blank), `invalid_name` (slug would be empty), `invalid_plan`,
`invalid_region`, `invalid_status`, `invalid_seats`, `invalid_storage`,
`invalid_email`, `invalid_created_at`, `missing_trial_end` (v1 or v2 trial tenant
without `trial_ends_at`; a v3 trial record may omit it because the v3
shape does not carry it, and if present it is still validated), `invalid_trial_end`, `invalid_features` (not a
list of strings), `unknown_feature`, then the blocking reasons
`blocked_suspended`, `blocked_trial_expired` (trial end at or before
`now`), and `blocked_over_quota` (seats or storage strictly above the plan
limit; exactly at the limit is allowed).

In a batch, records failing validation go to `quarantined`, records with a
blocking reason go to `blocked`, and each such entry is exactly
`{"id": <lowercase id or empty string>, "reason": <code>}`. Blocked and
quarantined lists are sorted by id, then reason.

Duplicates are resolved after individual validation and blocking, among
eligible records only, in ascending id order: the first record with a given
id wins and later ones are quarantined as `duplicate_id`; then, among the
survivors, the first record with a given slug wins and later ones are
quarantined as `duplicate_slug`. A blocked record never claims its slug.

## Batch ordering, summary, and checkpoint resume

Migrated records are sorted by plan rank (enterprise, then pro, then free),
then slug, then id. The summary has exactly `total`, `migrated`, `blocked`,
`quarantined`, `noop`, and `skipped_checkpoint`. `noop` counts migrated
records whose `from_version` is 3 and is a subset of `migrated`.

A checkpoint is a dict with `completed_ids`; checkpoint ids are
normalized to stripped lowercase on intake and in the returned union. Records whose lowercase id is
already in `completed_ids` are skipped entirely: they appear in no list and
are counted in `skipped_checkpoint`. The returned checkpoint has exactly
`completed_ids`, the sorted union of the incoming ids and the ids migrated
in this run, so resuming a partial fleet migration never duplicates work.
Checkpoint ids that are not in the batch are preserved.

## Rollback

`rollback_plan` takes migrated records and returns entries in reverse input
order, skipping no-op records. Each entry is exactly `{"id": ..., "steps":
[...], "target_version": <from_version>}` where steps are the inverse steps
in reverse order, for example `["v3_to_v2", "v2_to_v1"]` for a v1 origin.

## Constraints

Deterministic output for identical input, no input mutation, no network, no
clock reads (the `now` argument is the only time source), no randomness,
standard library only, and no real customer data anywhere.

## Worked example

Migrating the first seed tenant at the default `now` produces a v3 record
with id `t-100`, slug `acme-corp`, plan `pro`, seats limit 50, storage
2.0 GB against a 500 GB limit, features `["audit_log", "sso"]`, steps
`["v1_to_v2", "v2_to_v3"]`, and a checksum over the canonical JSON of the
record without its migration block. The suspended seed tenant is blocked
with reason `blocked_suspended` and does not appear in the migrated list.
The verifier also exercises fleet scale behavior: a generated fleet of
1500 tenants migrated in two checkpointed halves must produce 1500 unique
tenant ids with no overlap between halves, and a mixed fleet of 400
records must satisfy the summary arithmetic exactly. A solution that is
correct on single records but loses ordering, uniqueness, or checkpoint
state at fleet scale will fail those checks.
