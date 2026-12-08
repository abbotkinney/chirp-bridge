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
ROOT_DEV="$(python -c 'import os,sys; print(os.stat(sys.argv[1]).st_dev)' "$ROOT")"
BACKUP_DEV="$(python -c 'import os,sys; print(os.stat(sys.argv[1]).st_dev)' "$OSCAR_BACKUP_DIR")"
if [ "$ROOT_DEV" = "$BACKUP_DEV" ]; then
  echo "Refusing Git bundle on same filesystem as local clone." >&2
  exit 1
fi
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FINAL="$OSCAR_BACKUP_DIR/chirp-bridge-$STAMP.bundle"
TMP="$FINAL.tmp"
git -C "$ROOT" bundle create "$TMP" --all
git -C "$ROOT" bundle verify "$TMP"
mv "$TMP" "$FINAL"
python - "$OSCAR_BACKUP_DIR" <<'PY'
from pathlib import Path
import sys
files = sorted(Path(sys.argv[1]).glob("chirp-bridge-*.bundle"), key=lambda p: p.stat().st_mtime, reverse=True)
for old in files[6:]:
    old.unlink()
PY
echo "Verified source-history bundle: $FINAL"
