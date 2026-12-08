"""Signed, bounded capability registry for Phonecian Oscar resources.

This is a local authorization catalogue, not a network scanner or provider SDK.
It never stores provider credentials and never performs resource operations.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit

from prudence import LocalIdentity, PeerIdentity, canonical_bytes


class CapabilityRejected(Exception):
    """A resource grant is invalid, untrusted, expired, or out of scope."""


RESOURCE_KINDS = {
    "ipfs_gateway", "pinning", "object_store", "vps", "container",
    "sandbox", "api", "signaling", "stun", "turn", "peer",
    "removable_media",
}
PRICE_CLASSES = {"free", "metered", "operator_owned", "unknown"}
ALLOWED_OPERATIONS = {
    "read", "publish", "pin", "unpin", "compute", "relay", "signal",
    "discover", "store_forward",
}


def _nonempty(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CapabilityRejected(f"{field} must be non-empty text")
    return value.strip()


def _bounded_nonnegative_int(value: Any, field: str) -> int:
    if type(value) is not int or value < 0 or value > 2**63 - 1:
        raise CapabilityRejected(f"{field} must be a bounded non-negative integer")
    return value


@dataclass(frozen=True)
class ResourceGrant:
    resource_id: str
    kind: str
    provider_id: str
    endpoint: str
    jurisdiction: str
    operations: tuple[str, ...]
    data_classes: tuple[str, ...]
    budget_limits: dict[str, int]
    price_class: str
    credential_ref: str | None
    issuer_peer_id: str
    subject_peer_id: str
    issued_at_ms: int
    expires_at_ms: int
    revocation_id: str
    signature_b64: str

    def unsigned(self) -> dict[str, Any]:
        return {
            "resource_id": self.resource_id, "kind": self.kind,
            "provider_id": self.provider_id, "endpoint": self.endpoint,
            "jurisdiction": self.jurisdiction,
            "operations": list(self.operations),
            "data_classes": list(self.data_classes),
            "budget_limits": self.budget_limits,
            "price_class": self.price_class,
            "credential_ref": self.credential_ref,
            "issuer_peer_id": self.issuer_peer_id,
            "subject_peer_id": self.subject_peer_id,
            "issued_at_ms": self.issued_at_ms,
            "expires_at_ms": self.expires_at_ms,
            "revocation_id": self.revocation_id,
        }

    def to_dict(self) -> dict[str, Any]:
        return {**self.unsigned(), "signature_b64": self.signature_b64}

    @classmethod
    def issue(
        cls, issuer: LocalIdentity, *, kind: str, provider_id: str,
        endpoint: str, jurisdiction: str, operations: Iterable[str],
        data_classes: Iterable[str], budget_limits: dict[str, int],
        price_class: str = "unknown", credential_ref: str | None = None,
        ttl_ms: int = 86_400_000, now_ms: int | None = None,
        resource_id: str | None = None,
        subject_peer_id: str | None = None,
    ) -> "ResourceGrant":
        now = now_ms if now_ms is not None else time.time_ns() // 1_000_000
        unsigned = {
            "resource_id": resource_id or str(uuid.uuid4()),
            "kind": kind, "provider_id": provider_id, "endpoint": endpoint,
            "jurisdiction": jurisdiction,
            "operations": sorted(set(operations)),
            "data_classes": sorted(set(data_classes)),
            "budget_limits": dict(budget_limits), "price_class": price_class,
            "credential_ref": credential_ref,
            "issuer_peer_id": issuer.peer.peer_id,
            "subject_peer_id": subject_peer_id or issuer.peer.peer_id,
            "issued_at_ms": now,
            "expires_at_ms": now + ttl_ms, "revocation_id": str(uuid.uuid4()),
        }
        signature = issuer.sign(canonical_bytes(unsigned))
        return cls.from_dict({**unsigned, "signature_b64": signature})

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ResourceGrant":
        required = {
            "resource_id", "kind", "provider_id", "endpoint", "jurisdiction",
            "operations", "data_classes", "budget_limits", "price_class",
            "credential_ref", "issuer_peer_id", "subject_peer_id", "issued_at_ms",
            "expires_at_ms", "revocation_id", "signature_b64",
        }
        if not isinstance(value, dict) or set(value) != required:
            raise CapabilityRejected("grant fields are invalid")
        for field in ("resource_id", "kind", "provider_id", "endpoint",
                      "jurisdiction", "issuer_peer_id", "subject_peer_id", "revocation_id",
                      "signature_b64"):
            _nonempty(value[field], field)
        if value["kind"] not in RESOURCE_KINDS:
            raise CapabilityRejected("unsupported resource kind")
        if value["price_class"] not in PRICE_CLASSES:
            raise CapabilityRejected("unsupported price class")
        parsed = urlsplit(value["endpoint"])
        if parsed.scheme not in {"https", "http", "ipfs", "file", "wss", "ws"}:
            raise CapabilityRejected("endpoint scheme is not supported")
        if parsed.scheme in {"https", "http", "wss", "ws"} and not parsed.hostname:
            raise CapabilityRejected("network endpoint must include a host")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise CapabilityRejected("endpoint must not embed credentials or query data")
        if not isinstance(value["operations"], list) or not value["operations"]:
            raise CapabilityRejected("operations must be a non-empty list")
        if any(op not in ALLOWED_OPERATIONS for op in value["operations"]):
            raise CapabilityRejected("grant contains an unsupported operation")
        if len(set(value["operations"])) != len(value["operations"]):
            raise CapabilityRejected("duplicate operations are not allowed")
        if not isinstance(value["data_classes"], list) or not value["data_classes"]:
            raise CapabilityRejected("data_classes must be a non-empty list")
        if any(not isinstance(x, str) or not x.strip() for x in value["data_classes"]):
            raise CapabilityRejected("data_classes must contain non-empty strings")
        if not isinstance(value["budget_limits"], dict) or not value["budget_limits"]:
            raise CapabilityRejected("budget_limits must be a non-empty object")
        for key, amount in value["budget_limits"].items():
            _nonempty(key, "budget key")
            _bounded_nonnegative_int(amount, f"budget {key}")
        if value["credential_ref"] is not None:
            _nonempty(value["credential_ref"], "credential_ref")
        for field in ("issued_at_ms", "expires_at_ms"):
            _bounded_nonnegative_int(value[field], field)
        if value["expires_at_ms"] <= value["issued_at_ms"]:
            raise CapabilityRejected("grant expiry must follow issue time")
        return cls(
            resource_id=value["resource_id"], kind=value["kind"],
            provider_id=value["provider_id"], endpoint=value["endpoint"],
            jurisdiction=value["jurisdiction"],
            operations=tuple(value["operations"]),
            data_classes=tuple(value["data_classes"]),
            budget_limits=dict(value["budget_limits"]),
            price_class=value["price_class"],
            credential_ref=value["credential_ref"],
            issuer_peer_id=value["issuer_peer_id"],
            subject_peer_id=value["subject_peer_id"],
            issued_at_ms=value["issued_at_ms"],
            expires_at_ms=value["expires_at_ms"],
            revocation_id=value["revocation_id"],
            signature_b64=value["signature_b64"],
        )


class ResourceRegistry:
    """SQLite-backed registry; callers must explicitly invoke authorized actions."""

    def __init__(
        self, path: str | Path, identity: LocalIdentity,
        trusted_issuers: Iterable[PeerIdentity], *,
        clock_ms: Callable[[], int] | None = None,
    ):
        self.path = str(path)
        self.identity = identity
        self.trusted = {peer.peer_id: peer for peer in trusted_issuers}
        self.clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)
        self.db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS resource_grants (
                resource_id TEXT PRIMARY KEY,
                issuer_peer_id TEXT NOT NULL,
                grant_json TEXT NOT NULL,
                signature_b64 TEXT NOT NULL,
                added_at_ms INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS resource_revocations (
                revocation_id TEXT PRIMARY KEY,
                revoked_at_ms INTEGER NOT NULL,
                reason TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS resource_budget_usage (
                resource_id TEXT NOT NULL,
                budget_key TEXT NOT NULL,
                used INTEGER NOT NULL,
                PRIMARY KEY(resource_id, budget_key)
            );
            CREATE TABLE IF NOT EXISTS resource_observations (
                observation_id TEXT PRIMARY KEY,
                resource_id TEXT NOT NULL,
                observed_at_ms INTEGER NOT NULL,
                status TEXT NOT NULL,
                latency_ms INTEGER,
                evidence TEXT NOT NULL
            );
        """)

    def close(self) -> None:
        self.db.close()

    def add_grant(self, grant: ResourceGrant | dict[str, Any]) -> str:
        item = ResourceGrant.from_dict(grant.to_dict() if isinstance(grant, ResourceGrant) else grant)
        issuer = self.trusted.get(item.issuer_peer_id)
        if issuer is None:
            raise CapabilityRejected("grant issuer is not trusted")
        if not issuer.verify(canonical_bytes(item.unsigned()), item.signature_b64):
            raise CapabilityRejected("grant signature is invalid")
        now = self.clock_ms()
        if item.issued_at_ms > now or item.expires_at_ms <= now:
            raise CapabilityRejected("grant is not currently valid")
        if item.subject_peer_id != self.identity.peer.peer_id:
            raise CapabilityRejected("grant is not addressed to this Oscar identity")
        encoded = json.dumps(item.to_dict(), sort_keys=True, separators=(",", ":"))
        try:
            self.db.execute(
                "INSERT INTO resource_grants VALUES (?, ?, ?, ?, ?)",
                (item.resource_id, item.issuer_peer_id, encoded,
                 item.signature_b64, now),
            )
        except sqlite3.IntegrityError as exc:
            raise CapabilityRejected("resource_id already exists") from exc
        return item.resource_id

    def revoke(self, revocation_id: str, reason: str = "operator revoked") -> bool:
        _nonempty(revocation_id, "revocation_id")
        _nonempty(reason, "reason")
        cur = self.db.execute(
            "INSERT OR IGNORE INTO resource_revocations VALUES (?, ?, ?)",
            (revocation_id, self.clock_ms(), reason[:500]),
        )
        return cur.rowcount == 1

    def get_grant(self, resource_id: str) -> ResourceGrant | None:
        row = self.db.execute(
            "SELECT grant_json FROM resource_grants WHERE resource_id = ?",
            (resource_id,),
        ).fetchone()
        if row is None:
            return None
        try:
            return ResourceGrant.from_dict(json.loads(row["grant_json"]))
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise CapabilityRejected("stored grant is corrupt") from exc

    def list_grants(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT resource_id, grant_json FROM resource_grants ORDER BY added_at_ms"
        ).fetchall()
        return [{"resource_id": row["resource_id"],
                 "grant": json.loads(row["grant_json"])} for row in rows]

    def authorize(
        self, resource_id: str, operation: str, destination: str,
        data_class: str, costs: dict[str, int],
    ) -> ResourceGrant:
        """Validate scope and atomically reserve cumulative budget before use."""
        if not isinstance(costs, dict) or not costs:
            raise CapabilityRejected("costs must be a non-empty object")
        grant = self.get_grant(resource_id)
        if grant is None:
            raise CapabilityRejected("resource has no grant")
        now = self.clock_ms()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            revoked = self.db.execute(
                "SELECT 1 FROM resource_revocations WHERE revocation_id = ?",
                (grant.revocation_id,),
            ).fetchone()
            if revoked or now < grant.issued_at_ms or now >= grant.expires_at_ms:
                raise CapabilityRejected("grant is expired, not-yet-valid, or revoked")
            issuer = self.trusted.get(grant.issuer_peer_id)
            if (issuer is None or grant.subject_peer_id != self.identity.peer.peer_id
                    or not issuer.verify(canonical_bytes(grant.unsigned()), grant.signature_b64)):
                raise CapabilityRejected("stored grant signature or subject is invalid")
            if operation not in grant.operations:
                raise CapabilityRejected("operation is outside grant scope")
            if destination != grant.endpoint:
                raise CapabilityRejected("destination is outside grant scope")
            if data_class not in grant.data_classes:
                raise CapabilityRejected("data class is outside grant scope")
            for key, amount in costs.items():
                _bounded_nonnegative_int(amount, f"cost {key}")
                if key not in grant.budget_limits:
                    raise CapabilityRejected(f"budget not granted: {key}")
                row = self.db.execute(
                    "SELECT used FROM resource_budget_usage WHERE resource_id = ? AND budget_key = ?",
                    (resource_id, key),
                ).fetchone()
                used = row["used"] if row else 0
                if used + amount > grant.budget_limits[key]:
                    raise CapabilityRejected(f"cumulative budget exhausted: {key}")
            for key, amount in costs.items():
                self.db.execute(
                    "INSERT INTO resource_budget_usage VALUES (?, ?, ?) "
                    "ON CONFLICT(resource_id, budget_key) DO UPDATE SET used = used + excluded.used",
                    (resource_id, key, amount),
                )
            self.db.execute("COMMIT")
            return grant
        except Exception:
            self.db.execute("ROLLBACK")
            raise

    def budget_usage(self, resource_id: str) -> dict[str, int]:
        rows = self.db.execute(
            "SELECT budget_key, used FROM resource_budget_usage WHERE resource_id = ?",
            (resource_id,),
        ).fetchall()
        return {row["budget_key"]: row["used"] for row in rows}

    def record_observation(
        self, resource_id: str, status: str, *,
        latency_ms: int | None = None, evidence: str = "",
    ) -> str:
        if self.get_grant(resource_id) is None:
            raise CapabilityRejected("cannot observe an unregistered resource")
        _nonempty(status, "status")
        if latency_ms is not None:
            _bounded_nonnegative_int(latency_ms, "latency_ms")
        observation_id = str(uuid.uuid4())
        self.db.execute(
            "INSERT INTO resource_observations VALUES (?, ?, ?, ?, ?, ?)",
            (observation_id, resource_id, self.clock_ms(), status,
             latency_ms, evidence[:2000]),
        )
        return observation_id

    def observations(self, resource_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT observation_id, observed_at_ms, status, latency_ms, evidence "
            "FROM resource_observations WHERE resource_id = ? ORDER BY observed_at_ms",
            (resource_id,),
        ).fetchall()
        return [dict(row) for row in rows]
