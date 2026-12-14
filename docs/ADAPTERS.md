# Packet adapters

```text
crates/cb-router/src/
  adapters/
    mod.rs           PacketAdapter contract, PacketView, AdapterRegistry
    led.rs           LED image/control protocol and virtual LED device
    translate.rs     core packet-to-human-readable translation
    placeholders.rs  RTT, SDR, discovery and route adapter placeholders
```

## Boundary

The 13-byte ChirpFrame header and binary payload remain the wire protocol. Adapters are application-level modules: they interpret a packet, expose a typed event for the UI, and optionally connect to a device implementation. They do not change routing, radio framing, or authentication. Do not serialize dashboard JSON onto LoRa.

Register a module in `adapters/translate.rs` through `default_registry()`. A new adapter implements `PacketAdapter`; it does not need edits to the core parser. Hardware drivers implement the relevant device trait separately.

## LED image exchange

The first LED adapter is hardware-neutral and includes a `VirtualLedDevice` for software-only simulation.

| Kind | Value | Direction | Meaning |
|---|---:|---|---|
| LED_FRAME_BEGIN | 0x12 | either | Frame metadata: format, dimensions, frame ID, byte count |
| LED_FRAME_DATA | 0x13 | either | Image bytes in indexed chunks |
| LED_FRAME_ACK | 0x14 | either | Frame accepted / ready |
| LED_CAPTURE_REQUEST | 0x15 | request | Ask the remote LED device to return its current pixels |
| LED_CAPTURE_META | 0x16 | response | Metadata for the captured image |

Frame metadata is 12 bytes: version:u8, pixel_format:u8, width:u16 BE, height:u16 BE, frame_id:u16 BE, total_bytes:u32 BE. Image data chunks start with frame_id:u16 BE, chunk_index:u16 BE, chunk_count:u16 BE, followed by bytes. The receiver reassembles the chunks and presents the image; a capture response uses the same metadata/data flow in the reverse direction.

Pixel formats initially defined: Mono1, Gray4 and RGB565. A concrete LED panel driver can implement `LedDevice` using GPIO/SPI/I2C. The virtual implementation is not a claim of physical LED hardware support.

**MTU rule:** choose chunk payload size from the active transport's real maximum frame size, subtracting the 13-byte ChirpFrame header and 6-byte LED chunk header (plus any transport/authentication overhead). Never use the PWA's 16 KiB blob chunk size on LoRa. Keep image dimensions and total bytes bounded, and do not mark a frame complete until all indexed chunks have arrived and the expected byte count matches.

## Human-readable translation

`HumanEvent` is the UI-facing interpretation: adapter, title, detail and severity. The current core translator covers text, pointers, GPS, SOS, telemetry, bulletins, TTS and authentication. LED events report frame dimensions, pixel format, progress and capture/ack state. Unknown packet kinds remain available as raw hex/bytes at the caller; translation must never discard them.

## Reserved packet catalog

| Kind | Value | Purpose | Status |
|---|---:|---|---|
| CHIRP_DISCOVERY | 0x17 | Presence/capability advertisement | Placeholder |
| RTT_PING | 0x18 | Probe with sequence/token and monotonic send time | Placeholder |
| RTT_PONG | 0x19 | Echo probe token for RTT calculation | Placeholder |
| SDR_STATUS | 0x1A | Tuned frequency, sample rate, gain, lock/health | Placeholder |
| SDR_SCAN | 0x1B | Bounded spectrum-scan request/result descriptor | Placeholder |
| ROUTE_ANNOUNCE | 0x1C | Node/next-hop route advertisement | Placeholder |
| LINK_QUALITY | 0x1D | RSSI/SNR/packet-loss/latency observation | Placeholder |

These values are allocated in the Rust `MsgKind` enum and have basic human-readable diagnostics where applicable. They are not yet complete application protocols or claims of working radio drivers. Define exact payload layouts and limits before enabling transmission.

### Existing RTT-Ping Site Agent integration

The local Axum daemon has a separate, authenticated application-API adapter
for an existing RTT-Ping Site Agent. It proxies capabilities, status, bounded
receive-only IQ sessions and the binary CU8 stream. The site-agent bearer token
stays server-side; browser calls require a registered Chirp Bridge device token.

This HTTP integration does **not** assign payload layouts to the reserved
`0x18`–`0x1B` radio message kinds and does not serialize JSON onto LoRa.
Those packet kinds remain placeholders until their independent binary payload
contracts and golden vectors are defined. The bridge intentionally does not
proxy RF transmit commands in this integration.

## Next adapter modules

- `sdr/`: multi-SDR device discovery, tuning, sample-rate/gain control, health and spectrum observations. Keep vendor-specific drivers behind a common capability interface.
- `rtt/`: ping/pong sequence IDs, monotonic timestamps, timeout and loss statistics. Do not use wall-clock time for RTT.
- `reticulum/`, `meshcore/`, `meshtastic/`, `kiss_ax25/`: transport bridges; preserve each network's native framing and map only at the adapter boundary.
- `image_codec/`: optional deterministic resize/quantize/mono conversion for tiny LED displays, with explicit dimensions and codec identifiers.
- `audio/`: short voice-note or Codec2 packetization, subject to airtime and legal limits.
- `sensor/`: compact temperature, battery, motion and environmental telemetry.
- `time_beacon/`: coarse network-time hints, never a prerequisite for discovery or replay protection.

## Compatibility

Existing kinds 0x01–0x11 are unchanged. New values start at 0x12. Nodes that do not recognize a new kind should ignore it safely and continue handling existing kinds. Do not reuse allocated values.
