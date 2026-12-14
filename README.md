# Chirp Bridge

Offline-first multi-band binary mesh terminal.

## Version 1 — Three-tier foundation

V1 keeps the system deliberately small:

1. **Source/build/release:** Git repository, CI validation and a static PWA release.
2. **Application services:** the Rust/Axum daemon, SQLite device registry and local blob storage.
3. **Network core:** the Rust `cb-router` protocol primitives, with replaceable transport adapters.

See [the V1 foundation specification](docs/V1_THREE_TIER_FOUNDATION.md) and the [packet adapter architecture](docs/ADAPTERS.md).

## Packet adapters

The Rust router now has an extensible `crates/cb-router/src/adapters/` module tree. It separates binary frame parsing from application translation and device-specific behavior. The first adapter is a hardware-neutral LED image exchange with a virtual LED device, bidirectional capture/display packet definitions, and human-readable dashboard events. RTT, multi-SDR, discovery and mesh transport adapters have reserved extension points; placeholders are not represented as working hardware drivers.

Keep radio payloads binary. Human-readable events are produced at the dashboard/API boundary. LED image chunks must be sized to the active radio MTU, not the PWA's large blob chunk size.

## Static PWA

The root `index.html`, `manifest.json` and `sw.js` form the installable offline-capable client. The free Render static site publishes these files from `main`: https://chirp-bridge-v1.onrender.com.

**Important:** The static site serves files only. It does not host the Axum API, SQLite database or blob files. The browser's enrollment and blob API calls require the UI to be served from the same origin as the Axum daemon. The static preview therefore does not provide cloud enrollment or blob storage.

## Local daemon

The same UI is available at `client/index.html` for the Rust daemon. The daemon serves the client and API on the same origin. For local development, configure secrets and a blob directory before starting it:

```sh
export CHIRP_ENROLLMENT_SECRET="$(openssl rand -hex 32)"
export CHIRP_ADMIN_SECRET="$(openssl rand -hex 32)"
export CHIRP_BLOB_DIR="./var/chirp-blobs"
cargo run -p cb-daemon
```

The default listener is port 8080. Keep secrets private. This is a local development baseline, not a hardened public deployment.

### Optional RTT-Ping SDR Site Agent adapter

The local daemon can proxy one configured RTT-Ping Site Agent without exposing its
bearer token to the browser. Multi-site catalog resolution and per-site credential
selection belong in the Ghost-SDR Node Runtime integration that follows. Configure
both server-side variables:

- `RTTPING_AGENT_URL`: the agent's HTTPS base URL (plain HTTP is accepted only
  for loopback development).
- `RTTPING_AGENT_TOKEN`: the per-site agent bearer token.

When both are absent, the SDR routes return `503 Service Unavailable`. When
configured, registered Chirp Bridge devices can use:

- `GET /api/sdr/capabilities`
- `GET /api/sdr/status`
- `POST /api/sdr/iq/sessions` with `duration_s` from 0.5 to 30 seconds
- `GET /api/sdr/iq/sessions/{id}`
- `GET /api/sdr/iq/sessions/{id}/stream` (binary CU8 IQ)
- `DELETE /api/sdr/iq/sessions/{id}`

These are local application API routes, not new RF message kinds. The adapter
preserves binary IQ bytes and the upstream sample/frequency headers. It does
not proxy RF transmit or the RTT-Ping transmit command; those remain subject
to the separate site-operator authorization controls.

## $0 operating rule

No paid Render services, paid disks, paid sandboxes, trial-credit hosting, automatic upgrades or overages. Keep cloud features within free quotas and pause them when a quota is exhausted. Local functionality should remain usable.

## Version 2

The future V2 roadmap is provider-independent source mirrors, interchangeable backend providers, Iroh/libp2p transport adapters and IPFS/Kubo/Helia content distribution. Those are intentionally not V1 dependencies.
