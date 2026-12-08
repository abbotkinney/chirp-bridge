import json
import tempfile
import unittest
from pathlib import Path

from filebase_adapter import FILEBASE_ENDPOINT, FilebaseAdapter, FilebaseRejected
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


class FilebaseAdapterTests(unittest.TestCase):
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
            self.identity, kind="pinning", provider_id="filebase",
            endpoint=FILEBASE_ENDPOINT, jurisdiction="operator-selected",
            operations=["pin", "unpin"], data_classes=["public-content"],
            budget_limits={"requests": 10}, price_class="unknown",
            now_ms=self.now,
        )
        self.registry.add_grant(self.grant)
        self.opener = FakeOpener(json.dumps({
            "requestid": "request-123", "status": "queued",
            "pin": {"cid": "bafy-filebase-test", "name": "oscar"},
        }).encode())
        self.adapter = FilebaseAdapter(
            self.grant.resource_id, self.registry, lambda: "test-token-not-real",
            opener=self.opener,
        )

    def tearDown(self):
        self.registry.close()
        self.tmp.cleanup()

    def test_pin_existing_cid_uses_standard_json_api_and_returns_request_id(self):
        receipt = self.adapter.pin_cid("bafy-filebase-test", name="oscar")
        self.assertEqual(receipt.request_id, "request-123")
        self.assertEqual(receipt.cid, "bafy-filebase-test")
        request = self.opener.requests[0][0]
        self.assertEqual(request.full_url, FILEBASE_ENDPOINT)
        self.assertEqual(request.get_method(), "POST")
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertEqual(headers["authorization"], "Bearer test-token-not-real")
        self.assertEqual(json.loads(request.data), {
            "cid": "bafy-filebase-test", "name": "oscar",
        })

    def test_unpin_uses_request_id_and_delete(self):
        self.adapter.unpin("request-123")
        request = self.opener.requests[0][0]
        self.assertEqual(request.get_method(), "DELETE")
        self.assertEqual(request.full_url, FILEBASE_ENDPOINT + "/request-123")

    def test_no_credential_means_no_request(self):
        adapter = FilebaseAdapter(
            self.grant.resource_id, self.registry, lambda: "",
            opener=self.opener,
        )
        with self.assertRaises(FilebaseRejected):
            adapter.pin_cid("bafy-test")
        self.assertEqual(self.opener.requests, [])

    def test_missing_grant_fails_before_credential_lookup_or_network(self):
        called = []
        adapter = FilebaseAdapter(
            "missing", self.registry, lambda: called.append(True) or "token",
            opener=self.opener,
        )
        with self.assertRaises(CapabilityRejected):
            adapter.pin_cid("bafy-test")
        self.assertEqual(called, [])
        self.assertEqual(self.opener.requests, [])

    def test_request_budget_is_enforced_before_credential_or_network(self):
        self.registry.close()
        self.registry = ResourceRegistry(
            Path(self.tmp.name) / "small.db", self.identity,
            [self.identity.peer], clock_ms=self.clock,
        )
        small = ResourceGrant.issue(
            self.identity, kind="pinning", provider_id="filebase",
            endpoint=FILEBASE_ENDPOINT, jurisdiction="operator-selected",
            operations=["pin"], data_classes=["public-content"],
            budget_limits={"requests": 0}, price_class="unknown",
            now_ms=self.now,
        )
        self.registry.add_grant(small)
        called = []
        adapter = FilebaseAdapter(
            small.resource_id, self.registry,
            lambda: called.append(True) or "token", opener=self.opener,
        )
        with self.assertRaises(CapabilityRejected):
            adapter.pin_cid("bafy-test")
        self.assertEqual(called, [])
        self.assertEqual(self.opener.requests, [])

    def test_invalid_name_and_cid_rejected(self):
        with self.assertRaises(ValueError):
            self.adapter.pin_cid("../bad")
        with self.assertRaises(ValueError):
            self.adapter.pin_cid("bafy-test", name='bad"name')

    def test_invalid_provider_response_rejected(self):
        bad = FakeOpener(b'{"requestid":"x","status":"pinned","pin":{"cid":"other"}}')
        adapter = FilebaseAdapter(
            self.grant.resource_id, self.registry, lambda: "token", opener=bad,
        )
        with self.assertRaises(FilebaseRejected):
            adapter.pin_cid("bafy-filebase-test")


if __name__ == "__main__":
    unittest.main()
