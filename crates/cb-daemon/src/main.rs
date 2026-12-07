//! Chirp Bridge HTTPS web entry point.
//! Render terminates TLS at its edge; this process binds to the assigned PORT.
use std::{env, net::SocketAddr, path::PathBuf};

use cb_daemon::blob_api::{router, BlobState};
use tower_http::services::ServeDir;

#[tokio::main]
async fn main() {
    let token = env::var("CHIRP_BLOB_TOKEN")
        .expect("CHIRP_BLOB_TOKEN must be set; refusing to start without authentication");
    if token.len() < 32 {
        panic!("CHIRP_BLOB_TOKEN must contain at least 32 characters");
    }

    let port = env::var("PORT").unwrap_or_else(|_| "8080".to_string());
    let bind: SocketAddr = env::var("CHIRP_BIND")
        .unwrap_or_else(|_| format!("0.0.0.0:{port}"))
        .parse()
        .expect("CHIRP_BIND must be a valid socket address");
    let dir = PathBuf::from(env::var("CHIRP_BLOB_DIR").unwrap_or_else(|_| "./blobs".into()));
    let app = router(BlobState::new(dir, token))
        .fallback_service(ServeDir::new("client").append_index_html_on_directories(true));

    let listener = tokio::net::TcpListener::bind(bind).await.expect("bind daemon listener");
    println!("Chirp Bridge web/API listening on {bind}");
    axum::serve(listener, app).await.expect("serve Chirp Bridge API");
}
