"""Bounded local Kubo/IPFS adapter for Phonecian Oscar.

Only an explicitly granted loopback Kubo API is reachable. This adapter
never contacts public gateways, follows redirects, stores credentials,
or starts an IPFS daemon.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from resource_registry import CapabilityRejected, ResourceRegistry

DEFAULT_MAX_BYTES = 8 * 1024 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024


class IpfsRejected(Exception):
    """The local IPFS request failed closed."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _loopback_endpoint(endpoint: str) -> str:
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme != "http" or not parsed.hostname:
        raise ValueError("local Kubo endpoint must use HTTP on loopback")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("endpoint credentials, query, and fragment are forbidden")
    host = parsed.hostname.lower()
    if host != "localhost":
        try:
            if not ipaddress.ip_address(host).is_loopback:
                raise ValueError("IPFS adapter only permits a loopback endpoint")
        except ValueError as exc:
            if "does not appear to be an IPv4 or IPv6 address" in str(exc):
                raise ValueError("IPFS adapter only permits a loopback endpoint") from exc
            raise
    if parsed.path not in ("", "/"):
        raise ValueError("Kubo endpoint must be an origin without a path")
    return endpoint.rstrip("/")


@dataclass(frozen=True)
class AddedObject:
    cid: str
    size: int
    sha256: str


class LocalIpfsAdapter:
    """Kubo HTTP API client gated by Oscar's signed cumulative resource grants."""

    def __init__(
        self, endpoint: str, resource_id: str, registry: ResourceRegistry, *,
        data_class: str = "public-content", timeout_seconds: float = 8.0,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ):
        self.endpoint = _loopback_endpoint(endpoint)
        if not isinstance(registry, ResourceRegistry):
            raise ValueError("a ResourceRegistry is required")
        if not isinstance(resource_id, str) or not resource_id.strip():
            raise ValueError("resource_id is required")
        if not isinstance(data_class, str) or not data_class.strip():
            raise ValueError("data_class is required")
        if type(timeout_seconds) not in (int, float) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if type(max_bytes) is not int or not 1 <= max_bytes <= DEFAULT_MAX_BYTES:
            raise ValueError("max_bytes must be between 1 and 8 MiB")
        self.resource_id = resource_id
        self.registry = registry
        self.data_class = data_class
        self.timeout_seconds = float(timeout_seconds)
        self.max_bytes = max_bytes
        self._opener = urllib.request.build_opener(_NoRedirect())

    def _authorize(self, operation: str, costs: dict[str, int]) -> None:
        try:
            self.registry.authorize(
                self.resource_id, operation, self.endpoint, self.data_class, costs
            )
        except CapabilityRejected:
            raise

    def _request(self, path: str, *, method: str, body: bytes | None = None,
                 content_type: str | None = None, max_response: int = MAX_RESPONSE_BYTES) -> bytes:
        url = self.endpoint + "/api/v0/" + path
        headers = {"Accept": "application/json"}
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=self.timeout_seconds) as response:
                raw = response.read(max_response + 1)
        except urllib.error.HTTPError as exc:
            # Do not include provider response bodies, which may contain sensitive details.
            raise IpfsRejected(f"local Kubo returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise IpfsRejected("local Kubo request failed; data remains with caller") from exc
        if len(raw) > max_response:
            raise IpfsRejected("local Kubo response exceeded configured limit")
        return raw

    def add(self, data: bytes, *, filename: str = "oscar-object") -> AddedObject:
        if not isinstance(data, bytes) or not data:
            raise ValueError("data must be non-empty bytes")
        if len(data) > self.max_bytes:
            raise ValueError("object exceeds configured byte limit")
        if not isinstance(filename, str) or not filename or len(filename) > 128:
            raise ValueError("filename must be 1-128 characters")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", filename) or filename in {".", ".."}:
            raise ValueError("filename must contain only letters, numbers, dot, underscore, or dash")
        self._authorize("publish", {"bytes": len(data), "requests": 1})
        boundary = "----oscar-" + secrets.token_hex(16)
        prefix = (
            f"--{boundary}\\r\\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\\r\\n'
            "Content-Type: application/octet-stream\\r\\n\\r\\n"
        ).encode("utf-8")
        suffix = f"\\r\\n--{boundary}--\\r\\n".encode("ascii")
        body = prefix + data + suffix
        query = urllib.parse.urlencode({"pin": "false", "cid-version": "1"})
        raw = self._request(
            "add?" + query, method="POST", body=body,
            content_type=f"multipart/form-data; boundary={boundary}",
        )
        try:
            lines = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
            result = lines[-1]
            cid = result.get("Hash")
            size = int(result.get("Size", len(data)))
        except (UnicodeDecodeError, json.JSONDecodeError, IndexError, TypeError, ValueError, AttributeError) as exc:
            raise IpfsRejected("local Kubo add response was invalid") from exc
        if not isinstance(cid, str) or not cid or len(cid) > 256 or size < 0:
            raise IpfsRejected("local Kubo returned invalid object metadata")
        return AddedObject(cid=cid, size=size, sha256=hashlib.sha256(data).hexdigest())

    def cat(self, cid: str, *, max_bytes: int | None = None) -> bytes:
        if not isinstance(cid, str) or not cid or len(cid) > 256:
            raise ValueError("CID must be 1-256 characters")
        limit = self.max_bytes if max_bytes is None else max_bytes
        if type(limit) is not int or not 1 <= limit <= self.max_bytes:
            raise ValueError("max_bytes is outside the configured bound")
        self._authorize("read", {"bytes": limit, "requests": 1})
        query = urllib.parse.urlencode({"arg": cid})
        return self._request("cat?" + query, method="POST", max_response=limit)

    def pin(self, cid: str) -> None:
        self._pin_change("pin", cid, "pin")

    def unpin(self, cid: str) -> None:
        self._pin_change("unpin", cid, "unpin")

    def _pin_change(self, action: str, cid: str, operation: str) -> None:
        if not isinstance(cid, str) or not cid or len(cid) > 256:
            raise ValueError("CID must be 1-256 characters")
        self._authorize(operation, {"requests": 1})
        query = urllib.parse.urlencode({"arg": cid})
        raw = self._request(f"pin/{action}?" + query, method="POST")
        try:
            result: Any = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IpfsRejected("local Kubo pin response was invalid") from exc
        if not isinstance(result, dict) or "Pins" not in result:
            raise IpfsRejected("local Kubo pin response did not confirm the operation")
