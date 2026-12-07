//! Authenticated same-origin blob API.
//! The API is intended to sit behind Render's HTTPS edge. It never enables CORS.
use std::{
    path::{Path as FsPath, PathBuf},
    sync::{
        atomic::{AtomicU64, Ordering},
        Arc,
    },
};

use axum::{
    body::Bytes,
    extract::{DefaultBodyLimit, Path, State},
    http::{header, HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::get,
    Router,
};
use subtle::ConstantTimeEq;
use tokio::io::AsyncWriteExt;

const MAX_BLOB_BYTES: usize = 20 * 1024 * 1024;
static TEMP_SEQUENCE: AtomicU64 = AtomicU64::new(0);

#[derive(Clone)]
pub struct BlobState {
    directory: Arc<PathBuf>,
    token: Arc<[u8]>,
}

impl BlobState {
    pub fn new(directory: PathBuf, token: String) -> Self {
        Self {
            directory: Arc::new(directory),
            token: Arc::from(token.into_bytes()),
        }
    }

    fn path_for(&self, hex: &str) -> Option<PathBuf> {
        if hex.len() != 16 || !hex.bytes().all(|b| b.is_ascii_hexdigit()) {
            return None;
        }
        Some(self.directory.join(hex.to_ascii_lowercase()))
    }
}

pub fn router(state: BlobState) -> Router {
    Router::new()
        .route("/health", get(health))
        .route("/api/blobs/:hex", get(get_blob).post(put_blob))
        .layer(DefaultBodyLimit::max(MAX_BLOB_BYTES))
        .with_state(state)
}

async fn health() -> StatusCode {
    StatusCode::NO_CONTENT
}

fn authorized(headers: &HeaderMap, expected: &[u8]) -> bool {
    let Some(value) = headers.get(header::AUTHORIZATION) else {
        return false;
    };
    let Ok(value) = value.to_str() else {
        return false;
    };
    let Some(provided) = value.strip_prefix("Bearer ") else {
        return false;
    };
    let provided = provided.as_bytes();
    provided.len() == expected.len() && bool::from(provided.ct_eq(expected))
}

async fn get_blob(
    State(state): State<BlobState>,
    Path(hex): Path<String>,
    headers: HeaderMap,
) -> Response {
    if !authorized(&headers, &state.token) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    let Some(path) = state.path_for(&hex) else {
        return StatusCode::BAD_REQUEST.into_response();
    };
    match tokio::fs::read(path).await {
        Ok(data) => (
            StatusCode::OK,
            [(header::CONTENT_TYPE, "application/octet-stream"), (header::CACHE_CONTROL, "no-store")],
            data,
        )
            .into_response(),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            StatusCode::NOT_FOUND.into_response()
        }
        Err(_) => StatusCode::INTERNAL_SERVER_ERROR.into_response(),
    }
}

async fn put_blob(
    State(state): State<BlobState>,
    Path(hex): Path<String>,
    headers: HeaderMap,
    body: Bytes,
) -> Response {
    if !authorized(&headers, &state.token) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    let Some(path) = state.path_for(&hex) else {
        return StatusCode::BAD_REQUEST.into_response();
    };
    if body.len() > MAX_BLOB_BYTES {
        return StatusCode::PAYLOAD_TOO_LARGE.into_response();
    }
    if tokio::fs::metadata(&path).await.is_ok() {
        return StatusCode::OK.into_response();
    }
    if tokio::fs::create_dir_all(state.directory.as_ref()).await.is_err() {
        return StatusCode::INTERNAL_SERVER_ERROR.into_response();
    }

    let sequence = TEMP_SEQUENCE.fetch_add(1, Ordering::Relaxed);
    let temp_path = state.directory.join(format!(".upload-{}-{sequence}.tmp", std::process::id()));
    let write_result = async {
        let mut file = tokio::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&temp_path)
            .await?;
        file.write_all(&body).await?;
        file.sync_all().await?;
        drop(file);
        // hard_link publishes the complete file atomically without overwriting
        // an existing blob when two clients upload the same key concurrently.
        match tokio::fs::hard_link(&temp_path, &path).await {
            Ok(()) => Ok(StatusCode::CREATED),
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                Ok(StatusCode::OK)
            }
            Err(error) => Err(error),
        }
    }
    .await;
    let _ = tokio::fs::remove_file(&temp_path).await;

    match write_result {
        Ok(status) => status.into_response(),
        Err(_) => StatusCode::INTERNAL_SERVER_ERROR.into_response(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::body::to_bytes;

    fn test_state() -> (BlobState, PathBuf) {
        let dir = std::env::temp_dir().join(format!(
            "chirp-blob-api-test-{}-{}",
            std::process::id(),
            TEMP_SEQUENCE.fetch_add(1, Ordering::Relaxed)
        ));
        (BlobState::new(dir.clone(), "test-token-with-more-than-32-characters".into()), dir)
    }

    fn auth() -> HeaderMap {
        let mut headers = HeaderMap::new();
        headers.insert(header::AUTHORIZATION, "Bearer test-token-with-more-than-32-characters".parse().unwrap());
        headers
    }

    #[tokio::test]
    async fn rejects_missing_or_wrong_auth() {
        let (state, dir) = test_state();
        let missing = get_blob(State(state.clone()), Path("0123456789abcdef".into()), HeaderMap::new()).await;
        assert_eq!(missing.status(), StatusCode::UNAUTHORIZED);
        let mut wrong = HeaderMap::new();
        wrong.insert(header::AUTHORIZATION, "Bearer wrong".parse().unwrap());
        let response = put_blob(State(state), Path("0123456789abcdef".into()), wrong, Bytes::from_static(b"data")).await;
        assert_eq!(response.status(), StatusCode::UNAUTHORIZED);
        let _ = tokio::fs::remove_dir_all(dir).await;
    }

    #[tokio::test]
    async fn stores_and_returns_blob() {
        let (state, dir) = test_state();
        let hex = "0123456789abcdef".to_string();
        let stored = put_blob(State(state.clone()), Path(hex.clone()), auth(), Bytes::from_static(b"chirp data")).await;
        assert_eq!(stored.status(), StatusCode::CREATED);
        let fetched = get_blob(State(state), Path(hex), auth()).await;
        assert_eq!(fetched.status(), StatusCode::OK);
        let body = to_bytes(fetched.into_body(), MAX_BLOB_BYTES).await.unwrap();
        assert_eq!(&body[..], b"chirp data");
        let _ = tokio::fs::remove_dir_all(dir).await;
    }

    #[tokio::test]
    async fn rejects_path_traversal_keys() {
        let (state, dir) = test_state();
        let response = get_blob(State(state), Path("../secrets".into()), auth()).await;
        assert_eq!(response.status(), StatusCode::BAD_REQUEST);
        let _ = tokio::fs::remove_dir_all(dir).await;
    }
}
