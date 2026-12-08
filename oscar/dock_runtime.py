#!/usr/bin/env python3
"""Oscar Dock: small, read-only, authenticated runtime using only Python stdlib."""
from __future__ import annotations

import argparse
import hmac
import json
import os
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from oscar.oscar import DB, db

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard"
VERSION = "1.0.0"


def telemetry() -> dict:
    """Return privacy-minimized live ledger totals; never expose IDs or notes."""
    conn = db()
    try:
        rows = conn.execute(
            """SELECT resource,unit,period,capacity,used,reserved,enabled,
                      verified_at,resets_at FROM pools
               ORDER BY resource,unit,period"""
        ).fetchall()
    finally:
        conn.close()

    groups: dict[tuple, dict] = {}
    for row in rows:
        key = (row["resource"], row["unit"], row["period"])
        group = groups.setdefault(key, {
            "resource": row["resource"], "unit": row["unit"], "period": row["period"],
            "capacity": 0.0, "used": 0.0, "reserved": 0.0, "available": 0.0,
            "pool_count": 0, "enabled_pool_count": 0,
            "latest_verification": None, "next_reset": None,
        })
        group["capacity"] += row["capacity"]
        group["used"] += row["used"]
        group["reserved"] += row["reserved"]
        group["available"] += max(0, row["capacity"] - row["used"] - row["reserved"]) if row["enabled"] else 0
        group["pool_count"] += 1
        group["enabled_pool_count"] += int(bool(row["enabled"]))
        if row["verified_at"] is not None:
            group["latest_verification"] = max(group["latest_verification"] or 0, row["verified_at"])
        if row["resets_at"] is not None:
            group["next_reset"] = min(group["next_reset"] or row["resets_at"], row["resets_at"])

    resources = []
    for group in groups.values():
        group["utilization_pct"] = round(
            100 * (group["used"] + group["reserved"]) / group["capacity"], 2
        ) if group["capacity"] else 0
        resources.append(group)

    now = int(time.time())
    return {
        "schema_version": 1,
        "generated_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "generated_at_unix": now,
        "source": "Oscar Dock live read-only ledger",
        "policy": {"budget_ceiling_usd": 0, "paid_fallback": False, "overages_allowed": False},
        "summary": {
            "pool_count": len(rows),
            "enabled_pool_count": sum(int(bool(row["enabled"])) for row in rows),
            "resource_group_count": len(resources),
            "ledger_mode": "live_read_only",
        },
        "resources": resources,
        "privacy": {
            "provider_names_included": False, "pool_ids_included": False,
            "task_names_included": False, "notes_included": False,
            "evidence_urls_included": False,
        },
    }


def make_handler(token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OscarDock/" + VERSION
        sys_version = ""

        def log_message(self, fmt, *args):
            # Avoid logging authorization headers, query strings, or request bodies.
            print("oscar-dock", self.client_address[0], self.command, urlsplit(self.path).path)

        def _send(self, status: int, body: bytes, content_type: str = "application/json; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/health":
                self._send(200, json.dumps({
                    "ok": True, "service": "oscar-dock", "version": VERSION,
                    "database_configured": bool(os.environ.get("OSCAR_DB") or DB),
                }).encode())
                return
            if path == "/api/telemetry":
                supplied = self.headers.get("Authorization", "")
                expected = "Bearer " + token
                if not hmac.compare_digest(supplied, expected):
                    self._send(401, b'{"error":"unauthorized"}')
                    return
                try:
                    payload = json.dumps(telemetry(), separators=(",", ":")).encode()
                except Exception:
                    self._send(503, b'{"error":"ledger_unavailable"}')
                    return
                self._send(200, payload)
                return
            if path in ("/", "/dashboard", "/dashboard/"):
                target = DASHBOARD / "index.html"
            elif path.startswith("/dashboard/"):
                relative = path.removeprefix("/dashboard/")
                target = (DASHBOARD / relative).resolve()
                if DASHBOARD.resolve() not in target.parents:
                    self._send(404, b'{"error":"not_found"}')
                    return
            else:
                self._send(404, b'{"error":"not_found"}')
                return
            if not target.is_file():
                self._send(404, b'{"error":"not_found"}')
                return
            kind = "text/html; charset=utf-8" if target.suffix == ".html" else "application/octet-stream"
            self._send(200, target.read_bytes(), kind)

        def do_POST(self):
            self._send(405, b'{"error":"read_only"}')

        def do_PUT(self):
            self._send(405, b'{"error":"read_only"}')

        def do_DELETE(self):
            self._send(405, b'{"error":"read_only"}')

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Oscar Dock — $0-only read-only runtime")
    parser.add_argument("--host", default=os.environ.get("OSCAR_DOCK_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8787")))
    args = parser.parse_args()

    token = os.environ.get("OSCAR_DOCK_TOKEN", "")
    if len(token) < 32:
        parser.error("OSCAR_DOCK_TOKEN must be set to at least 32 random characters")
    if args.host not in ("127.0.0.1", "::1", "localhost") and os.environ.get("OSCAR_DOCK_ALLOW_REMOTE") != "1":
        parser.error("remote binding is disabled; set OSCAR_DOCK_ALLOW_REMOTE=1 only behind a trusted HTTPS/private-network proxy")
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")

    server = ThreadingHTTPServer((args.host, args.port), make_handler(token))
    server.daemon_threads = True
    print(f"Oscar Dock {VERSION} listening on {args.host}:{args.port}; $0-only; read-only API")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nOscar Dock stopping")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
