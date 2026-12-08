import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from ipfs_adapter import IpfsRejected, LocalIpfsAdapter
from prudence import LocalIdentity
from resource_registry import CapabilityRejected, ResourceGrant, ResourceRegistry


class KuboHandler(BaseHTTPRequestHandler):
    stored = b""
    requests_seen = 0

    def log_message(self, *_args):
        pass

    def do_POST(self):
        type(self).requests_seen += 1
        parsed = urlsplit(self.path)
        if parsed.path == "/api/v0/add":
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            marker = b"\\r\\n\\r\\n"
            start = body.find(marker)
            end = body.rfind(b"\\r\\n--")
            type(self).stored = body[start + len(marker):end]
            raw = (json.dumps({"Name": "object", "Hash": "bafy-test-cid", "Size": str(len(type(self).stored))}) + "\\n").encode()
        elif parsed.path == "/api/v0/cat":
            raw = type(self).stored
        elif parsed.path in ("/api/v0/pin/add", "/api/v0/pin/rm"):
            raw = json.dumps({"Pins": [parse_qs(parsed.query).get("arg", [""])[0]]}).encode()
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class LocalIpfsAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.identity = LocalIdentity.generate()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), KuboHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}"
        self.registry = ResourceRegistry(
            Path(self.tmp.name) / "registry.db", self.identity,
            [self.identity.peer], clock_ms=self.clock,
        )
        self.grant = ResourceGrant.issue(
            self.identity, kind="ipfs_gateway", provider_id="local-kubo",
            endpoint=self.endpoint, jurisdiction="local",
            operations=["publish", "read", "pin", "unpin"],
            data_classes=["public-content"],
            budget_limits={"bytes": 4096, "requests": 20},
            price_class="operator_owned", now_ms=self.now,
        )
        self.registry.add_grant(self.grant)
        self.adapter = LocalIpfsAdapter(
            self.endpoint, self.grant.resource_id, self.registry, max_bytes=1024
        )
        KuboHandler.stored = b""
        KuboHandler.requests_seen = 0

    def tearDown(self):
        self.registry.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def test_add_cat_and_hash(self):
        payload = b"Phonecian Oscar local object"
        added = self.adapter.add(payload)
        self.assertEqual(added.cid, "bafy-test-cid")
        self.assertEqual(added.sha256, __import__("hashlib").sha256(payload).hexdigest())
        self.assertEqual(self.adapter.cat(added.cid), payload)

    def test_pin_and_unpin(self):
        self.adapter.pin("bafy-test-cid")
        self.adapter.unpin("bafy-test-cid")
        self.assertEqual(KuboHandler.requests_seen, 2)

    def test_remote_endpoint_rejected_before_network(self):
        with self.assertRaisesRegex(ValueError, "loopback"):
            LocalIpfsAdapter("http://198.51.100.7:5001", self.grant.resource_id, self.registry)

    def test_wrong_scope_and_cumulative_budget_fail_closed(self):
        other = LocalIpfsAdapter(
            self.endpoint, "missing-grant", self.registry, max_bytes=1024
        )
        before = KuboHandler.requests_seen
        with self.assertRaises(CapabilityRejected):
            other.add(b"not authorized")
        self.assertEqual(KuboHandler.requests_seen, before)
        self.registry.close()
        self.registry = ResourceRegistry(
            Path(self.tmp.name) / "small.db", self.identity,
            [self.identity.peer], clock_ms=self.clock,
        )
        small = ResourceGrant.issue(
            self.identity, kind="ipfs_gateway", provider_id="small",
            endpoint=self.endpoint, jurisdiction="local",
            operations=["publish"], data_classes=["public-content"],
            budget_limits={"bytes": 4, "requests": 1}, now_ms=self.now,
        )
        self.registry.add_grant(small)
        adapter = LocalIpfsAdapter(self.endpoint, small.resource_id, self.registry, max_bytes=1024)
        with self.assertRaises(CapabilityRejected):
            adapter.add(b"12345")
        self.assertEqual(KuboHandler.requests_seen, before)

    def test_oversized_and_empty_objects_rejected(self):
        with self.assertRaises(ValueError):
            self.adapter.add(b"")
        with self.assertRaises(ValueError):
            self.adapter.add(b"x" * 1025)


if __name__ == "__main__":
    unittest.main()
