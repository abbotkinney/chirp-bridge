#!/data/data/com.termux/files/usr/bin/bash
# One-time installer for Oscar Dock on Android via Termux.
set -eu
ROOT="$HOME/chirp-bridge"
DATA="$HOME/.local/share/oscar-dock"
CONFIG="$HOME/.config/oscar-dock"
STATE="$HOME/.local/state/oscar-dock"
mkdir -p "$DATA" "$CONFIG" "$STATE"
if ! command -v pkg >/dev/null 2>&1; then
  echo "Run this inside the Termux app, not Android's shell."
  exit 1
fi
pkg update -y
pkg install -y python git curl termux-api
if [ ! -d "$ROOT/.git" ]; then
  if git clone https://gitlab.com/phonecian-group/chirp-bridge.git "$ROOT"; then
    if [ ! -f "$ROOT/ops/android-termux/boot-oscar-dock" ]; then
      echo "GitLab mirror is behind; falling back to GitHub for the bootstrap copy."
      rm -rf "$ROOT"
      git clone https://github.com/abbotkinney/chirp-bridge.git "$ROOT"
    fi
  else
    git clone https://github.com/abbotkinney/chirp-bridge.git "$ROOT"
  fi
fi
if [ ! -f "$ROOT/ops/android-termux/boot-oscar-dock" ]; then
  echo "This checkout does not contain Oscar Dock v1. Update the local repo before installing." >&2
  exit 1
fi
if [ ! -f "$CONFIG/env" ]; then
  TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
  umask 077
  printf 'OSCAR_DOCK_TOKEN=%s\nOSCAR_DB=%s\nOSCAR_BACKUP_DIR=%s\n' "$TOKEN" "$DATA/oscar.sqlite3" "$HOME/storage/shared/OscarBackups" > "$CONFIG/env"
fi
chmod 600 "$CONFIG/env"
mkdir -p "$HOME/.termux/boot"
cp "$ROOT/ops/android-termux/boot-oscar-dock" "$HOME/.termux/boot/10-oscar-dock"
chmod 700 "$HOME/.termux/boot/10-oscar-dock"
chmod 700 "$ROOT/ops/android-termux/supervise-oscar-dock.sh"
chmod 700 "$ROOT/scripts/oscar-backup.py"
chmod 700 "$ROOT/scripts/oscar-forge-bundle.sh"
echo "Oscar Dock files installed at $ROOT"
echo "Private token saved in $CONFIG/env (do not share it)."
echo "Boot launcher installed. Install Termux:Boot and Termux:API apps from the same trusted source as Termux."
echo "Connect the OWC SSD and set OSCAR_BACKUP_DIR in $CONFIG/env to its writable mount path."
echo "Independent backups are NOT active until the SSD is mounted and backup verification succeeds."
echo "Set Android battery usage for Termux and Termux:Boot to Unrestricted, then reboot."
