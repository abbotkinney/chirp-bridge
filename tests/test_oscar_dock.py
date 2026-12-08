"""Focused tests for Oscar Dock's live read-only API."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from oscar import dock_runtime, oscar as ledger


class OscarDockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "oscar.sqlite3"
        self.token = "test-token-" + ("x" * 40)
        self.db_patch = patch.object(ledger, "DB", self.db_path)
        self.db_patch.start()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), dock_runtime.make_handler(self.token))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%d" % self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.db_patch.stop()
        self.temp.cleanup()

    def request(self, path, token=None, method="GET"):
        headers = {}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(self.base + path, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=3) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def test_health_is_public_and_minimal(self):
        status, body = self.request("/health")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertNotIn("token", body.decode().lower())

    def test_telemetry_requires_bearer_token(self):
        status, body = self.request("/api/telemetry")
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(body)["error"], "unauthorized")

    def test_telemetry_is_live_and_privacy_minimized(self):
        conn = dock_runtime.db()
        conn.execute(
            """INSERT INTO pools(id,provider,resource,capacity,used,reserved,unit,period,
               verified_at,source) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            ("secret-pool-id", "private-provider", "api_calls", 100, 20, 10,
             "calls", "monthly", 1234, "private evidence url"),
        )
        conn.commit()
        conn.close()
        status, body = self.request("/api/telemetry", self.token)
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["summary"]["pool_count"], 1)
        resource = data["resources"][0]
        self.assertEqual(resource["available"], 70)
        self.assertEqual(resource["utilization_pct"], 30)
        rendered = body.decode()
        for secret in ("secret-pool-id", "private-provider", "private evidence url"):
            self.assertNotIn(secret, rendered)
        self.assertEqual(data["policy"]["budget_ceiling_usd"], 0)
        self.assertFalse(data["policy"]["paid_fallback"])

    def test_write_methods_are_rejected(self):
        for method in ("POST", "PUT", "DELETE"):
            status, body = self.request("/api/telemetry", self.token, method)
            self.assertEqual(status, 405)
            self.assertEqual(json.loads(body)["error"], "read_only")

    def test_dashboard_is_served_same_origin(self):
        status, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Connect to Oscar Dock", body)


if __name__ == "__main__":
    unittest.main()
