#!/usr/bin/env bash
# Push only the approved main branch to optional, explicitly configured forge mirrors.
# Missing credentials are a safe skip. No mirror can write back to the source.
set -euo pipefail

push_one() {
  local label="$1" url="$2" username="$3" token="$4" host credential_file
  if [[ -z "$url" || -z "$username" || -z "$token" ]]; then
    echo "SKIP $label: mirror URL/username/token not configured"
    return 0
  fi
  [[ "$url" == https://* ]] || { echo "REFUSE $label: HTTPS URL required"; return 1; }
  host="$(python3 -c 'import sys,urllib.parse; u=urllib.parse.urlparse(sys.argv[1]); print((u.hostname or "").lower())' "$url")"
  case "$label:$host" in
    gitlab:gitlab.com|codeberg:codeberg.org) ;;
    *) echo "REFUSE $label: host is not on the allowlist"; return 1 ;;
  esac
  [[ "$url" != *"@"* ]] || { echo "REFUSE $label: do not embed credentials in mirror URL"; return 1; }
  credential_file="$(mktemp)"
  chmod 600 "$credential_file"
  trap 'rm -f "$credential_file"' RETURN
  printf 'https://%s:%s@%s\n' "$username" "$token" "$host" > "$credential_file"
  echo "PUSH $label: approved main branch only"
  git -c credential.helper="store --file=$credential_file" \
      push "$url" "HEAD:refs/heads/main"
  rm -f "$credential_file"
  trap - RETURN
}

push_one gitlab "${GITLAB_MIRROR_URL:-}" "${GITLAB_MIRROR_USERNAME:-}" "${GITLAB_MIRROR_TOKEN:-}"
push_one codeberg "${CODEBERG_MIRROR_URL:-}" "${CODEBERG_MIRROR_USERNAME:-}" "${CODEBERG_MIRROR_TOKEN:-}"
