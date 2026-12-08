import tempfile
import unittest
from pathlib import Path

from prudence import LocalIdentity
from resource_registry import ResourceGrant, ResourceRegistry
from resource_manager import ResourceManager


class ResourceManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.owner = LocalIdentity.generate()
        self.registry = ResourceRegistry(
            Path(self.tmp.name) / "resources.sqlite3", self.owner,
            [self.owner.peer], clock_ms=self.clock,
        )
        self.manager = ResourceManager(self.registry, clock_ms=self.clock,
                                       health_ttl_ms=1_000)
        self.grants = []
        for provider, price in (("slow-free", "free"), ("fast-free", "free"),
                                ("metered", "metered"), ("unknown-cost", "unknown")):
            grant = ResourceGrant.issue(
                self.owner, kind="pinning", provider_id=provider,
                endpoint=f"https://{provider}.example.test/pins",
                jurisdiction="operator-approved",
                operations=["pin"], data_classes=["public-content"],
                budget_limits={"bytes": 1000, "requests": 5},
                price_class=price, now_ms=self.now,
            )
            self.registry.add_grant(grant)
            self.grants.append(grant)

    def tearDown(self):
        self.registry.close()
        self.tmp.cleanup()

    def test_prefers_recent_healthy_low_latency_and_free_resources(self):
        slow, fast, metered, unknown = self.grants
        self.registry.record_observation(slow.resource_id, "healthy", latency_ms=90)
        self.registry.record_observation(fast.resource_id, "healthy", latency_ms=12)
        self.registry.record_observation(metered.resource_id, "healthy", latency_ms=1)
        ranked = self.manager.rank(operation="pin", data_class="public-content",
                                   costs={"bytes": 100, "requests": 1})
        self.assertEqual([x.provider_id for x in ranked], ["fast-free", "slow-free"])
        self.assertEqual(self.manager.select(
            operation="pin", data_class="public-content",
            costs={"bytes": 100, "requests": 1}).provider_id, "fast-free")

    def test_does_not_reserve_budget(self):
        grant = self.grants[0]
        self.manager.rank(operation="pin", data_class="public-content",
                          costs={"bytes": 100, "requests": 1})
        self.assertEqual(self.registry.budget_usage(grant.resource_id), {})

    def test_excludes_expired_revoked_unhealthy_and_exhausted(self):
        slow, fast, metered, unknown = self.grants
        self.registry.record_observation(slow.resource_id, "unhealthy")
        self.registry.authorize(fast.resource_id, "pin", fast.endpoint,
                                "public-content", {"bytes": 1000})
        self.registry.revoke(unknown.revocation_id)
        self.now = metered.expires_at_ms
        ranked = self.manager.rank(operation="pin", data_class="public-content",
                                   costs={"bytes": 1, "requests": 1})
        self.assertEqual(ranked, [])

    def test_unknown_health_is_eligible_but_ranked_after_healthy(self):
        slow, fast, _, _ = self.grants
        self.registry.record_observation(slow.resource_id, "healthy", latency_ms=100)
        ranked = self.manager.rank(operation="pin", data_class="public-content",
                                   costs={"bytes": 1})
        self.assertEqual([x.provider_id for x in ranked], ["slow-free", "fast-free"])
        self.now += 2_000
        ranked = self.manager.rank(operation="pin", data_class="public-content",
                                   costs={"bytes": 1})
        self.assertTrue(all(x.health == "unknown" for x in ranked))

    def test_scope_and_budget_requirements_are_enforced_without_mutation(self):
        self.assertEqual(self.manager.rank(
            operation="publish", data_class="public-content",
            costs={"bytes": 1}), [])
        self.assertEqual(self.manager.rank(
            operation="pin", data_class="private",
            costs={"bytes": 1}), [])
        self.assertEqual(self.manager.rank(
            operation="pin", data_class="public-content",
            costs={"bytes": 1001}), [])


if __name__ == "__main__":
    unittest.main()
