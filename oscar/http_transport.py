"""Oscar Phase D: bounded HTTPS/loopback HTTP peer transport.

The client uses urllib with normal TLS certificate verification. Cleartext HTTP
is permitted only for loopback development/tests. The server handler is intended
to sit behind a TLS terminator (or a server configured with TLS); do not expose
it on a public interface over cleartext HTTP.
"""
from __future__ import annotations

import ipaddress
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from typing import Any, Callable

from message_bus import MessageRejected, MessageStore
from prudence import canonical_bytes

PROTOCOL_PATH = "/v1/exchange"
MAX_BATCH_SIZE = 100
MAX_REQUEST_BYTES = 2 * 1024 * 1024


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class HttpMessageTransport:
    """Client adapter for one explicitly configured Oscar peer endpoint."""

    def __init__(
        self,
        endpoint: str,
        *,
        timeout_seconds: float = 10.0,
        ssl_context: ssl.SSLContext | None = None,
        allow_insecure_loopback: bool = False,
        max_batch_size: int = MAX_BATCH_SIZE,
    ):
        parsed = urllib.parse.urlsplit(endpoint)
        if parsed.scheme not in ("https", "http") or not parsed.hostname:
            raise ValueError("endpoint must be an absolute HTTPS URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("endpoint credentials, query, and fragment are not allowed")
        if parsed.scheme == "http" and not (
            allow_insecure_loopback and _is_loopback_host(parsed.hostname)
        ):
            raise ValueError("cleartext HTTP is allowed only for explicit loopback tests")
        if type(timeout_seconds) not in (int, float) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if type(max_batch_size) is not int or not 1 <= max_batch_size <= MAX_BATCH_SIZE:
            raise ValueError("max_batch_size must be between 1 and 100")
        self.endpoint = endpoint.rstrip("/") + (
            "" if parsed.path.rstrip("/").endswith(PROTOCOL_PATH) else PROTOCOL_PATH
        )
        self.timeout_seconds = float(timeout_seconds)
        self.ssl_context = ssl_context or ssl.create_default_context()
        self.allow_insecure_loopback = allow_insecure_loopback
        self.max_batch_size = max_batch_size

    def exchange(self, outbound_envelopes, delivery_receipts):
        if len(outbound_envelopes) > self.max_batch_size or len(delivery_receipts) > self.max_batch_size:
            raise MessageRejected("outbound exchange batch exceeds configured limit")
        body = canonical_bytes({
            "protocol": 1,
            "envelopes": outbound_envelopes,
            "delivery_receipts": delivery_receipts,
        })
        if len(body) > MAX_REQUEST_BYTES:
            raise MessageRejected("exchange request exceeds byte limit")
        request = urllib.request.Request(
            self.endpoint,
            data=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=self.ssl_context)
        )
        try:
            with opener.open(request, timeout=self.timeout_seconds) as response:
                if response.status != 200:
                    raise MessageRejected(f"peer returned HTTP {response.status}")
                raw = response.read(MAX_REQUEST_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise MessageRejected(f"peer returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise MessageRejected("peer exchange failed; queued messages remain durable") from exc
        if len(raw) > MAX_REQUEST_BYTES:
            raise MessageRejected("peer response exceeds byte limit")
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MessageRejected("peer response is not valid JSON") from exc
        required = {"protocol", "inbound_envelopes", "delivery_receipts", "accepted_receipt_ids"}
        if not isinstance(result, dict) or set(result) != required or result["protocol"] != 1:
            raise MessageRejected("peer response schema or protocol is invalid")
        for field in ("inbound_envelopes", "delivery_receipts", "accepted_receipt_ids"):
            if not isinstance(result[field], list) or len(result[field]) > self.max_batch_size:
                raise MessageRejected(f"peer response {field} exceeds configured limit")
        return _exchange_batch(result)


def _exchange_batch(value):
    # Local import avoids making transport.py depend on this HTTP adapter.
    from transport import ExchangeBatch
    return ExchangeBatch(
        inbound_envelopes=value["inbound_envelopes"],
        delivery_receipts=value["delivery_receipts"],
        accepted_receipt_ids=value["accepted_receipt_ids"],
    )


def make_peer_handler(store: MessageStore, *, max_batch_size: int = MAX_BATCH_SIZE):
    """Create a bounded HTTP handler bound to one local MessageStore.

    The hosting process must bind to loopback/LAN deliberately and provide TLS
    before any non-loopback exposure. Message signatures remain mandatory even
    inside TLS; TLS protects confidentiality and endpoint integrity in transit.
    """
    if type(max_batch_size) is not int or not 1 <= max_batch_size <= MAX_BATCH_SIZE:
        raise ValueError("max_batch_size must be between 1 and 100")

    class OscarPeerHandler(BaseHTTPRequestHandler):
        server_version = "OscarPeer/1"
        sys_version = ""

        def log_message(self, format, *args):
            return

        def _reply(self, status: int, payload: dict[str, Any]):
            raw = canonical_bytes(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/health":
                self._reply(200, {"status": "ok", "protocol": 1})
            else:
                self._reply(404, {"error": "not-found"})

        def do_POST(self):
            if self.path != PROTOCOL_PATH:
                self._reply(404, {"error": "not-found"})
                return
            if self.headers.get_content_type() != "application/json":
                self._reply(415, {"error": "content-type-must-be-json"})
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._reply(411, {"error": "content-length-required"})
                return
            if length < 1 or length > MAX_REQUEST_BYTES:
                self._reply(413, {"error": "request-size-out-of-bounds"})
                return
            try:
                request = json.loads(self.rfile.read(length).decode("utf-8"))
                required = {"protocol", "envelopes", "delivery_receipts"}
                if not isinstance(request, dict) or set(request) != required or request["protocol"] != 1:
                    raise MessageRejected("request schema or protocol is invalid")
                envelopes = request["envelopes"]
                receipts = request["delivery_receipts"]
                if not isinstance(envelopes, list) or not isinstance(receipts, list):
                    raise MessageRejected("exchange queues must be arrays")
                if len(envelopes) > max_batch_size or len(receipts) > max_batch_size:
                    raise MessageRejected("exchange batch exceeds configured limit")

                # Bind every response to one explicitly trusted caller. A
                # peer cannot poll or enumerate another peer's outbox.
                caller_ids = {
                    item.get("sender_peer_id")
                    for item in [*envelopes, *receipts]
                    if isinstance(item, dict) and isinstance(item.get("sender_peer_id"), str)
                }
                if len(caller_ids) > 1:
                    raise MessageRejected("one exchange may represent only one peer")
                caller_peer_id = next(iter(caller_ids), None)
                if caller_peer_id is not None and caller_peer_id not in store.trusted:
                    raise MessageRejected("caller is not a configured trusted peer")

                accepted_receipt_ids = []
                for receipt in receipts:
                    if receipt.get("sender_peer_id") != caller_peer_id:
                        raise MessageRejected("receipt sender does not match exchange peer")
                    store.accept_delivery_receipt(receipt)
                    accepted_receipt_ids.append(receipt["message_id"])

                for envelope in envelopes:
                    if not isinstance(envelope, dict):
                        raise MessageRejected("envelope must be an object")
                    if envelope.get("sender_peer_id") != caller_peer_id:
                        raise MessageRejected("envelope sender does not match exchange peer")
                    try:
                        store.receive(envelope)
                    except MessageRejected as exc:
                        # Safe retry path: only an exact byte-equivalent envelope
                        # already committed by this peer is treated as a retry.
                        message_id = envelope.get("message_id") if isinstance(envelope, dict) else None
                        if not isinstance(message_id, str):
                            raise
                        with store._connect() as conn:
                            row = conn.execute(
                                "SELECT envelope_json FROM message_inbox WHERE message_id=?",
                                (message_id,),
                            ).fetchone()
                            if row is None or canonical_bytes(json.loads(row["envelope_json"])) != canonical_bytes(envelope):
                                raise exc
                            conn.execute(
                                "UPDATE message_receipts SET sent_at_ms=NULL WHERE message_id=?",
                                (message_id,),
                            )

                # Empty unauthenticated polls are harmless and reveal no
                # queue state. Only return records explicitly addressed to
                # the authenticated caller.
                outbound = [
                    item for item in store.pending_outbox(max_batch_size)
                    if caller_peer_id is not None and item["recipient_peer_id"] == caller_peer_id
                ]
                receipts_for_caller = [
                    item for item in store.pending_receipts(max_batch_size)
                    if caller_peer_id is not None and item["sender_peer_id"] == caller_peer_id
                ]
                response = {
                    "protocol": 1,
                    "inbound_envelopes": outbound,
                    "delivery_receipts": receipts_for_caller,
                    "accepted_receipt_ids": accepted_receipt_ids,
                }
                # A sent receipt is re-queued if the peer retries the exact
                # original envelope after a lost response.
                for receipt in receipts_for_caller:
                    store.mark_receipt_sent(receipt["message_id"])
                self._reply(200, response)
            except (MessageRejected, ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
                self._reply(400, {"error": "exchange-rejected"})
            except Exception:
                self._reply(500, {"error": "peer-internal-error"})

    return OscarPeerHandler
