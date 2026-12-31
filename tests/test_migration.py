"""Behavior tests for the tenant migration contract."""

import copy
import hashlib
import importlib.util
import json
import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = pathlib.Path(os.environ.get(
    "APP_DIR", ROOT / "workspace" / "verify-tenant-migration"))


def load_module():
    spec = importlib.util.spec_from_file_location(
        "migrate_under_test", APP_DIR / "migrate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m = load_module()
NOW = "2026-01-01T00:00:00Z"


def v1(**over):
    record = {
        "tenant_id": "T-001", "name": "Acme Corp", "plan": "PRO",
        "region": "eu-west", "schema": 1, "users": 12, "storage_mb": 2048,
        "addons": ["SSO", " audit ", "sso"], "status": "active",
        "created_at": "2024-01-02T03:04:05Z",
        "owner_email": "Ops@Example.Test",
    }
    record.update(over)
    return record


def v2(**over):
    record = {
        "tenant_id": "T-002", "slug": "Beta Labs", "display_name": "Beta  Labs",
        "plan": "business", "region": "US-EAST", "schema": 2, "seats_used": 9,
        "storage_gb": 12.3456, "features": ["api", "analytics"],
        "status": "active", "created_at": "2025-06-01T12:00:00+02:00",
        "owner_email": "Team@Beta.Example.Test",
    }
    record.update(over)
    return record


class SlugTests(unittest.TestCase):
    def test_slug_basic(self):
        self.assertEqual(m.normalize_slug("  Acme   Corp! "), "acme-corp")

    def test_slug_unicode_accents(self):
        self.assertEqual(m.normalize_slug("Cafe\u0301 Labs"), "cafe-labs")
        self.assertEqual(m.normalize_slug("Z\u00fcrich Systems"), "zurich-systems")

    def test_slug_truncates_to_40_without_trailing_hyphen(self):
        slug = m.normalize_slug("a" * 39 + " bbbb")
        self.assertEqual(slug, "a" * 39)
        self.assertEqual(len(m.normalize_slug("x" * 80)), 40)

    def test_slug_empty_raises(self):
        with self.assertRaises(ValueError):
            m.normalize_slug("!!! ---")
        with self.assertRaises(ValueError):
            m.normalize_slug(None)


class SingleTenantTests(unittest.TestCase):
    def test_v1_full_migration(self):
        out = m.migrate_tenant(v1(), now=NOW)
        self.assertEqual(out["id"], "t-001")
        self.assertEqual(out["slug"], "acme-corp")
        self.assertEqual(out["display_name"], "Acme Corp")
        self.assertEqual(out["plan"], "pro")
        self.assertEqual(out["seats_limit"], 50)
        self.assertEqual(out["storage_gb"], 2.0)
        self.assertEqual(out["storage_limit_gb"], 500)
        self.assertEqual(out["features"], ["audit_log", "sso"])
        self.assertEqual(out["owner_email"], "ops@example.test")
        self.assertEqual(out["schema_version"], 3)
        self.assertEqual(out["migration"]["from_version"], 1)
        self.assertEqual(out["migration"]["steps"], ["v1_to_v2", "v2_to_v3"])
        self.assertEqual(len(out), 15)

    def test_checksum_is_canonical(self):
        out = m.migrate_tenant(v1(), now=NOW)
        core = {k: v for k, v in out.items() if k != "migration"}
        expected = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(out["migration"]["checksum"], expected)
        changed = m.migrate_tenant(v1(users=13), now=NOW)
        self.assertNotEqual(changed["migration"]["checksum"], expected)

    def test_v2_migration_and_offset_date(self):
        out = m.migrate_tenant(v2(), now=NOW)
        self.assertEqual(out["slug"], "beta-labs")
        self.assertEqual(out["display_name"], "Beta Labs")
        self.assertEqual(out["plan"], "pro")
        self.assertEqual(out["region"], "us-east")
        self.assertEqual(out["storage_gb"], 12.346)
        self.assertEqual(out["features"], ["analytics", "api_access"])
        self.assertEqual(out["created_at"], "2025-06-01T10:00:00Z")
        self.assertEqual(out["migration"]["steps"], ["v2_to_v3"])

    def test_plan_aliases_and_limits(self):
        free = m.migrate_tenant(v1(plan="starter", users=5, storage_mb=10240), now=NOW)
        self.assertEqual((free["plan"], free["seats_limit"],
                          free["storage_limit_gb"]), ("free", 5, 10))
        ent = m.migrate_tenant(v1(plan="ent", users=1000, storage_mb=10240000), now=NOW)
        self.assertEqual((ent["plan"], ent["seats_limit"],
                          ent["storage_limit_gb"]), ("enterprise", 1000, 10000))

    def test_at_limit_is_allowed_over_limit_blocked(self):
        m.migrate_tenant(v1(users=50, storage_mb=512000), now=NOW)
        with self.assertRaises(ValueError) as ctx:
            m.migrate_tenant(v1(users=51), now=NOW)
        self.assertEqual(str(ctx.exception), "blocked_over_quota")
        with self.assertRaises(ValueError) as ctx:
            m.migrate_tenant(v1(storage_mb=512001), now=NOW)
        self.assertEqual(str(ctx.exception), "blocked_over_quota")

    def test_suspended_and_trial_blocking(self):
        with self.assertRaises(ValueError) as ctx:
            m.migrate_tenant(v1(status="suspended"), now=NOW)
        self.assertEqual(str(ctx.exception), "blocked_suspended")
        with self.assertRaises(ValueError) as ctx:
            m.migrate_tenant(v1(status="trial",
                                trial_ends_at="2026-01-01T00:00:00Z"), now=NOW)
        self.assertEqual(str(ctx.exception), "blocked_trial_expired")
        ok = m.migrate_tenant(v1(status="trial",
                                 trial_ends_at="2026-01-01T00:00:01Z"), now=NOW)
        self.assertEqual(ok["status"], "trial")

    def test_validation_reason_codes(self):
        cases = [
            ({"schema": 9}, "invalid_record"),
            ({"name": "  "}, "missing_field"),
            ({"plan": "   "}, "missing_field"),
            ({"region": ""}, "missing_field"),
            ({"owner_email": " "}, "missing_field"),
            ({"created_at": "  "}, "missing_field"),
            ({"name": "!!!"}, "invalid_name"),
            ({"plan": "gold"}, "invalid_plan"),
            ({"region": "moon-1"}, "invalid_region"),
            ({"status": "pending"}, "invalid_status"),
            ({"users": True}, "invalid_seats"),
            ({"users": -1}, "invalid_seats"),
            ({"users": 1.5}, "invalid_seats"),
            ({"storage_mb": -5}, "invalid_storage"),
            ({"storage_mb": "lots"}, "invalid_storage"),
            ({"owner_email": "not-an-email"}, "invalid_email"),
            ({"owner_email": "a@b"}, "invalid_email"),
            ({"created_at": "yesterday"}, "invalid_created_at"),
            ({"status": "trial"}, "missing_trial_end"),
            ({"status": "trial", "trial_ends_at": "soon"}, "invalid_trial_end"),
            ({"addons": "sso"}, "invalid_features"),
            ({"addons": [42]}, "invalid_features"),
            ({"addons": ["teleport"]}, "unknown_feature"),
        ]
        for over, reason in cases:
            with self.subTest(reason=reason, over=over):
                with self.assertRaises(ValueError) as ctx:
                    m.migrate_tenant(v1(**over), now=NOW)
                self.assertEqual(str(ctx.exception), reason)

    def test_validation_precedence(self):
        with self.assertRaises(ValueError) as ctx:
            m.migrate_tenant(v1(plan="gold", region="moon-1"), now=NOW)
        self.assertEqual(str(ctx.exception), "invalid_plan")
        with self.assertRaises(ValueError) as ctx:
            m.migrate_tenant(v1(status="suspended", users=9999), now=NOW)
        self.assertEqual(str(ctx.exception), "blocked_suspended")

    def test_feature_aliases_dedup_sorted(self):
        out = m.migrate_tenant(v1(addons=[
            "custom-domain", "custom_domain", "API", "api_access",
            "analytics", "audit_log"]), now=NOW)
        self.assertEqual(out["features"],
                         ["analytics", "api_access", "audit_log", "custom_domain"])

    def test_v3_noop_idempotent(self):
        once = m.migrate_tenant(v1(), now=NOW)
        twice = m.migrate_tenant(copy.deepcopy(once), now=NOW)
        self.assertEqual(twice["migration"]["steps"], [])
        self.assertEqual(twice["migration"]["from_version"], 3)
        self.assertEqual(twice["migration"]["checksum"],
                         once["migration"]["checksum"])
        core_once = {k: v for k, v in once.items() if k != "migration"}
        core_twice = {k: v for k, v in twice.items() if k != "migration"}
        self.assertEqual(core_once, core_twice)

    def test_all_regions_valid(self):
        for region in ("eu-west", "us-east", "ap-south"):
            self.assertEqual(m.migrate_tenant(v1(region=region), now=NOW)["region"], region)

    def test_v3_trial_noop_without_trial_end(self):
        trial = m.migrate_tenant(v1(status="trial",
                                    trial_ends_at="2026-06-01T00:00:00Z"), now=NOW)
        self.assertNotIn("trial_ends_at", trial)
        again = m.migrate_tenant(copy.deepcopy(trial), now=NOW)
        self.assertEqual(again["migration"]["steps"], [])
        self.assertEqual(again["status"], "trial")


    def test_schema_and_numeric_edge_cases(self):
        with self.assertRaises(ValueError) as ctx:
            m.migrate_tenant(v1(schema=True), now=NOW)
        self.assertEqual(str(ctx.exception), "invalid_record")
        for bad_storage in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(storage=bad_storage):
                with self.assertRaises(ValueError) as ctx:
                    m.migrate_tenant(v1(storage_mb=bad_storage), now=NOW)
                self.assertEqual(str(ctx.exception), "invalid_storage")
        with self.assertRaises(ValueError) as ctx:
            m.migrate_tenant(
                v1(status="trial", trial_ends_at="   "), now=NOW)
        self.assertEqual(str(ctx.exception), "missing_trial_end")

    def test_input_not_mutated(self):
        record = v1()
        snapshot = copy.deepcopy(record)
        m.migrate_tenant(record, now=NOW)
        self.assertEqual(record, snapshot)


class BatchTests(unittest.TestCase):
    def fleet(self):
        return [
            v1(tenant_id="T-010", name="Free One", plan="free", users=2,
               storage_mb=1024),
            v1(tenant_id="T-011", name="Pro One", plan="pro"),
            v1(tenant_id="T-012", name="Ent One", plan="enterprise", users=100),
            v1(tenant_id="T-013", name="Pro Alpha", plan="pro"),
        ]

    def test_batch_ordering_by_plan_then_slug(self):
        result = m.migrate_batch(self.fleet(), now=NOW)
        self.assertEqual([r["slug"] for r in result["migrated"]],
                         ["ent-one", "pro-alpha", "pro-one", "free-one"])
        self.assertEqual(result["summary"], {
            "total": 4, "migrated": 4, "blocked": 0, "quarantined": 0,
            "noop": 0, "skipped_checkpoint": 0})
        self.assertEqual(result["checkpoint"]["completed_ids"],
                         ["t-010", "t-011", "t-012", "t-013"])

    def test_batch_blocked_and_quarantined_split(self):
        records = [
            v1(tenant_id="T-020", name="Good One"),
            v1(tenant_id="T-021", name="Sleepy", status="suspended"),
            v1(tenant_id="T-022", name="Broken", plan="gold"),
            "not a record",
        ]
        result = m.migrate_batch(records, now=NOW)
        self.assertEqual([r["id"] for r in result["migrated"]], ["t-020"])
        self.assertEqual(result["blocked"],
                         [{"id": "t-021", "reason": "blocked_suspended"}])
        self.assertEqual(result["quarantined"], [
            {"id": "", "reason": "invalid_record"},
            {"id": "t-022", "reason": "invalid_plan"}])
        self.assertEqual(result["summary"]["total"], 4)

    def test_duplicate_slug_first_id_wins(self):
        records = [
            v1(tenant_id="T-031", name="Acme Corp"),
            v1(tenant_id="T-030", name="Acme-Corp"),
        ]
        result = m.migrate_batch(records, now=NOW)
        self.assertEqual([r["id"] for r in result["migrated"]], ["t-030"])
        self.assertEqual(result["quarantined"],
                         [{"id": "t-031", "reason": "duplicate_slug"}])

    def test_duplicate_id_quarantined(self):
        records = [v1(tenant_id="T-040", name="First"),
                   v1(tenant_id="t-040", name="Second")]
        result = m.migrate_batch(records, now=NOW)
        self.assertEqual(len(result["migrated"]), 1)
        self.assertEqual(result["quarantined"],
                         [{"id": "t-040", "reason": "duplicate_id"}])

    def test_blocked_record_does_not_claim_slug(self):
        records = [
            v1(tenant_id="T-050", name="Shared Name", status="suspended"),
            v1(tenant_id="T-051", name="Shared Name"),
        ]
        result = m.migrate_batch(records, now=NOW)
        self.assertEqual([r["id"] for r in result["migrated"]], ["t-051"])
        self.assertEqual(len(result["blocked"]), 1)
        self.assertEqual(result["quarantined"], [])

    def test_checkpoint_resume_skips_completed(self):
        first = m.migrate_batch(self.fleet()[:2], now=NOW)
        resumed = m.migrate_batch(self.fleet(), now=NOW,
                                  checkpoint=first["checkpoint"])
        self.assertEqual(resumed["summary"]["skipped_checkpoint"], 2)
        self.assertEqual([r["id"] for r in resumed["migrated"]],
                         ["t-012", "t-013"])
        self.assertEqual(resumed["checkpoint"]["completed_ids"],
                         ["t-010", "t-011", "t-012", "t-013"])

    def test_checkpoint_preserves_unknown_ids(self):
        result = m.migrate_batch([v1()], now=NOW,
                                 checkpoint={"completed_ids": ["T-999"]})
        self.assertEqual(result["checkpoint"]["completed_ids"],
                         ["t-001", "t-999"])

    def test_noop_counted_in_batch(self):
        done = m.migrate_tenant(v1(tenant_id="T-060", name="Done Co"), now=NOW)
        result = m.migrate_batch([done, v1(tenant_id="T-061", name="New Co")],
                                 now=NOW)
        self.assertEqual(result["summary"]["migrated"], 2)
        self.assertEqual(result["summary"]["noop"], 1)

    def test_dry_run_plan_does_not_mutate(self):
        records = self.fleet()
        snapshot = copy.deepcopy(records)
        result = m.plan_migration(records, now=NOW)
        self.assertTrue(result["dry_run"])
        self.assertEqual(records, snapshot)
        self.assertEqual(result["summary"]["migrated"], 4)

    def test_deterministic_repeat(self):
        first = m.migrate_batch(self.fleet(), now=NOW)
        second = m.migrate_batch(self.fleet(), now=NOW)
        self.assertEqual(first, second)


class RollbackTests(unittest.TestCase):
    def test_rollback_reverse_order_and_steps(self):
        migrated = m.migrate_batch([
            v1(tenant_id="T-070", name="Alpha"),
            v2(tenant_id="T-071"),
        ], now=NOW)["migrated"]
        plan = m.rollback_plan(migrated)
        self.assertEqual([entry["id"] for entry in plan],
                         [r["id"] for r in reversed(migrated)])
        by_id = {entry["id"]: entry for entry in plan}
        self.assertEqual(by_id["t-070"]["steps"], ["v3_to_v2", "v2_to_v1"])
        self.assertEqual(by_id["t-070"]["target_version"], 1)
        self.assertEqual(by_id["t-071"]["steps"], ["v3_to_v2"])
        self.assertEqual(by_id["t-071"]["target_version"], 2)

    def test_rollback_skips_noop(self):
        done = m.migrate_tenant(v1(), now=NOW)
        noop = m.migrate_tenant(copy.deepcopy(done), now=NOW)
        self.assertEqual(m.rollback_plan([noop]), [])


class ScaleTests(unittest.TestCase):
    def test_seed_fleet_exact_outcome(self):
        candidates = []
        if os.environ.get("FIXTURES_DIR"):
            candidates.append(pathlib.Path(os.environ["FIXTURES_DIR"]) / "seed.json")
        candidates.append(ROOT / "fixtures" / "seed.json")
        candidates.append(APP_DIR / "fixtures" / "seed.json")
        seed_path = next(path for path in candidates if path.exists())
        seed = json.loads(seed_path.read_text(encoding="utf-8"))
        result = m.migrate_batch(seed, now=NOW)
        self.assertEqual([r["slug"] for r in result["migrated"]],
                         ["acme-corp", "beta-labs"])
        self.assertEqual(result["blocked"],
                         [{"id": "t-102", "reason": "blocked_suspended"}])
        self.assertEqual(result["summary"]["total"], 3)

    def test_large_fleet_and_resume_at_scale(self):
        plans = [("free", 3, 5120), ("pro", 20, 102400),
                 ("enterprise", 300, 1048576)]
        fleet = []
        for i in range(1500):
            plan, users, storage = plans[i % 3]
            fleet.append(v1(tenant_id="T-{:04d}".format(i),
                            name="Tenant {:04d}".format(i), plan=plan,
                            users=users, storage_mb=storage,
                            region=["eu-west", "us-east", "ap-south"][i % 3]))
        first = m.migrate_batch(fleet[:750], now=NOW)
        resumed = m.migrate_batch(fleet, now=NOW,
                                  checkpoint=first["checkpoint"])
        self.assertEqual(first["summary"]["migrated"], 750)
        self.assertEqual(resumed["summary"]["skipped_checkpoint"], 750)
        self.assertEqual(resumed["summary"]["migrated"], 750)
        all_ids = ([r["id"] for r in first["migrated"]]
                   + [r["id"] for r in resumed["migrated"]])
        self.assertEqual(len(set(all_ids)), 1500)
        self.assertEqual(len(resumed["checkpoint"]["completed_ids"]), 1500)
        ranks = [{"enterprise": 0, "pro": 1, "free": 2}[r["plan"]]
                 for r in resumed["migrated"]]
        self.assertTrue(ranks == sorted(ranks))

    def test_mixed_fleet_invariants(self):
        import random
        rng = random.Random(16828)
        records = []
        for i in range(400):
            record = v1(tenant_id="T-{:04d}".format(i),
                        name="Mixed {:04d}".format(i),
                        plan=rng.choice(["free", "pro", "enterprise", "gold"]),
                        users=rng.choice([1, 4, 40, 900]),
                        storage_mb=rng.choice([512, 5120, 102400]),
                        status=rng.choice(["active", "suspended"]))
            records.append(record)
        result = m.migrate_batch(records, now=NOW)
        summary = result["summary"]
        self.assertEqual(summary["total"], 400)
        self.assertEqual(summary["migrated"] + summary["blocked"]
                         + summary["quarantined"], 400)
        ids = [r["id"] for r in result["migrated"]]
        slugs = [r["slug"] for r in result["migrated"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(slugs), len(set(slugs)))
        for record in result["migrated"]:
            core = {k: v for k, v in record.items() if k != "migration"}
            digest = hashlib.sha256(json.dumps(
                core, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            self.assertEqual(record["migration"]["checksum"], digest)


if __name__ == "__main__":
    unittest.main()
