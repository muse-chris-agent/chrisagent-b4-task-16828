"""Typed records that move between the stores and the migration engine.

The engine works on plain dicts at the public boundary because the task
contract is dict shaped. Inside the service, TenantRow and OutboxEvent
give the dual write coordinator and the backfill worker a checked
structure to pass around, with explicit conversion back to dicts for
storage and JSON.
"""

import copy
from dataclasses import dataclass, field


@dataclass
class TenantRow:
    tenant_id: str
    slug: str
    display_name: str
    plan: str
    region: str
    schema_version: int
    seats_used: int
    seats_limit: int
    storage_gb: float
    storage_limit_gb: int
    features: list = field(default_factory=list)
    status: str = "active"
    created_at: str = ""
    owner_email: str = ""

    def core_dict(self):
        return {
            "id": self.tenant_id,
            "slug": self.slug,
            "display_name": self.display_name,
            "plan": self.plan,
            "region": self.region,
            "schema_version": self.schema_version,
            "seats_used": self.seats_used,
            "seats_limit": self.seats_limit,
            "storage_gb": self.storage_gb,
            "storage_limit_gb": self.storage_limit_gb,
            "features": list(self.features),
            "status": self.status,
            "created_at": self.created_at,
            "owner_email": self.owner_email,
        }

    @classmethod
    def from_core(cls, core):
        return cls(
            tenant_id=core["id"],
            slug=core["slug"],
            display_name=core["display_name"],
            plan=core["plan"],
            region=core["region"],
            schema_version=core["schema_version"],
            seats_used=core["seats_used"],
            seats_limit=core["seats_limit"],
            storage_gb=core["storage_gb"],
            storage_limit_gb=core["storage_limit_gb"],
            features=list(core["features"]),
            status=core["status"],
            created_at=core["created_at"],
            owner_email=core["owner_email"],
        )

    @classmethod
    def from_record(cls, record):
        core = {key: value for key, value in record.items()
                if key != "migration"}
        return cls.from_core(core)

    def over_quota(self):
        return (self.seats_used > self.seats_limit
                or self.storage_gb > self.storage_limit_gb)


@dataclass
class OutboxEvent:
    event_id: str
    tenant_id: str
    kind: str
    payload: dict
    applied: bool = False
    attempts: int = 0

    def to_dict(self):
        return {
            "event_id": self.event_id,
            "tenant_id": self.tenant_id,
            "kind": self.kind,
            "payload": copy.deepcopy(self.payload),
            "applied": self.applied,
            "attempts": self.attempts,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            event_id=data["event_id"],
            tenant_id=data["tenant_id"],
            kind=data["kind"],
            payload=copy.deepcopy(data.get("payload", {})),
            applied=bool(data.get("applied", False)),
            attempts=int(data.get("attempts", 0)),
        )


@dataclass
class Checkpoint:
    completed_ids: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            return cls([])
        if not isinstance(data.get("completed_ids"), list):
            return cls([])
        cleaned = sorted({str(item).strip().lower()
                          for item in data["completed_ids"]
                          if str(item).strip()})
        return cls(cleaned)

    def merged(self, new_ids):
        return Checkpoint(sorted(set(self.completed_ids) | set(new_ids)))

    def to_dict(self):
        return {"completed_ids": list(self.completed_ids)}


@dataclass
class BatchSummary:
    total: int = 0
    migrated: int = 0
    blocked: int = 0
    quarantined: int = 0
    noop: int = 0
    skipped_checkpoint: int = 0

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            total=int(data.get("total", 0)),
            migrated=int(data.get("migrated", 0)),
            blocked=int(data.get("blocked", 0)),
            quarantined=int(data.get("quarantined", 0)),
            noop=int(data.get("noop", 0)),
            skipped_checkpoint=int(data.get("skipped_checkpoint", 0)),
        )

    def to_dict(self):
        return {
            "total": self.total,
            "migrated": self.migrated,
            "blocked": self.blocked,
            "quarantined": self.quarantined,
            "noop": self.noop,
            "skipped_checkpoint": self.skipped_checkpoint,
        }

    def balanced(self):
        return self.total == (self.migrated + self.blocked
                              + self.quarantined + self.skipped_checkpoint)
