# Oscar Dock babysitting schedule (Linux/systemd)

This is an operator-side schedule, not a cloud promise. It assumes a Linux
machine that stays powered and a separately mounted backup disk. No hosted
cron, paid service, trial credit, or third-party monitoring vendor is used.

## Schedule

| When | Task | Action |
|---|---|---|
| At boot + 2 minutes | Health probe | Check `127.0.0.1:8787/health`; restart Oscar only if unhealthy |
| Every 5 minutes | Babysitter | Repeat the health probe; log failure if restart cannot recover |
| Daily, 02:15 host-local time | Backup | SQLite online backup to separate mounted filesystem; integrity check; retain 7 daily copies |
| Sundays, after daily backup | Weekly checkpoint | Keep 4 weekly copies |
| Sundays, 03:00 host-local time | Integrity audit | Verify live DB and every retained backup |

Oscar's own service manager also restarts the process after an unexpected exit.
The babysitter does not restart a healthy process, and backup failure is loud:
it does not silently write a same-disk backup and call it independent.

## Install assumptions

- Linux with systemd and Python 3.10+.
- Repository checked out at `/opt/chirp-bridge`.
- Dedicated unprivileged account `oscar` owns the runtime.
- Persistent database directory: `/var/lib/oscar-dock`.
- Separate backup disk mounted at `/mnt/oscar-backup`.
- The machine itself is operator-owned and has a $0 operating cost.

Create the account and directories as an administrator, then place the repo at
the path above. Ensure the backup mount is a different filesystem:

```sh
sudo useradd --system --home /var/lib/oscar-dock --shell /usr/sbin/nologin oscar
sudo install -d -o oscar -g oscar -m 0700 /var/lib/oscar-dock
sudo install -d -o oscar -g oscar -m 0700 /mnt/oscar-backup
```

Mount the independent disk at `/mnt/oscar-backup` before enabling the backup
timer. The backup script refuses to run if it detects the same filesystem.

Create `/etc/oscar-dock.env` with a strong random token and the mounted backup
path. Generate a token locally; never paste it into GitHub, GitLab, or chat:

```sh
sudo sh -c 'umask 077; printf "OSCAR_DOCK_TOKEN=%s\\nOSCAR_BACKUP_DIR=/mnt/oscar-backup\\n" "$(python3 -c "import secrets; print(secrets.token_urlsafe(48))")" > /etc/oscar-dock.env'
sudo chown root:oscar /etc/oscar-dock.env
sudo chmod 0640 /etc/oscar-dock.env
```

Copy the unit files from `ops/systemd/` into `/etc/systemd/system/`, then:

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now oscar-dock.service oscar-dock-watchdog.timer
sudo systemctl enable --now oscar-dock-backup.timer oscar-dock-integrity.timer
```

The console is local at `http://127.0.0.1:8787/`. Keep it on loopback. For
remote access, use a private overlay network or SSH tunnel; do not expose this
plain HTTP listener to the public internet.

## Operator checks

```sh
systemctl status oscar-dock.service
systemctl list-timers 'oscar-dock-*'
journalctl -u oscar-dock.service -n 50 --no-pager
journalctl -u oscar-dock-backup.service -n 50 --no-pager
```

## Honest boundary

These files automate babysitting **after** a compatible host and separate
backup disk exist. They cannot power on a machine, create free persistent
compute, or protect against loss of the host and backup disk together. A
phone-only operator without a Linux host cannot run systemd units directly.
The runtime remains portable; an Android-specific always-on host is a separate
packaging target, not assumed to exist.
