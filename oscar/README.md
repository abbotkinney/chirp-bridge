# Oscar — the Joule Thief

Oscar is a portable Python resource ledger and admission controller. It measures and allocates authorized spare capacity: free CI minutes, sandbox runtime, API calls, bandwidth, storage and explicitly donated compute.

## Ethos and hard limits
- Capture unused capacity; do not steal accounts, credentials, compute, bandwidth or quota.
- Use provider-approved free tiers, public offers, explicitly donated machines and APIs whose terms permit the intended use.
- Never evade rate limits, create fake accounts, rotate identities to defeat quotas, scrape secrets, mine on unsuspecting devices, or use machines without consent.
- Hard $0 ceiling. No card, paid trial, automatic upgrade, paid fallback or overage. If uncertain, disable the pool.
- Measure before scheduling. Reserve before work. Record actual use afterward. Release unused reservations.
- Providers are replaceable. Oscar's core does not depend on any forge.

## Run the resource ledger
The ledger requires Python 3.10+ and the standard library.

    python3 oscar/oscar.py add-pool --provider demo-free --resource api_calls --capacity 1000 --unit calls --source "official quota URL"
    python3 oscar/oscar.py reserve --pool POOL_ID --amount 50 --task "CI job"
    python3 oscar/oscar.py settle --reservation RESERVATION_ID --action consume
    python3 oscar/oscar.py report

Capacity is illustrative, not a claim about current provider quotas. Register pools only after checking official terms and actual account quota. OSCAR_DB selects persistent SQLite storage.

## PoP trust foundation
The separate trust module adds Ed25519 signatures, canonical JSON, HLC future-skew admission, durable SQLite records, duplicate-ID rejection, and evidence receipts bound to the exact record hash, expected action, and expected outcome.

Install the optional cryptographic dependency and run the full suite:

    python3 -m pip install -r oscar/requirements-trust.txt
    python3 -m unittest discover -s oscar -p 'test_*.py' -v

This module is local-only: it does not open network listeners, execute remote tasks, or implement distributed consensus. It fails closed on invalid signatures, unknown records, untrusted witness keys, mismatched receipts, future-skewed timestamps, and duplicate records. Private key bytes are exported only for owner-controlled persistence; production deployment still needs OS-backed or encrypted key storage and an explicit recovery process.

## Resource types
compute_seconds, sandbox_minutes, api_calls, bandwidth_bytes and storage_bytes. Each pool tracks capacity, used, reserved, available, utilization, period, reset time, verification time and evidence source. Admission refuses work that would exceed the cap.

## Current limits
This MVP is a local ledger and hard-stop admission controller, not yet a provider quota scraper, distributed scheduler, cloud account creator or bandwidth relay. It does not automatically call external AI APIs or launch sandboxes. The PoP trust module is a local storage and verification primitive, not a distributed peer network. The supplied Rust PoP engine has not yet been added to this repository or wired to this module.

## Portability
The resource ledger remains standard-library-only. The optional trust module requires the open-source `cryptography` package. GitHub Actions, GitLab CI and Forgejo Actions can run the same tests after installing that dependency. No GitHub-specific API is required by Oscar's core.


## Phase B — offline message inbox/outbox

`message_bus.py` adds a local-only, SQLite-backed store-and-forward queue. Outbound envelopes are Ed25519-signed and durably queued before they are eligible for transport. Inbound messages are accepted only from explicitly configured peer keys, addressed to the local identity, within clock/TTL bounds, within payload/queue limits, with a matching SHA-256 payload digest and valid signature. Message IDs are unique, so retries cannot replay an accepted message.

A receiver's successful `receive()` return is the durable-commit boundary; a transport adapter may acknowledge only after that return. The sender marks delivery only after receiving that durable acknowledgement. Inbox application acknowledgement is a separate idempotent operation. Expired items are excluded from pending views. No sockets, WebRTC, relay, automatic peer discovery, task execution, shell commands, or plugin dispatch are implemented here. Transport delivery and permission to execute remain separate concerns.

Run the trust and message tests with the command above. The message layer uses the same optional `cryptography` dependency and does not change the resource ledger's standard-library-only runtime.


## Phase C — transport-independent synchronization

`transport.py` defines a small adapter contract and a bounded `SyncEngine.sync_once()` pass. Adapters exchange signed message envelopes, signed durable-delivery receipts, and acknowledgements for queued receipts. Oscar verifies a receipt against the trusted recipient key and the original outbox envelope before marking a message delivered.

The receiver creates its signed `durably-stored` receipt in the same SQLite transaction as the inbox insert. Therefore a crash cannot leave an accepted message without a recoverable receipt. Receipts are themselves queued durably and bounded by the same queue limits. A transport must retry until it receives confirmation that a queued receipt was accepted.

The current test adapter simulates a direct peer link between two independent SQLite stores. It validates the sync contract and authenticated acknowledgement flow, but it is not a live network transport. No WebRTC, HTTPS listener, signaling service, relay, peer discovery, NAT traversal, or background sync loop is included yet. Those are replaceable adapter implementations to add only after the contract is tested. Sync never executes message payloads.


A sync pass is explicitly invoked and bounded; it does not run a hidden retry loop. The host application decides when to call `sync_once()`, allowing battery, connectivity, and operator policy to govern network activity.

## Phase D — first real peer transport (HTTPS / loopback HTTP tests)

`http_transport.py` implements the Phase C adapter over a bounded JSON exchange endpoint. The client uses the platform TLS trust store and verifies HTTPS certificates normally. Cleartext HTTP is rejected except when explicitly enabled for loopback development/tests. The server handler is designed to run behind a TLS reverse proxy or a TLS-enabled host; do not expose a cleartext listener to a LAN or the public internet.

The exchange carries only signed envelopes and signed durable-delivery receipts. The receiver verifies each item through the existing `MessageStore`; exact duplicate envelopes are treated as safe retries only when their canonical content matches the already-committed record. Payloads remain inert JSON. There is no remote shell, plugin invocation, task execution, automatic peer discovery, or background retry loop.

Run the full suite with:

    python3 -m pip install -r oscar/requirements-trust.txt
    python3 -m unittest discover -s oscar -p 'test_*.py' -v

This is a real HTTP transport tested between two independent SQLite stores on loopback. It is not yet a deployed public peer, a WebRTC data channel, a NAT traversal solution, or proof of operation across two physical devices. A production node still needs an explicitly configured HTTPS endpoint, trusted peer keys, firewall policy, and owner-managed TLS deployment.


Peer polling is authenticated with a fresh Ed25519-signed request bound to the trusted peer ID and a short timestamp window. Responses are scoped to messages addressed to that peer, so an empty poll cannot enumerate another peer's queues. A received durable-delivery receipt is marked sent after it is included in the response; if that response is lost, the sender's still-pending envelope is retried and the exact duplicate causes the receipt to be queued again.


Peer public keys must be provisioned through an owner-approved channel before adding a peer to the trust list. The signed exchange authenticates an existing trust relationship; it is not a peer-discovery or key-enrollment mechanism.


The peer exchange is mutually authenticated at the application layer: clients sign each request, and servers sign each response with the configured peer identity. The client verifies the expected remote peer key before trusting response acknowledgements. HTTPS remains required for non-loopback use to protect message confidentiality and endpoint traffic metadata.
