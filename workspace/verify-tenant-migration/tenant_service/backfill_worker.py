"""Backfill worker that migrates the legacy fleet in checkpointed batches.

The worker scans the legacy store in id order, hands each page to the
migration callback with the running checkpoint, and writes migrated
rows to the target store under their own tenant context. Blocked and
quarantined rows are reported, never written. Resuming with the
returned checkpoint skips finished tenants, which is what makes a
multi hour fleet backfill safe to interrupt.
"""

from .audit_log import AuditLog
from .models import Checkpoint
from .tenant_context import system_scope, tenant_scope


class BackfillWorker:
    def __init__(self, legacy_store, target_store, engine, audit=None,
                 batch_size=250):
        self.legacy = legacy_store
        self.target = target_store
        self.engine = engine
        self.audit = audit if audit is not None else AuditLog()
        self.batch_size = batch_size

    def run_page(self, records, now, checkpoint, actor="backfill"):
        if isinstance(checkpoint, Checkpoint):
            checkpoint_data = checkpoint.to_dict()
        else:
            checkpoint_data = Checkpoint.from_dict(checkpoint).to_dict()
        result = self.engine.migrate_batch(
            records, now=now, checkpoint=checkpoint_data)
        for record in result["migrated"]:
            with tenant_scope(record["id"], actor=actor):
                self.target.put(record)
            self.audit.record(record["id"], "backfilled", now,
                              {"slug": record["slug"]}, actor=actor)
        for entry in result["blocked"]:
            self.audit.record(entry["id"], "blocked", now,
                              {"reason": entry["reason"]}, actor=actor)
        for entry in result["quarantined"]:
            self.audit.record(entry["id"], "quarantined", now,
                              {"reason": entry["reason"]}, actor=actor)
        return result

    def run_all(self, now, checkpoint=None, actor="backfill"):
        checkpoint = checkpoint or Checkpoint()
        if not isinstance(checkpoint, Checkpoint):
            checkpoint = Checkpoint.from_dict(checkpoint)
        totals = {"total": 0, "migrated": 0, "blocked": 0,
                  "quarantined": 0, "noop": 0, "skipped_checkpoint": 0}
        cursor = None
        with system_scope(actor=actor):
            while True:
                page = self.legacy.scan(after_id=cursor,
                                        limit=self.batch_size)
                if not page:
                    break
                cursor = self._page_cursor(page)
                result = self.run_page(page, now, checkpoint, actor=actor)
                checkpoint = Checkpoint.from_dict(result["checkpoint"])
                for key in totals:
                    totals[key] += result["summary"][key]
                if len(page) < self.batch_size:
                    break
        return {"summary": totals, "checkpoint": checkpoint.to_dict()}

    @staticmethod
    def _page_cursor(page):
        last = page[-1]
        raw = last.get("tenant_id", last.get("id", ""))
        return str(raw).strip().lower()

    def remaining(self, checkpoint):
        if not isinstance(checkpoint, Checkpoint):
            checkpoint = Checkpoint.from_dict(checkpoint)
        done = set(checkpoint.completed_ids)
        return [rid for rid in self.legacy.ids() if rid not in done]
