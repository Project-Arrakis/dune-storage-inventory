#!/bin/sh
# Nightly copy of the two small state files of the Imperium portal: the link table and the revoked list (with its tombstones).
# The datasets are NOT backed up: they are rebuilt on the operator's machine, and keeping them here would keep a deleted
# player's data past the stated window. Copies older than KEEP_DAYS are removed (the operator's answer: 30 days).
# Run as root (systemd timer). Needs python3 and the read-only checkout of this repository.
set -eu
umask 077
SRC="${IMPERIUM_STATE_DIR:-/var/lib/imperium}"
DST="${IMPERIUM_BACKUP_DIR:-/var/backups/imperium}"
APP="${IMPERIUM_APP_DIR:-/opt/imperium/app}"
KEEP_DAYS="${IMPERIUM_KEEP_DAYS:-30}"
PYTHON="${IMPERIUM_PYTHON:-/usr/bin/python3}"

mkdir -p "$DST"
chmod 700 "$DST"
tmp=$(mktemp -d "$DST/.tmp.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cp -p "$SRC/hosted-revoked.json" "$SRC/hosted-links.json" "$tmp/"
# never keep a copy the server itself would refuse: a bad copy is worse than none
"$PYTHON" -I -B "$APP/tools/check_state_backup.py" "$tmp"
(cd "$tmp" && sha256sum hosted-revoked.json hosted-links.json > SHA256SUMS)
stamp=$(date -u +%Y%m%dT%H%M%SZ)
mv "$tmp" "$DST/$stamp"
trap - EXIT
find "$DST" -mindepth 1 -maxdepth 1 -type d -name '20*' -mtime "+$KEEP_DAYS" -exec rm -rf {} +
echo "imperium-backup: kept $stamp"
