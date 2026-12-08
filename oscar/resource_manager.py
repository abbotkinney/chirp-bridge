"""Permission-aware resource ranking for Phonecian Oscar.

This module evaluates already-granted resources. It performs no discovery,
network requests, provider calls, credential resolution, or resource actions.
Callers must still use ResourceRegistry.authorize immediately before an action.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from prudence import canonical_bytes
from resource_registry import CapabilityRejected, ResourceRegistry

HEALTH_TTL_MS = 15 * 60 * 1000
_HEALTH_ORDER = {"healthy": 0, "degraded": 1, "unknown": 2}


@dataclass(frozen=True)
class ResourceCandidate:
    resource_id: str
    provider_id: str
    kind: str
    endpoint: str
    jurisdiction: str
    price_class: str
    health: str
    latency_ms: int | None
    last_observed_at_ms: int | None
    remaining_budget: dict[str, int]


class ResourceManager:
    """Rank eligible grants without consuming budget or performing I/O."""

    def __init__(self, registry: ResourceRegistry, *,
                 health_ttl_ms: int = HEALTH_TTL_MS, clock_ms=None):
        if type(health_ttl_ms) is not int or health_ttl_ms < 1:
            raise ValueError("health_ttl_ms must be a positive integer")
        self.registry = registry
        self.health_ttl_ms = health_ttl_ms
        self.clock_ms = clock_ms or registry.clock_ms

    def rank(self, *, operation: str, data_class: str, costs: dict[str, int],
             resource_ids: Iterable[str] | None = None) -> list[ResourceCandidate]:
        """Return eligible resources, best first; does not reserve budgets."""
        if not isinstance(operation, str) or not operation.strip():
            raise CapabilityRejected("operation must be non-empty text")
        if not isinstance(data_class, str) or not data_class.strip():
            raise CapabilityRejected("data_class must be non-empty text")
        if not isinstance(costs, dict) or not costs:
            raise CapabilityRejected("costs must be a non-empty object")
        for key, amount in costs.items():
            if not isinstance(key, str) or not key.strip():
                raise CapabilityRejected("budget keys must be non-empty text")
            if type(amount) is not int or amount < 0 or amount > 2**63 - 1:
                raise CapabilityRejected("costs must be bounded non-negative integers")

        wanted = None if resource_ids is None else set(resource_ids)
        now = self.clock_ms()
        candidates = []
        for row in self.registry.list_grants():
            grant = self.registry.get_grant(row["resource_id"])
            if grant is None or (wanted is not None and grant.resource_id not in wanted):
                continue
            if grant.price_class not in {"free", "operator_owned"}:
                continue
            if now < grant.issued_at_ms or now >= grant.expires_at_ms:
                continue
            issuer = self.registry.trusted.get(grant.issuer_peer_id)
            if (issuer is None or grant.subject_peer_id != self.registry.identity.peer.peer_id
                    or not issuer.verify(canonical_bytes(grant.unsigned()), grant.signature_b64)):
                continue
            revoked = self.registry.db.execute(
                "SELECT 1 FROM resource_revocations WHERE revocation_id = ?",
                (grant.revocation_id,),
            ).fetchone()
            if revoked or operation not in grant.operations or data_class not in grant.data_classes:
                continue
            if any(key not in grant.budget_limits for key in costs):
                continue
            used = self.registry.budget_usage(grant.resource_id)
            remaining = {key: grant.budget_limits[key] - used.get(key, 0)
                         for key in grant.budget_limits}
            if any(remaining.get(key, -1) < amount for key, amount in costs.items()):
                continue

            observations = self.registry.observations(grant.resource_id)
            latest = observations[-1] if observations else None
            observed_at = latest["observed_at_ms"] if latest else None
            health, latency = "unknown", None
            if latest and 0 <= now - observed_at <= self.health_ttl_ms:
                status = latest["status"]
                if status in _HEALTH_ORDER:
                    health, latency = status, latest["latency_ms"]
                elif status == "unhealthy":
                    continue
            candidates.append(ResourceCandidate(
                resource_id=grant.resource_id, provider_id=grant.provider_id,
                kind=grant.kind, endpoint=grant.endpoint,
                jurisdiction=grant.jurisdiction, price_class=grant.price_class,
                health=health, latency_ms=latency,
                last_observed_at_ms=observed_at, remaining_budget=remaining,
            ))

        return sorted(candidates, key=lambda item: (
            _HEALTH_ORDER[item.health],
            item.latency_ms if item.latency_ms is not None else 2**63 - 1,
            item.provider_id, item.resource_id,
        ))

    def select(self, **requirements) -> ResourceCandidate | None:
        """Return the best eligible candidate, or None; still performs no action."""
        ranked = self.rank(**requirements)
        return ranked[0] if ranked else None
