#!/usr/bin/env bash
# Two-instance network relay smoke test.
# Starts two independent Chirp daemons with separate databases, secrets and blob stores.
# The test client relays one authenticated blob from Node A to Node B over HTTP.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
A_PORT="${CHIRP_NODE_A_PORT:-18081}"
B_PORT="${CHIRP_NODE_B_PORT:-18082}"
A_BASE="http://127.0.0.1:$A_PORT"
B_BASE="http://127.0.0.1:$B_PORT"
A_PID=""
B_PID=""
cleanup() {
  [[ -z "$A_PID" ]] || kill "$A_PID" 2>/dev/null || true
  [[ -z "$B_PID" ]] || kill "$B_PID" 2>/dev/null || true
  [[ -z "$A_PID" ]] || wait "$A_PID" 2>/dev/null || true
  [[ -z "$B_PID" ]] || wait "$B_PID" 2>/dev/null || true
  rm -rf "$TMP"
}
trap cleanup EXIT

A_ENROLL="$(openssl rand -hex 32)"
A_ADMIN="$(openssl rand -hex 32)"
B_ENROLL="$(openssl rand -hex 32)"
B_ADMIN="$(openssl rand -hex 32)"

cd "$ROOT"
echo "[1/6] Starting two independent Chirp daemon instances..."
CHIRP_ENROLLMENT_SECRET="$A_ENROLL" CHIRP_ADMIN_SECRET="$A_ADMIN" \
CHIRP_BLOB_DIR="$TMP/node-a" CHIRP_BIND="127.0.0.1:$A_PORT" \
  cargo run --quiet -p cb-daemon >"$TMP/node-a.log" 2>&1 &
A_PID=$!
CHIRP_ENROLLMENT_SECRET="$B_ENROLL" CHIRP_ADMIN_SECRET="$B_ADMIN" \
CHIRP_BLOB_DIR="$TMP/node-b" CHIRP_BIND="127.0.0.1:$B_PORT" \
  cargo run --quiet -p cb-daemon >"$TMP/node-b.log" 2>&1 &
B_PID=$!

wait_ready() {
  local base="$1" pid="$2" log="$3" ready=0
  for _ in $(seq 1 90); do
    if curl --silent --output /dev/null "$base/health"; then ready=1; break; fi
    if ! kill -0 "$pid" 2>/dev/null; then cat "$log"; exit 1; fi
    sleep 1
  done
  if [[ "$ready" != 1 ]]; then cat "$log"; echo "Node at $base did not become ready"; exit 1; fi
}
wait_ready "$A_BASE" "$A_PID" "$TMP/node-a.log"
wait_ready "$B_BASE" "$B_PID" "$TMP/node-b.log"

register() {
  local base="$1" secret="$2" name="$3"
  CHIRP_ENROLLMENT_SECRET="$secret" python3 -c 'import json,os,sys; print(json.dumps({"invite_code":os.environ["CHIRP_ENROLLMENT_SECRET"],"device_name":sys.argv[1]}))' "$name" |
    curl --fail --silent --show-error "$base/api/devices/register" -H 'content-type: application/json' --data-binary @-
}
json_field() {
  python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}

echo "[2/6] Confirming both independent nodes answer health checks..."
curl --fail --silent "$A_BASE/health" >/dev/null
curl --fail --silent "$B_BASE/health" >/dev/null

echo "[3/6] Enrolling separate node-local device identities..."
A_JSON="$(register "$A_BASE" "$A_ENROLL" "Node A relay client")"
B_JSON="$(register "$B_BASE" "$B_ENROLL" "Node B relay client")"
A_TOKEN="$(printf '%s' "$A_JSON" | json_field device_token)"
B_TOKEN="$(printf '%s' "$B_JSON" | json_field device_token)"
A_ID="$(printf '%s' "$A_JSON" | json_field device_id)"
B_ID="$(printf '%s' "$B_JSON" | json_field device_id)"

echo "[4/6] Uploading a payload only to Node A..."
printf 'Chirp distributed relay test: A -> B\n' > "$TMP/source.bin"
BLOB_ID="fedcba9876543210"
STATUS="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' \
  -X POST "$A_BASE/api/blobs/$BLOB_ID" -H "Authorization: Bearer $A_TOKEN" \
  -H 'content-type: application/octet-stream' --data-binary @"$TMP/source.bin")"
[[ "$STATUS" == "201" || "$STATUS" == "200" ]]

echo "[5/6] Relaying bytes over HTTP from Node A to Node B..."
curl --fail --silent --show-error "$A_BASE/api/blobs/$BLOB_ID" \
  -H "Authorization: Bearer $A_TOKEN" -o "$TMP/relayed.bin"
STATUS="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' \
  -X POST "$B_BASE/api/blobs/$BLOB_ID" -H "Authorization: Bearer $B_TOKEN" \
  -H 'content-type: application/octet-stream' --data-binary @"$TMP/relayed.bin")"
[[ "$STATUS" == "201" || "$STATUS" == "200" ]]

echo "[6/6] Retrieving from Node B and verifying exact bytes..."
curl --fail --silent --show-error "$B_BASE/api/blobs/$BLOB_ID" \
  -H "Authorization: Bearer $B_TOKEN" -o "$TMP/destination.bin"
cmp "$TMP/source.bin" "$TMP/destination.bin"
[[ "$A_ID" != "$B_ID" ]]
echo "PASS: independent Node A and Node B exchanged and verified a blob over HTTP."
echo "Node A device: $A_ID"
echo "Node B device: $B_ID"
echo "Each node used its own enrollment secret, admin secret, SQLite identity DB and blob directory."
echo "Scope: client-mediated HTTP relay between two daemon instances; not automatic replication, radio, WebRTC or direct peer routing."
