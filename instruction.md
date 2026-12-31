# SaaS multi-tenant large-scale migration and upgrade

You are migrating a synthetic SaaS tenant fleet from schema v1 and v2
to schema v3. The starter workspace holds a tenant service: the public
facade `workspace/verify-tenant-migration/migrate.py` delegates to the
`tenant_service` package, where normalization, validation, the cutover
gate, reconciliation, stores, dual write, backfill, database
persistence, cache, API, and CLI modules share state. Repair the
package so every behavior below holds exactly. Work only inside the
workspace. Do not read or depend on any test, solution, checkpoint,
audit, or verification directory; the verifier proves behavior with
its own fixtures and with live infrastructure checks.

The runtime drivers are locked in `requirements.lock`: pg8000 1.31.2
for Postgres and redis 5.2.1 for Redis, plus their transitive
dependencies. The Dockerfile installs that lock file for the api and verify
services and packages the starter workspace, `db/init`, `fixtures`,
and this instruction for those services. The compose stack runs
Postgres 16.4, Redis 7.2, an API service, and a verify service on
an internal bridge network. The solve service builds from the repository Dockerfile so the
requirements.lock dependencies are installed, is network
isolated, runs read only as a non root user with all capabilities
dropped, and mounts only the starter workspace.
The pure migration contract functions are deterministic and offline.
The service layer uses real Postgres, real Redis, and a real TCP HTTP
server when the environment configures them.

## Public API

The module `migrate.py` must expose these functions:

- `normalize_slug(raw)` returns a slug string or raises `ValueError`.
- `migrate_tenant(record, now="2026-01-01T00:00:00Z")` returns one v3
  record or raises `ValueError` whose message is exactly a reason
  code below.
- `migrate_batch(records, now="2026-01-01T00:00:00Z", checkpoint=None)`
  returns a dict with keys `migrated`, `blocked`, `quarantined`,
  `summary`, and `checkpoint`.
- `rollback_plan(migrated)` returns a list of rollback entries.
- `plan_migration(records, now="2026-01-01T00:00:00Z")` returns the
  batch result of a dry run plus a `dry_run` key set to `True`; it
  must not mutate its input records.
- `run_service_stack(records=None, now="2026-01-01T00:00:00Z",
  config=None, persist=False)` runs the service stack once and
  returns a report with the batch summary, health, HTTP probe,
  database probe, and cache probe.
- `serve(host=None, port=None, config=None)` serves the HTTP API with
  this facade module injected as the migration callback.

The CLI entry point is `python3 -B migrate.py` for a stack check, or
`python3 -B migrate.py serve --host 0.0.0.0 --port 8080` for the API.
Other CLI commands are `plan`, `migrate`, `rollback-plan`,
`reconcile`, and `describe-config`, each accepting the global `--now`
flag before the command name.

## HTTP service

The API service listens on TCP port 8080 inside the compose network
and exposes these routes:

- `GET /health` returns `status`, `database`, `cache`, `config`,
  `legacy_tenants`, `target_tenants`, and `audit_entries`. When
  Postgres is configured, health performs a real `SELECT 1` through
  pg8000. When Redis is configured, health performs a real Redis
  `PING`. Configured infrastructure that fails returns HTTP 503 with
  `status` set to `error`. Unconfigured infrastructure reports
  `not_configured`.
- `GET /catalog` returns the plan, region, status, and feature
  catalog plus the record schema summary.
- `POST /plan` accepts `records` and optional `now`, and returns the
  dry run batch result.
- `POST /migrate` accepts `records`, optional `now`, and optional
  `checkpoint`, and returns the batch result. Migrated tenants are
  written to the target store, mirrored through the dual write
  outbox, persisted to Postgres when configured, and cached in Redis
  when configured. Blocked and quarantined tenants are not persisted
  as v3 rows and are not cached as migrated tenants.
- `GET /tenants/{id}` returns one migrated tenant from the target
  store, the Redis cache, or Postgres, in that order, or HTTP 404.
- `POST /rollback-plan` accepts `migrated` and returns `plan`.
- `POST /reconcile` accepts `migrated` and returns the reconciliation
  report for the target store.

HTTP migration behavior must come through the injected or lazily
loaded facade callback, so the API and the public Python functions
cannot drift into two different contract implementations.

## Database and cache contract

The single database init script is `db/init/001_tenant_migration.sql`.
It creates the legacy v1 and v2 tables, the v3 target table with row
level security, the dual write outbox, migration checkpoints, the
migration audit table, indexes, and synthetic seed rows. It must run
without error on PostgreSQL 16.4.

When `PGHOST` is present, database code must connect with
`pg8000.dbapi` using `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, and
`PGPASSWORD`. Migrated rows go to `tenants_v3`. Because row level
security is forced on that table, each tenant write and tenant read
binds `app.tenant_id` for that tenant inside the transaction before
touching the row. Outbox events go to `dual_write_outbox`, audit
entries go to `migration_audit`, and the completed checkpoint union
goes to `migration_checkpoints`. Connections and cursors close in
finally blocks.

When `REDIS_HOST` is present, cache code must connect with
`redis.Redis` using `REDIS_HOST`, `REDIS_PORT`, and `REDIS_DB`.
Migrated tenant JSON is cached under `tenant:{id}` with a TTL, the
tenant id is added to the `tenants:index` set, reads use `GET`,
eviction uses `DELETE`, and health uses `PING`. A tenant payload that
is already cached byte for byte is not written again. Clients close
in finally blocks. A memory fallback is allowed only when no Redis
host is configured, for offline contract checks.

## Input shapes

A v1 record has `tenant_id`, `name`, `plan`, `region`, `schema` equal
to 1, `users`, `storage_mb`, `addons`, `status`, `created_at`, and
`owner_email`. Trial tenants also carry `trial_ends_at`.

A v2 record has `tenant_id`, `slug`, `display_name`, `plan`, `region`,
`schema` equal to 2, `seats_used`, `storage_gb`, `features`,
`status`, `created_at`, and `owner_email`. Trial tenants also carry
`trial_ends_at`.

A v3 record has `schema_version` equal to 3 plus the output fields
below. Migrating a valid v3 record is a no-op apart from recomputing
its checksum and setting its migration steps to an empty list with
`from_version` 3.

## Output shape

Each migrated record has exactly these keys: `id`, `slug`,
`display_name`, `plan`, `region`, `schema_version`, `seats_used`,
`seats_limit`, `storage_gb`, `storage_limit_gb`, `features`,
`status`, `created_at`, `owner_email`, and `migration`. The
`migration` value has exactly `from_version`, `steps`, and
`checksum`. Steps are `["v1_to_v2", "v2_to_v3"]` from v1,
`["v2_to_v3"]` from v2, and `[]` from v3. `schema_version` is 3. The
checksum is the SHA-256 hex digest of the canonical JSON encoding of
the record without the `migration` key, using sorted keys,
separators `(",", ":")`, and UTF-8 encoding.

## Normalization rules

Slug: apply Unicode NFKD decomposition, drop non-ASCII marks,
lowercase, replace every run of characters outside `a-z0-9` with one
hyphen, strip leading and trailing hyphens, truncate to 40
characters, then strip any trailing hyphen left by truncation. An
empty result raises `ValueError`. For v1 the slug comes from `name`;
for v2 and v3 the supplied slug is normalized the same way.
`display_name` is the v1 `name` or the v2 and v3 `display_name`,
stripped, with internal whitespace runs collapsed to one space. The
output `id` is the stripped lowercase `tenant_id` for v1 and v2, and
the stripped lowercase `id` for v3.

Plan: strip and lowercase. Aliases `starter` map to `free`,
`business` maps to `pro`, and `ent` maps to `enterprise`. Limits by
plan, as (seats_limit, storage_limit_gb), are free (5, 10), pro
(50, 500), and enterprise (1000, 10000).

Region: strip and lowercase. Only `eu-west`, `us-east`, and
`ap-south` are valid.

Status: strip and lowercase. Only `active`, `trial`, and `suspended`
are valid.

Seats: v1 `users` or v2 and v3 `seats_used` must be an integer
(booleans do not count) and at least 0. Storage: v1 `storage_mb`
divided by 1024, or v2 and v3 `storage_gb` as given; either way it
must be a finite number (booleans do not count), at least 0, and the
output `storage_gb` is rounded to 3 decimal places.

Features: v1 reads `addons`, v2 and v3 read `features`. The value
must be a list of strings. Each entry is stripped and lowercased,
then mapped: `sso` to `sso`, `audit` and `audit_log` to
`audit_log`, `api` and `api_access` to `api_access`,
`custom-domain` and `custom_domain` to `custom_domain`, and
`analytics` to `analytics`. Output features are deduplicated and
sorted. An unmapped entry is an error.

Email: strip, lowercase, and require one `@`, no whitespace, and a
dot in the domain part.

Dates: `created_at` and `trial_ends_at` are ISO 8601 timestamps.
Accept a trailing `Z` or a numeric offset, convert to UTC, and emit
`YYYY-MM-DDTHH:MM:SSZ` with second precision.

## Errors, blocking, and quarantine

`migrate_tenant` raises `ValueError` with exactly one of these
reason codes, checked in this precedence order: `invalid_record`
(not a dict, or schema not 1, 2, or 3), `missing_field` (a required
field absent or, for strings, blank), `invalid_name` (slug would be
empty), `invalid_plan`, `invalid_region`, `invalid_status`,
`invalid_seats`, `invalid_storage`, `invalid_email`,
`invalid_created_at`, `missing_trial_end` (v1 or v2 trial tenant
without `trial_ends_at`; a v3 trial record may omit it because the
v3 shape does not carry it, and if present it is still validated),
`invalid_trial_end`, `invalid_features` (not a list of strings),
`unknown_feature`, then the blocking reasons `blocked_suspended`,
`blocked_trial_expired` (trial end at or before `now`), and
`blocked_over_quota` (seats or storage strictly above the plan
limit; exactly at the limit is allowed).

In a batch, records failing validation go to `quarantined`, records
with a blocking reason go to `blocked`, and each such entry is
exactly `{"id": <lowercase id or empty string>, "reason": <code>}`.
Blocked and quarantined lists are sorted by id, then reason.

Duplicates are resolved after individual validation and blocking,
among eligible records only, in ascending id order: the first record
with a given id wins and later ones are quarantined as
`duplicate_id`; then, among the survivors, the first record with a
given slug wins and later ones are quarantined as `duplicate_slug`.
A blocked record never claims its slug.

## Batch ordering, summary, and checkpoint resume

Migrated records are sorted by plan rank (enterprise, then pro, then
free), then slug, then id. The summary has exactly `total`,
`migrated`, `blocked`, `quarantined`, `noop`, and
`skipped_checkpoint`. `noop` counts migrated records whose
`from_version` is 3 and is a subset of `migrated`.

A checkpoint is a dict with `completed_ids`; checkpoint ids are
normalized to stripped lowercase on intake and in the returned
union. Records whose lowercase id is already in `completed_ids` are
skipped entirely: they appear in no list and are counted in
`skipped_checkpoint`. The returned checkpoint has exactly
`completed_ids`, the sorted union of the incoming ids and the ids
migrated in this run, so resuming a partial fleet migration never
duplicates work. Checkpoint ids that are not in the batch are
preserved.

## Rollback

`rollback_plan` takes migrated records and returns entries in
reverse input order, skipping no-op records. Each entry is exactly
`{"id": ..., "steps": [...], "target_version": <from_version>}`
where steps are the inverse steps in reverse order, for example
`["v3_to_v2", "v2_to_v1"]` for a v1 origin.

## Constraints

Deterministic contract output for identical input, no input
mutation, no network access from the pure contract functions, no
clock reads for migration decisions (the `now` argument is the only
migration time source), no randomness in contract output, and no
real customer data anywhere. Imports in starter code are limited to
the Python standard library, the locked pg8000 and redis drivers,
the tenant_service package, and the migrate facade module itself.

## Worked example

Migrating the first seed tenant at the default `now` produces a v3
record with id `t-100`, slug `acme-corp`, plan `pro`, seats limit
50, storage 2.0 GB against a 500 GB limit, features
`["audit_log", "sso"]`, steps `["v1_to_v2", "v2_to_v3"]`, and a
checksum over the canonical JSON of the record without its migration
block. The suspended seed tenant is blocked with reason
`blocked_suspended` and does not appear in the migrated list. The
verifier also exercises fleet scale behavior: a generated fleet of
1500 tenants migrated in two checkpointed halves must produce 1500
unique tenant ids with no overlap between halves, and a mixed fleet
of 400 records must satisfy the summary arithmetic exactly. A
solution that is correct on single records but loses ordering,
uniqueness, or checkpoint state at fleet scale will fail those
checks.
