"""Optional Filebase IPFS Pinning Service API adapter.

Pins an existing CID; it does not upload bytes or create a Filebase account.
Credentials are resolved at call time and are never persisted or logged.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from resource_registry import ResourceRegistry

FILEBASE_ENDPOINT = "https://api.filebase.io/v1/ipfs/pins"
MAX_RESPONSE_BYTES = 256 * 1024
MAX_CID_CHARS = 256
MAX_REQUEST_ID_CHARS = 256


class FilebaseRejected(Exception):
    """A Filebase operation failed or was refused by local policy."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class FilebasePinReceipt:
    request_id: str
    cid: str
    status: str


class FilebaseAdapter:
    """Bounded remote pin/unpin client gated by Oscar's signed resource grant."""

    def __init__(
        self, resource_id: str, registry: ResourceRegistry,
        credential_resolver: Callable[[], str], *,
        data_class: str = "public-content",
        timeout_seconds: float = 15.0,
        opener=None,
    ):
        if not isinstance(registry, ResourceRegistry):
            raise ValueError("a ResourceRegistry is required")
        if not isinstance(resource_id, str) or not resource_id.strip():
            raise ValueError("resource_id is required")
        if not callable(credential_resolver):
            raise ValueError("credential_resolver callback is required")
        if not isinstance(data_class, str) or not data_class.strip():
            raise ValueError("data_class is required")
        if type(timeout_seconds) not in (int, float) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.resource_id = resource_id
        self.registry = registry
        self.credential_resolver = credential_resolver
        self.data_class = data_class
        self.timeout_seconds = float(timeout_seconds)
        self.opener = opener or urllib.request.build_opener(_NoRedirect())

    def _authorize(self, operation: str) -> None:
        self.registry.authorize(
            self.resource_id, operation, FILEBASE_ENDPOINT,
            self.data_class, {"requests": 1},
        )

    def _token(self) -> str:
        token = self.credential_resolver()
        if not isinstance(token, str) or not token.strip():
            raise FilebaseRejected("Filebase credential is unavailable")
        if "\r" in token or "\n" in token:
            raise FilebaseRejected("Filebase credential has invalid characters")
        return token.strip()

    def _request(self, suffix: str, *, method: str,
                 body: bytes | None = None) -> bytes:
        headers = {
            "Authorization": "Bearer " + self._token(),
            "Accept": "application/json",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            FILEBASE_ENDPOINT + suffix, data=body, headers=headers, method=method
        )
        try:
            with self.opener.open(request, timeout=self.timeout_seconds) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise FilebaseRejected(f"Filebase returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise FilebaseRejected("Filebase request failed; local CID reference remains available") from exc
        if len(raw) > MAX_RESPONSE_BYTES:
            raise FilebaseRejected("Filebase response exceeded configured limit")
        return raw

    def pin_cid(self, cid: str, *, name: str = "phonecian-oscar") -> FilebasePinReceipt:
        """Ask Filebase to pin an existing CID; returns its asynchronous request ID."""
        if (not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9]{1,256}", cid)):
            raise ValueError("CID must be 1-256 alphanumeric multibase characters")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,255}", name):
            raise ValueError("name must contain only letters, numbers, dot, underscore, or dash")
        self._authorize("pin")
        body = json.dumps({"cid": cid, "name": name},
                          separators=(",", ":")).encode("utf-8")
        raw = self._request("", method="POST", body=body)
        try:
            result = json.loads(raw.decode("utf-8"))
            request_id = result["requestid"]
            status = result["status"]
            pin = result["pin"]
            returned_cid = pin["cid"]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
            raise FilebaseRejected("Filebase pin response was invalid") from exc
        if (not isinstance(request_id, str) or not request_id
                or len(request_id) > MAX_REQUEST_ID_CHARS
                or not isinstance(returned_cid, str) or returned_cid != cid
                or status not in {"queued", "pinning", "pinned", "failed"}):
            raise FilebaseRejected("Filebase returned invalid pin metadata")
        return FilebasePinReceipt(request_id=request_id, cid=returned_cid, status=status)

    def unpin(self, request_id: str) -> None:
        """Remove a pin by Filebase request ID, not by CID."""
        if (not isinstance(request_id, str) or not request_id
                or len(request_id) > MAX_REQUEST_ID_CHARS):
            raise ValueError("request_id must be 1-256 characters")
        self._authorize("unpin")
        encoded = urllib.parse.quote(request_id, safe="")
        self._request("/" + encoded, method="DELETE")
