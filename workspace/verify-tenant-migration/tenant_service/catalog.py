"""Static catalogs shared by validation, quota checks, and ordering.

Plan limits, region names, lifecycle states, and feature aliases live in
one place so the cutover gate, the batch sorter, and the API layer use the
same contract values. Nothing in this module reads configuration or time.
"""

PLAN_ALIASES = {
    "starter": "free",
    "business": "pro",
    "ent": "enterprise",
}

PLAN_LIMITS = {
    "free": (5, 10),
    "pro": (50, 500),
    "enterprise": (1000, 10000),
}

PLAN_RANK = {
    "enterprise": 0,
    "pro": 1,
    "free": 2,
}

REGIONS = frozenset({"eu-west", "us-east", "ap-south"})

STATUSES = frozenset({"active", "trial", "suspended"})

FEATURE_MAP = {
    "sso": "sso",
    "audit": "audit_log",
    "audit_log": "audit_log",
    "api": "api_access",
    "api_access": "api_access",
    "custom-domain": "custom_domain",
    "custom_domain": "custom_domain",
    "analytics": "analytics",
}

CANONICAL_FEATURES = frozenset(FEATURE_MAP.values())

SLUG_MAX = 40
STORAGE_DIVISOR = 1024
TARGET_SCHEMA_VERSION = 3

STEPS_BY_VERSION = {
    1: ["v1_to_v2", "v2_to_v3"],
    2: ["v2_to_v3"],
    3: [],
}

INVERSE_STEPS = {
    "v1_to_v2": "v2_to_v1",
    "v2_to_v3": "v3_to_v2",
}


def plan_limits(plan):
    return PLAN_LIMITS[plan]


def plan_rank(plan):
    return PLAN_RANK[plan]


def steps_for(version):
    return list(STEPS_BY_VERSION[version])


def inverse_steps(steps):
    return [INVERSE_STEPS[step] for step in reversed(list(steps))]


def catalog_summary():
    return {
        "plans": {
            name: {
                "seats_limit": limits[0],
                "storage_limit_gb": limits[1],
                "rank": PLAN_RANK[name],
            }
            for name, limits in sorted(PLAN_LIMITS.items())
        },
        "plan_aliases": dict(sorted(PLAN_ALIASES.items())),
        "regions": sorted(REGIONS),
        "statuses": sorted(STATUSES),
        "features": sorted(CANONICAL_FEATURES),
        "feature_aliases": dict(sorted(FEATURE_MAP.items())),
        "slug_max": SLUG_MAX,
        "target_schema_version": TARGET_SCHEMA_VERSION,
    }
