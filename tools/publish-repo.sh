#!/usr/bin/env bash
# Upload Syluxium Industries' apt repository (the master copy, APT_REPO) to
# os.syluxium.com/apt. In an order that keeps it usable while it uploads:
# new packages and the key files first, then the signed indexes, then the
# packages no index lists any more are removed.
#   tools/publish-repo.sh <repo dir> [--dry-run]
# Needs apt-publish.conf (git-ignored; see apt-publish.conf.example).
set -euo pipefail
cd "$(dirname "$0")/.."
repo=${1:?usage: publish-repo.sh <repo dir> [--dry-run]}
[[ -f apt-publish.conf ]] || { echo "apt-publish.conf missing: copy apt-publish.conf.example" >&2; exit 1; }
source apt-publish.conf
case "${REMOTE_DIR:-}" in */apt) ;; *) echo "REMOTE_DIR must end in /apt" >&2; exit 1 ;; esac
[[ -f "$repo/dists/stable/InRelease" ]] || { echo "$repo: not a signed repository (make repo)" >&2; exit 1; }
SSH=(ssh -i "${SSH_KEY/#\~/$HOME}" -o IdentitiesOnly=yes)
DRY=(); [[ "${2:-}" == "--dry-run" ]] && DRY=(--dry-run)
dest="$SFTP_USER@$SFTP_HOST:$REMOTE_DIR"
"${SSH[@]}" "$SFTP_USER@$SFTP_HOST" "mkdir -p '$REMOTE_DIR'"
rsync -rlz --checksum -e "${SSH[*]}" "${DRY[@]}" --exclude=/dists/ "$repo/" "$dest/"
rsync -rlz --checksum --delete -e "${SSH[*]}" "${DRY[@]}" "$repo/dists/" "$dest/dists/"
rsync -rlz --checksum --delete -e "${SSH[*]}" "${DRY[@]}" "$repo/" "$dest/"
echo "Published${DRY:+ (dry run, nothing uploaded)}: https://os.syluxium.com/apt"
