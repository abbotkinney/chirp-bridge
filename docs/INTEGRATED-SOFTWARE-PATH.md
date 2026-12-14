# Integrated software path: Canoe, Chirp Bridge, RTT-Ping and Ghost-SDR

**Status:** interfaces are merged into their respective repositories; end-to-end operation is not yet declared green. Current Chirp Bridge GitHub Actions failures show runner_name empty and zero executed steps across Rust, PWA and mirror jobs. This points to a job-start/runner assignment failure before repository commands ran, not evidence of a Rust compile or test failure. The code-level result is therefore unknown until a runner executes the workflows.

## Canonical ownership

| Repository | Owns | Canonical branch |
|---|---|---|
| [Canoe Browser](https://github.com/abbotkinney/canoe-browser) | Stateless browser/LWeb node, device-token client for Chirp Bridge UDP, receive-only SDR browser client | main |
| [Chirp Bridge](https://github.com/abbotkinney/chirp-bridge) | Rust daemon, registered browser device credentials, opaque application-frame UDP adapter, server-side RTT-Ping proxy | main |
| [RTT-Ping](https://github.com/abbotkinney/rtt-ping) | Site Agent, receive-only IQ sessions, radio-site capabilities and native CU8 capture | main |
| [Ghost-SDR](https://github.com/abbotkinney/ghost-sdr) | CHIRP Lab, native observations, DSP, synthetic CSS codec and UDP software echo | main |
| [RP13E](https://github.com/abbotkinney/rp13e) | Separate constrained-link and authenticated-envelope contracts | main; integration PRs remain separately owned/reviewed |

## Software application-frame path

1. Canoe Stateless obtains a host-provisioned Chirp Bridge device token and calls the same-origin daemon API.
2. Chirp Bridge validates the device token. The browser cannot choose an arbitrary UDP destination.
3. The daemon sends the raw opaque application frame to one configured UDP peer. It does not parse or rewrite the frame.
4. Ghost-SDR's software-only UDP echo can receive the datagram, encode the payload with the GCS1 synthetic codec, generate SF10 complex samples, decode them, verify exact byte equality, and return the original datagram.
5. Canoe receives the returned frame through the configured API path.

The existing application frame remains unchanged. The UDP datagram limit is 1200 bytes. RP13's 13-byte frame and RP13E's existing 19-byte frame are not redefined here. UDP is unauthenticated; loopback is the default safe development boundary. Non-loopback use requires an exact configured peer allowlist and a trusted network.

## RTT-Ping receive path

1. Canoe's browser SDR client calls the authenticated Chirp Bridge SDR proxy.
2. Chirp Bridge validates the registered device token and keeps the RTT-Ping Site Agent bearer token server-side.
3. The daemon requests a bounded receive-only IQ session from RTT-Ping and relays raw CU8 bytes with capture headers.
4. Ghost-SDR's Python adapter creates a NativeObservation preserving the exact CU8 bytes and capture provenance.
5. Ghost-SDR converts CU8 to normalized complex samples for its experimental detector and attaches GSD1 output as a SHA-256-linked Derivation. The original observation remains authoritative.

A real capture need not contain Ghost CSS. A zero-detection result is valid. The experimental detector is not a universal LoRa/CSS decoder and has not been validated against physical channels, multipath or arbitrary sample-clock offset.

## Local software-only configuration

Chirp Bridge daemon environment:

- CHIRP_ENROLLMENT_SECRET and CHIRP_ADMIN_SECRET: required local daemon secrets (at least 32 characters).
- CHIRP_BLOB_DIR: local durable blob/identity directory.
- CHIRP_BIND: HTTP daemon bind address.
- RTTPING_AGENT_URL and RTTPING_AGENT_TOKEN: configure together; remote agent URLs must use HTTPS. Loopback HTTP is allowed for development.
- CHIRP_UDP_BIND: defaults to 127.0.0.1:8766.
- CHIRP_UDP_PEER: one exact UDP peer address. Non-loopback bind requires it.

For the Ghost-SDR software echo on loopback port 8767:

```sh
python -m chirpOS.lab.transports.ghost_css_udp_echo \
  --host 127.0.0.1 --port 8767 --peer 127.0.0.1:8766 --verbose
```

Configure Chirp Bridge with CHIRP_UDP_PEER=127.0.0.1:8767 and the default loopback bind. The browser calls the daemon API; it does not open an arbitrary UDP socket itself.

## Explicit non-claims

- This path is not Semtech LoRa, an SX1262 driver, or over-the-air transmission.
- The Ghost-SDR synthetic CSS echo is not an actual RF receiver or a physical channel test.
- RTT-Ping's Site Agent is receive-only in this integration; no RF transmit API is exposed.
- Canoe's merged browser SDR client returns raw captures; it does not run Python DSP inside the browser.
- The full long-running Ghost-SDR Node Runtime and multi-site credential selection are not yet implemented.
- Bluetooth/native Android transport is not established by the current browser adapter merges.
- RP13E federation and security PRs are not silently copied into Chirp Bridge; their owning repository remains authoritative.

## Validation gates before declaring complete

- Chirp Bridge Rust build, unit tests and clippy pass on current main.
- Chirp Bridge PWA validation passes.
- A local two-process UDP echo proves byte-for-byte round-trip at boundary sizes and malformed datagrams are rejected.
- Authenticated HTTP access rejects missing/revoked device tokens.
- Site Agent proxy preserves CU8 bytes and rejects out-of-bound sessions.
- Ghost-SDR laboratory suite passes with source observations unchanged after derivation.
- Canoe tests verify API adapter bounds and accurately report unavailable capabilities.
- No test is represented as hardware validation unless run against named hardware and recorded separately.