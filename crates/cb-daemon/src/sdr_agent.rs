//! Authenticated local API adapter for an existing RTT-Ping SDR Site Agent.
//!
//! The browser talks only to Chirp Bridge. Site-agent credentials remain on
//! this server and are never returned to the client. IQ stays binary; this
//! adapter does not translate or reframe the RF engine's 25-byte RTT-Ping MAC.
use std::{env, future::ready, io, time::Duration};

use axum::{
    body::Body,
    extract::{Path, State},
    http::{header, HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use futures_util::TryStreamExt;
use reqwest::{Client, Url};
use serde::{Deserialize, Serialize};

use crate::blob_api::BlobState;

const MAX_JSON_RESPONSE: u64 = 64 * 1024;

#[derive(Clone)]
struct AgentConfig {
    base_url: String,
    token: String,
}

#[derive(Clone)]
pub struct SdrAgentState {
    devices: BlobState,
    agent: Option<AgentConfig>,
    client: Client,
}

impl SdrAgentState {
    pub fn from_env(devices: BlobState) -> Result<Self, String> {
        let raw_url = env::var("RTTPING_AGENT_URL").ok();
        let token = env::var("RTTPING_AGENT_TOKEN").ok();
        let agent = match (raw_url, token) {
            (None, None) => None,
            (Some(url), Some(token)) if !token.trim().is_empty() => Some(AgentConfig {
                base_url: validate_agent_url(&url)?,
                token,
            }),
            _ => return Err("RTTPING_AGENT_URL and RTTPING_AGENT_TOKEN must be configured together".into()),
        };
        let client = Client::builder()
            .connect_timeout(Duration::from_secs(5))
            .build()
            .map_err(|e| format!("build SDR agent HTTP client: {e}"))?;
        Ok(Self { devices, agent, client })
    }

    fn authorized(&self, headers: &HeaderMap) -> bool {
        self.devices.valid_device_token(headers)
    }

    fn request(&self, method: reqwest::Method, path: &str) -> Result<reqwest::RequestBuilder, Response> {
        let Some(agent) = &self.agent else {
            return Err((StatusCode::SERVICE_UNAVAILABLE, "RTT-Ping Site Agent is not configured").into_response());
        };
        let url = format!("{}{path}", agent.base_url);
        Ok(self.client.request(method, url).bearer_auth(&agent.token))
    }
}

fn validate_agent_url(raw: &str) -> Result<String, String> {
    let parsed = Url::parse(raw).map_err(|_| "RTTPING_AGENT_URL must be an absolute URL")?;
    let host = parsed.host_str().unwrap_or_default();
    let local_http = parsed.scheme() == "http"
        && matches!(host, "localhost" | "127.0.0.1" | "[::1]");
    if parsed.scheme() != "https" && !local_http {
        return Err("RTTPING_AGENT_URL must use HTTPS (HTTP is allowed only for loopback)".into());
    }
    if parsed.username() != "" || parsed.password().is_some()
        || parsed.query().is_some() || parsed.fragment().is_some()
    {
        return Err("RTTPING_AGENT_URL must not contain credentials, query, or fragment".into());
    }
    Ok(raw.trim_end_matches('/').to_string())
}

fn session_id_is_valid(value: &str) -> bool {
    value.len() == 32 && value.bytes().all(|b| b.is_ascii_hexdigit())
}

fn require_device(state: &SdrAgentState, headers: &HeaderMap) -> Result<(), Response> {
    if state.authorized(headers) {
        Ok(())
    } else {
        Err(StatusCode::UNAUTHORIZED.into_response())
    }
}

async fn relay_json(upstream: reqwest::Response) -> Response {
    let status = StatusCode::from_u16(upstream.status().as_u16())
        .unwrap_or(StatusCode::BAD_GATEWAY);
    if upstream.content_length().is_some_and(|n| n > MAX_JSON_RESPONSE) {
        return StatusCode::BAD_GATEWAY.into_response();
    }
    match upstream.bytes().await {
        Ok(bytes) if bytes.len() as u64 <= MAX_JSON_RESPONSE => Response::builder()
            .status(status)
            .header(header::CONTENT_TYPE, "application/json")
            .header(header::CACHE_CONTROL, "no-store")
            .body(Body::from(bytes))
            .unwrap_or_else(|_| StatusCode::BAD_GATEWAY.into_response()),
        _ => StatusCode::BAD_GATEWAY.into_response(),
    }
}

async fn get_capabilities(State(state): State<SdrAgentState>, headers: HeaderMap) -> Response {
    if let Err(response) = require_device(&state, &headers) { return response; }
    let request = match state.request(reqwest::Method::GET, "/v1/radio/capabilities") {
        Ok(request) => request,
        Err(response) => return response,
    };
    match request.timeout(Duration::from_secs(8)).send().await {
        Ok(upstream) => relay_json(upstream).await,
        Err(_) => StatusCode::BAD_GATEWAY.into_response(),
    }
}

async fn get_status(State(state): State<SdrAgentState>, headers: HeaderMap) -> Response {
    if let Err(response) = require_device(&state, &headers) { return response; }
    let request = match state.request(reqwest::Method::GET, "/v1/radio/status") {
        Ok(request) => request,
        Err(response) => return response,
    };
    match request.timeout(Duration::from_secs(8)).send().await {
        Ok(upstream) => relay_json(upstream).await,
        Err(_) => StatusCode::BAD_GATEWAY.into_response(),
    }
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct CreateIqSession {
    duration_s: f32,
}

async fn create_iq_session(
    State(state): State<SdrAgentState>,
    headers: HeaderMap,
    Json(body): Json<CreateIqSession>,
) -> Response {
    if let Err(response) = require_device(&state, &headers) { return response; }
    if !body.duration_s.is_finite() || !(0.5..=30.0).contains(&body.duration_s) {
        return StatusCode::BAD_REQUEST.into_response();
    }
    let request = match state.request(reqwest::Method::POST, "/v1/radio/iq/sessions") {
        Ok(request) => request,
        Err(response) => return response,
    };
    match request.timeout(Duration::from_secs(8)).json(&body).send().await {
        Ok(upstream) => relay_json(upstream).await,
        Err(_) => StatusCode::BAD_GATEWAY.into_response(),
    }
}

async fn get_iq_session(
    State(state): State<SdrAgentState>,
    Path(session_id): Path<String>,
    headers: HeaderMap,
) -> Response {
    if let Err(response) = require_device(&state, &headers) { return response; }
    if !session_id_is_valid(&session_id) { return StatusCode::BAD_REQUEST.into_response(); }
    let path = format!("/v1/radio/iq/sessions/{session_id}");
    let request = match state.request(reqwest::Method::GET, &path) {
        Ok(request) => request,
        Err(response) => return response,
    };
    match request.timeout(Duration::from_secs(8)).send().await {
        Ok(upstream) => relay_json(upstream).await,
        Err(_) => StatusCode::BAD_GATEWAY.into_response(),
    }
}

async fn stop_iq_session(
    State(state): State<SdrAgentState>,
    Path(session_id): Path<String>,
    headers: HeaderMap,
) -> Response {
    if let Err(response) = require_device(&state, &headers) { return response; }
    if !session_id_is_valid(&session_id) { return StatusCode::BAD_REQUEST.into_response(); }
    let path = format!("/v1/radio/iq/sessions/{session_id}");
    let request = match state.request(reqwest::Method::DELETE, &path) {
        Ok(request) => request,
        Err(response) => return response,
    };
    match request.timeout(Duration::from_secs(8)).send().await {
        Ok(upstream) => relay_json(upstream).await,
        Err(_) => StatusCode::BAD_GATEWAY.into_response(),
    }
}

async fn stream_iq_session(
    State(state): State<SdrAgentState>,
    Path(session_id): Path<String>,
    headers: HeaderMap,
) -> Response {
    if let Err(response) = require_device(&state, &headers) { return response; }
    if !session_id_is_valid(&session_id) { return StatusCode::BAD_REQUEST.into_response(); }
    let path = format!("/v1/radio/iq/sessions/{session_id}/stream");
    let request = match state.request(reqwest::Method::GET, &path) {
        Ok(request) => request,
        Err(response) => return response,
    };
    let upstream = match request.send().await {
        Ok(response) => response,
        Err(_) => return StatusCode::BAD_GATEWAY.into_response(),
    };
    if !upstream.status().is_success() {
        return relay_json(upstream).await;
    }
    let status = StatusCode::from_u16(upstream.status().as_u16())
        .unwrap_or(StatusCode::BAD_GATEWAY);
    let format = upstream.headers().get("x-iq-format").cloned();
    let sample_rate = upstream.headers().get("x-iq-sample-rate").cloned();
    let frequency = upstream.headers().get("x-iq-center-frequency-hz").cloned();
    let max_bytes = upstream.headers().get("x-iq-max-bytes")
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.parse::<u64>().ok())
        .unwrap_or(64 * 1024 * 1024)
        .min(64 * 1024 * 1024);
    let stream = upstream.bytes_stream()
        .map_err(|error| io::Error::new(io::ErrorKind::Other, format!("SDR IQ stream failed: {error}")))
        .try_scan(0u64, move |total, chunk| {
            *total = total.saturating_add(chunk.len() as u64);
            if *total > max_bytes {
                ready(Err(io::Error::new(io::ErrorKind::Other, "SDR IQ stream exceeded its advertised byte budget")))
            } else {
                ready(Ok(Some(chunk)))
            }
        });
    let mut builder = Response::builder()
        .status(status)
        .header(header::CONTENT_TYPE, "application/octet-stream")
        .header(header::CACHE_CONTROL, "no-store")
        .header("x-iq-max-bytes", max_bytes.to_string());
    if let Some(value) = format { builder = builder.header("x-iq-format", value); }
    if let Some(value) = sample_rate { builder = builder.header("x-iq-sample-rate", value); }
    if let Some(value) = frequency { builder = builder.header("x-iq-center-frequency-hz", value); }
    builder.body(Body::from_stream(stream))
        .unwrap_or_else(|_| StatusCode::BAD_GATEWAY.into_response())
}

pub fn router(state: SdrAgentState) -> Router {
    Router::new()
        .route("/api/sdr/capabilities", get(get_capabilities))
        .route("/api/sdr/status", get(get_status))
        .route("/api/sdr/iq/sessions", post(create_iq_session))
        .route("/api/sdr/iq/sessions/:session_id", get(get_iq_session).delete(stop_iq_session))
        .route("/api/sdr/iq/sessions/:session_id/stream", get(stream_iq_session))
        .with_state(state)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn agent_url_requires_tls_except_loopback() {
        assert!(validate_agent_url("https://10.8.0.4:9443").is_ok());
        assert!(validate_agent_url("http://127.0.0.1:9443").is_ok());
        assert!(validate_agent_url("http://10.8.0.4:9443").is_err());
        assert!(validate_agent_url("https://user:pass@example.net").is_err());
    }

    #[test]
    fn iq_session_ids_are_fixed_hex_tokens() {
        assert!(session_id_is_valid("0123456789abcdef0123456789abcdef"));
        assert!(!session_id_is_valid("../etc/passwd"));
        assert!(!session_id_is_valid("short"));
    }
}
