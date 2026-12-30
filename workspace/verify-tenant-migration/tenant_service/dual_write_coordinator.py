"""Dual write coordinator for the cutover window.

While the fleet migrates, tenant writes land in the legacy store and
are mirrored into the target store through an outbox. Each mirror
write is an OutboxEvent with a deterministic id derived from the
tenant id and a sequence number, so replaying the outbox after a
crash applies the same event twice without creating a second tenant.
The coordinator records every step in the audit log under the tenant
context of the row.
"""

import copy
import hashlib

from .audit_log import AuditLog
from .errors import StoreError
from .models import OutboxEvent
from .schema import version_of
from .tenant_context import tenant_scope


class DualWriteCoordinator:
    def __init__(self, legacy_store, target_store, audit=None, enabled=True):
        self.legacy = legacy_store
        self.target = target_store
        self.audit = audit if audit is not None else AuditLog()
        self.enabled = enabled
        self.outbox = []
        self._sequence = 0

    def _event_id(self, tenant_id, kind):
        self._sequence += 1
        seed = "{}:{}:{}".format(tenant_id, kind, self._sequence)
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]

    def mirror_migrated(self, migrated, at, legacy_record=None,
                        actor="dual-write"):
        rid = str(migrated["id"]).strip().lower()
        if legacy_record is not None and version_of(legacy_record) in (1, 2):
            self.legacy.put(legacy_record)
        event = OutboxEvent(
            event_id=self._event_id(rid, "tenant_mirrored"),
            tenant_id=rid,
            kind="tenant_mirrored",
            payload=copy.deepcopy(migrated),
        )
        self.outbox.append(event)
        if self.enabled:
            self.apply_event(event, at=at, actor=actor)
        self.audit.record(rid, "dual_write", at,
                          {"event_id": event.event_id,
                           "applied": event.applied}, actor=actor)
        return event

    def write_legacy(self, record, migrated, at, actor="dual-write"):
        """Store the legacy row and mirror its migrated form to target."""
        return self.mirror_migrated(
            migrated, at=at, legacy_record=record, actor=actor)

    def apply_event(self, event, at, actor="dual-write"):
        if event.applied:
            return event
        event.attempts += 1
        with tenant_scope(event.tenant_id, actor=actor):
            self.target.put(copy.deepcopy(event.payload))
        event.applied = True
        self.audit.record(event.tenant_id, "outbox_applied", at,
                          {"event_id": event.event_id,
                           "attempts": event.attempts}, actor=actor)
        return event

    def replay_pending(self, at, actor="dual-write"):
        applied = 0
        for event in self.outbox:
            if not event.applied:
                self.apply_event(event, at=at, actor=actor)
                applied += 1
        return applied

    def pending(self):
        return [event for event in self.outbox if not event.applied]

    def events(self):
        return [event.to_dict() for event in self.outbox]

    def verify_mirror(self, tenant_id):
        rid = str(tenant_id).strip().lower()
        if rid not in self.legacy and rid not in self.target:
            raise StoreError("tenant {} missing from both stores".format(rid))
        return rid in self.target
