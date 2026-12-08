#!/data/data/com.termux/files/usr/bin/bash
# Create a verified, self-contained Git history bundle on the independent disk.
set -eu
ROOT="$HOME/chirp-bridge"
CONFIG="$HOME/.config/oscar-dock/env"
if [ ! -r "$CONFIG" ]; then echo "Missing $CONFIG" >&2; exit 1; fi
set -a
. "$CONFIG"
set +a
: "${OSCAR_BACKUP_DIR:?Set OSCAR_BACKUP_DIR to the external SSD mount}"
if [ ! -d "$OSCAR_BACKUP_DIR" ]; then echo "Backup disk is not mounted: $OSCAR_BACKUP_DIR" >&2; exit 1; fi
if [ "$(stat -c %d "$ROOT")" = "$(stat -c %d "$OSCAR_BACKUP_DIR")" ]; then
  echo "Refusing Git bundle on same filesystem as local clone." >&2
  exit 1
fi
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FINAL="$OSCAR_BACKUP_DIR/chirp-bridge-$STAMP.bundle"
TMP="$FINAL.tmp"
git -C "$ROOT" bundle create "$TMP" --all
git -C "$ROOT" bundle verify "$TMP"
mv "$TMP" "$FINAL"
find "$OSCAR_BACKUP_DIR" -maxdepth 1 -type f -name 'chirp-bridge-*.bundle' -printf '%T@ %p\n' | sort -nr | awk 'NR>6 { $1=""; sub(/^ /,""); print }' | while IFS= read -r old; do rm -f -- "$old"; done
echo "Verified source-history bundle: $FINAL"
