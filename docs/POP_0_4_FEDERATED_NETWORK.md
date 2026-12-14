# Oscar Federated Network — PoP 0.4 Design
**Status:** Proposed protocol and implementation plan  
**Version:** 0.4-draft  
**Scope:** Multi-system peer networking, safe resource sharing, offline operation, and verifiable work  
**Compatibility:** Builds on the PoP 0.3 `PrudenceEngine` / `Node::settle()` design and Oscar's existing local resource ledger. This document does not claim that the network transports or federation are implemented.

## 1. Purpose

Oscar must be able to operate across devices and environments without depending on one hosting provider, repository, cloud account, or always-on coordinator. A node may be a phone, laptop, home server, community bridge, or temporary field device. Nodes may appear, disappear, sleep, lose internet access, and reconnect later.

The network is designed around four principles:

1. **Local sovereignty:** each node owns its identity, data, policy, storage, and resource budget.
2. **Connectivity is not authority:** discovering or connecting to a peer never grants permission to execute work, read private data, relay arbitrary traffic, or consume resources.
3. **Transport independence:** the same signed protocol envelopes can move over LAN, Bluetooth-assisted exchange, WebRTC, libp2p, removable media, or a later transport.
4. **Evidence before trust:** remote claims are advertisements until verified; task results are untrusted until checked against the task manifest and policy.

The operating rule is:

> Intelligence proposes. Prudence admits. A lease limits. A transport carries. Evidence verifies. The local owner remains in control.

## 2. Architecture: planes, tiers, and roles

### 2.1 Separate control plane from data plane

**Control plane** carries identity, capability advertisements, discovery, lease requests, policy epochs, revocations, task manifests, acknowledgements, and evidence receipts. Control messages are small, signed, replay-resistant, and safe to queue offline.

**Data plane** carries explicitly authorized task inputs, outputs, and content-addressed chunks. It is governed by a live lease with byte, time, storage, and task limits. A data-plane connection must not implicitly widen control-plane permissions.

### 2.2 Functional tiers

Tiers describe capabilities, not a permanent ranking of nodes. A node can participate in more than one tier.

| Tier | Responsibility | Initial implementation |
|---|---|---|
| 0 — Local core | Identity, local policy, durable event ledger, budgets, admission decisions | Existing Oscar local runtime and SQLite ledger |
| 1 — Nearby links | Local discovery and bootstrap without internet | LAN/mDNS; QR, NFC, Bluetooth, USB/manual exchange |
| 2 — Peer transport | Encrypted peer sessions and bounded relaying | WebRTC DataChannels; libp2p transport adapter |
| 3 — Resource federation | Capability exchange, leases, task routing, content transfer | Signed Capability Cards, ResourceLease, TaskManifest |
| 4 — Prudence and governance | Witness receipts, policy epochs, revocation, quorum proposals | PoP engine integration; quorum protocol remains a later implementation |

### 2.3 Node roles

Roles are temporary capabilities, not identities or ranks:

- **worker:** accepts a specific leased task.
- **relay:** forwards bounded encrypted envelopes or chunks without interpreting task content.
- **archive:** stores explicitly addressed, encrypted content for a defined retention period.
- **witness:** verifies and signs evidence about a defined event.
- **coordinator:** proposes task placement or synchronization; cannot override local admission.
- **client:** requests a service or task.

A node may disable any role at any time. Role advertisements do not grant role permissions.

## 3. Identity and trust

### 3.1 Peer identity

Each node has a stable `PeerId` derived from a public-key identity. The private key is generated and held locally. Prefer OS-backed secure storage when available; otherwise use encrypted local storage with a clear warning about device compromise. Private keys are never transmitted.

A peer identity record contains:

- `peer_id`: stable identifier derived from the public key.
- `public_key`: encoded public key and declared algorithm.
- `created_at`: informational creation time.
- `key_epoch`: monotonically increasing key version.
- `signature`: proof of possession over the canonical identity record.

Key rotation creates a signed transition from the previous key where possible. Recovery from a lost key requires explicit owner recovery or re-enrollment; the network must not silently infer that a replacement key is the same person or device.

### 3.2 CapabilityCard

A CapabilityCard is a short-lived, signed advertisement. It is descriptive, not an authorization.

Required fields:

- protocol version and schema identifier
- peer identity and key epoch
- issue time, expiry time, and unique nonce
- supported task types and protocol features
- available resource ranges (not exact device telemetry by default)
- supported transports and reachability hints
- role offers (worker, relay, archive, witness, coordinator)
- policy digest and optional software build digest
- signature over canonical serialized fields

Do not advertise private IPs, precise location, installed applications, user files, or detailed hardware identifiers by default. The owner may explicitly opt into additional disclosure.

Capabilities are estimates. The receiving node must still request a lease and the offering node must independently admit it.

### 3.3 Trust states

Use explicit states rather than a single trusted/untrusted Boolean:

1. **Seen:** discovered, not authenticated.
2. **Authenticated:** cryptographic proof of key possession succeeded.
3. **Known:** owner or policy has recorded the peer.
4. **Eligible:** peer meets task-specific policy.
5. **Leased:** a specific bounded operation was authorized.
6. **Suspended / revoked:** no new work; active leases follow local revocation policy.

Trust is scoped to an identity, task type, and policy epoch. A witness for one action is not automatically trusted for every action.

## 4. ResourceLease and admission

A ResourceLease is the only authorization to consume another node's offered capacity. It is bilateral: the requester signs a request, and the resource owner signs an acceptance after local admission.

Required lease fields:

- unique `lease_id` and protocol version
- requester and provider PeerIds
- task or capability scope
- policy epoch and capability-card digest
- not-before and expiry bounds
- maximum compute seconds
- maximum ingress and egress bytes
- maximum storage bytes and retention duration
- maximum task count / concurrency
- permitted input and output content hashes or namespace
- cancellation and revocation behavior
- monotonic sequence / nonce for replay protection
- signatures from both parties

Admission must reserve budget atomically in the provider's local ledger before the lease becomes active. The existing Oscar ledger's atomic reservation and idempotent settlement model is the intended local accounting foundation. A reservation failure means no lease. A disconnected peer cannot assume that a previous reservation remains available after expiry or revocation.

**Hard limits:** no negative or unbounded quotas; no implicit paid API usage; no paid fallback; no resource borrowing across nodes without an explicit lease. A node must reject a request that exceeds its own configured $0-only policy.

A lease is not a remote shell credential. It authorizes only the declared task class and data scope.

## 5. TaskManifest and execution safety

A TaskManifest describes work in a deterministic, inspectable form.

Required fields:

- `task_id`, schema version, and idempotency key
- requester identity and accepted lease ID
- task type from a local allowlist
- input content hashes and declared sizes
- expected output schema and maximum output size
- deterministic parameters and resource estimate
- deadline / expiry and retry policy
- verification method (hash, schema, deterministic recomputation, or named verifier)
- cancellation policy
- signature

### 5.1 Safe task classes

Initial task classes should be declarative and allowlisted, for example:

- hash / integrity verification
- compression or bounded format conversion
- indexing explicitly shared content
- replication of encrypted blobs
- bounded metadata extraction
- test execution against a fixed, reviewed test bundle

Arbitrary remote shell, arbitrary code upload, unrestricted file access, credential access, and privilege escalation are **out of scope**. If future versions support user-supplied code, it must run in a separately configured sandbox with no ambient secrets, no host filesystem access by default, bounded CPU/memory/time/network, and explicit local owner approval. Sandboxing is not assumed to be a perfect security boundary.

### 5.2 Result verification

A worker returns a signed result envelope containing task ID, lease ID, input hashes, output hashes, resource accounting, completion status, and worker identity. The requester verifies:
- signature and identity;
- lease is valid for the task and was not revoked before execution;
- input and output hashes;
- declared output schema and size;
- resource use does not exceed lease bounds;
- task-specific verification succeeds.

A worker's self-reported resource accounting is evidence, not unquestionable truth. Disputes remain visible and must not be silently settled as success.

## 6. Transport ladder and offline operation

Transport selection is opportunistic. The protocol payload and authorization rules remain the same regardless of carrier.

Preferred order:

1. **Local direct:** same LAN, Ethernet, Wi-Fi, Wi-Fi Direct where supported, or USB networking.
2. **Nearby bootstrap:** QR, NFC, Bluetooth, or removable media exchanges a signed connection invitation or pending envelope.
3. **Direct peer path:** WebRTC DataChannel or another authenticated direct transport.
4. **Bounded relay:** a reachable, explicitly authorized relay forwards encrypted data under byte/time limits.
5. **Store-carry-forward:** signed envelopes and encrypted content are queued until a path becomes available.

### 6.1 WebRTC reality check

WebRTC DataChannels provide encrypted peer data transport once a usable network path is established. They do not create connectivity by themselves.

- On a LAN, peers can exchange signaling locally and attempt direct ICE connectivity.
- On the public internet, ICE uses connectivity candidates; STUN can help discover NAT mappings, but does not guarantee traversal.
- TURN relay is a fallback only when a reachable TURN service exists. A free/open-source TURN implementation is software, not free infrastructure or a magically reachable endpoint.
- Offline QR/NFC/Bluetooth exchange can move signaling data or invitations, but the peers still need a shared network path (or later relay/store-carry-forward) to exchange live WebRTC data.
- No node should assume that a WebRTC offer/answer exchanged offline means a call or data channel is connected.

Oscar should expose connection states such as `discovered`, `signaling-exchanged`, `checking-path`, `direct-connected`, `relay-connected`, `queued-offline`, and `disconnected`. Do not collapse these into a misleading “online” flag.

### 6.2 Local discovery

First implementation should use local-network discovery (mDNS/DNS-SD) only as a hint. Discovery records are unauthenticated until challenged and verified. Avoid broadcast storms: rate-limit announcements, use expiry, and do not broadcast private capability details.

QR/NFC/Bluetooth bootstrap should carry a short-lived, single-use invitation or signed rendezvous record. It must not contain a long-lived owner secret.

### 6.3 Store-and-forward

When no live path exists, queue signed envelopes in a durable outbox. Each envelope has a unique ID, creation time, expiry, sender identity, destination or topic scope, payload hash, and signature. Receivers deduplicate by envelope ID and reject expired or invalid envelopes. Queue limits apply to count, bytes, age, and per-peer allocation.

Store-and-forward is delayed delivery, not live communication. Expired leases must not become valid merely because a queued request arrives later.

## 7. Protocol envelope and synchronization

Use a versioned canonical serialization. JSON may be used for human-readable development fixtures, but signatures must be computed over a documented canonical representation; never sign arbitrary JSON text whose key ordering or whitespace can vary.

Suggested envelope:

```text
Envelope {
  protocol_version,
  envelope_id,
  message_type,
  sender_peer_id,
  recipient_peer_id_or_scope,
  sender_key_epoch,
  created_at,
  expires_at,
  sequence,
  correlation_id,
  payload_hash,
  payload,
  signature
}
```

Message types for the first protocol slice:

- `HELLO`, `CHALLENGE`, `IDENTITY_PROOF`
- `CAPABILITY_ADVERTISE`, `CAPABILITY_QUERY`
- `LEASE_REQUEST`, `LEASE_ACCEPT`, `LEASE_REJECT`, `LEASE_REVOKE`
- `TASK_OFFER`, `TASK_ACCEPT`, `TASK_RESULT`, `TASK_CANCEL`
- `CONTENT_GET`, `CONTENT_CHUNK`, `CONTENT_ACK`
- `EVIDENCE_RECEIPT`, `POLICY_EPOCH`, `PEER_REVOKE`

All message handlers must validate version, signature, size, expiry, sequence/nonce, sender state, and policy before causing side effects. Unknown message types are rejected or safely quarantined; they are never interpreted as commands.

## 8. Content-addressed data and replication

Use content hashes to identify immutable blobs. A hash proves byte identity, not authorship, correctness, safety, or permission to access the content.

- Encrypt private content before sending it to an untrusted relay or archive.
- Separate content identity from authorization to fetch it.
- Use bounded chunk sizes and resumable transfers.
- Verify each chunk and the final whole-object hash.
- Deduplicate only within a privacy scope that does not reveal sensitive cross-user equality.
- Retention is governed by an explicit lease or archive contract.
- Revocation prevents future fetches where possible; it cannot guarantee erasure of copies already received by an untrusted peer.

IPFS or another content-addressed system may be evaluated as an optional storage adapter. It must not become a mandatory dependency or the only route to retrieve essential metadata. The protocol should remain usable with direct HTTP, local filesystem, removable media, or other adapters.

## 9. PrudenceEngine integration

PoP 0.3 provides a useful deterministic decision seam, but the current source is not yet a production trust or network implementation. Before network admission is enabled, address these known gaps:

1. **Clock skew:** propagate and reject failed peer-HLC observations; never ignore the result. Expiry and replay protection must also use monotonic local deadlines after admission.
2. **Real signatures:** replace Boolean `valid_sig` placeholders with cryptographic verification over canonical bytes and an explicit algorithm/key policy.
3. **Receipt binding:** bind each receipt to the exact subject hash, action, outcome, policy epoch, and issuer. Reject mismatched receipts.
4. **Duplicate identity:** reject duplicate record IDs or make insertion explicitly idempotent with collision detection.
5. **Durability:** replace in-memory-only persistence with transactional durable storage before acknowledging a record as committed.
6. **Admission integration:** reserve and settle resource budgets through Oscar's local ledger; do not maintain a separate uncoordinated budget.
7. **Governance:** Tier 2 proposals remain proposals until a specified quorum protocol and key custody design are implemented and tested. Do not label a queued proposal as consensus.
8. **Transport boundary:** keep transports behind adapters; transport success must never bypass policy admission.

The PrudenceEngine should decide whether an action is allowed and emit a typed action. A node-local executor applies that action only after rechecking current policy, lease, and budget. A transport adapter carries already-authorized envelopes; it does not decide trust.

## 10. Threat model and required defenses

Assume peers may be buggy, compromised, malicious, stale, or simply offline. Assume relays can observe traffic metadata and may drop, delay, replay, reorder, or duplicate messages. Do not assume a connected peer is honest.

| Threat | Required defense |
|---|---|
| Forged identity / capability | Verify signatures and proof of possession |
| Replay / duplicate delivery | Unique IDs, sequence/nonce, expiry, durable deduplication |
| Clock manipulation | Bounded skew, HLC validation, monotonic local deadlines |
| Quota exhaustion | Atomic reservation, hard caps, per-peer rate limits |
| Malicious task input | Strict schemas, size limits, allowlisted task types |
| Malicious worker result | Hash/schema checks and task-specific verification |
| Relay inspection | End-to-end encryption; metadata minimization |
| Relay abuse | Explicit relay leases, byte/time caps, rate limits |
| Peer revocation | Local denylist/revocation state; reject new work immediately |
| Offline replay after expiry | Verify expiry at receipt and again at admission |
| Storage exhaustion | Queue quotas, retention expiry, per-peer allocation |
| Coordinator compromise | Local admission remains authoritative; no global override |
| Key loss | Explicit recovery/re-enrollment; never silently trust replacement key |

No design can guarantee that data already disclosed to a peer is later erased. Minimize disclosure before transfer.

## 11. Observability and operator control

Oscar's local console should eventually show, without exposing secrets:

- node identity fingerprint and key epoch
- transport availability and last successful contact
- peer count by trust state
- active leases and remaining limits
- queued envelopes and bytes by age
- tasks accepted, rejected, completed, failed, and awaiting verification
- relay traffic totals and resource ledger totals
- policy epoch, revocations, and integrity warnings

The console must distinguish local live telemetry from imported snapshots. A stale snapshot must show its timestamp and must never be presented as current state. No public dashboard should reveal private peer addresses, keys, file names, or precise device telemetry.

Owner controls must include pause networking, disable each role, revoke peer, cancel lease, clear pending outbox, and export an auditable local record. Controls should be local-first and usable without a cloud account.

## 12. Implementation sequence

### Phase A — PoP 0.4 trust hardening
- Define canonical signed records and key handling.
- Enforce clock-skew errors.
- Bind receipts to subject/action/outcome.
- Add duplicate-ID handling.
- Add durable transaction boundary and migration tests.
- Add adversarial unit tests before enabling network admission.

**Exit:** invalid signatures, expired messages, duplicate IDs, and mismatched receipts are rejected deterministically.

### Phase B — Network protocol core
- Add versioned envelope types and strict size limits.
- Add durable inbox/outbox, deduplication, expiry, and replay tests.
- Add CapabilityCard and peer state machine.
- Add local operator controls and audit events.

**Exit:** two local processes can authenticate, exchange capabilities, queue messages offline, reconnect, and deduplicate without a public service.

### Phase C — Local and direct transports
- Add mDNS discovery as an unauthenticated hint.
- Add explicit QR/manual bootstrap.
- Add a transport adapter interface.
- Prototype WebRTC DataChannel with local signaling and direct LAN path.
- Add libp2p adapter only after the protocol core is stable.

**Exit:** tests demonstrate LAN direct exchange and accurately report when no path exists. WebRTC is not marked connected until the data channel is actually open.

### Phase D — Leases and safe tasks
- Integrate bilateral leases with the local atomic resource ledger.
- Start with fixed allowlisted tasks (hash verification and encrypted blob replication).
- Add bounded chunk transfer, resume, cancellation, and result verification.
- Test concurrent lease requests and provider shutdown.

**Exit:** no task runs without a valid lease; no resource limit can be exceeded by concurrent requests; results are independently verifiable.

### Phase E — Federation and governance
- Add witness receipts and policy epoch propagation.
- Specify quorum membership, key custody, and failure behavior before implementing consensus.
- Add multi-hop routing and bounded relay reservations.
- Evaluate optional content-addressed storage adapters.

**Exit:** nodes can federate across independent operators without a central authority being able to grant access or spend local resources.

## 13. Minimum adversarial acceptance matrix

Every test must assert both the returned decision and the absence of forbidden side effects.

- Invalid signature: reject; no peer state or budget change.
- Expired CapabilityCard: ignore; no lease offer.
- Duplicate envelope: process at most once.
- Same ID with different payload hash: quarantine as collision.
- Future-skewed HLC: reject or quarantine according to explicit policy; never silently accept.
- Receipt for wrong subject/action/outcome: reject.
- Lease request above quota: reject before task dispatch.
- Two concurrent requests competing for the same remaining budget: at most one can reserve it.
- Revoked peer with queued message: reject on reconnect.
- Expired lease delivered late: reject; no task execution.
- Malformed or oversized manifest/chunk: reject before allocation.
- Worker returns wrong output hash: mark unverified; do not settle as success.
- Relay drops or duplicates chunks: transfer retries safely and final hash remains authoritative.
- Node restarts with pending outbox: recover durable queue and preserve deduplication.
- No internet / no common LAN: report disconnected or queued-offline; never claim a live peer path.
- TURN unavailable: report direct-path failure and no relay path; do not invent a free fallback.
- Policy changes during lease: apply documented revocation rules and prevent new work.
- Clock moves backwards: monotonic lease deadlines do not extend.

## 14. Explicit non-goals for this version

- No global superuser, master node, or mandatory cloud coordinator.
- No automatic trust based solely on discovery, shared network, or successful transport.
- No arbitrary remote shell or unrestricted remote code execution.
- No assumption that WebRTC, STUN, TURN, IPFS, GitHub, GitLab, Render, or any one provider is always available.
- No claim that offline signaling creates a live network path.
- No claim that a proposed governance action has achieved consensus.
- No paid API, paid relay, or paid hosting fallback.
- No guarantee of 24/7 operation on mobile operating systems.

## 15. Definition of done for PoP 0.4

PoP 0.4 is ready to move from design to implementation only when:
- protocol schemas and canonical signature rules are versioned;
- identity, replay, expiry, and receipt-binding tests pass;
- local persistence and atomic resource reservations are verified;
- a two-node local integration test demonstrates authenticated capability exchange;
- offline queue/reconnect and duplicate-delivery tests pass;
- logs and console distinguish proposed, admitted, executing, completed, and verified states;
- documentation clearly states which transports and features are implemented versus experimental.

**Current state:** this document is a design artifact. It does not add WebRTC, libp2p, peer discovery, task execution, or federation to the running Oscar runtime. Those are separate implementation phases with their own tests and evidence.
