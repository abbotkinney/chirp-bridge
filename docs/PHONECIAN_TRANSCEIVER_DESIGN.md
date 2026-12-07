# Chirp Bridge — Phonecian Transceiver Core

Branch: `feat/phonecian-transceiver-core`

## Product direction

Chirp Bridge is a store-and-forward transceiver: it hears frames on one adapter, validates and classifies them, stores them when necessary, and retransmits them through an authorized adapter when a path exists. It is not merely a chat client or a radio UI.

The design goal is a field device that can survive partitions and heterogeneous links without pretending that hearing, forwarding, or relay custody proves final delivery.

## Invariants

Every adapter and future durable store must preserve these invariants:

1. **Origin authenticity** — the origin signs the immutable frame content with Ed25519. A relay must never rewrite the origin or payload.
2. **Bounded work** — payloads are capped at 64 KiB in the router core. Larger objects must use content-addressed blobs and explicit chunking.
3. **Finite propagation** — each frame has a signed maximum hop budget and a mutable remaining-hop counter. A relay consumes one hop before retransmission.
4. **Replay resistance** — each node admits a bounded set of `(origin, message)` identifiers and suppresses duplicates.
5. **Expiry** — frames have creation and expiry times. Expired frames are not forwarded.
6. **Local policy** — forwarding is an opt-in local decision, with priority classes so emergency traffic can be handled differently from bulk traffic.
7. **Evidence semantics** — `Heard`, `Stored`, `Forwarded`, `AcceptedByRelay`, `Acknowledged`, and `Confirmed` are separate states. No adapter may report confirmation merely because it transmitted bytes.
8. **Adapter isolation** — radio, serial, WebSocket, WebRTC, and browser adapters should feed the same router policy rather than implementing their own trust rules.

## Current increment

`crates/cb-router/src/transceiver.rs` implements the policy primitives and tests for:

- authenticated frame creation and verification;
- signed maximum hop budget with safe decrementing;
- payload, lifetime, and hop validation;
- bounded replay suppression;
- priority-aware forwarding policy;
- explicit delivery-state transitions.

The current increment intentionally does **not** claim to provide a production wire codec, durable queue, key rotation, delegated relay signatures, or hardware interoperability.

## Next increments

### 1. Canonical wire envelope

Add versioned binary encoding with strict length checks, canonical endianness, signature encoding, and malformed-frame tests. The existing 13-byte Chirp header should remain an adapter-facing envelope, while the authenticated frame becomes the protocol payload.

### 2. Durable store-and-forward

Add a bounded durable queue behind a trait such as:

```rust
trait FrameStore {
    fn put(&mut self, frame: &AuthenticatedFrame) -> Result<(), StoreError>;
    fn next(&mut self, policy: &ForwardPolicy, now: u64) -> Option<AuthenticatedFrame>;
    fn mark(&mut self, id: FrameId, state: DeliveryState) -> Result<(), StoreError>;
}
```

The first implementation should use SQLite or an append-only log with crash-safe commit semantics. Emergency frames must not be evicted to admit bulk traffic.

### 3. Relay provenance

The current origin signature protects content. A later envelope should add authenticated relay stamps, each binding relay identity, received time, outgoing adapter, and the remaining hop count. Relay custody must remain distinct from destination acknowledgement.

### 4. Capability-aware adapters

Each adapter should expose capabilities such as maximum frame size, cost, energy, legal band, available direction, and whether it is receive-only. Forwarding policy should reject a frame when the adapter cannot satisfy local safety or resource policy.

### 5. Integration tests

Test serial-to-WebSocket, WebSocket-to-radio, offline restart, duplicate radio reception, partition/reconnection, emergency-vs-bulk scheduling, and malformed/adversarial frames. Hardware tests must remain separate from deterministic protocol tests.

## Relationship to Phonecian Bridge

Phonecian supplies the protocol discipline: identity, provenance, resource limits, evidence states, and partition-first behavior. Chirp supplies the concrete transceiver: it hears, stores, translates, and retransmits. The two should meet at the router and adapter interfaces, not through a wholesale merge of unrelated application code.
