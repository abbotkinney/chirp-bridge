# Chirp Bridge V1 — Three-Tier Foundation

Status: implementation baseline; not a production-ready mesh network.

Version 2 is the planned distributed architecture with multiple source hosts, backend providers, Iroh/libp2p transports, and IPFS/Kubo/Helia content distribution. Do not add those dependencies to V1.

## Tier 1 — Source, build, and release

- Primary source of truth: this Git repository.
- GitHub Actions validates the PWA and Rust workspace.
- GitHub Pages publishes the static PWA shell only.
- Keep an exportable Git mirror/backup as an operational practice; no second provider is required to run V1.
- No paid runners, trial-credit services, or automatic paid fallback.

GitHub Pages is static hosting. It does not host the Axum API, SQLite registry, or blob files.

## Tier 2 — Application services

V1 uses the existing Rust/Axum daemon as the application-service process:

- `GET /health`
- `POST /api/devices/register`
- `POST /api/devices/:device_id/revoke`
- `GET/POST /api/blobs/:hex`
- SQLite device registry stores token hashes, not raw device tokens.
- Filesystem stores blobs.
- Enrollment and admin secrets are supplied through environment variables.

This service is intended to run on a machine the operator controls for V1. Do not deploy the current `cb-daemon` to a paid hosted service. Do not expose it to the public internet without a separate security review, TLS termination, rate limiting, backup plan, and credential recovery process.

## Tier 3 — Network protocol core

The `cb-router` crate currently provides protocol primitives:

- message-kind identifiers;
- a 13-byte frame-header size constant;
- subject hashing;
- COBS framing encode/decode;
- payload and table modules.

This is not yet a complete multi-hop routing engine. Hardware/radio adapters, peer discovery, route selection, durable message queues, and end-to-end encrypted messaging remain future work.

## V1 data flow

1. The PWA creates and displays user content.
2. The local Axum service enrolls devices and stores/retrieves authenticated blobs.
3. The protocol crate defines the message/framing primitives used by future transports.

The static GitHub Pages copy is a public offline-capable client preview. The current browser enrollment/blob calls use same-origin `/api` paths, so they work only when the UI is served from the same origin as the Axum API. GitHub Pages does not provide those API routes. Do not represent cloud enrollment/blob storage as working on Pages until a separately configured API origin and CORS policy are implemented.

## $0 operating rule

- Use free GitHub repository and Actions allowances.
- Use GitHub Pages for static assets only.
- Run the API locally/on operator-owned hardware for now.
- No Render Starter service, paid disk, paid sandbox, trial-credit hosting, paid upgrade, or automatic overage.
- If a free quota is exhausted, pause the affected hosted operation. Local protocol and local storage must remain usable.

## Run the local API

From the repository root, with Rust stable installed:

```sh
export CHIRP_ENROLLMENT_SECRET="$(openssl rand -hex 32)"
export CHIRP_ADMIN_SECRET="$(openssl rand -hex 32)"
export CHIRP_BLOB_DIR="./var/chirp-blobs"
cargo run -p cb-daemon
```

The daemon defaults to port 8080. Keep the secrets private and back up the blob directory. This command is a local development baseline, not a hardened public deployment recipe.

## Acceptance criteria for V1

- [ ] PWA workflow validates the inline JavaScript and mirrored client.
- [ ] Rust workflow formats, builds, tests, and runs Clippy.
- [ ] GitHub Pages workflow publishes only the static client.
- [ ] Local daemon starts with operator-supplied secrets.
- [ ] Device enrollment, revocation, and blob upload/download tests pass.
- [ ] A browser served from the daemon's own origin can reach the API.
- [ ] No paid infrastructure is provisioned.
