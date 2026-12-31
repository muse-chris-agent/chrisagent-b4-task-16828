"""Synthetic seed fleet loading and generation.

The seed fixture holds three hand written tenants that exercise the
worked example. For scale checks this module can also generate a
deterministic fleet of any size from arithmetic alone, with no clock
and no entropy source, so two runs always produce the same records.
All addresses use the example.test domain and no real customer data.
"""

import json
import os
import pathlib

PLANS = [("free", 3, 5120), ("pro", 20, 102400),
         ("enterprise", 300, 1048576)]
REGIONS = ["eu-west", "us-east", "ap-south"]


def default_seed_path():
    candidates = []
    fixtures_dir = os.environ.get("FIXTURES_DIR", "")
    if fixtures_dir:
        candidates.append(pathlib.Path(fixtures_dir) / "seed.json")
    here = pathlib.Path(__file__).resolve()
    candidates.append(here.parents[1] / "fixtures" / "seed.json")
    if len(here.parents) > 3:
        candidates.append(here.parents[3] / "fixtures" / "seed.json")
    candidates.append(pathlib.Path.cwd() / "fixtures" / "seed.json")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def load_seed(path=None):
    seed_path = pathlib.Path(path) if path is not None else default_seed_path()
    if path is None and not seed_path.exists():
        return generate_fleet(3)
    data = json.loads(seed_path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data.get("records", [])
    return data


def generate_fleet(count, start=0):
    fleet = []
    for offset in range(count):
        index = start + offset
        plan, users, storage_mb = PLANS[index % len(PLANS)]
        fleet.append({
            "tenant_id": "T-{:04d}".format(index),
            "name": "Tenant {:04d}".format(index),
            "plan": plan,
            "region": REGIONS[index % len(REGIONS)],
            "schema": 1,
            "users": users,
            "storage_mb": storage_mb,
            "addons": ["sso"],
            "status": "active",
            "created_at": "2024-01-02T03:04:05Z",
            "owner_email": "ops{:04d}@example.test".format(index),
        })
    return fleet


def mixed_fleet(count):
    """Deterministic mixed fleet with blocked and invalid rows mixed in."""
    fleet = generate_fleet(count)
    for index, record in enumerate(fleet):
        if index % 17 == 0:
            record["status"] = "suspended"
        if index % 23 == 0:
            record["plan"] = "gold"
        if index % 29 == 0:
            record["users"] = 9000
    return fleet
