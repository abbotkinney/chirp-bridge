#!/usr/bin/env bash
# Local two-device smoke test for the V1 authenticated blob exchange.
# Requires: Rust toolchain, curl, openssl, python3.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${CHIRP_TEST_PORT:-18080}"
BASE="http://127.0.0.1:${PORT}"
TMP="$(mktemp -d)"
PID=""
cleanup() {
  if [[ -n "$PID" ]]; then kill "$PID" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT

export CHIRP_ENROLLMENT_SECRET="$(openssl rand -hex 32)"
export CHIRP_ADMIN_SECRET="$(openssl rand -hex 32)"
export CHIRP_BLOB_DIR="$TMP/blobs"
export CHIRP_BIND="127.0.0.1:$PORT"

cd "$ROOT"
echo "[1/5] Building and starting local Chirp daemon..."
cargo run --quiet -p cb-daemon >"$TMP/daemon.log" 2>&1 &
PID=$!

ready=0
for _ in $(seq 1 60); do
  if curl --silent --output /dev/null "$BASE/health"; then ready=1; break; fi
  if ! kill -0 "$PID" 2>/dev/null; then cat "$TMP/daemon.log"; exit 1; fi
  sleep 1
done
if [[ "$ready" != 1 ]]; then cat "$TMP/daemon.log"; echo "Daemon did not become ready"; exit 1; fi

register() {
  local name="$1"
  curl --fail --silent --show-error "$BASE/api/devices/register" \
    -H 'content-type: application/json' \
    -d "$(python3 -c 'import json,os,sys; print(json.dumps({"invite_code":os.environ["CHIRP_ENROLLMENT_SECRET"],"device_name":sys.argv[1]}))' "$name")"
}
json_field() {
  python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}

echo "[2/5] Enrolling two independent device identities..."
A_JSON="$(register "Chirp Node A")"
B_JSON="$(register "Chirp Node B")"
A_TOKEN="$(printf '%s' "$A_JSON" | json_field device_token)"
B_TOKEN="$(printf '%s' "$B_JSON" | json_field device_token)"
A_ID="$(printf '%s' "$A_JSON" | json_field device_id)"
B_ID="$(printf '%s' "$B_JSON" | json_field device_id)"

echo "[3/5] Node A uploads a test payload..."
printf 'hello from Chirp node A -> node B\n' > "$TMP/message.bin"
BLOB_ID="0123456789abcdef"
STATUS="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' \
  -X POST "$BASE/api/blobs/$BLOB_ID" -H "Authorization: Bearer $A_TOKEN" \
  -H 'content-type: application/octet-stream' --data-binary @"$TMP/message.bin")"
[[ "$STATUS" == "201" || "$STATUS" == "200" ]]

echo "[4/5] Node B retrieves the same payload using its own credential..."
curl --fail --silent --show-error "$BASE/api/blobs/$BLOB_ID" \
  -H "Authorization: Bearer $B_TOKEN" -o "$TMP/received.bin"
cmp "$TMP/message.bin" "$TMP/received.bin"

echo "[5/5] Confirming device identities are distinct..."
[[ "$A_ID" != "$B_ID" ]]
echo "PASS: two separately enrolled devices exchanged and verified a blob."
echo "Node A: $A_ID"
echo "Node B: $B_ID"
echo "This validates authenticated shared-blob exchange through one local daemon."
echo "It does NOT yet validate radio, WebRTC, direct peer routing, or multi-host networking."
