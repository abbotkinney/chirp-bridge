#!/data/data/com.termux/files/usr/bin/bash
# Local babysitter; no cloud scheduler or remote dependency after clone.
set -u
ROOT="$HOME/chirp-bridge"
CONFIG="$HOME/.config/oscar-dock/env"
STATE="$HOME/.local/state/oscar-dock"
mkdir -p "$STATE"
if [ ! -r "$CONFIG" ]; then echo "Missing private config: $CONFIG" >&2; exit 1; fi
set -a
. "$CONFIG"
set +a
export OSCAR_DOCK_HOST=127.0.0.1
export PORT=8787
cd "$ROOT"
last_backup_day=""
last_bundle_month=""
while true; do
  if ! curl --silent --fail --max-time 3 http://127.0.0.1:8787/health >/dev/null 2>&1; then
    echo "$(date -Is) dock unhealthy; restarting" >> "$STATE/supervisor.log"
    pkill -f '[o]scar.dock_runtime' >/dev/null 2>&1 || true
    if [ -f "$STATE/runtime.log" ] && [ "$(wc -c < "$STATE/runtime.log")" -gt 5242880 ]; then
      mv "$STATE/runtime.log" "$STATE/runtime.log.1"
    fi
    nohup python -m oscar.dock_runtime --host 127.0.0.1 --port 8787 >> "$STATE/runtime.log" 2>&1 </dev/null &
    sleep 3
  fi
  today="$(date -u +%Y-%m-%d)"
  if [ "$today" != "$last_backup_day" ]; then
    if python "$ROOT/scripts/oscar-backup.py" >> "$STATE/backup.log" 2>&1; then
      last_backup_day="$today"
    else
      echo "$(date -Is) backup unavailable; check external SSD mount/config" >> "$STATE/supervisor.log"
    fi
  fi
  month="$(date -u +%Y-%m)"
  if [ "$month" != "$last_bundle_month" ]; then
    if bash "$ROOT/scripts/oscar-forge-bundle.sh" >> "$STATE/bundle.log" 2>&1; then
      last_bundle_month="$month"
    else
      echo "$(date -Is) source bundle unavailable; check external SSD mount/config" >> "$STATE/supervisor.log"
    fi
  fi
  sleep 300
done
