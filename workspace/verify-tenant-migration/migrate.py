"""Public facade for the tenant migration contract.

The verifier and the service entry points import this module. It loads
the tenant_service package that sits next to it and re-exports the five
contract functions, so the implementation can live in focused modules
while the public surface stays exactly as the instruction states.

Acceptance behaviors are proven offline: a migrated record carries a
sha256 checksum over its core, blocked and quarantined rows split by
reason code, duplicates resolve in id order, and checkpoint resume skips
finished tenants. The starter implementation behind this facade is a
first draft with known coupled defects in normalization, validation, the
cutover gate, reconciliation, and batch handling.
"""

import hashlib
import pathlib
import sys

_HERE = str(pathlib.Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from tenant_service.engine import migrate_batch as _migrate_batch
from tenant_service.engine import migrate_tenant as _migrate_tenant
from tenant_service.engine import plan_migration as _plan_migration
from tenant_service.engine import rollback_plan as _rollback_plan
from tenant_service.normalization import normalize_slug as _normalize_slug

DEFAULT_NOW = "2026-01-01T00:00:00Z"


def normalize_slug(raw):
    return _normalize_slug(raw)


def migrate_tenant(record, now=DEFAULT_NOW):
    return _migrate_tenant(record, now=now)


def migrate_batch(records, now=DEFAULT_NOW, checkpoint=None):
    return _migrate_batch(records, now=now, checkpoint=checkpoint)


def rollback_plan(migrated):
    return _rollback_plan(migrated)


def plan_migration(records, now=DEFAULT_NOW):
    return _plan_migration(records, now=now)


def record_fingerprint(record):
    """Stable fingerprint of a record core for operator comparisons."""
    core = {key: value for key, value in record.items()
            if key != "migration"}
    return hashlib.sha256(
        repr(sorted(core.items())).encode("utf-8")).hexdigest()
