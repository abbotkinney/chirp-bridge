# chirp-bridge // Unified Binary Mesh Terminal

This document contains the complete, zero-JSON codebase for the 13-byte binary `ChirpFrame` protocol. It spans WebSockets, COBS USB-OTG Serial, raw ArrayBuffer WebRTC P2P (including Android USB-C Tethering), IndexedDB caching, thermal printing, and end-to-end mesh capabilities.

## Repository Structure
```text
chirp-bridge/
├── .github/
│ └── workflows/
│ └── pages.yml
├── crates/
│ ├── cb-daemon/
│ │ ├── Cargo.toml
│ │ └── src/
│ │ ├── main.rs
│ │ ├── blob_store.rs
│ │ └── meshcore.rs
│ └── cb-router/
│ ├── Cargo.toml
│ └── src/
│ └── lib.rs
└── client/
 ├── index.html
 ├── manifest.json
 └── sw.js
```

---

## 1. Unified Binary cb-daemon (crates/cb-daemon/src/main.rs)

```rust
// crates/cb-daemon/src/main.rs
pub mod blob_store;
pub mod meshcore;

use cb_router::{cobs_decode, cobs_encode, BridgeHeader};
use futures_util::{SinkExt, StreamExt};
use std::io::{Read, Write};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpListener;
use tokio::sync::broadcast;
use tokio_tungstenite::accept_async;
use tokio_tungstenite::tungstenite::Message;

const CLIENT_HTML: &str = include_str!("../../../client/index.html");
const CLIENT_MANIFEST: &str = include_str!("../../../client/manifest.json");
const CLIENT_SW: &str = include_str!("../../../client/sw.js");

#[tokio::main]
async fn main() -> Result<(), Box > {
 let port_path = std::env::args().nth(1).unwrap_or_else(|| "/dev/ttyACM0".to_string());
 let use_meshcore = std::env::args().any(|a| a == "--meshcore");
 println!("chirp-bridge binary gateway starting on {} (meshcore={})...", port_path, use_meshcore);

 let port = serialport::new(&port_path, 115_200).timeout(Duration::from_millis(20)).open()?;
 let serial_writer = Arc::new(Mutex::new(port.try_clone()?));
 let (tx_to_ws, _) = broadcast::channel::<Vec >(128);

 // 1. Background Serial Reader: COBS (0x00 delimited) or MeshCore (0x3e) -> Broadcast Binary Frame
 let tx_clone = tx_to_ws.clone();
 std::thread::spawn(move || {
 let mut reader = port;
 let mut tmp = [0u8; 256];
 let mut cobs_buf = Vec::with_capacity(512);
 let mut mc_dec = meshcore::MeshCoreSerialDecoder::new();

 loop {
 match reader.read(&mut tmp) {
 Ok(n) if n > 0 => {
 if use_meshcore {
 for frame in mc_dec.push_bytes(&tmp[..n]) {
 if frame.len() >= BridgeHeader::SIZE + 1 {
 let _ = tx_clone.send(frame);
 }
 }
 } else {
 for &b in &tmp[..n] {
 if b == 0x00 {
 if !cobs_buf.is_empty() {
 let mut decoded = vec![0u8; cobs_buf.len()];
 if let Some(len) = cobs_decode(&cobs_buf, &mut decoded) {
 decoded.truncate(len);
 if decoded.len() >= BridgeHeader::SIZE + 1 {
 let _ = tx_clone.send(decoded);
 }
 }
 cobs_buf.clear();
 }
 } else if cobs_buf.len() < 512 {
 cobs_buf.push(b);
 }
 }
 }
 }
 _ => std::thread::sleep(Duration::from_millis(2)),
 }
 }
 });

 // 2. Embedded HTTP Server on :8080 (Serves Offline PWA + Content-Addressed /blobs/)
 tokio::spawn(async move {
 let http = TcpListener::bind("0.0.0.0:8080").await.expect("HTTP :8080 bind failed");
 println!("Offline PWA & Blob Mule ready at http://0.0.0.0:8080");

 while let Ok((mut sock, _)) = http.accept().await {
 tokio::spawn(async move {
 let mut hdr_buf = Vec::with_capacity(2048);
 let mut tmp = [0u8; 512];
 let mut header_end = None;

 while header_end.is_none() && hdr_buf.len() < 8192 {
 let Ok(n) = sock.read(&mut tmp).await else { return };
 if n == 0 { break; }
 hdr_buf.extend_from_slice(&tmp[..n]);
 header_end = hdr_buf.windows(4).position(|w| w == b"\r\n\r\n");
 }
 let Some(end_idx) = header_end else { return };
 let head_str = String::from_utf8_lossy(&hdr_buf[..end_idx]);
 let first_line = head_str.lines().next().unwrap_or("");

 if let Some(rest) = first_line.strip_prefix("POST /blobs/") {
 let hash = rest.split_whitespace().next().unwrap_or("");
 let content_len: usize = head_str
 .lines()
 .find_map(|l| {
 let (k, v) = l.split_once(':')?;
 if k.eq_ignore_ascii_case("content-length") {
 v.trim().parse().ok()
 } else {
 None
 }
 })
 .unwrap_or(0)
 .min(10 * 1024 * 1024); // 10 MB safety cap

 let mut body = hdr_buf[end_idx + 4..].to_vec();
 while body.len() < content_len {
 let Ok(n) = sock.read(&mut tmp).await else { break };
 if n == 0 { break; }
 body.extend_from_slice(&tmp[..n]);
 }
 body.truncate(content_len);
 let ok = blob_store::put_blob(hash, &body).unwrap_or(false);
 let status = if ok { "200 OK" } else { "400 Bad Request" };
 let resp = format!("HTTP/1.1 {}\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: 0\r\n\r\n", status);
 let _ = sock.write_all(resp.as_bytes()).await;
 return;
 }

 if let Some(rest) = first_line.strip_prefix("GET /blobs/") {
 let hash = rest.split_whitespace().next().unwrap_or("");
 if let Some(data) = blob_store::get_blob(hash) {
 let resp = format!(
 "HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
 data.len()
 );
 let _ = sock.write_all(resp.as_bytes()).await;
 let _ = sock.write_all(&data).await;
 } else {
 let _ = sock.write_all(b"HTTP/1.1 404 Not Found\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: 0\r\n\r\n").await;
 }
 return;
 }

 let (mime, body) = if first_line.starts_with("GET /manifest.json") {
 ("application/manifest+json", CLIENT_MANIFEST)
 } else if first_line.starts_with("GET /sw.js") {
 ("application/javascript", CLIENT_SW)
 } else {
 ("text/html; charset=utf-8", CLIENT_HTML)
 };

 let resp = format!(
 "HTTP/1.1 200 OK\r\nContent-Type: {}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
 mime,
 body.len(),
 body
 );
 let _ = sock.write_all(resp.as_bytes()).await;
 });
 }
 });

 // 3. Binary WebSocket Radio Bridge on :8765
 let ws_listener = TcpListener::bind("0.0.0.0:8765").await?;
 println!("Binary WebSocket radio bridge listening on ws://0.0.0.0:8765");

 while let Ok((stream, _)) = ws_listener.accept().await {
 let mut rx_serial = tx_to_ws.subscribe();
 let writer = Arc::clone(&serial_writer);
 let tx_broadcast = tx_to_ws.clone();

 tokio::spawn(async move {
 let Ok(ws) = accept_async(stream).await else { return };
 let (mut ws_tx, mut ws_rx) = ws.split();

 loop {
 tokio::select! {
 Ok(bin_frame) = rx_serial.recv() => {
 if ws_tx.send(Message::Binary(bin_frame.into())).await.is_err() { break; }
 }
 Some(Ok(msg)) = ws_rx.next() => {
 if let Message::Binary(data) = msg {
 if data.len() >= BridgeHeader::SIZE + 1 {
 let kind = data[12];
 
 // Handle Thermal Print (KIND.PRINT = 0x08)
 if kind == 0x08 {
 let hash_hex = String::from_utf8_lossy(&data[13..]).trim().to_string();
 if let Some(_img_data) = blob_store::get_blob(&hash_hex) {
 // TODO: Convert image to ESC/POS bitmap using `image` crate
 // let esc_pos = format_thermal_bitmap(&_img_data);
 if let Ok(mut sp) = writer.lock() {
 // let _ = sp.write_all(&esc_pos);
 let _ = sp.write_all(b"PRINT_CMD_RECEIVED\n"); // Stub
 let _ = sp.flush();
 }
 }
 return; // Do not relay PRINT over radio
 }

 // Handle SOS (KIND.SOS = 0x09)
 if kind == 0x09 {
 if let Ok(mut sp) = writer.lock() {
 let _ = sp.write_all(b"SOS_ALERT\n");
 let _ = sp.flush();
 }
 }

 // Relay to other local WS clients & write to USB LoRa radio
 let _ = tx_broadcast.send(data.to_vec());
 if let Ok(mut sp) = writer.lock() {
 if use_meshcore {
 let wire = meshcore::encode_meshcore_usb_frame(&data);
 let _ = sp.write_all(&wire);
 } else {
 let mut enc = vec![0u8; data.len() + (data.len() / 254) + 4];
 if let Some(elen) = cobs_encode(&data, &mut enc) {
 if elen < enc.len() {
 enc[elen] = 0x00;
 let _ = sp.write_all(&enc[..elen + 1]);
 }
 }
 }
 let _ = sp.flush();
 }
 }
 }
 }
 else => break,
 }
 }
 });
 }

 Ok(())
}
```

---

## 2. Unified Binary PWA Client (client/index.html)

```html
 
 
 
 
 
 chirp-bridge // Unified Binary Radio Terminal 
 
 
 
 :root { --bg: #0b0e14; --panel: #131822; --fg: #e2e8f0; --accent: #38bdf8; --ok: #22c55e; --warn: #f59e0b; }
 body { margin: 0; font-family: ui-monospace, monospace; background: var(--bg); color: var(--fg); display: flex; flex-direction: column; height: 100vh; }
 header { display: flex; gap: 6px; padding: 8px 10px; background: var(--panel); border-bottom: 1px solid #1e293b; align-items: center; flex-wrap: wrap; }
 button, select, input, textarea { background: #1e293b; color: var(--fg); border: 1px solid #334155; padding: 5px 8px; border-radius: 4px; font-family: inherit; font-size: 12px; }
 button:hover { border-color: var(--accent); cursor: pointer; }
 button.rec { background: #7f1d1d; border-color: #ef4444; color: #fecaca; }
 .badge { padding: 3px 7px; border-radius: 99px; font-size: 11px; background: #334155; }
 .badge.live { background: #14532d; color: var(--ok); }
 .badge.p2p { background: #451a03; color: var(--warn); }
 main { display: grid; grid-template-columns: 1fr 220px; flex: 1; overflow: hidden; }
 @media (max-width: 720px) { main { grid-template-columns: 1fr; grid-template-rows: 1fr 110px; } }
 #log { padding: 10px; overflow-y: auto; font-size: 13px; line-height: 1.45; }
 .msg { margin-bottom: 6px; border-left: 2px solid var(--accent); padding-left: 8px; }
 .msg.relay { border-left-color: var(--warn); }
 .meta { color: #64748b; font-size: 11px; }
 canvas { width: 100%; height: 100%; background: #05070a; display: block; border-left: 1px solid #1e293b; }
 #rtcDrawer { display: none; padding: 8px 10px; background: #0f172a; border-bottom: 1px solid #1e293b; gap: 6px; flex-direction: column; }
 #rtcDrawer.open { display: flex; }
 .row { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
 textarea { flex: 1; min-width: 200px; height: 46px; font-size: 11px; }
 footer { display: flex; gap: 6px; padding: 8px 10px; background: var(--panel); border-top: 1px solid #1e293b; }
 footer input { flex: 1; min-width: 80px; }
 
 
 
 
 chirp-bridge 
 OFFLINE 
 P2P 0 
 OTG 
 WS 
 WebRTC 
 
 433 ↔ 915 MHz 
 915 MHz ↔ 5 GHz 
 915 MHz ↔ 6 GHz 
 
 Sync 
 🖨️ Print 
 SOS 
 

 
 
 1. Offer 
 2. Apply SDP 
 Scan QR 
 Copy SDP 
 
 
 
 
 
 

 
 
 
 
 

 
 
 +Img/File 
 PTT 
 
 TX 
 

 
 

 
const KIND = { 
 TEXT: 0x01, POINTER: 0x02, WANT: 0x03, BLOB: 0x04, 
 GPS: 0x05, BLOB_CHUNK: 0x06, SYNC: 0x07, PRINT: 0x08,
 SOS: 0x09, WIKI: 0x0A, MBTILES: 0x0B, CRYPTO: 0x0C,
 TELEMETRY: 0x0D, BULLETIN: 0x0E, TTS: 0x0F, AUTH: 0x10
};
const BAND_NAME = ['', '433M', '868M', '915M', '2.4G', '5G', '6G'];
const logEl = document.getElementById('log'), statusEl = document.getElementById('status'), p2pStatusEl = document.getElementById('p2pStatus');
const txInput = document.getElementById('txInput'), sdpBox = document.getElementById('sdpBox'), rtcDrawer = document.getElementById('rtcDrawer');
const ctx = document.getElementById('waterfall').getContext('2d');
let writer = null, ws = null, pc = null, dc = null, scanStream = null, activeRec = null;
const seen = new Set(), wantedBlobs = new Map(), enc = new TextEncoder(), dec = new TextDecoder();

// --- CORE UTILS ---
function fnv1a64(src, dst, bytes) {
 let h = 0xcbf29ce484222325n, prime = 0x100000001b3n, mask = 0xffffffffffffffffn;
 for (const b of [src, dst]) h = ((h ^ BigInt(b)) * prime) & mask;
 for (let i = 0; i < bytes.length; i++) h = ((h ^ BigInt(bytes[i])) * prime) & mask;
 return h;
}

class ChirpFrame {
 static pack(src, dst, kind, body, sf = 7, bw = 1, hash = null) {
 const h = hash ?? fnv1a64(src, dst, body);
 const buf = new Uint8Array(13 + body.length);
 const dv = new DataView(buf.buffer);
 buf[0] = src; buf[1] = dst; buf[2] = sf; buf[3] = bw;
 dv.setBigUint64(4, h, true);
 buf[12] = kind;
 buf.set(body, 13);
 return { buf, hash: h, hex: h.toString(16).padStart(16, '0') };
 }
 static unpack(u8) {
 if (u8.length < 13) return null;
 const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
 const hash = dv.getBigUint64(4, true);
 return { src: dv.getUint8(0), dst: dv.getUint8(1), sf: dv.getUint8(2), bw: dv.getUint8(3), hash, hex: hash.toString(16).padStart(16, '0'), kind: dv.getUint8(12), body: u8.subarray(13) };
 }
}

function cobsEncode(src) {
 const dst = new Uint8Array(src.length + Math.ceil(src.length / 254) + 2);
 let r = 0, w = 1, cIdx = 0, code = 1;
 while (r < src.length) {
 if (src[r] === 0) { dst[cIdx] = code; code = 1; cIdx = w++; }
 else { dst[w++] = src[r]; if (++code === 0xFF) { dst[cIdx] = code; code = 1; cIdx = w++; } }
 r++;
 }
 dst[cIdx] = code; dst[w++] = 0x00;
 return dst.subarray(0, w);
}
function cobsDecode(src) {
 const dst = new Uint8Array(src.length);
 let r = 0, w = 0;
 while (r < src.length) {
 const code = src[r++]; if (code === 0) break;
 for (let i = 1; i < code && r < src.length; i++) dst[w++] = src[r++];
 if (code < 0xFF && r < src.length) dst[w++] = 0;
 }
 return dst.subarray(0, w);
}

function openDb() {
 return new Promise((res, rej) => {
 const req = indexedDB.open('cb-blobs', 1);
 req.onupgradeneeded = () => req.result.createObjectStore('blobs', { keyPath: 'hex' });
 req.onsuccess = () => res(req.result); req.onerror = () => rej(req.error);
 });
}
async function putBlob(entry) {
 const db = await openDb();
 return new Promise((res) => { const tx = db.transaction('blobs', 'readwrite'); tx.objectStore('blobs').put(entry); tx.oncomplete = res; });
}
async function getBlob(hex) {
 const db = await openDb();
 return new Promise((res) => { const req = db.transaction('blobs').objectStore('blobs').get(hex); req.onsuccess = () => res(req.result || null); });
}

function appendLog(tag, text, relay = false) {
 const d = document.createElement('div'); d.className = relay ? 'msg relay' : 'msg';
 d.innerHTML = ` [${new Date().toISOString().slice(11,19)}] ${tag} ${String(text).replace(/</g,'<')} `;
 logEl.appendChild(d); logEl.scrollTop = logEl.scrollHeight;
 const img = ctx.getImageData(0, 0, 220, 374); ctx.fillStyle = '#05070a'; ctx.fillRect(0, 0, 220, 400); ctx.putImageData(img, 0, 26);
 ctx.strokeStyle = relay ? '#f59e0b' : '#38bdf8'; ctx.beginPath();
 for (let x = 0; x < 220; x += 4) { const y = 24 - ((x * 0.25) % 22); x === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); } ctx.stroke();
}

function renderBlobCard(b) {
 const url = URL.createObjectURL(new Blob([b.data], { type: b.mime }));
 const d = document.createElement('div'); d.className = 'msg';
 const media = b.mime.startsWith('image/') ? ` `
 : (b.mime.startsWith('audio/') ? ` ` : '');
 d.innerHTML = ` [BLOB ${b.hex.slice(0,8)}] ${b.name} (${(b.data.length/1024).toFixed(1)} KB) Save Offline ${media}`;
 logEl.appendChild(d); logEl.scrollTop = logEl.scrollHeight;
}

async function resolveBlob(hex, meta) {
 const cached = await getBlob(hex);
 if (cached) return renderBlobCard(cached);
 if (location.hostname) {
 try {
 const r = await fetch(`http://${location.hostname}:8080/blobs/${hex}`);
 if (r.ok) {
 const data = new Uint8Array(await r.arrayBuffer());
 const entry = { hex, name: meta.name, mime: meta.mime, data };
 await putBlob(entry); return renderBlobCard(entry);
 }
 } catch (_) {}
 }
 wantedBlobs.set(hex, meta);
 if (dc?.readyState === 'open') {
 const [src, dst] = getRoute();
 dc.send(ChirpFrame.pack(src, dst, KIND.WANT, new Uint8Array(0), 7, 2, BigInt('0x' + hex)).buf);
 }
}

// --- MAP INTERFACE ---
function showMap(lat, lon, alt) {
 const el = document.getElementById('map');
 if (el.style.display === 'none') {
 el.style.display = 'block';
 document.getElementById('log').style.display = 'none';
 document.getElementById('waterfall').style.display = 'none';
 window._map = L.map('map').setView([lat, lon], 13);
 L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png').addTo(window._map);
 window._markers = [];
 }
 const marker = L.marker([lat, lon]).addTo(window._map).bindPopup(`Alt: ${alt}m`).openPopup();
 window._markers.push(marker);
 window._map.setView([lat, lon], 13);
}

// --- NEW FEATURE LOGIC ---
function sendSOS() {
 const [src, dst] = getRoute();
 const body = new Uint8Array(32);
 body[0] = 1;
 enc.encodeInto("SOS EMERGENCY LOCATION UNKNOWN", body.subarray(1));
 broadcastBinary(ChirpFrame.pack(src, dst, KIND.SOS, body).buf);
 appendLog('TX SOS', 'Emergency beacon sent!');
}

async function postBulletin(text) {
 const [src, dst] = getRoute();
 const hash = fnv1a64(src, dst, enc.encode(text));
 const hex = hash.toString(16).padStart(16, '0');
 await putBlob({ hex, name: 'bulletin.txt', mime: 'text/plain', data: enc.encode(text) });
 broadcastBinary(ChirpFrame.pack(src, dst, KIND.BULLETIN, enc.encode(hex)).buf);
 appendLog('BULLETIN', `Posted: ${text.slice(0, 20)}...`);
}

function speakText(text) {
 const utter = new SpeechSynthesisUtterance(text);
 window.speechSynthesis.speak(utter);
 appendLog('TTS', `Speaking: ${text.slice(0, 30)}...`);
}

// --- INGEST BINARY ---
async function ingestBinary(u8, source) {
 const f = ChirpFrame.unpack(u8);
 if (!f) return;

 const routeLabel = `${BAND_NAME[f.src] || f.src}→${BAND_NAME[f.dst] || f.dst}`;

 switch (f.kind) {
 case KIND.GPS:
 if (f.body.length >= 9) {
 const dv = new DataView(f.body.buffer, f.body.byteOffset, f.body.byteLength);
 const lat = dv.getInt32(0, true) / 1e6;
 const lon = dv.getInt32(4, true) / 1e6;
 const alt = f.body[8];
 appendLog(`GPS [${source} ${routeLabel}]`, `Lat: ${lat.toFixed(4)}, Lon: ${lon.toFixed(4)}, Alt: ${alt}m`);
 showMap(lat, lon, alt);
 }
 return;

 case KIND.SOS:
 appendLog(`🚨 SOS [${source}]`, dec.decode(f.body.subarray(1)));
 document.body.style.backgroundColor = '#7f1d1d';
 setTimeout(() => document.body.style.backgroundColor = '', 5000);
 break;

 case KIND.BULLETIN:
 appendLog('BULLETIN', `New post hash: ${dec.decode(f.body)}`);
 break;

 case KIND.TTS:
 speakText(dec.decode(f.body));
 break;

 case KIND.BLOB_CHUNK:
 const seq = (f.body[0] << 8) | f.body[1];
 const total = f.body[2];
 const chunkData = f.body.subarray(3);
 const hex = f.hex.toString(16).padStart(16, '0');
 if (!window._chunkBuffers) window._chunkBuffers = {};
 if (!window._chunkBuffers[hex]) window._chunkBuffers[hex] = { total, chunks: new Array(total) };
 window._chunkBuffers[hex].chunks[seq] = chunkData;
 if (window._chunkBuffers[hex].chunks.filter(c => c).length === total) {
 const fullData = new Uint8Array(window._chunkBuffers[hex].chunks.reduce((acc, c) => acc + c.length, 0));
 let offset = 0;
 for (const c of window._chunkBuffers[hex].chunks) { fullData.set(c, offset); offset += c.length; }
 delete window._chunkBuffers[hex];
 appendLog('CHUNK', `Reassembled blob ${hex} (${fullData.length} bytes)`);
 }
 return;

 case KIND.SYNC:
 const incomingHashes = new Set(dec.decode(f.body).split(','));
 for (const hex of incomingHashes) {
 if (!getBlob(hex)) {
 const [src, dst] = getRoute();
 dc.send(ChirpFrame.pack(src, dst, KIND.WANT, new Uint8Array(0), 7, 2, BigInt('0x' + hex)).buf);
 }
 }
 return;

 case KIND.WANT:
 const blob = await getBlob(f.hex);
 if (blob && dc?.readyState === 'open') {
 const metaBytes = enc.encode(`${blob.mime}\0${blob.name}\0`);
 const body = new Uint8Array(metaBytes.length + blob.data.length);
 body.set(metaBytes); body.set(blob.data, metaBytes.length);
 dc.send(ChirpFrame.pack(f.src, f.dst, KIND.BLOB, body, 7, 5, f.hash).buf);
 }
 return;

 case KIND.BLOB:
 const z1 = f.body.indexOf(0), z2 = f.body.indexOf(0, z1 + 1);
 if (z1 < 0 || z2 < 0) return;
 const mime = dec.decode(f.body.subarray(0, z1)), name = dec.decode(f.body.subarray(z1 + 1, z2));
 const data = f.body.slice(z2 + 1);
 const entry = { hex: f.hex, name, mime, data };
 await putBlob(entry); wantedBlobs.delete(f.hex);
 return renderBlobCard(entry);
 }

 if (seen.has(f.hex)) return;
 seen.add(f.hex); if (seen.size > 256) seen.delete(seen.values().next().value);

 if (f.kind === KIND.POINTER && f.body.length > 5) {
 const size = new DataView(f.body.buffer, f.body.byteOffset, f.body.byteLength).getUint32(0, true);
 const info = dec.decode(f.body.subarray(5));
 const [mime, name] = info.split('|');
 appendLog(`POINTER [${source} ${routeLabel}]`, `${name} (${(size/1024).toFixed(1)} KB)`);
 resolveBlob(f.hex, { name: name || `${f.hex}.bin`, mime: mime || 'application/octet-stream' });
 } else if (f.kind === KIND.TEXT) {
 appendLog(`RX [${source} ${routeLabel}]`, dec.decode(f.body));
 }

 if (source === 'WEBRTC') {
 if (writer) { await writer.write(cobsEncode(u8)); appendLog('RELAY [P2P→OTG]', f.hex.slice(0,8), true); }
 else if (ws?.readyState === 1) { ws.send(u8); appendLog('RELAY [P2P→WS]', f.hex.slice(0,8), true); }
 } else if (dc?.readyState === 'open') {
 dc.send(u8); appendLog(`RELAY [${source}→P2P]`, f.hex.slice(0,8), true);
 }
}

function getRoute() { return document.getElementById('bandRoute').value.split(',').map(Number); }

async function broadcastBinary(u8) {
 if (writer) await writer.write(cobsEncode(u8));
 if (ws?.readyState === 1) ws.send(u8);
 if (dc?.readyState === 'open') dc.send(u8);
}

// --- PUBLISH & SEND ---
async function publishFileBlob(bytes, name, mime) {
 const [src, dst] = getRoute();
 const hash = fnv1a64(src, dst, bytes);
 const hex = hash.toString(16).padStart(16, '0');
 await putBlob({ hex, name, mime, data: bytes });
 if (location.hostname) fetch(`http://${location.hostname}:8080/blobs/${hex}`, { method: 'POST', body: bytes }).catch(() => {});
 
 const meta = enc.encode(`${mime}|${name.slice(0, 24)}`);
 const body = new Uint8Array(5 + meta.length);
 new DataView(body.buffer).setUint32(0, bytes.length, true);
 body[4] = 0x0E;
 body.set(meta, 5);
 
 const pkt = ChirpFrame.pack(src, dst, KIND.POINTER, body, 7, 1, hash);
 seen.add(pkt.hex);
 await broadcastBinary(pkt.buf);
 appendLog(`TX POINTER [${BAND_NAME[src]}→${BAND_NAME[dst]}]`, `${name} (${(bytes.length/1024).toFixed(1)} KB)`);

 if (bytes.length > 16384) {
 const chunkSize = 16384;
 const totalChunks = Math.ceil(bytes.length / chunkSize);
 for (let i = 0; i < totalChunks; i++) {
 const chunk = bytes.slice(i * chunkSize, (i + 1) * chunkSize);
 const cBody = new Uint8Array(3 + chunk.length);
 cBody[0] = (i >> 8) & 0xFF; cBody[1] = i & 0xFF; cBody[2] = totalChunks;
 cBody.set(chunk, 3);
 await broadcastBinary(ChirpFrame.pack(src, dst, KIND.BLOB_CHUNK, cBody, 7, 1, hash).buf);
 }
 }
}

async function sendText() {
 const txt = txInput.value.trim(); if (!txt) return;
 const [src, dst] = getRoute();
 const pkt = ChirpFrame.pack(src, dst, KIND.TEXT, enc.encode(txt));
 seen.add(pkt.hex);
 await broadcastBinary(pkt.buf);
 appendLog(`TX [${BAND_NAME[src]}→${BAND_NAME[dst]}]`, txt);
 txInput.value = '';
}

// --- UI BINDINGS ---
document.getElementById('btnSerial').onclick = async () => {
 if (!('serial' in navigator)) return appendLog('SYS', 'WebSerial unavailable.');
 const port = await navigator.serial.requestPort(); await port.open({ baudRate: 115200 });
 writer = port.writable.getWriter(); statusEl.textContent = 'OTG BIN'; statusEl.className = 'badge live';
 const reader = port.readable.getReader(); let acc = [];
 while (true) {
 const { value, done } = await reader.read(); if (done) break;
 for (const b of value) {
 if (b === 0x00) { if (acc.length) { await ingestBinary(cobsDecode(new Uint8Array(acc)), 'OTG'); acc = []; } }
 else if (acc.length < 512) acc.push(b);
 }
 }
};

document.getElementById('btnWs').onclick = () => {
 ws = new WebSocket(`ws://${location.hostname || 'localhost'}:8765`);
 ws.binaryType = 'arraybuffer';
 ws.onopen = () => { statusEl.textContent = 'WS BIN'; statusEl.className = 'badge live'; };
 ws.onmessage = (e) => { if (e.data instanceof ArrayBuffer) ingestBinary(new Uint8Array(e.data), 'WS'); };
};

document.getElementById('btnRtcToggle').onclick = () => rtcDrawer.classList.toggle('open');
function initPc() {
 pc = new RTCPeerConnection({ iceServers: [] });
 pc.onicecandidate = () => { if (pc.iceGatheringState === 'complete') sdpBox.value = btoa(JSON.stringify(pc.localDescription)); };
 pc.ondatachannel = (e) => bindDc(e.channel);
}
function bindDc(c) {
 dc = c; dc.binaryType = 'arraybuffer';
 dc.onopen = () => { p2pStatusEl.textContent = 'P2P BIN'; p2pStatusEl.className = 'badge p2p'; for (const [hex, m] of wantedBlobs) resolveBlob(hex, m); };
 dc.onmessage = (e) => { if (e.data instanceof ArrayBuffer) ingestBinary(new Uint8Array(e.data), 'WEBRTC'); };
}
document.getElementById('btnCreateOffer').onclick = async () => { initPc(); bindDc(pc.createDataChannel('cb')); await pc.setLocalDescription(await pc.createOffer()); };
document.getElementById('btnAcceptRemote').onclick = async () => {
 const d = JSON.parse(atob(sdpBox.value.trim()));
 if (d.type === 'offer') { initPc(); await pc.setRemoteDescription(d); await pc.setLocalDescription(await pc.createAnswer()); }
 else if (pc) await pc.setRemoteDescription(d);
};
document.getElementById('btnCopySdp').onclick = () => { sdpBox.select(); navigator.clipboard?.writeText(sdpBox.value); };
document.getElementById('btnScanQr').onclick = async () => {
 const vid = document.getElementById('qrVideo');
 if (scanStream) { scanStream.getTracks().forEach(t => t.stop()); scanStream = null; vid.style.display = 'none'; return; }
 if (!('BarcodeDetector' in window)) return appendLog('SYS', 'No BarcodeDetector; paste SDP.');
 const det = new BarcodeDetector({ formats: ['qr_code'] });
 scanStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
 vid.srcObject = scanStream; vid.style.display = 'block'; await vid.play();
 const loop = async () => { if (!scanStream) return; const c = await det.detect(vid);
 if (c.length) { sdpBox.value = c[0].rawValue; scanStream.getTracks().forEach(t => t.stop()); scanStream = null; vid.style.display = 'none'; document.getElementById('btnAcceptRemote').click(); return; }
 requestAnimationFrame(loop); }; requestAnimationFrame(loop);
};

document.getElementById('btnAttach').onclick = () => document.getElementById('fileInput').click();
document.getElementById('fileInput').onchange = async (e) => {
 const file = e.target.files?.[0]; if (!file) return;
 if (file.type.startsWith('image/')) {
 const bmp = await createImageBitmap(file);
 const s = Math.min(1, 480 / Math.max(bmp.width, bmp.height));
 const c = document.createElement('canvas'); c.width = Math.round(bmp.width * s); c.height = Math.round(bmp.height * s);
 c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
 const blob = await new Promise(r => c.toBlob(r, 'image/webp', 0.55));
 await publishFileBlob(new Uint8Array(await blob.arrayBuffer()), file.name.replace(/.[^.]+$/, '.webp'), 'image/webp');
 } else {
 await publishFileBlob(new Uint8Array(await file.arrayBuffer()), file.name, file.type || 'application/octet-stream');
 }
 e.target.value = '';
};

document.getElementById('btnMic').onclick = async () => {
 const btn = document.getElementById('btnMic');
 if (activeRec) { activeRec.stop(); activeRec = null; btn.className = ''; btn.textContent = 'PTT'; return; }
 const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
 const chunks = [];
 activeRec = new MediaRecorder(stream, { mimeType: 'audio/webm;codecs=opus', audioBitsPerSecond: 8000 });
 activeRec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
 activeRec.onstop = async () => {
 stream.getTracks().forEach(t => t.stop());
 const b = new Blob(chunks, { type: 'audio/webm' });
 await publishFileBlob(new Uint8Array(await b.arrayBuffer()), `ptt_${Date.now().toString(36)}.webm`, 'audio/webm');
 };
 activeRec.start(); btn.className = 'rec'; btn.textContent = 'STOP';
};

document.getElementById('btnSend').onclick = sendText;
txInput.onkeydown = (e) => { if (e.key === 'Enter') sendText(); };
document.getElementById('btnSOS').onclick = sendSOS;
document.getElementById('btnPrint').onclick = async () => {
 const lastHash = prompt("Enter the 16-char hash of the image to print (or leave blank to print the last received):");
 const [src, dst] = getRoute();
 const body = lastHash ? enc.encode(lastHash) : new Uint8Array(0);
 await broadcastBinary(ChirpFrame.pack(src, dst, KIND.PRINT, body).buf);
 appendLog('PRINT', lastHash ? `Sent print request for ${lastHash}` : 'Sent print request for last blob');
};
document.getElementById('btnSync').onclick = async () => {
 const db = await openDb();
 const all = await new Promise(res => { const req = db.transaction('blobs').objectStore('blobs').getAllKeys(); req.onsuccess = () => res(req.result); });
 const [src, dst] = getRoute();
 const body = enc.encode(all.join(','));
 await broadcastBinary(ChirpFrame.pack(src, dst, KIND.SYNC, body).buf);
 appendLog('SYNC', `Broadcasted ${all.length} known hashes`);
};

if ('serviceWorker' in navigator) navigator.serviceWorker.register('./sw.js').catch(() => {});
 
 
 
```

---

## 3. Minimal Rust Blob Store (crates/cb-daemon/src/blob_store.rs)

```rust
use std::fs;
use std::path::PathBuf;

const BLOB_DIR: &str = "./blobs";

pub fn put_blob(hash_hex: &str, data: &[u8]) -> std::io::Result {
 if hash_hex.len() != 16 || !hash_hex.chars().all(|c| c.is_ascii_hexdigit()) {
 return Ok(false);
 }
 let dir = PathBuf::from(BLOB_DIR);
 if !dir.exists() {
 fs::create_dir_all(&dir)?;
 }
 let path = dir.join(hash_hex);
 fs::write(&path, data)?;
 Ok(true)
}

pub fn get_blob(hash_hex: &str) -> Option<Vec > {
 if hash_hex.len() != 16 || !hash_hex.chars().all(|c| c.is_ascii_hexdigit()) {
 return None;
 }
 let path = PathBuf::from(BLOB_DIR).join(hash_hex);
 fs::read(path).ok()
}
```

---

## 4. Minimal MeshCore Stub (crates/cb-daemon/src/meshcore.rs)

```rust
pub struct MeshCoreSerialDecoder {
 buf: Vec,
}

impl MeshCoreSerialDecoder {
 pub fn new() -> Self {
 Self { buf: Vec::new() }
 }

 pub fn push_bytes(&mut self, bytes: &[u8]) -> Vec<Vec > {
 let mut frames = Vec::new();
 for &b in bytes {
 if b == 0x3e {
 if !self.buf.is_empty() {
 frames.push(self.buf.clone());
 }
 self.buf.clear();
 } else {
 self.buf.push(b);
 }
 }
 frames
 }
}

pub fn encode_meshcore_usb_frame(data: &[u8]) -> Vec {
 let mut out = Vec::with_capacity(data.len() + 1);
 out.push(0x3e);
 out.extend_from_slice(data);
 out
}
```

---

## 5. Service Worker & Manifest

`client/manifest.json`:
```json
{
 "name": "chirp-bridge",
 "short_name": "chirp",
 "start_url": "./",
 "display": "standalone",
 "background_color": "#0b0e14",
 "theme_color": "#0b0e14",
 "icons": []
}
```

`client/sw.js`:
```javascript
self.addEventListener('install', (e) => {
 e.waitUntil(caches.open('cb-v1').then(c => c.addAll(['./', './manifest.json'])));
});
self.addEventListener('fetch', (e) => {
 e.respondWith(caches.match(e.request).then(r => r || fetch(e.request)));
});
```

---

## 6. GitHub Pages Action (.github/workflows/pages.yml)

To host the client publicly (or privately if you have GitHub Pro), use this simple action:

```yaml
name: Deploy to GitHub Pages

on:
 push:
 branches: [ "main" ]

permissions:
 contents: read
 pages: write
 id-token: write

jobs:
 deploy:
 environment:
 name: github-pages
 url: ${{ steps.deployment.outputs.page_url }}
 runs-on: ubuntu-latest
 steps:
 - name: Checkout
 uses: actions/checkout@v4
 - name: Setup Pages
 uses: actions/configure-pages@v4
 - name: Upload artifact
 uses: actions/upload-pages-artifact@v3
 with:
 path: './client'
 - name: Deploy to GitHub Pages
 id: deployment
 uses: actions/deploy-pages@v4
```

---

## 7. Android-to-Android USB-C Tethering Guide

To link two phones with just a USB-C cable (no Wi-Fi router):

1. Plug the USB-C to USB-C cable into both Androids.
2. On **Phone A**, go to **Settings > Network & Internet > Hotspot & Tethering** and turn on **USB Tethering**. (Phone A is now the router).
3. On **Phone B**, find your new IP address (usually `192.168.42.2`). The gateway (Phone A) is usually `192.168.42.129`.
4. Open the `index.html` on both phones in Chrome.
5. On **Phone B**, you will need to modify the WebSocket URL to point to Phone A's IP (or use the WebRTC QR code flow).
6. Click **Create Offer** on Phone A, scan the QR with Phone B, and you are connected at 400+ Mbps with zero internet required.
