"""Oscar Phase B: bounded, signed, durable store-and-forward messages.

This module stores declarative JSON messages only. It has no sockets, transport,
scheduler, plugin execution, shell access, or remote-command interpreter.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from prudence import LocalIdentity, PeerIdentity, canonical_bytes


class MessageRejected(Exception):
    """A message failed admission; callers must fail closed."""


@dataclass(frozen=True)
class MessageEnvelope:
    message_id: str
    sender_peer_id: str
    recipient_peer_id: str
    created_at_ms: int
    expires_at_ms: int
    payload: dict[str, Any]
    payload_sha256: str
    signature_b64: str

    def unsigned(self) -> dict[str, Any]:
        return {
            "message_id": self.message_id,
            "sender_peer_id": self.sender_peer_id,
            "recipient_peer_id": self.recipient_peer_id,
            "created_at_ms": self.created_at_ms,
            "expires_at_ms": self.expires_at_ms,
            "payload": self.payload,
            "payload_sha256": self.payload_sha256,
        }

    def to_dict(self) -> dict[str, Any]:
        result = self.unsigned()
        result["signature_b64"] = self.signature_b64
        return result

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "MessageEnvelope":
        required = {
            "message_id", "sender_peer_id", "recipient_peer_id",
            "created_at_ms", "expires_at_ms", "payload",
            "payload_sha256", "signature_b64",
        }
        if not isinstance(value, dict) or set(value) != required:
            raise MessageRejected("message envelope fields are invalid")
        if not isinstance(value["payload"], dict):
            raise MessageRejected("message payload must be a JSON object")
        for field in ("message_id", "sender_peer_id", "recipient_peer_id",
                      "payload_sha256", "signature_b64"):
            if not isinstance(value[field], str):
                raise MessageRejected(f"{field} must be text")
        for field in ("created_at_ms", "expires_at_ms"):
            if type(value[field]) is not int:
                raise MessageRejected(f"{field} must be an integer")
        return cls(**value)


@dataclass(frozen=True)
class DeliveryReceipt:
    """Signed proof that the named recipient durably committed a message."""
    message_id: str
    sender_peer_id: str
    recipient_peer_id: str
    received_at_ms: int
    status: str
    signature_b64: str

    def unsigned(self) -> dict[str, Any]:
        return {
            "message_id": self.message_id,
            "sender_peer_id": self.sender_peer_id,
            "recipient_peer_id": self.recipient_peer_id,
            "received_at_ms": self.received_at_ms,
            "status": self.status,
        }

    def to_dict(self) -> dict[str, Any]:
        result = self.unsigned()
        result["signature_b64"] = self.signature_b64
        return result

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "DeliveryReceipt":
        required = {"message_id", "sender_peer_id", "recipient_peer_id",
                    "received_at_ms", "status", "signature_b64"}
        if not isinstance(value, dict) or set(value) != required:
            raise MessageRejected("delivery receipt fields are invalid")
        for key in ("message_id", "sender_peer_id", "recipient_peer_id",
                    "status", "signature_b64"):
            if not isinstance(value[key], str):
                raise MessageRejected(f"receipt {key} must be text")
        if type(value["received_at_ms"]) is not int:
            raise MessageRejected("receipt timestamp must be an integer")
        return cls(**value)


class MessageStore:
    """SQLite inbox/outbox with explicit peer trust and bounded admission."""

    def __init__(
        self,
        path: str | Path,
        identity: LocalIdentity,
        trusted_peers: Iterable[PeerIdentity],
        *,
        clock_ms: Callable[[], int] | None = None,
        max_clock_skew_ms: int = 120_000,
        max_ttl_ms: int = 7 * 24 * 60 * 60 * 1000,
        max_payload_bytes: int = 64 * 1024,
        max_queue_messages: int = 1000,
        max_queue_bytes: int = 8 * 1024 * 1024,
    ):
        if min(max_clock_skew_ms, max_ttl_ms) < 0:
            raise ValueError("clock and TTL bounds must be nonnegative")
        if min(max_payload_bytes, max_queue_messages, max_queue_bytes) < 1:
            raise ValueError("queue and payload limits must be positive")
        self.path = str(path)
        self.identity = identity
        self.trusted = {peer.peer_id: peer for peer in trusted_peers}
        self.clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)
        self.max_clock_skew_ms = max_clock_skew_ms
        self.max_ttl_ms = max_ttl_ms
        self.max_payload_bytes = max_payload_bytes
        self.max_queue_messages = max_queue_messages
        self.max_queue_bytes = max_queue_bytes
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS message_outbox (
                message_id TEXT PRIMARY KEY,
                envelope_json TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                created_at_ms INTEGER NOT NULL,
                expires_at_ms INTEGER NOT NULL,
                delivered_at_ms INTEGER
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS message_inbox (
                message_id TEXT PRIMARY KEY,
                sender_peer_id TEXT NOT NULL,
                envelope_json TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                received_at_ms INTEGER NOT NULL,
                expires_at_ms INTEGER NOT NULL,
                acknowledged_at_ms INTEGER
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS message_receipts (
                message_id TEXT PRIMARY KEY,
                receipt_json TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                queued_at_ms INTEGER NOT NULL,
                sent_at_ms INTEGER
            )""")

    def _queue_size(self, conn: sqlite3.Connection, table: str) -> tuple[int, int]:
        row = conn.execute(
            f"SELECT COUNT(*), COALESCE(SUM(size_bytes),0) FROM {table} "
            + ("WHERE delivered_at_ms IS NULL" if table == "message_outbox"
               else "WHERE sent_at_ms IS NULL" if table == "message_receipts"
               else "WHERE acknowledged_at_ms IS NULL")
        ).fetchone()
        return int(row[0]), int(row[1])

    def _prune_expired(self, conn: sqlite3.Connection, now_ms: int) -> None:
        # Expired unacknowledged records no longer consume bounded queue space.
        conn.execute("DELETE FROM message_outbox WHERE expires_at_ms <= ?", (now_ms,))
        conn.execute("DELETE FROM message_inbox WHERE expires_at_ms <= ?", (now_ms,))

    def _check_capacity(self, conn: sqlite3.Connection, table: str,
                        size: int) -> None:
        count, used = self._queue_size(conn, table)
        if count + 1 > self.max_queue_messages or used + size > self.max_queue_bytes:
            raise MessageRejected("message queue capacity exceeded")

    def enqueue(self, recipient: PeerIdentity, payload: dict[str, Any],
                *, ttl_ms: int = 24 * 60 * 60 * 1000) -> MessageEnvelope:
        """Sign and durably queue an outbound JSON message."""
        if recipient.peer_id not in self.trusted:
            raise MessageRejected("recipient is not a configured trusted peer")
        if not isinstance(payload, dict):
            raise MessageRejected("payload must be a JSON object")
        now = self.clock_ms()
        if type(ttl_ms) is not int or ttl_ms < 1 or ttl_ms > self.max_ttl_ms:
            raise MessageRejected("message TTL is outside configured bounds")
        payload_raw = canonical_bytes(payload)
        if len(payload_raw) > self.max_payload_bytes:
            raise MessageRejected("payload exceeds configured byte limit")
        unsigned = {
            "message_id": str(uuid.uuid4()),
            "sender_peer_id": self.identity.peer.peer_id,
            "recipient_peer_id": recipient.peer_id,
            "created_at_ms": now,
            "expires_at_ms": now + ttl_ms,
            "payload": payload,
            "payload_sha256": hashlib.sha256(payload_raw).hexdigest(),
        }
        envelope = MessageEnvelope(
            **unsigned, signature_b64=self.identity.sign(canonical_bytes(unsigned))
        )
        encoded = canonical_bytes(envelope.to_dict()).decode("utf-8")
        size = len(encoded.encode("utf-8"))
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            self._prune_expired(conn, now)
            self._check_capacity(conn, "message_outbox", size)
            conn.execute(
                """INSERT INTO message_outbox
                (message_id,envelope_json,size_bytes,created_at_ms,expires_at_ms)
                VALUES(?,?,?,?,?)""",
                (envelope.message_id, encoded, size, now, now + ttl_ms),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return envelope

    def receive(self, raw: MessageEnvelope | dict[str, Any]) -> str:
        """Verify and durably commit an inbound message before acknowledging it."""
        # Re-parse dataclass inputs too, so callers cannot bypass strict validation.
        envelope = MessageEnvelope.from_dict(
            raw.to_dict() if isinstance(raw, MessageEnvelope) else raw
        )
        now = self.clock_ms()
        if not envelope.message_id or len(envelope.message_id) > 200:
            raise MessageRejected("message ID is invalid")
        if envelope.recipient_peer_id != self.identity.peer.peer_id:
            raise MessageRejected("message is addressed to another peer")
        sender = self.trusted.get(envelope.sender_peer_id)
        if sender is None:
            raise MessageRejected("sender is not a configured trusted peer")
        if envelope.created_at_ms < 0 or envelope.expires_at_ms <= envelope.created_at_ms:
            raise MessageRejected("message timestamps are invalid")
        if envelope.created_at_ms > now + self.max_clock_skew_ms:
            raise MessageRejected("message timestamp is too far in the future")
        if envelope.expires_at_ms <= now:
            raise MessageRejected("message has expired")
        if envelope.expires_at_ms - envelope.created_at_ms > self.max_ttl_ms:
            raise MessageRejected("message TTL exceeds configured maximum")
        payload_raw = canonical_bytes(envelope.payload)
        if len(payload_raw) > self.max_payload_bytes:
            raise MessageRejected("payload exceeds configured byte limit")
        digest = hashlib.sha256(payload_raw).hexdigest()
        if digest != envelope.payload_sha256:
            raise MessageRejected("payload digest mismatch")
        if not sender.verify(canonical_bytes(envelope.unsigned()), envelope.signature_b64):
            raise MessageRejected("message signature verification failed")
        encoded = canonical_bytes(envelope.to_dict()).decode("utf-8")
        size = len(encoded.encode("utf-8"))
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            self._prune_expired(conn, now)
            self._check_capacity(conn, "message_inbox", size)
            conn.execute(
                """INSERT INTO message_inbox
                (message_id,sender_peer_id,envelope_json,size_bytes,received_at_ms,expires_at_ms)
                VALUES(?,?,?,?,?,?)""",
                (envelope.message_id, envelope.sender_peer_id, encoded, size,
                 now, envelope.expires_at_ms),
            )
            receipt_unsigned = {
                "message_id": envelope.message_id,
                "sender_peer_id": envelope.sender_peer_id,
                "recipient_peer_id": self.identity.peer.peer_id,
                "received_at_ms": now,
                "status": "durably-stored",
            }
            receipt = DeliveryReceipt(
                **receipt_unsigned,
                signature_b64=self.identity.sign(canonical_bytes(receipt_unsigned)),
            )
            receipt_json = canonical_bytes(receipt.to_dict()).decode("utf-8")
            receipt_size = len(receipt_json.encode("utf-8"))
            self._check_capacity(conn, "message_receipts", receipt_size)
            conn.execute(
                """INSERT INTO message_receipts
                (message_id,receipt_json,size_bytes,queued_at_ms)
                VALUES(?,?,?,?)""",
                (envelope.message_id, receipt_json, receipt_size, now),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise MessageRejected("replayed or duplicate message ID") from exc
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        # Return only after SQLite commit: this is the durable-receipt boundary.
        return envelope.message_id

    def pending_outbox(self, limit: int = 100) -> list[dict[str, Any]]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT envelope_json FROM message_outbox
                WHERE delivered_at_ms IS NULL AND expires_at_ms > ?
                ORDER BY created_at_ms,message_id LIMIT ?""",
                (self.clock_ms(), limit),
            ).fetchall()
        return [json.loads(row["envelope_json"]) for row in rows]

    def accept_delivery_receipt(self, raw: DeliveryReceipt | dict[str, Any]) -> bool:
        """Mark an outbound message delivered only after verifying recipient proof."""
        receipt = DeliveryReceipt.from_dict(
            raw.to_dict() if isinstance(raw, DeliveryReceipt) else raw
        )
        peer = self.trusted.get(receipt.recipient_peer_id)
        if peer is None:
            raise MessageRejected("delivery receipt signer is not trusted")
        if receipt.sender_peer_id != self.identity.peer.peer_id:
            raise MessageRejected("delivery receipt is for another sender")
        if receipt.status != "durably-stored":
            raise MessageRejected("delivery receipt status is not durable")
        if receipt.received_at_ms > self.clock_ms() + self.max_clock_skew_ms:
            raise MessageRejected("delivery receipt timestamp is in the future")
        if not peer.verify(canonical_bytes(receipt.unsigned()), receipt.signature_b64):
            raise MessageRejected("delivery receipt signature verification failed")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT envelope_json FROM message_outbox WHERE message_id=?",
                (receipt.message_id,),
            ).fetchone()
            if row is None:
                conn.rollback()
                raise MessageRejected("delivery receipt references an unknown message")
            envelope = MessageEnvelope.from_dict(json.loads(row["envelope_json"]))
            if envelope.recipient_peer_id != receipt.recipient_peer_id:
                conn.rollback()
                raise MessageRejected("delivery receipt is from the wrong recipient")
            if receipt.received_at_ms < envelope.created_at_ms - self.max_clock_skew_ms:
                conn.rollback()
                raise MessageRejected("delivery receipt predates the message")
            if receipt.received_at_ms > envelope.expires_at_ms:
                conn.rollback()
                raise MessageRejected("delivery receipt was created after message expiry")
            cursor = conn.execute(
                """UPDATE message_outbox SET delivered_at_ms=?
                WHERE message_id=? AND delivered_at_ms IS NULL""",
                (receipt.received_at_ms, receipt.message_id),
            )
            conn.commit()
            return cursor.rowcount == 1

    def pending_receipts(self, limit: int = 100) -> list[dict[str, Any]]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT receipt_json FROM message_receipts
                WHERE sent_at_ms IS NULL ORDER BY queued_at_ms,message_id LIMIT ?""",
                (limit,),
            ).fetchall()
        return [json.loads(row["receipt_json"]) for row in rows]

    def mark_receipt_sent(self, message_id: str) -> bool:
        """Mark a queued receipt sent only after the adapter confirms peer acceptance."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                """UPDATE message_receipts SET sent_at_ms=?
                WHERE message_id=? AND sent_at_ms IS NULL""",
                (self.clock_ms(), message_id),
            )
            conn.commit()
            return cursor.rowcount == 1

    def pending_inbox(self, limit: int = 100) -> list[dict[str, Any]]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT envelope_json FROM message_inbox
                WHERE acknowledged_at_ms IS NULL AND expires_at_ms > ?
                ORDER BY received_at_ms,message_id LIMIT ?""",
                (self.clock_ms(), limit),
            ).fetchall()
        return [json.loads(row["envelope_json"]) for row in rows]

    def acknowledge_inbox(self, message_id: str) -> bool:
        """Mark an inbox item handled by the local application, idempotently."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                """UPDATE message_inbox SET acknowledged_at_ms=?
                WHERE message_id=? AND acknowledged_at_ms IS NULL""",
                (self.clock_ms(), message_id),
            )
            conn.commit()
            return cursor.rowcount == 1
