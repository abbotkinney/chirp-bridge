# Chirp Bridge V1 — Three-Tier Foundation

Version 1 is deliberately smaller than the proposed Version 2 distributed architecture.

## Tier 1 — Source, builds and releases
- GitHub is the primary source repository and review location.
- GitHub Actions validates the PWA and Rust workspace.
- Keep portable source archives and release checksums so another Git host can mirror the project later.
- GitHub Pages serves only the static PWA. It does not host the Rust API.

## Tier 2 — Application services
- The existing Axum service provides device enrollment, per-device bearer credentials, revocation and authenticated blob transfer.
- SQLite stores device-token hashes; blob files are stored on the local filesystem.
- Run this service locally on a developer machine or a node we control for V1.
- Do not deploy it to paid Render, paid sandboxes, or a trial-credit host.
- Do not expose the local API publicly without HTTPS, secret management, backup/restore tests, rate limiting and an explicit deployment decision.

## Tier 3 — Rust network core
- `cb-router` owns the Chirp frame/message definitions, COBS framing and routing primitives.
- `cb-daemon` hosts the local application/API adapter.
- Transport adapters remain replaceable; no IPFS, Iroh or libp2p dependency is required for V1.
- Radio hardware and multi-node routing are not claimed complete until tested with actual devices.

## Free-only operating rules
1. No paid services, paid sandboxes, trials that roll into billing, automatic overages or billing fallback.
2. Stop cloud activity when a free quota is exhausted.
3. Keep local functionality available where possible.
4. Do not share credentials between Chirp Bridge and Venice Bridge.
5. A successful CI run is not proof of radio hardware operation or public API deployment.

## V1 acceptance gates
- PWA validation passes.
- Rust formatting, build, tests and Clippy pass on the same commit.
- PWA can be published as a static site with no API secrets embedded.
- Local Axum API passes enrollment, blob upload/download, invalid invite and revocation tests.
- README clearly distinguishes static-hosted mode from local API mode.
