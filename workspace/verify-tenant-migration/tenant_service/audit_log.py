"""Append only audit trail for migration decisions.

Each entry records what happened to one tenant, which actor decided it,
and the injected timestamp of the run. The log is deliberately boring: a
list of dicts that serializes to JSON lines for the reconciler report and
for operator review after a cutover window.
"""

import json


class AuditLog:
    def __init__(self):
        self.entries = []
        self._sequence = 0

    def record(self, tenant_id, action, at, detail=None, actor="system"):
        self._sequence += 1
        entry = {
            "seq": self._sequence,
            "tenant_id": str(tenant_id).strip().lower(),
            "action": action,
            "at": at,
            "actor": actor,
            "detail": dict(detail or {}),
        }
        self.entries.append(entry)
        return entry

    def for_tenant(self, tenant_id):
        wanted = str(tenant_id).strip().lower()
        return [entry for entry in self.entries
                if entry["tenant_id"] == wanted]

    def actions(self):
        counts = {}
        for entry in self.entries:
            counts[entry["action"]] = counts.get(entry["action"], 0) + 1
        return counts

    def to_json_lines(self):
        return "".join(json.dumps(entry, sort_keys=True) + "\n"
                       for entry in self.entries)

    def __len__(self):
        return len(self.entries)
