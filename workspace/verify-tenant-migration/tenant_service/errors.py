"""Reason codes and typed errors for the tenant migration service.

The public contract raises ValueError with a message that is exactly one
reason code. Internally the service raises MigrationError, a ValueError
subclass, so callers can catch the standard type while still reading the
machine readable code from the ``code`` attribute. Blocking codes mean
the record is well formed but must not cut over yet. Every other code
means the record itself is invalid and belongs in quarantine.
"""

BLOCKING_CODES = frozenset({
    "blocked_suspended",
    "blocked_trial_expired",
    "blocked_over_quota",
})

VALIDATION_CODES = frozenset({
    "invalid_record",
    "missing_field",
    "invalid_name",
    "invalid_plan",
    "invalid_region",
    "invalid_status",
    "invalid_seats",
    "invalid_storage",
    "invalid_email",
    "invalid_created_at",
    "missing_trial_end",
    "invalid_trial_end",
    "invalid_features",
    "unknown_feature",
})

DUPLICATE_CODES = frozenset({"duplicate_id", "duplicate_slug"})

ALL_CODES = BLOCKING_CODES | VALIDATION_CODES | DUPLICATE_CODES


class MigrationError(ValueError):
    """A ValueError whose message is exactly one contract reason code."""

    def __init__(self, code):
        if code not in ALL_CODES:
            raise AssertionError("unknown reason code: " + str(code))
        super().__init__(code)
        self.code = code

    @property
    def blocking(self):
        return self.code in BLOCKING_CODES


class StoreError(RuntimeError):
    """Raised when a tenant store cannot honour a write or a read."""


class IsolationError(RuntimeError):
    """Raised when a tenant context does not match the row being touched."""


class CutoverError(RuntimeError):
    """Raised when a cutover is attempted before its gate has opened."""


class PersistenceError(RuntimeError):
    """Raised when configured database or cache persistence fails."""


def is_blocking(code):
    return code in BLOCKING_CODES


def classify(code):
    if code in BLOCKING_CODES:
        return "blocked"
    return "quarantined"


def reason_summary():
    return {
        "blocking": sorted(BLOCKING_CODES),
        "validation": sorted(VALIDATION_CODES),
        "duplicate": sorted(DUPLICATE_CODES),
    }
