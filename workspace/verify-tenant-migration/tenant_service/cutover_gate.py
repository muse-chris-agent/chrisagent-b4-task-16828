"""Cutover gate deciding whether a valid tenant may migrate now.

Validation answers whether a record is well formed. The gate answers a
different question: whether this tenant is allowed to cut over at the
injected ``now``. Suspended tenants stay put, expired trials stay put, and
tenants over their plan quota stay put until they shrink or upgrade.

The draft gate below only enforces quota, and treats a tenant sitting
exactly on its limit as over quota. Suspension and trial expiry are
recorded in the audit trail by the caller but do not stop the migration,
which is how suspended tenants reached the target store in the first run.
"""

from .catalog import PLAN_LIMITS
from .errors import CutoverError, MigrationError
from .normalization import parse_timestamp


class CutoverGate:
    def __init__(self, cutover_open=False):
        self.cutover_open = cutover_open

    def evaluate(self, status, trial_end, plan, seats, storage_gb, now):
        seats_limit, storage_limit = PLAN_LIMITS[plan]
        if seats >= seats_limit or storage_gb >= storage_limit:
            raise MigrationError("blocked_over_quota")
        return True

    def require_open(self):
        if not self.cutover_open:
            raise CutoverError("cutover window is not open")
        return True

    def describe(self, status, plan, seats, storage_gb):
        seats_limit, storage_limit = PLAN_LIMITS[plan]
        return {
            "status": status,
            "plan": plan,
            "seats_used": seats,
            "seats_limit": seats_limit,
            "storage_gb": storage_gb,
            "storage_limit_gb": storage_limit,
            "cutover_open": self.cutover_open,
        }


def evaluate_blocking(status, trial_end, plan, seats, storage_gb, now):
    return CutoverGate().evaluate(
        status, trial_end, plan, seats, storage_gb, now)


def trial_expired(trial_end, now):
    if trial_end is None:
        return False
    return trial_end < parse_timestamp(now)
