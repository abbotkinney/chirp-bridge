"""Optional Pinata pinning adapter.

Credentials are resolved at call time from an operator-owned secret store.
This module never creates accounts, stores keys, logs tokens, or follows redirects.
"""
from __future__ import annotations

import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from resource_registry import CapabilityRejected, ResourceRegistry

PINATA_ENDPOINT = "https://api.pinata.cloud"
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_RESPONSE_BYTES = 256 * 1024


class PinataRejected(Exception):
    """A Pinata operation failed or was refused by local policy."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class PinataReceipt:
    cid: str
    pin_size: int
    timestamp: str | None


class PinataAdapter:
    """Bounded legacy Pinata IPFS API client, gated by Oscar's resource registry."""

    def __init__(
        self, resource_id: str, registry: ResourceRegistry,
        credential_resolver: Callable[[], str], *,
        data_class: str = "public-content",
        timeout_seconds: float = 15.0,
        max_upload_bytes: int = MAX_UPLOAD_BYTES,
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
        if type(max_upload_bytes) is not int or not 1 <= max_upload_bytes <= MAX_UPLOAD_BYTES:
            raise ValueError("max_upload_bytes must be between 1 and 8 MiB")
        self.resource_id = resource_id
        self.registry = registry
        self.credential_resolver = credential_resolver
        self.data_class = data_class
        self.timeout_seconds = float(timeout_seconds)
        self.max_upload_bytes = max_upload_bytes
        self.opener = opener or urllib.request.build_opener(_NoRedirect())

    def _authorize(self, operation: str, costs: dict[str, int]) -> None:
        self.registry.authorize(
            self.resource_id, operation, PINATA_ENDPOINT, self.data_class, costs
        )

    def _token(self) -> str:
        token = self.credential_resolver()
        if not isinstance(token, str) or not token.strip():
            raise PinataRejected("Pinata credential is unavailable")
        if "\\r" in token or "\\n" in token:
            raise PinataRejected("Pinata credential has invalid characters")
        return token.strip()

    def _request(self, path: str, *, method: str, body: bytes | None = None,
                 content_type: str | None = None) -> bytes:
        headers = {
            "Authorization": "Bearer " + self._token(),
            "Accept": "application/json",
        }
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(
            PINATA_ENDPOINT + path, data=body, headers=headers, method=method
        )
        try:
            with self.opener.open(request, timeout=self.timeout_seconds) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            # Never include response body or authorization data in logs/errors.
            raise PinataRejected(f"Pinata returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise PinataRejected("Pinata request failed; local copy remains available") from exc
        if len(raw) > MAX_RESPONSE_BYTES:
            raise PinataRejected("Pinata response exceeded configured limit")
        return raw

    def pin_bytes(self, data: bytes, *, filename: str = "oscar-object") -> PinataReceipt:
        if not isinstance(data, bytes) or not data:
            raise ValueError("data must be non-empty bytes")
        if len(data) > self.max_upload_bytes:
            raise ValueError("upload exceeds configured byte limit")
        if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", filename):
            raise ValueError("filename must contain only letters, numbers, dot, underscore, or dash")
        self._authorize("publish", {"bytes": len(data), "requests": 1})
        boundary = "----oscar-pinata-" + secrets.token_hex(16)
        prefix = (
            f"--{boundary}\\r\\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\\r\\n'
            "Content-Type: application/octet-stream\\r\\n\\r\\n"
        ).encode("utf-8")
        suffix = f"\\r\\n--{boundary}--\\r\\n".encode("ascii")
        body = prefix + data + suffix
        raw = self._request(
            "/pinning/pinFileToIPFS", method="POST", body=body,
            content_type=f"multipart/form-data; boundary={boundary}",
        )
        try:
            result = json.loads(raw.decode("utf-8"))
            cid = result["IpfsHash"]
            pin_size = int(result["PinSize"])
            timestamp = result.get("Timestamp")
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise PinataRejected("Pinata upload response was invalid") from exc
        if not isinstance(cid, str) or not cid or len(cid) > 256 or pin_size < 0:
            raise PinataRejected("Pinata returned invalid pin metadata")
        if timestamp is not None and not isinstance(timestamp, str):
            raise PinataRejected("Pinata returned invalid timestamp metadata")
        return PinataReceipt(cid=cid, pin_size=pin_size, timestamp=timestamp)

    def unpin(self, cid: str) -> None:
        if not isinstance(cid, str) or not cid or len(cid) > 256:
            raise ValueError("CID must be 1-256 characters")
        self._authorize("unpin", {"requests": 1})
        encoded_cid = urllib.parse.quote(cid, safe="")
        self._request("/pinning/unpin/" + encoded_cid, method="DELETE")
