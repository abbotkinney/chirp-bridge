# Oscar Phone Dock — Android / Termux

This is the practical first home for a phone-only operator. It uses the Android
phone as Oscar's local host, with the Termux app runtime, local SQLite storage,
and a boot-time supervisor. It costs no hosting fee and requires no cloud VM.
It is not a guarantee that Android will never kill a background process.

## What it gives Oscar

- Local runtime at 127.0.0.1:8787; not publicly exposed.
- Ledger stored in Termux app-private storage.
- Supervisor checks health every five minutes and restarts the dock if needed.
- Termux:Boot starts the supervisor after device restart.
- Daily SQLite backup attempts; backup script refuses to call a same-filesystem
  copy independent. Configure the OWC USB SSD mount before counting backups.
- GitLab mirror is tried first for initial clone; GitHub is fallback. Once
  cloned, the working copy runs locally without either forge being online.

## One-time setup

1. Install Termux from F-Droid or the official Termux GitHub release. Do not
   mix Termux and add-on apps from different signing sources.
2. Open Termux and run the installer from a local clone of this repo:

       bash ops/android-termux/install-oscar-dock.sh

   If you do not yet have a clone, run:

       pkg update -y && pkg install -y git
       git clone https://gitlab.com/phonecian-group/chirp-bridge.git ~/chirp-bridge || git clone https://github.com/abbotkinney/chirp-bridge.git ~/chirp-bridge
       cd ~/chirp-bridge
       bash ops/android-termux/install-oscar-dock.sh

3. Install Termux:Boot from the same source/signing family as Termux. Open it
   once, then reboot the phone.
4. In Android Settings, set battery usage for Termux and Termux:Boot to
   Unrestricted (wording varies by manufacturer). Allow background activity.
5. Keep the phone powered and ventilated. A wake lock can increase battery and
   heat; do not leave the device in direct sun or under bedding.
6. Open Termux and check local status:

       curl http://127.0.0.1:8787/health
       tail -n 30 ~/.local/state/oscar-dock/supervisor.log

## The 4 TB OWC SSD is the recovery anchor

The installer intentionally does not claim independent backups are active.
It initially points at the shared-storage OscarBackups folder, which may be on
the phone's internal storage and will be rejected if it shares the database
filesystem. Connect the OWC SSD, grant Termux storage access, identify its
actual writable mount path, and change OSCAR_BACKUP_DIR in
~/.config/oscar-dock/env to a directory on that SSD. Then run:

       python ~/chirp-bridge/scripts/oscar-backup.py
       python ~/chirp-bridge/scripts/oscar-backup.py --verify-only

Do not count a backup as independent until both commands succeed and the
backup file is visibly on the external SSD. Keep the SSD disconnected when
not backing up to reduce accidental loss or corruption.

## Daily babysitting schedule

| Interval | Action | Mechanism |
|---|---|---|
| At Android boot | Start Oscar supervisor | Termux:Boot |
| Every 5 minutes | Check health; restart if unhealthy | Local supervisor |
| Once per UTC day | Attempt verified SQLite backup | Supervisor + backup script |
| Weekly | Inspect backup, verify SSD mount, test copy | Operator |
| Monthly | Create a verified Git bundle automatically; test a restore in a spare folder | Supervisor + operator |

## Limitations — no pretend autonomy

- Android vendors can kill background apps; unrestricted battery settings and
  a wake lock improve continuity but cannot guarantee 24/7 uptime.
- The dock runs only while the phone is on, charged, and Termux is permitted
  to run.
- The web console is loopback-only. This version does not enable remote access,
  public URLs, or automatic network exposure.
- No backup is independent until the external SSD mount and integrity checks
  succeed.
- Git remotes are useful for recovery, but the local clone plus external SSD
  backup reduce forge dependence.
- Do not enable automatic git pull on the running phone: updates should be
  reviewed and backed up before replacing the runtime.

This is the first affordable cradle, not a data center. It keeps the project
usable without paying a hosting provider and makes failure visible rather than
quietly pretending to be online.
