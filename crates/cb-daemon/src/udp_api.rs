//! Authenticated HTTP boundary for raw Chirp Bridge UDP datagrams.
//!
//! The UDP payload is the existing opaque 13-byte-header frame. No JSON,
//! wrapper, COBS, or new radio message kind is introduced here. UDP itself is
//! unauthenticated; bind to loopback or configure one exact trusted peer.
use std::{
    env,
    net::SocketAddr,
    sync::Arc,
    time::Duration,
};

use axum::{
    body::{Body, Bytes},
    extract::State,
    http::{header, HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use serde::Serialize;
use tokio::{net::UdpSocket, sync::broadcast};

use crate::blob_api::BlobState;

pub const MIN_FRAME_BYTES: usize = 13;
pub const MAX_DATAGRAM_BYTES: usize = 1200;
const RECEIVE_QUEUE: usize = 64;

#[derive(Clone, Debug)]
struct Datagram {
    bytes: Vec<u8>,
    peer: SocketAddr,
}

#[derive(Clone)]
pub struct UdpState {
    devices: BlobState,
    socket: Arc<UdpSocket>,
    bind: SocketAddr,
    peer: Option<SocketAddr>,
    received: broadcast::Sender<Datagram>,
}

#[derive(Serialize)]
struct UdpStatus {
    enabled: bool,
    bind: String,
    peer: Option<String>,
    max_datagram_bytes: usize,
    authenticated_http: bool,
    udp_peer_authenticated: bool,
}

pub fn peer_allowed(allowlist: Option<SocketAddr>, source: SocketAddr) -> bool {
    allowlist.map_or(true, |allowed| allowed == source)
}

pub fn valid_frame_length(length: usize) -> bool {
    (MIN_FRAME_BYTES..=MAX_DATAGRAM_BYTES).contains(&length)
}

impl UdpState {
    pub async fn from_env(devices: BlobState) -> Result<Self, String> {
        let bind: SocketAddr = env::var("CHIRP_UDP_BIND")
            .unwrap_or_else(|_| "127.0.0.1:8766".to_string())
            .parse()
            .map_err(|_| "CHIRP_UDP_BIND must be an IP:port socket address")?;
        let peer = env::var("CHIRP_UDP_PEER")
            .ok()
            .map(|value| value.parse::<SocketAddr>()
                .map_err(|_| "CHIRP_UDP_PEER must be an IP:port socket address"))
            .transpose()?;

        if !bind.ip().is_loopback() && peer.is_none() {
            return Err("non-loopback CHIRP_UDP_BIND requires an exact CHIRP_UDP_PEER allowlist".into());
        }

        let socket = Arc::new(UdpSocket::bind(bind).await.map_err(|e| format!("bind Chirp UDP socket: {e}"))?);
        let actual_bind = socket.local_addr().map_err(|e| e.to_string())?;
        let (received, _) = broadcast::channel(RECEIVE_QUEUE);
        let rx_socket = socket.clone();
        let tx = received.clone();

        tokio::spawn(async move {
            let mut buffer = [0u8; MAX_DATAGRAM_BYTES + 1];
            loop {
                let Ok((length, source)) = rx_socket.recv_from(&mut buffer).await else {
                    break;
                };
                if !valid_frame_length(length) || !peer_allowed(peer, source) {
                    continue;
                }
                let _ = tx.send(Datagram {
                    bytes: buffer[..length].to_vec(),
                    peer: source,
                });
            }
        });

        Ok(Self { devices, socket, bind: actual_bind, peer, received })
    }

    fn authorized(&self, headers: &HeaderMap) -> bool {
        self.devices.valid_device_token(headers)
    }
}

pub fn router(state: UdpState) -> Router {
    Router::new()
        .route("/api/udp/status", get(status))
        .route("/api/udp/send", post(send_frame))
        .route("/api/udp/receive", get(receive_frame))
        .with_state(state)
}

async fn status(State(state): State<UdpState>, headers: HeaderMap) -> Response {
    if !state.authorized(&headers) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    Json(UdpStatus {
        enabled: state.peer.is_some(),
        bind: state.bind.to_string(),
        peer: state.peer.map(|peer| peer.to_string()),
        max_datagram_bytes: MAX_DATAGRAM_BYTES,
        authenticated_http: true,
        udp_peer_authenticated: false,
    }).into_response()
}

async fn send_frame(
    State(state): State<UdpState>,
    headers: HeaderMap,
    body: Bytes,
) -> Response {
    if !state.authorized(&headers) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    if body.len() < MIN_FRAME_BYTES {
        return StatusCode::BAD_REQUEST.into_response();
    }
    if body.len() > MAX_DATAGRAM_BYTES {
        return StatusCode::PAYLOAD_TOO_LARGE.into_response();
    }
    let Some(peer) = state.peer else {
        return StatusCode::SERVICE_UNAVAILABLE.into_response();
    };
    match state.socket.send_to(&body, peer).await {
        Ok(length) if length == body.len() => Response::builder()
            .status(StatusCode::ACCEPTED)
            .header("x-udp-bytes", length.to_string())
            .header(header::CACHE_CONTROL, "no-store")
            .body(Body::empty())
            .unwrap_or_else(|_| StatusCode::INTERNAL_SERVER_ERROR.into_response()),
        _ => StatusCode::BAD_GATEWAY.into_response(),
    }
}

async fn receive_frame(State(state): State<UdpState>, headers: HeaderMap) -> Response {
    if !state.authorized(&headers) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    let mut receiver = state.received.subscribe();
    let datagram = loop {
        match tokio::time::timeout(Duration::from_secs(25), receiver.recv()).await {
            Ok(Ok(value)) => break value,
            Ok(Err(broadcast::error::RecvError::Lagged(_))) => continue,
            Ok(Err(broadcast::error::RecvError::Closed)) => return StatusCode::SERVICE_UNAVAILABLE.into_response(),
            Err(_) => return StatusCode::NO_CONTENT.into_response(),
        }
    };
    Response::builder()
        .status(StatusCode::OK)
        .header(header::CONTENT_TYPE, "application/octet-stream")
        .header(header::CACHE_CONTROL, "no-store")
        .header("x-udp-peer", datagram.peer.to_string())
        .header("x-udp-bytes", datagram.bytes.len().to_string())
        .body(Body::from(datagram.bytes))
        .unwrap_or_else(|_| StatusCode::INTERNAL_SERVER_ERROR.into_response())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn datagram_bounds_match_existing_bridge_header() {
        assert!(!valid_frame_length(12));
        assert!(valid_frame_length(13));
        assert!(valid_frame_length(1200));
        assert!(!valid_frame_length(1201));
    }

    #[test]
    fn configured_peer_is_an_exact_source_allowlist() {
        let allowed: SocketAddr = "192.0.2.10:8766".parse().unwrap();
        let other: SocketAddr = "192.0.2.11:8766".parse().unwrap();
        assert!(peer_allowed(Some(allowed), allowed));
        assert!(!peer_allowed(Some(allowed), other));
        assert!(peer_allowed(None, other));
    }
}
