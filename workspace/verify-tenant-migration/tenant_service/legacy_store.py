"""Legacy fleet store holding schema v1 and v2 tenant records.

This is the source side of the migration. Records arrive as plain
dicts in their original shape, keyed by lowercase tenant id, and are
handed to the engine in stable id order so backfill batches are
reproducible. The store never mutates a record it was given; reads
return deep copies.
"""

import copy

from .errors import StoreError
from .schema import record_id, version_of


class LegacyStore:
    def __init__(self, records=None):
        self._rows = {}
        for record in records or []:
            self.put(record)

    def put(self, record):
        if not isinstance(record, dict):
            raise StoreError("legacy store only accepts record dicts")
        rid = record_id(record)
        if not rid:
            raise StoreError("legacy record has no tenant id")
        if version_of(record) not in (1, 2):
            raise StoreError("legacy store holds schema v1 and v2 only")
        self._rows[rid] = copy.deepcopy(record)
        return rid

    def get(self, tenant_id):
        row = self._rows.get(str(tenant_id).strip().lower())
        return copy.deepcopy(row) if row is not None else None

    def delete(self, tenant_id):
        return self._rows.pop(str(tenant_id).strip().lower(), None) is not None

    def ids(self):
        return sorted(self._rows)

    def scan(self, after_id=None, limit=None):
        """Return records in id order, optionally after a cursor id."""
        rows = []
        for rid in self.ids():
            if after_id is not None and rid <= after_id:
                continue
            rows.append(copy.deepcopy(self._rows[rid]))
            if limit is not None and len(rows) >= limit:
                break
        return rows

    def all_records(self):
        return self.scan()

    def counts_by_version(self):
        counts = {1: 0, 2: 0}
        for row in self._rows.values():
            counts[version_of(row)] += 1
        return counts

    def clear(self):
        self._rows.clear()

    def __len__(self):
        return len(self._rows)

    def __contains__(self, tenant_id):
        return str(tenant_id).strip().lower() in self._rows
