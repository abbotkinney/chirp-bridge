import json
import tempfile
import unittest
from pathlib import Path

from pinata_adapter import PINATA_ENDPOINT, PinataAdapter, PinataRejected
from prudence import LocalIdentity
from resource_registry import CapabilityRejected, ResourceGrant, ResourceRegistry


class FakeResponse:
    def __init__(self, body=b"{}"):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit=-1):
        return self.body[:limit]


class FakeOpener:
    def __init__(self, body=b"{}"):
        self.body = body
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        return FakeResponse(self.body)


class PinataAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.identity = LocalIdentity.generate()
        self.registry = ResourceRegistry(
            Path(self.tmp.name) / "registry.db", self.identity,
            [self.identity.peer], clock_ms=self.clock,
        )
        self.grant = ResourceGrant.issue(
            self.identity, kind="pinning", provider_id="pinata",
            endpoint=PINATA_ENDPOINT, jurisdiction="operator-selected",
            operations=["publish", "unpin"],
            data_classes=["public-content"],
            budget_limits={"bytes": 4096, "requests": 10},
            price_class="unknown", now_ms=self.now,
        )
        self.registry.add_grant(self.grant)
        self.opener = FakeOpener(json.dumps({
            "IpfsHash": "bafy-pinata-test",
            "PinSize": 24,
            "Timestamp": "2026-12-08T00:00:00Z",
        }).encode())
        self.adapter = PinataAdapter(
            self.grant.resource_id, self.registry, lambda: "test-token-not-real",
            opener=self.opener, max_upload_bytes=1024,
        )

    def tearDown(self):
        self.registry.close()
        self.tmp.cleanup()

    def test_upload_uses_bearer_token_and_returns_cid(self):
        receipt = self.adapter.pin_bytes(b"public test object")
        self.assertEqual(receipt.cid, "bafy-pinata-test")
        request = self.opener.requests[0][0]
        self.assertEqual(request.full_url, PINATA_ENDPOINT + "/pinning/pinFileToIPFS")
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertEqual(headers["authorization"], "Bearer test-token-not-real")
        self.assertIn(b"public test object", request.data)

    def test_unpin_uses_delete_and_url_encoded_cid(self):
        self.adapter.unpin("bafy-pinata-test")
        request = self.opener.requests[0][0]
        self.assertEqual(request.get_method(), "DELETE")
        self.assertIn("/pinning/unpin/bafy-pinata-test", request.full_url)

    def test_no_credential_means_no_request(self):
        adapter = PinataAdapter(
            self.grant.resource_id, self.registry, lambda: "",
            opener=self.opener,
        )
        before = len(self.opener.requests)
        with self.assertRaises(PinataRejected):
            adapter.pin_bytes(b"test")
        self.assertEqual(len(self.opener.requests), before)

    def test_missing_grant_fails_before_credential_lookup_or_network(self):
        called = []
        adapter = PinataAdapter(
            "missing", self.registry, lambda: called.append(True) or "token",
            opener=self.opener,
        )
        before = len(self.opener.requests)
        with self.assertRaises(CapabilityRejected):
            adapter.pin_bytes(b"test")
        self.assertEqual(called, [])
        self.assertEqual(len(self.opener.requests), before)

    def test_upload_limit_and_filename_validation(self):
        with self.assertRaises(ValueError):
            self.adapter.pin_bytes(b"x" * 1025)
        with self.assertRaises(ValueError):
            self.adapter.pin_bytes(b"ok", filename='bad"name')

    def test_unpin_budget_is_enforced(self):
        self.registry.close()
        self.registry = ResourceRegistry(
            Path(self.tmp.name) / "small.db", self.identity,
            [self.identity.peer], clock_ms=self.clock,
        )
        small = ResourceGrant.issue(
            self.identity, kind="pinning", provider_id="pinata",
            endpoint=PINATA_ENDPOINT, jurisdiction="operator-selected",
            operations=["unpin"], data_classes=["public-content"],
            budget_limits={"requests": 0}, now_ms=self.now,
        )
        self.registry.add_grant(small)
        adapter = PinataAdapter(small.resource_id, self.registry, lambda: "token", opener=self.opener)
        before = len(self.opener.requests)
        with self.assertRaises(CapabilityRejected):
            adapter.unpin("bafy-cid")
        self.assertEqual(len(self.opener.requests), before)


if __name__ == "__main__":
    unittest.main()
