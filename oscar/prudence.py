"""Oscar's fail-closed PoP trust primitives.

Ed25519 signatures, canonical JSON, bounded HLC admission, receipt binding,
and durable SQLite records. No network listener or remote code execution.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def canonical_bytes(value: dict[str, Any]) -> bytes:
    """Stable UTF-8 encoding used for every signature and content digest."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def b64encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def b64decode(value: str) -> bytes:
    try:
        return base64.b64decode(value.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError("invalid base64 encoding") from exc


@dataclass(frozen=True)
class PeerIdentity:
    """Ed25519 identity; private key material is never part of public_record."""
    public_key_b64: str

    @property
    def peer_id(self) -> str:
        return hashlib.sha256(b64decode(self.public_key_b64)).hexdigest()

    def public_record(self) -> dict[str, str]:
        return {"algorithm": "Ed25519", "peer_id": self.peer_id,
                "public_key": self.public_key_b64}

    def verify(self, message: bytes, signature_b64: str) -> bool:
        try:
            key = Ed25519PublicKey.from_public_bytes(b64decode(self.public_key_b64))
            key.verify(b64decode(signature_b64), message)
            return True
        except (InvalidSignature, ValueError, TypeError):
            return False


class LocalIdentity:
    """Local signing identity. Persist private_bytes() only in owner-controlled storage."""

    def __init__(self, private_key: Ed25519PrivateKey):
        self._private_key = private_key
        raw = private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        self.peer = PeerIdentity(b64encode(raw))

    @classmethod
    def generate(cls) -> "LocalIdentity":
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def from_private_bytes(cls, raw: bytes) -> "LocalIdentity":
        return cls(Ed25519PrivateKey.from_private_bytes(raw))

    def private_bytes(self) -> bytes:
        return self._private_key.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )

    def sign(self, message: bytes) -> str:
        return b64encode(self._private_key.sign(message))


@dataclass(frozen=True)
class SignedPost:
    record_id: str
    author_peer_id: str
    hlc_wall_ms: int
    hlc_logical: int
    payload: dict[str, Any]
    signature_b64: str

    def unsigned(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "author_peer_id": self.author_peer_id,
            "hlc_wall_ms": self.hlc_wall_ms,
            "hlc_logical": self.hlc_logical,
            "payload": self.payload,
        }

    @property
    def subject_hash(self) -> str:
        return hashlib.sha256(canonical_bytes(self.unsigned())).hexdigest()

    @classmethod
    def create(cls, identity: LocalIdentity, record_id: str,
               hlc_wall_ms: int, hlc_logical: int,
               payload: dict[str, Any]) -> "SignedPost":
        unsigned = {
            "record_id": record_id,
            "author_peer_id": identity.peer.peer_id,
            "hlc_wall_ms": hlc_wall_ms,
            "hlc_logical": hlc_logical,
            "payload": payload,
        }
        return cls(record_id, identity.peer.peer_id, hlc_wall_ms,
                   hlc_logical, payload,
                   identity.sign(canonical_bytes(unsigned)))


@dataclass(frozen=True)
class EvidenceReceipt:
    record_id: str
    issuer_peer_id: str
    subject_hash: str
    action: str
    outcome: str
    signature_b64: str

    def unsigned(self) -> dict[str, str]:
        return {
            "record_id": self.record_id,
            "issuer_peer_id": self.issuer_peer_id,
            "subject_hash": self.subject_hash,
            "action": self.action,
            "outcome": self.outcome,
        }

    @classmethod
    def create(cls, identity: LocalIdentity, record_id: str,
               subject_hash: str, action: str, outcome: str) -> "EvidenceReceipt":
        unsigned = {
            "record_id": record_id,
            "issuer_peer_id": identity.peer.peer_id,
            "subject_hash": subject_hash,
            "action": action,
            "outcome": outcome,
        }
        return cls(record_id, identity.peer.peer_id, subject_hash, action,
                   outcome, identity.sign(canonical_bytes(unsigned)))


class PrudenceError(Exception):
    """Base class for deterministic admission failures."""


class InvalidRecord(PrudenceError):
    pass


class FutureClock(InvalidRecord):
    pass


class DuplicateRecord(InvalidRecord):
    pass


class ReceiptRejected(InvalidRecord):
    pass


class PrudenceStore:
    """Durable, fail-closed local record store.

    The injected clock returns Unix milliseconds. max_clock_skew_ms is an
    admission bound, not a replacement for monotonic timers used by leases.
    """

    def __init__(self, path: str | Path, *, max_clock_skew_ms: int = 120_000,
                 max_receipts: int = 16,
                 trusted_issuers: Iterable[str] | None = None,
                 clock_ms: Callable[[], int] | None = None):
        if max_clock_skew_ms < 0 or max_receipts < 1:
            raise ValueError("clock skew must be nonnegative and max_receipts positive")
        self.path = str(path)
        self.max_clock_skew_ms = max_clock_skew_ms
        self.max_receipts = max_receipts
        self.trusted_issuers = set(trusted_issuers or ())
        self.clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS prudence_posts (
                record_id TEXT PRIMARY KEY,
                author_peer_id TEXT NOT NULL,
                hlc_wall_ms INTEGER NOT NULL CHECK(hlc_wall_ms >= 0),
                hlc_logical INTEGER NOT NULL CHECK(hlc_logical >= 0),
                payload_json TEXT NOT NULL,
                subject_hash TEXT NOT NULL UNIQUE,
                signature_b64 TEXT NOT NULL,
                stored_at_ms INTEGER NOT NULL
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS prudence_receipts (
                record_id TEXT NOT NULL REFERENCES prudence_posts(record_id),
                issuer_peer_id TEXT NOT NULL,
                subject_hash TEXT NOT NULL,
                action TEXT NOT NULL,
                outcome TEXT NOT NULL,
                signature_b64 TEXT NOT NULL,
                stored_at_ms INTEGER NOT NULL,
                PRIMARY KEY(record_id, issuer_peer_id)
            )""")

    def submit_post(self, post: SignedPost, author: PeerIdentity) -> str:
        if not post.record_id or len(post.record_id) > 200:
            raise InvalidRecord("record_id must contain 1..200 characters")
        if post.author_peer_id != author.peer_id:
            raise InvalidRecord("author identity does not match signing key")
        if not isinstance(post.payload, dict):
            raise InvalidRecord("post payload must be a JSON object")
        if post.hlc_wall_ms < 0 or post.hlc_logical < 0:
            raise InvalidRecord("HLC values must be nonnegative")
        if post.hlc_wall_ms > self.clock_ms() + self.max_clock_skew_ms:
            raise FutureClock("peer HLC exceeds configured future-skew bound")
        if not author.verify(canonical_bytes(post.unsigned()), post.signature_b64):
            raise InvalidRecord("post signature verification failed")
        encoded_payload = canonical_bytes(post.payload).decode("utf-8")
        digest = post.subject_hash
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT INTO prudence_posts
                (record_id,author_peer_id,hlc_wall_ms,hlc_logical,payload_json,
                 subject_hash,signature_b64,stored_at_ms)
                VALUES(?,?,?,?,?,?,?,?)""",
                (post.record_id, post.author_peer_id, post.hlc_wall_ms,
                 post.hlc_logical, encoded_payload, digest, post.signature_b64,
                 self.clock_ms()),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise DuplicateRecord("record_id or subject hash already exists") from exc
        finally:
            conn.close()
        return digest

    def submit_receipt(self, receipt: EvidenceReceipt, issuer: PeerIdentity) -> int:
        if receipt.issuer_peer_id != issuer.peer_id:
            raise ReceiptRejected("receipt issuer does not match signing key")
        if not issuer.verify(canonical_bytes(receipt.unsigned()), receipt.signature_b64):
            raise ReceiptRejected("receipt signature verification failed")
        if receipt.issuer_peer_id not in self.trusted_issuers:
            raise ReceiptRejected("issuer is not in the configured trusted issuer set")

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            post = conn.execute(
                "SELECT author_peer_id,subject_hash,payload_json FROM prudence_posts WHERE record_id=?",
                (receipt.record_id,),
            ).fetchone()
            if post is None:
                raise ReceiptRejected("receipt references an unknown record")
            if receipt.issuer_peer_id == post["author_peer_id"]:
                raise ReceiptRejected("author cannot witness their own record")
            if receipt.subject_hash != post["subject_hash"]:
                raise ReceiptRejected("receipt subject hash does not match record")
            payload = json.loads(post["payload_json"])
            if receipt.action != payload.get("expected_action"):
                raise ReceiptRejected("receipt action does not match record")
            if receipt.outcome != payload.get("expected_outcome"):
                raise ReceiptRejected("receipt outcome does not match record")
            count = conn.execute(
                "SELECT COUNT(*) FROM prudence_receipts WHERE record_id=?",
                (receipt.record_id,),
            ).fetchone()[0]
            if count >= self.max_receipts:
                raise ReceiptRejected("record has reached its receipt limit")
            conn.execute(
                """INSERT INTO prudence_receipts
                (record_id,issuer_peer_id,subject_hash,action,outcome,signature_b64,stored_at_ms)
                VALUES(?,?,?,?,?,?,?)""",
                (receipt.record_id, receipt.issuer_peer_id, receipt.subject_hash,
                 receipt.action, receipt.outcome, receipt.signature_b64, self.clock_ms()),
            )
            conn.commit()
            return count + 1
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise ReceiptRejected("duplicate issuer receipt for this record") from exc
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_post(self, record_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM prudence_posts WHERE record_id=?", (record_id,)
            ).fetchone()
            if row is None:
                return None
            result = dict(row)
            result["payload"] = json.loads(result.pop("payload_json"))
            return result

    def receipt_count(self, record_id: str) -> int:
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM prudence_receipts WHERE record_id=?",
                (record_id,),
            ).fetchone()[0]
