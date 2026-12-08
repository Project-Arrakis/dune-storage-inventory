#!/bin/sh
# Nightly copy of the two small state files of the Imperium portal: the link table and the revoked list (with its tombstones).
# The datasets are NOT backed up: they are rebuilt on the operator's machine, and keeping them here would keep a deleted
# player's data past the stated window. Copies expire so that none is older than KEEP_DAYS (the operator's answer: 30 days) when
# the NEXT run has happened: the pruning comes first and does not depend on the copy succeeding.
# Run as root (systemd timer) with ONE capability, CAP_DAC_READ_SEARCH (imperium-backup.service): it reads files that belong to the portal's and
# the collector's users and that root, with no other capability, could not read. Needs python3 and the read-only checkout of this repository
# (root-owned and not writable by any service user: docs/HOSTED-PORTAL-DEPLOYMENT.md, section 7a). GNU cp (coreutils) is assumed.
# The two state folders are writable by service users (group imperium-data), so every name in them is untrusted input: only a plain file is
# copied, never a link and never a pipe or a device, and the copy keeps no owner and no mode (a root-only folder holds root-owned files).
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
# copy_plain SOURCE NAME: SOURCE must be a plain file ([ -f ] follows a link, so a link is refused by name first; a pipe or a device is not
# a plain file). cp -P never follows a link, so a name swapped for a link after the test is copied AS a link and refused by the second test;
# a name swapped for a pipe after the test would make cp wait: the unit's TimeoutStartSec= ends that. No ownership is copied (cp -p would
# need CAP_CHOWN), only the times; the mode is the one umask 077 gives (a root-only copy).
copy_plain() {
  if [ ! -f "$1" ] || [ -L "$1" ]; then echo "imperium-backup: $2 is not a plain file, or cannot be reached: nothing kept" >&2; exit 1; fi
  cp -P --preserve=timestamps -- "$1" "$tmp/$2"
  if [ ! -f "$tmp/$2" ] || [ -L "$tmp/$2" ]; then echo "imperium-backup: the copy of $2 is not a plain file: nothing kept" >&2; exit 1; fi
}
copy_plain "$STATE_FILE" hosted-revoked.json
copy_plain "$LINKS_FILE" hosted-links.json
# never keep a copy the server itself would refuse: a bad copy is worse than none
"$PYTHON" -I -B "$APP/tools/check_state_backup.py" "$tmp"
(cd "$tmp" && sha256sum hosted-revoked.json hosted-links.json > SHA256SUMS)
stamp=$(date -u +%Y%m%dT%H%M%SZ)
mv "$tmp" "$DST/$stamp"
trap - EXIT HUP INT TERM
echo "imperium-backup: kept $stamp"
