//! Chirp Bridge local daemon entry point.
//!
//! The blob API binds to loopback by default. Set CHIRP_BIND only when placing
//! it behind a trusted TLS reverse proxy. CHIRP_BLOB_TOKEN is mandatory.
use std::{env, net::SocketAddr, path::PathBuf};

use cb_daemon::blob_api::{router, BlobState};

#[tokio::main]
async fn main() {
    let token = env::var("CHIRP_BLOB_TOKEN")
        .expect("CHIRP_BLOB_TOKEN must be set; refusing to start without authentication");
    if token.len() < 32 {
        panic!("CHIRP_BLOB_TOKEN must contain at least 32 characters");
    }

    let bind: SocketAddr = env::var("CHIRP_BIND")
        .unwrap_or_else(|_| "127.0.0.1:8080".to_string())
        .parse()
        .expect("CHIRP_BIND must be a valid socket address");
    let dir = PathBuf::from(env::var("CHIRP_BLOB_DIR").unwrap_or_else(|_| "./blobs".into()));
    let app = router(BlobState::new(dir, token));

    let listener = tokio::net::TcpListener::bind(bind).await.expect("bind daemon listener");
    println!("Chirp Bridge blob API listening on {bind}");
    axum::serve(listener, app).await.expect("serve Chirp Bridge API");
}
