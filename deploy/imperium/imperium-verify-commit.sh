#!/bin/sh
# Check that the checkout the portal runs from is exactly the commit the operator meant to deploy (deployment page, section 7a).
# usage: imperium-verify-commit.sh <full 40-digit commit id> [checkout folder]
# The folder defaults to IMPERIUM_APP_DIR, then /opt/imperium/app. It changes nothing: it reads the checkout's HEAD and its state.
# Exit 0 and one line "imperium-verify-commit: ok <id>" when HEAD is exactly that commit and no tracked file differs from it and no
# file is untracked; exit 1 with one line saying which of these is wrong; exit 2 for a bad argument. Whether the commit PASSED the
# repository's checks is not something the host can see: the operator reads that from the commit's check runs before deploying
# (the deployment page says how), and takes the id from there.
set -eu
want="${1:-}"
dir="${2:-${IMPERIUM_APP_DIR:-/opt/imperium/app}}"
case "$want" in
  *[!0-9a-f]*|"") echo "imperium-verify-commit: the first argument must be a full commit id (40 lower-case hex digits)" >&2; exit 2 ;;
esac
[ "${#want}" -eq 40 ] || { echo "imperium-verify-commit: the first argument must be a full commit id (40 lower-case hex digits)" >&2; exit 2; }
[ -d "$dir" ] || { echo "imperium-verify-commit: no such folder" >&2; exit 2; }
# the checkout belongs to another user than the one running this: tell git it is the one folder meant (no global setting is changed)
git_in() { git -c "safe.directory=$dir" -C "$dir" "$@"; }
have=$(git_in rev-parse --verify HEAD 2>/dev/null) || { echo "imperium-verify-commit: the folder is not a git checkout" >&2; exit 1; }
if [ "$have" != "$want" ]; then
  echo "imperium-verify-commit: the checkout is at $have, not at $want" >&2
  exit 1
fi
if [ -n "$(git_in status --porcelain --untracked-files=all 2>/dev/null)" ]; then
  echo "imperium-verify-commit: the checkout has changed or untracked files: it is not exactly $want" >&2
  exit 1
fi
echo "imperium-verify-commit: ok $want"
