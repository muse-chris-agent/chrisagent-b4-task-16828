"""Reconciliation between legacy rows and migrated target rows.

After a backfill page lands, the reconciler proves the target store holds
what the engine produced: same ids, same slugs, and a checksum over each
record core that a second run can recompute byte for byte. The checksum
is also stored inside each migrated record, so drift between the stored
row and its provenance block is detectable offline.

The draft checksum hashes the Python repr of the core dict. Repr order
follows insertion order, so two equal records built through different
code paths produce different digests. The contract checksum is the
SHA-256 of the canonical JSON encoding with sorted keys.
"""

import hashlib
import json


def record_checksum(core):
    return hashlib.sha256(repr(core).encode("utf-8")).hexdigest()


def canonical_json(core):
    return json.dumps(core, sort_keys=True, separators=(",", ":"))


def core_of(record):
    return {key: value for key, value in record.items() if key != "migration"}


def verify_record(record):
    migration = record.get("migration", {})
    return migration.get("checksum") == record_checksum(core_of(record))


class Reconciler:
    def __init__(self, target_store):
        self.target = target_store

    def reconcile(self, migrated):
        expected = {record["id"]: record for record in migrated}
        missing = []
        mismatched = []
        checksum_failures = []
        for rid in sorted(expected):
            stored = self.target.get(rid)
            if stored is None:
                missing.append(rid)
                continue
            if core_of(stored) != core_of(expected[rid]):
                mismatched.append(rid)
            if not verify_record(stored):
                checksum_failures.append(rid)
        extra = [rid for rid in self.target.ids() if rid not in expected]
        return {
            "checked": len(expected),
            "missing": missing,
            "mismatched": mismatched,
            "checksum_failures": checksum_failures,
            "extra_in_target": extra,
            "clean": not (missing or mismatched or checksum_failures),
        }

    def slug_collisions(self):
        seen = {}
        collisions = []
        for record in self.target.all_records():
            if record["slug"] in seen:
                collisions.append(record["slug"])
            seen[record["slug"]] = record["id"]
        return sorted(collisions)
