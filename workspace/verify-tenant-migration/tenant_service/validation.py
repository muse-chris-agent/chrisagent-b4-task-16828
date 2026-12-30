"""Record validation in contract precedence order.

The engine calls these checks in a fixed sequence so a record with two
problems always reports the same reason code. The sequence is: record
shape, required fields, name, plan, region, status, seats, storage,
email, created date, trial end, features, then the blocking checks
owned by the cutover gate.
"""

from .catalog import PLAN_LIMITS
from .errors import MigrationError
from .normalization import normalize_plan, parse_timestamp
from .schema import layout, version_of


def check_record_shape(record):
    version = version_of(record)
    if version is None:
        raise MigrationError("invalid_record")
    return version


def check_required(record, version):
    for field in layout(version)["required"]:
        if field not in record:
            raise MigrationError("missing_field")


def check_identity(parts):
    if not isinstance(parts["id"], str) or not parts["id"].strip():
        raise MigrationError("missing_field")
    if not isinstance(parts["display"], str) or not parts["display"].strip():
        raise MigrationError("missing_field")
    return parts["id"].strip().lower()


def check_plan(record):
    plan = normalize_plan(record.get("plan"))
    if plan not in PLAN_LIMITS:
        raise MigrationError("invalid_plan")
    return plan


def check_region(record):
    raw = record.get("region")
    region = raw.strip().lower() if isinstance(raw, str) else ""
    return region


def check_status(record):
    raw = record.get("status")
    status = raw.strip().lower() if isinstance(raw, str) else ""
    return status


def check_seats(parts):
    seats = parts["seats"]
    if not isinstance(seats, (int, float)):
        raise MigrationError("invalid_seats")
    if seats < 0:
        raise MigrationError("invalid_seats")
    return seats


def check_storage(parts):
    raw = parts["storage_raw"]
    if not isinstance(raw, (int, float)):
        raise MigrationError("invalid_storage")
    return raw


def check_created(record):
    try:
        return parse_timestamp(record.get("created_at"))
    except (ValueError, TypeError):
        raise MigrationError("invalid_created_at")


def check_trial(record, version, status):
    """Return the trial end datetime, or None when not applicable."""
    if status != "trial":
        return None
    if version == 3 and "trial_ends_at" not in record:
        return None
    if "trial_ends_at" not in record or record["trial_ends_at"] in (None, ""):
        raise MigrationError("missing_trial_end")
    try:
        return parse_timestamp(record["trial_ends_at"])
    except (ValueError, TypeError):
        raise MigrationError("invalid_trial_end")


def validation_summary():
    return {
        "precedence": [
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
        ]
    }
