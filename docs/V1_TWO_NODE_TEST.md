# V1: Two-device local exchange

This is the first end-to-end V1 acceptance test. It creates one local Axum daemon,
enrolls two independent device identities, uploads a payload with Node A's
credential, and retrieves it with Node B's credential.

## Run it

From the repository root:

```sh
chmod +x scripts/two-node-smoke.sh
./scripts/two-node-smoke.sh
```

Requirements: Rust stable toolchain, Cargo, curl, OpenSSL and Python 3.

The script generates temporary enrollment/admin secrets and a temporary blob
directory, binds only to `127.0.0.1`, and removes the temporary data when it exits.
It does not deploy anything or contact a paid service.

Expected final line:

```
PASS: two separately enrolled devices exchanged and verified a blob.
```

## What this proves

- The daemon starts locally.
- Two separate device credentials can be enrolled.
- Device A can upload a blob.
- Device B, using a different credential, can retrieve the same bytes.
- The received bytes match the original payload.

## What this does not prove

This is a shared local service test, not yet direct device-to-device networking.
It does not validate radio hardware, WebRTC, NAT traversal, multi-host routing,
offline message queues, or IPFS. Those remain later acceptance gates.
