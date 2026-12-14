# Daemon integration boundary

The checked-in daemon entry point is intentionally a buildable scaffold, not the complete serial/WebSocket daemon described in UNIFIED_CODEBASE.md. Thermal conversion and MBTiles access are implemented as library modules with unit tests.

## Thermal print integration
In the eventual PRINT handler, resolve the authorized blob, call `cb_daemon::esc_pos::format_thermal_bitmap(&bytes)`, then write the returned ESC/POS bytes to the selected printer. Do not accept arbitrary client-provided filesystem paths.

## MBTiles integration
Call `cb_daemon::mbtiles::init_mbtiles("offline.mbtiles")` during startup. Add a bounded `GET /tiles/{z}/{x}/{y}` route before the PWA fallback, return 404 for invalid/missing tiles, set Content-Length and Connection: close, and detect PNG/JPEG/WebP from the tile bytes. This HTTP route is not yet wired into a server in this scaffold.

## RTT-Ping Site Agent API adapter

The optional `sdr_agent` module proxies an already-running RTT-Ping Site Agent.
Set `RTTPING_AGENT_URL` and `RTTPING_AGENT_TOKEN` on the daemon host. The
agent URL must use HTTPS, except for loopback-only HTTP development. The
browser never receives the site-agent token; each local request must present
a registered Chirp Bridge device token.

Only capabilities, status, bounded receive-only IQ session lifecycle and
binary IQ streaming are proxied. RF transmit/ping is deliberately not exposed
through this bridge API. This adapter does not alter ChirpFrame or the RTT-Ping
25-byte authenticated RF frame.

## Protocol boundary
The router registers KIND.GAME = 0x11. The PWA implementation and transport frame integration are tracked separately; Pong snapshots should be restricted to low-latency transports, not LoRa.


## Binary UDP application transport

The `udp_api` module is a separate application transport. It sends and
receives one raw datagram containing the existing opaque Chirp Bridge frame;
it does not add a new wire header, parse application payloads, or serialize
JSON onto the radio/application frame.

- Default bind: `127.0.0.1:8766`.
- Optional exact peer: `CHIRP_UDP_PEER=IP:port`.
- A non-loopback bind requires the peer allowlist.
- Datagrams are bounded to 1200 bytes and require a 13-byte minimum.
- HTTP routes require a registered device bearer token.
- UDP itself is unauthenticated; restrict it to loopback or a trusted peer.

For a synthetic software test, Ghost-SDR's
`chirpOS.lab.transports.ghost_css_udp_echo` accepts one datagram, encodes and
decodes it using the GCS1/SF10 software codec, verifies byte equality, and
echoes the original bytes. The echo service is loopback by default and
requires an exact peer allowlist for non-loopback binding. This is not a
physical modem or RF validation.
