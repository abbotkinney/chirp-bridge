# Chirp Bridge Recovery v1

This guide makes the GitLab mirror useful if GitHub is unavailable. It is deliberately conservative: GitHub remains the normal source of truth until a recovery is deliberately promoted.

## Current recovery topology

- Primary: `https://github.com/abbotkinney/chirp-bridge`
- Mirror: `https://gitlab.com/phonecian-group/chirp-bridge`
- Direction: GitHub `main` → GitLab `main` only.
- The mirror workflow does not copy GitHub Actions secrets, GitLab variables, database contents, Oscar's local SQLite ledger, or runtime state.

A green mirror workflow is not enough by itself: verify that GitLab's `main` branch contains the expected commit and files.

## If GitHub becomes unavailable

### Phone-only source access

1. Open the GitLab project in a browser: https://gitlab.com/phonecian-group/chirp-bridge
2. Confirm the project is still **Private** and sign in with an account authorized for it.
3. Open **Code** or **Repository** and choose **Download source code** / **Download source code archive** (the wording may vary).
4. Save the archive to a safe location and extract it with the phone's file manager.
5. This archive gives you the source files, but not the complete Git commit history. Keep the GitLab project itself intact for history.

### Restore a full Git working copy

On a trusted computer or hosted development environment with Git installed:

```bash
git clone https://gitlab.com/phonecian-group/chirp-bridge.git
cd chirp-bridge
git remote -v
git log -5 --oneline
```

The clone should show GitLab as `origin`. Do not add credentials to the URL or paste access tokens into chat, source files, terminal transcripts, or screenshots.

If GitHub returns, add it as a separate remote only if needed:

```bash
git remote add github https://github.com/abbotkinney/chirp-bridge.git
git remote -v
```

Do not push from GitLab to GitHub automatically. Compare histories and decide deliberately which repository is authoritative before any write-back.

## Recovery checklist

- [ ] GitLab project is Private and the recovery account can sign in.
- [ ] GitLab `main` contains `README.md`, `oscar.py`, `scripts/`, and the expected latest commit.
- [ ] A source archive has been downloaded to a separate storage location.
- [ ] A full Git clone has been tested in a trusted environment when one is available.
- [ ] Runtime state and secrets are backed up separately, using encrypted storage.
- [ ] No access token or private key is stored in the repository.

## Important limits

This is source-code recovery, not full service failover. It does not yet provide an always-on independent runner, automatic GitLab-side deployment, a replicated Oscar SQLite database, or recovery of secrets. The mirror is hosted by GitLab and therefore is not a substitute for an offline backup. Keep at least one encrypted copy outside both GitHub and GitLab.

## Next engineering steps

1. Add a scheduled GitLab-side integrity check of the mirrored `main` branch.
2. Produce a reproducible, versioned source bundle and checksum.
3. Design encrypted backup/restore for Oscar's SQLite ledger separately from source code.
4. Test restoration from GitLab without using GitHub.
