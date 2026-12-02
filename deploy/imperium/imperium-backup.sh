#!/bin/sh
# Nightly copy of the two small state files of the Imperium portal: the link table and the revoked list (with its tombstones).
# The datasets are NOT backed up: they are rebuilt on the operator's machine, and keeping them here would keep a deleted
# player's data past the stated window. Copies expire so that none is older than KEEP_DAYS (the operator's answer: 30 days) when
# the NEXT run has happened: the pruning comes first and does not depend on the copy succeeding.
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

# 1. prune first, whatever happens next. A copy older than KEEP_DAYS-2 days goes: the run is nightly with up to ten minutes of
#    drift, so the oldest copy that can survive a run is then at most about KEEP_DAYS-1 days old at the next one.
find "$DST" -mindepth 1 -maxdepth 1 -type d -name '20*' -mmin "+$(( (KEEP_DAYS - 2) * 1440 ))" -exec rm -rf {} +
# a run that was killed half way leaves its working folder behind: it holds a copy of the link table too
find "$DST" -mindepth 1 -maxdepth 1 -type d -name '.tmp.*' -mmin +1440 -exec rm -rf {} +

# 2. the new copy
tmp=$(mktemp -d "$DST/.tmp.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
trap 'exit 1' HUP INT TERM  # a signal ends the script (the EXIT trap then cleans up), it does not carry on
# the files may sit directly in $SRC (the first layout) or in $SRC/state and $SRC/links (the layout with a collector); an explicit
# IMPERIUM_STATE_FILE / IMPERIUM_LINKS_FILE wins. Whichever is used, it is copied under the fixed names the checker expects.
STATE_FILE="${IMPERIUM_STATE_FILE:-}"
LINKS_FILE="${IMPERIUM_LINKS_FILE:-}"
[ -n "$STATE_FILE" ] || { if [ -f "$SRC/state/hosted-revoked.json" ]; then STATE_FILE="$SRC/state/hosted-revoked.json"; else STATE_FILE="$SRC/hosted-revoked.json"; fi; }
[ -n "$LINKS_FILE" ] || { if [ -f "$SRC/links/hosted-links.json" ]; then LINKS_FILE="$SRC/links/hosted-links.json"; else LINKS_FILE="$SRC/hosted-links.json"; fi; }
cp -p "$STATE_FILE" "$tmp/hosted-revoked.json"
cp -p "$LINKS_FILE" "$tmp/hosted-links.json"
# never keep a copy the server itself would refuse: a bad copy is worse than none
"$PYTHON" -I -B "$APP/tools/check_state_backup.py" "$tmp"
(cd "$tmp" && sha256sum hosted-revoked.json hosted-links.json > SHA256SUMS)
stamp=$(date -u +%Y%m%dT%H%M%SZ)
mv "$tmp" "$DST/$stamp"
trap - EXIT HUP INT TERM
echo "imperium-backup: kept $stamp"
