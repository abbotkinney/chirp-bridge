import tempfile
import unittest
from pathlib import Path

from prudence import LocalIdentity
from resource_registry import CapabilityRejected, ResourceGrant, ResourceRegistry


class ResourceRegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.owner = LocalIdentity.generate()
        self.other = LocalIdentity.generate()
        self.registry = ResourceRegistry(
            Path(self.tmp.name) / "resources.sqlite3", self.owner,
            [self.owner.peer, self.other.peer], clock_ms=self.clock,
        )
        self.grant = ResourceGrant.issue(
            self.owner, kind="pinning", provider_id="local-ipfs",
            endpoint="https://ipfs.example.test/api/v0",
            jurisdiction="operator-controlled",
            operations=["read", "pin", "unpin"],
            data_classes=["public-content"],
            budget_limits={"bytes": 1000, "requests": 10},
            price_class="operator_owned", now_ms=self.now,
        )

    def tearDown(self):
        self.registry.close()
        self.tmp.cleanup()

    def test_signed_grant_persists_and_authorizes_exact_scope(self):
        self.registry.add_grant(self.grant)
        reopened = ResourceRegistry(
            Path(self.tmp.name) / "resources.sqlite3", self.owner,
            [self.owner.peer], clock_ms=self.clock,
        )
        try:
            item = reopened.authorize(
                self.grant.resource_id, "pin", self.grant.endpoint,
                "public-content", {"bytes": 500, "requests": 1},
            )
            self.assertEqual(item.provider_id, "local-ipfs")
        finally:
            reopened.close()

    def test_wrong_endpoint_operation_and_data_class_fail_closed(self):
        self.registry.add_grant(self.grant)
        cases = [
            ("pin", "https://elsewhere.example", "public-content", {"bytes": 1}),
            ("compute", self.grant.endpoint, "public-content", {"bytes": 1}),
            ("pin", self.grant.endpoint, "private", {"bytes": 1}),
        ]
        for op, endpoint, data_class, costs in cases:
            with self.assertRaises(CapabilityRejected):
                self.registry.authorize(self.grant.resource_id, op, endpoint, data_class, costs)

    def test_budget_exhaustion_and_unknown_budget_fail_closed(self):
        self.registry.add_grant(self.grant)
        for costs in ({"bytes": 1001}, {"cpu_seconds": 1}, {"requests": -1}):
            with self.assertRaises(CapabilityRejected):
                self.registry.authorize(self.grant.resource_id, "pin",
                    self.grant.endpoint, "public-content", costs)


    def test_budget_is_cumulative_across_authorizations(self):
        self.registry.add_grant(self.grant)
        self.registry.authorize(self.grant.resource_id, "pin", self.grant.endpoint,
                                "public-content", {"bytes": 700, "requests": 1})
        with self.assertRaisesRegex(CapabilityRejected, "cumulative budget"):
            self.registry.authorize(self.grant.resource_id, "pin", self.grant.endpoint,
                                    "public-content", {"bytes": 301, "requests": 1})
        self.assertEqual(self.registry.budget_usage(self.grant.resource_id)["bytes"], 700)

    def test_expiry_and_revocation_fail_closed(self):
        self.registry.add_grant(self.grant)
        self.now = self.grant.expires_at_ms
        with self.assertRaisesRegex(CapabilityRejected, "expired"):
            self.registry.authorize(self.grant.resource_id, "pin",
                self.grant.endpoint, "public-content", {"bytes": 1})
        self.now -= 1
        self.registry.revoke(self.grant.revocation_id)
        with self.assertRaisesRegex(CapabilityRejected, "revoked"):
            self.registry.authorize(self.grant.resource_id, "pin",
                self.grant.endpoint, "public-content", {"bytes": 1})

    def test_operator_can_issue_grant_bound_to_oscar_identity(self):
        grant = ResourceGrant.issue(
            self.other, kind="pinning", provider_id="operator-approved",
            endpoint="https://storage.example.test", jurisdiction="operator-approved",
            operations=["publish"], data_classes=["public-content"],
            budget_limits={"bytes": 100, "requests": 2}, now_ms=self.now,
            subject_peer_id=self.owner.peer.peer_id,
        )
        self.registry.add_grant(grant)
        authorized = self.registry.authorize(
            grant.resource_id, "publish", grant.endpoint, "public-content",
            {"bytes": 50, "requests": 1},
        )
        self.assertEqual(authorized.issuer_peer_id, self.other.peer.peer_id)
        self.assertEqual(authorized.subject_peer_id, self.owner.peer.peer_id)

    def test_untrusted_and_tampered_grants_rejected(self):
        outsider = LocalIdentity.generate()
        forged = ResourceGrant.issue(
            outsider, kind="pinning", provider_id="unknown",
            endpoint="https://ipfs.example.test", jurisdiction="unknown",
            operations=["pin"], data_classes=["public-content"],
            budget_limits={"bytes": 1}, now_ms=self.now,
        )
        with self.assertRaises(CapabilityRejected):
            self.registry.add_grant(forged)
        tampered = self.grant.to_dict()
        tampered["provider_id"] = "attacker"
        with self.assertRaises(CapabilityRejected):
            self.registry.add_grant(tampered)

    def test_duplicate_resource_id_rejected(self):
        self.registry.add_grant(self.grant)
        with self.assertRaisesRegex(CapabilityRejected, "already exists"):
            self.registry.add_grant(self.grant)

    def test_credentials_never_embedded_in_endpoint(self):
        value = self.grant.to_dict()
        value["endpoint"] = "https://user:password@example.test/path"
        with self.assertRaises(CapabilityRejected):
            ResourceGrant.from_dict(value)

    def test_observations_are_persistent_and_timestamped(self):
        self.registry.add_grant(self.grant)
        self.registry.record_observation(self.grant.resource_id, "healthy",
                                         latency_ms=17, evidence="local test")
        self.assertEqual(self.registry.observations(self.grant.resource_id)[0]["latency_ms"], 17)


if __name__ == "__main__":
    unittest.main()
