"""SaaS multi-tenant migration service package.

Layers, from the contract surface inward: the migrate facade
re-exports the engine, the engine orchestrates validation,
normalization, the cutover gate, and reconciliation, and the stores,
dual write coordinator, backfill worker, database adapter, cache,
API, and CLI sit on top of those primitives. The contract modules are
offline and deterministic. Infrastructure modules that touch Postgres
or Redis live behind explicit construction in the entry points.
"""

from .engine import (DEFAULT_NOW, migrate_batch, migrate_tenant,
                     plan_migration, rollback_plan)
from .errors import MigrationError
from .normalization import normalize_slug

__all__ = [
    "DEFAULT_NOW",
    "MigrationError",
    "migrate_batch",
    "migrate_tenant",
    "normalize_slug",
    "plan_migration",
    "rollback_plan",
]
