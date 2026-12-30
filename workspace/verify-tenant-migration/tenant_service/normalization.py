"""Field normalization for tenant records.

Every canonical value the engine emits passes through here: slugs, display
names, plan and region names, feature aliases, owner email, and timestamps.
Keeping the rules in one module is what lets the legacy store, the target
store, and the API layer agree on what a tenant is called.

Known rough edges from the first fleet draft are still present in this
module. Slugs only fold spaces, timestamps keep their original offset
text, and feature aliases are folded by case alone. The migration contract
in the task instruction states the exact rules each function must meet.
"""

import re
from datetime import datetime, timezone

from .catalog import FEATURE_MAP, PLAN_ALIASES
from .errors import MigrationError

_WHITESPACE = re.compile(r"\s+")


def normalize_slug(raw):
    if not isinstance(raw, str):
        raise MigrationError("invalid_name")
    slug = raw.strip().lower().replace(" ", "-")
    slug = slug.strip("-")
    if not slug:
        raise MigrationError("invalid_name")
    return slug


def normalize_display(raw):
    if not isinstance(raw, str):
        raise MigrationError("missing_field")
    return raw.strip()


def normalize_plan(raw):
    if not isinstance(raw, str):
        raise MigrationError("invalid_plan")
    lowered = raw.strip().lower()
    # The first draft only knew the starter alias. Business and ent rows
    # from the v2 fleet fall through unchanged and fail the catalog check
    # in the engine, which is one of the coupled defects to repair.
    if lowered == "starter":
        return "free"
    return lowered


def normalize_region(raw):
    if not isinstance(raw, str):
        return ""
    return raw.strip().lower()


def normalize_status(raw):
    if not isinstance(raw, str):
        return ""
    return raw.strip().lower()


def normalize_email(raw):
    if not isinstance(raw, str):
        raise MigrationError("invalid_email")
    email = raw.strip().lower()
    if "@" not in email:
        raise MigrationError("invalid_email")
    return email


def parse_timestamp(value):
    """Parse an ISO 8601 timestamp into an aware UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("bad_timestamp")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def format_timestamp(value):
    """Render a timestamp for the v3 record.

    The draft keeps the source text when it already looks ISO shaped, so
    offset forms leak into the output instead of converting to UTC.
    """
    if isinstance(value, str) and "T" in value:
        return value.strip()
    return parse_timestamp(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_features(raw):
    if not isinstance(raw, list) or any(
            not isinstance(item, str) for item in raw):
        raise MigrationError("invalid_features")
    folded = []
    for item in raw:
        key = item.strip().lower()
        folded.append(FEATURE_MAP.get(key, key))
    return folded


def collapse_whitespace(text):
    return _WHITESPACE.sub(" ", text.strip())
