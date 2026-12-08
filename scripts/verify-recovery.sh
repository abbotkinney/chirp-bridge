#!/usr/bin/env bash
set -euo pipefail

fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
command -v git >/dev/null 2>&1 || fail "git is not installed"
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || fail "run this inside a Chirp Bridge Git checkout"

root="$(git rev-parse --show-toplevel)"
cd "$root"

printf 'Repository: %s\n' "$root"
printf 'Current branch: %s\n' "$(git branch --show-current)"
printf 'HEAD: %s\n' "$(git rev-parse HEAD)"
printf '\nRemotes:\n'
git remote -v || true

printf '\nRecent commits:\n'
git log -5 --oneline || fail "could not read commit history"

printf '\nWorking tree:\n'
if [[ -z "$(git status --porcelain)" ]]; then
  printf 'clean\n'
else
  git status --short
  printf 'NOTE: uncommitted changes exist; they are not part of the committed recovery copy.\n'
fi

printf '\nGit object integrity:\n'
git fsck --full
printf '\nPASS: Git metadata and reachable objects passed git fsck.\n'
printf 'Note: this checks the local clone only; it does not prove the remote mirror is current.\n'
