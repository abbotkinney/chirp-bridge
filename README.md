# chirp-bridge

Offline-first multi-band binary mesh terminal.

## GitHub Pages

The repository now includes a runnable root `index.html`, `manifest.json`, and `sw.js` service worker. The GitHub Actions workflow in `.github/workflows/pages.yml` publishes the repository root to GitHub Pages after pushes to `main`.

Open the deployed Pages URL in a supported browser. The service worker caches the page and core assets so the app can reload after a browser or device restart, including when the device is temporarily offline. A reboot does not automatically launch the browser or reconnect to hardware; use the OTG, WS, or WebRTC controls after the page opens.

## Local daemon client

The same page is duplicated at `client/index.html` for the Rust daemon architecture described in `UNIFIED_CODEBASE.md`. The client can connect to a local USB-OTG serial radio, a WebSocket bridge on port `8765`, or a browser-to-browser WebRTC DataChannel.

## Repository assets

- `index.html` — GitHub Pages entry point.
- `manifest.json` — installable PWA metadata.
- `sw.js` — offline cache and reload support.
- `client/index.html` — daemon-served client copy.
- `.github/workflows/pages.yml` — GitHub Pages deployment.
- `UNIFIED_CODEBASE.md` — complete shared code reference.
