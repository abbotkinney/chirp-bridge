#!/bin/sh
# Start Oscar Dock locally. No installer, paid service, or third-party package.
set -eu
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
: "${OSCAR_DOCK_TOKEN:?Set OSCAR_DOCK_TOKEN to at least 32 random characters}"
export OSCAR_DB="${OSCAR_DB:-$ROOT/oscar-data/oscar.sqlite3}"
cd "$ROOT"
exec python3 -m oscar.dock_runtime "$@"
