#!/usr/bin/env python3
"""Atomic SQLite backup with integrity checks and bounded retention."""
import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

SOURCE = Path(os.environ.get("OSCAR_DB", "oscar-data/oscar.sqlite3"))
BACKUP_DIR = Path(os.environ.get("OSCAR_BACKUP_DIR", "/mnt/oscar-backup"))
DAILY_KEEP = 7
WEEKLY_KEEP = 4


def check_database(path: Path):
    connection = sqlite3.connect("file:" + str(path) + "?mode=ro", uri=True, timeout=10)
    try:
        result = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"integrity check failed for {path}: {result}")
    finally:
        connection.close()


def verify_only():
    if not SOURCE.is_file():
        raise FileNotFoundError(f"Oscar database missing: {SOURCE}")
    check_database(SOURCE)
    if not BACKUP_DIR.is_dir():
        raise FileNotFoundError(f"independent backup directory not mounted: {BACKUP_DIR}")
    backups = sorted(BACKUP_DIR.glob("oscar-*.sqlite3"))
    if not backups:
        raise FileNotFoundError("no verified Oscar backups found")
    for backup in backups:
        check_database(backup)
    print(f"integrity OK: source and {len(backups)} backup(s)")
    return 0


def prune():
    files = sorted(BACKUP_DIR.glob("oscar-daily-*.sqlite3"), reverse=True)
    for old in files[DAILY_KEEP:]:
        old.unlink()
    weekly = sorted(BACKUP_DIR.glob("oscar-weekly-*.sqlite3"), reverse=True)
    for old in weekly[WEEKLY_KEEP:]:
        old.unlink()


def create_backup():
    if not SOURCE.is_file():
        raise FileNotFoundError(f"Oscar database missing: {SOURCE}")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    if SOURCE.stat().st_dev == BACKUP_DIR.stat().st_dev:
        raise RuntimeError("backup destination is on the same filesystem as Oscar DB; refusing non-independent backup")

    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    final = BACKUP_DIR / f"oscar-daily-{stamp}.sqlite3"
    temporary = final.with_suffix(".sqlite3.tmp")
    source = sqlite3.connect(str(SOURCE), timeout=15)
    destination = sqlite3.connect(str(temporary), timeout=15)
    try:
        source.backup(destination)
        destination.commit()
    finally:
        destination.close()
        source.close()
    check_database(temporary)
    os.replace(temporary, final)

    # Preserve a weekly checkpoint on Sundays; daily retention remains independent.
    if time.gmtime().tm_wday == 6:
        weekly = BACKUP_DIR / f"oscar-weekly-{stamp}.sqlite3"
        temp_weekly = weekly.with_suffix(".sqlite3.tmp")
        with sqlite3.connect(str(final)) as src, sqlite3.connect(str(temp_weekly)) as dst:
            src.backup(dst)
        check_database(temp_weekly)
        os.replace(temp_weekly, weekly)
    prune()
    print(f"verified backup created: {final}")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Oscar independent SQLite backup")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    try:
        return verify_only() if args.verify_only else create_backup()
    except Exception as exc:
        print(f"BACKUP FAILURE: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
