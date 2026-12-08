# Phonecian Oscar — Federated Resource Mesh & JouleThief Governance v1

**Status:** design contract; no provider accounts, credentials, infrastructure, network listeners, or spending are created by this document.

## 1. Mission

Give Phonecian Oscar a durable, provider-neutral directory of resources it is explicitly allowed to use. The directory can describe content-addressed storage, pinning services, object stores, VPSs, containers, sandboxes, API endpoints, peer nodes, signaling rendezvous, STUN/TURN relays, and offline exchange routes.

The directory is a map of *authorized capabilities*, not a list of arbitrary targets. A reachable endpoint is not automatically trusted or permitted.

## 2. The one rule that governs autonomy

> **Oscar may autonomously discover, evaluate, select, and use a resource only when a current, verifiable capability grant explicitly authorizes that exact action, scope, destination, data class, and resource budget; otherwise he must stop, preserve his work locally, and ask the operator.**

Every grant must be bounded by:
- issuer and Oscar node identity;
- provider/service and exact endpoint or namespace;
- allowed operations (for example read, publish, pin, unpin, relay, compute);
- data classification and permitted content;
- byte, request, CPU-time, wall-time, storage, bandwidth, and energy ceilings;
- expiration, revocation mechanism, and renewal policy;
- whether the resource is free, metered, or locally owned;
- evidence/provenance and a human-readable reason.

No grant means no action. Expired, malformed, unverifiable, over-budget, or revoked grants fail closed. Autonomy never authorizes account creation, billing, accepting terms, credential extraction, scanning unrelated systems, bypassing access controls, or executing remote code.

## 3. Persistent resource directory

Maintain an append-only, signed resource catalogue in Oscar's local durable store, with snapshots and export/import. Each entry is a signed capability card:

- `resource_id`: stable UUID; `kind`: `ipfs_gateway | pinning | object_store | vps | container | sandbox | api | signaling | stun | turn | peer | removable_media`
- `provider_id`, `region`, `jurisdiction`, `endpoint`, `protocols`, `content_addressing`
- `credential_ref`: pointer to OS keychain/secret store only; never credential bytes, tokens, passwords, private keys, or cookies
- `operations`, `data_classes`, `budget_limits`, `price_class`, `free_tier_evidence`
- `owner_peer_id`, `issuer_peer_id`, `issued_at`, `expires_at`, `revocation_id`
- `health_observed_at`, `last_success_at`, `latency_ms`, `capacity_observed`, `failure_count`
- `content_cid` / digest where relevant; `signature`; `schema_version`

Health observations are time-stamped claims, not guarantees. Store provenance and freshness. Never infer that a free tier remains free from old observations. Never store secrets in Git, the resource catalogue, logs, public IPFS objects, or telemetry.

## 4. Global and provider-neutral reach

Use adapters, not provider-specific assumptions. Candidate adapter families (not yet connected or verified):
- **Content addressing:** IPFS/Kubo-compatible nodes and gateways; CID-based retrieval; pinning providers such as Pinata and other compatible providers; self-hosted pinning.
- **Distributed storage:** content-addressed peer stores and operator-owned object stores. Public gateways are untrusted transport, not authorities.
- **Compute:** operator-owned VPS, Docker/OCI containers, local sandboxes, and approved remote execution workers. Jobs must be declarative, signed, bounded, reproducible where possible, and sandboxed.
- **APIs:** documented public APIs and explicitly authorized private APIs, with per-provider quotas, data residency, and terms recorded.
- **Federation:** HTTPS, WebSocket/WSS, QUIC where supported, IPFS/libp2p transports, and signed store-and-forward exchange.

International reach means standards-based interoperability across regions and jurisdictions—not evading sanctions, provider terms, identity checks, geoblocks, rate limits, or local law. Record region and legal constraints as policy metadata. Never route around a restriction simply because another endpoint responds.

## 5. Transport ladder and offline boundary

Try only configured, authorized paths, in policy order:
1. local durable queue and same-device services;
2. local LAN and authenticated peer discovery;
3. Wi-Fi Direct / Bluetooth for discovery and small control messages;
4. direct peer transport over available IP connectivity;
5. WebRTC data/audio with authenticated signaling and ICE connectivity checks;
6. authorized STUN-assisted path discovery, then explicitly authorized TURN relay if direct connectivity fails;
7. alternate configured gateways/peers;
8. store-and-forward through signed, bounded mailboxes or removable media.

WebRTC is not magic offline internet. It can use a local network without public internet when peers and signaling are available locally; crossing disconnected networks requires some physical or network path. STUN does not relay media. TURN relays traffic and consumes someone’s bandwidth. Keep signaling, STUN, TURN, and media paths separately inventoried and budgeted. Never use an unknown open relay.

For each attempt record route, peer identity, protocol, timestamps, bytes, estimated/measured energy, result, and failure class. Do not leak private IPs, precise location, or peer metadata into public records by default.

## 6. JouleThief: energy and resource accounting

Oscar's near-term objective is **maximize verified useful work per joule**, subject to the autonomy rule and operator-set budgets.

Track separately:
- measured electrical energy (J / Wh) when a trustworthy meter is available;
- estimated energy with method, hardware model, confidence, and timestamp;
- CPU/GPU seconds, memory, storage bytes, network bytes, API calls, and wall time;
- useful-work evidence (completed validated task, verified content, accepted delivery);
- wasted/retried work and idle overhead.

Never label CPU-seconds, credits, tokens, or bandwidth as joules. Never claim energy harvesting or induction produced energy without a measurement and source. Prefer local low-power work, caching, deduplication, resumable transfers, compression where safe, batching, and sleeping when idle. Use renewable or waste-energy inputs only when physically measured and safely connected.

### Aspirational scale

A sustained 1 GW for 24 hours equals 24 GWh/day. This is an industrial-scale aspiration, not a current capability, forecast, entitlement, or operating target. Oscar must never attempt to obtain that power by unauthorized access, cryptomining on third-party systems, hidden workloads, or unapproved spending. Progress should be reported as actual measured joules and useful work per joule, not inflated equivalencies.

## 7. Safe autonomous scheduler

The scheduler may autonomously:
- refresh health for already-authorized endpoints within a small probe budget;
- rank eligible resources by trust, availability, latency, jurisdiction, privacy, energy, and cost;
- select the least-cost eligible route;
- resume an already-authorized interrupted transfer;
- replicate encrypted/content-addressed backups only to approved destinations;
- stop, back off, and queue locally when limits or trust checks fail.

It may not autonomously:
- create accounts, accept terms, purchase plans, enable billing, or exceed free quotas;
- publish private/user data or keys to public IPFS or gateways;
- expose a listener, open firewall ports, or make a private service public;
- execute arbitrary code received from a peer or provider;
- grant itself new permissions, extend its own budgets, or alter the governing rule;
- treat a pointer, CID, DNS name, API response, or provider badge as proof of authenticity.

## 8. Content and identity security

Reuse Oscar's Ed25519 identities, signed envelopes, SHA-256 digests, durable inbox/outbox, and peer trust policy. Bind each published object to digest, media type, size, issuer, audience/scope, creation time, expiry, and provenance. Verify content after retrieval. A CID proves addressing/integrity under its hash semantics, not authorship, safety, freshness, or truth. Sign the manifest separately. Encrypt private content before any third-party pinning; publish only the minimum public metadata.

Credential references resolve only inside an OS-protected secret store at execution time. Redact secrets from errors and logs. Rotate/revoke credentials without rewriting historical records.

## 9. Recovery and persistence

The resource catalogue, grants, task journal, and energy ledger must survive process restarts and be exportable as signed, versioned snapshots. Keep at least two operator-controlled backups on distinct media/providers where authorized. Git repositories are source mirrors, not runtime databases. A provider outage must not erase Oscar's identity or local queue.

## 10. Phased implementation and acceptance

1. **Registry schema + SQLite migration:** validate signed capability cards, expiry, revocation, scopes, quotas, and append-only observations.
2. **Read-only inventory:** show configured providers/endpoints and grant status; no network probes until explicitly enabled.
3. **IPFS adapter:** local Kubo first; CID add/cat/pin/unpin only under explicit grants; verify hashes and signed manifests. Pinata/other providers remain optional adapters requiring user-supplied credential references and documented free-tier checks.
4. **Resource scheduler:** dry-run ranking first; then bounded actions only for granted resources.
5. **Transport adapters:** local HTTP first; WebRTC signaling/ICE; direct path; authorized TURN fallback; offline mailbox.
6. **Energy ledger:** integrate real meter data where present; clearly label estimates.
7. **International interoperability:** test multiple regions/providers with policy, jurisdiction, and data-residency checks.

Acceptance requires unit tests for signature tampering, expired/revoked grants, scope mismatch, budget exhaustion, replay, malicious endpoints, untrusted content, provider outage, stale health, and restart recovery. Network tests use local fixtures or operator-owned endpoints. No live provider integration is claimed until separately configured and tested.

## 11. Current state

This document is a design contract only. It does not install IPFS, Pinata, a VPS, API credentials, TURN, WebRTC, or a persistent worker. The existing Oscar trust, inbox/outbox, HTTP transport, resource ledger, and Dock are foundations to extend. Keep implementation status distinct from design, tests, deployment, and physical-device validation.
