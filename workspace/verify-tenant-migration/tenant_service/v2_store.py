"""Target store for migrated schema v3 tenant records.

The service generation that owns this store is the v2 platform, which is
why the module keeps the v2 name while the rows it holds are schema v3.
Writes are checked against the active tenant context when one is set, the
slug index is unique, and every row keeps its migration block so rollback
and reconciliation can read the provenance back.
"""

import copy

from .errors import StoreError
from .models import TenantRow
from .tenant_context import current_context


class TargetStore:
    def __init__(self):
        self._rows = {}
        self._slug_index = {}

    def put(self, record):
        if not isinstance(record, dict) or record.get("schema_version") != 3:
            raise StoreError("target store holds schema v3 records only")
        rid = str(record.get("id", "")).strip().lower()
        slug = record.get("slug", "")
        if not rid or not slug:
            raise StoreError("target record needs id and slug")
        ctx = current_context()
        if ctx is not None:
            ctx.check_row(rid)
        owner = self._slug_index.get(slug)
        if owner is not None and owner != rid:
            raise StoreError("slug {} already owned by {}".format(slug, owner))
        previous = self._rows.get(rid)
        if previous is not None and previous["slug"] != slug:
            self._slug_index.pop(previous["slug"], None)
        self._rows[rid] = copy.deepcopy(record)
        self._slug_index[slug] = rid
        return rid

    def get(self, tenant_id):
        row = self._rows.get(str(tenant_id).strip().lower())
        return copy.deepcopy(row) if row is not None else None

    def get_by_slug(self, slug):
        rid = self._slug_index.get(slug)
        return self.get(rid) if rid else None

    def row(self, tenant_id):
        record = self.get(tenant_id)
        if record is None:
            return None
        core = {key: value for key, value in record.items()
                if key != "migration"}
        return TenantRow.from_core(core)

    def delete(self, tenant_id):
        rid = str(tenant_id).strip().lower()
        row = self._rows.pop(rid, None)
        if row is None:
            return False
        self._slug_index.pop(row["slug"], None)
        return True

    def ids(self):
        return sorted(self._rows)

    def slugs(self):
        return sorted(self._slug_index)

    def all_records(self):
        return [copy.deepcopy(self._rows[rid]) for rid in self.ids()]

    def __len__(self):
        return len(self._rows)

    def __contains__(self, tenant_id):
        return str(tenant_id).strip().lower() in self._rows
