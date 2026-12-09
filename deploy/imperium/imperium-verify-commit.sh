#!/bin/sh
# Check that the checkout the portal runs from is exactly the release the operator meant to deploy (deployment page, section 7a;
# Requirement 34 (the organization's release requirement): production deploys a final tag, a test target a candidate tag or a commit id).
# usage: imperium-verify-commit.sh [--target prod|test] <tag | full 40-digit commit id> [checkout folder]
#   --target prod (the default)  accepts only a FINAL tag vX.Y.Z; a bare commit id and a candidate tag are refused.
#   --target test                accepts a final or candidate tag (vX.Y.Z-beta.N, vX.Y.Z-rc.N), or a commit id.
# A tag is resolved in the checkout (fetch first: `git fetch origin --tags`). It must be an ANNOTATED tag, its commit must be on
# origin/main, and the checkout's HEAD must be exactly that commit with no changed and no untracked file. The script prints the tag,
# the full commit id, whether it is on origin/main and the stage, then one line "imperium-verify-commit: ok <tag> <commit>".
# The script does not know the rollback target (the previous tag): the operator writes it down at every update, and a first tagged
# deploy has none (a bare commit id from before the scheme is the rollback then; the deployment page says so).
# The folder defaults to IMPERIUM_APP_DIR, then /opt/imperium/app. It changes nothing: it reads the checkout's refs, HEAD and state.
# Exit 0 when all of it holds; exit 1 with one line saying which part is wrong; exit 2 for a bad argument or a refused kind of id.
# Whether the commit PASSED the repository's checks is not something the host can see: the operator reads that from the commit's
# check runs before deploying (the deployment page says how). A tag's name can be wrong only by a mistake: tags are protected on
# GitHub, and this check still resolves the name on the host's own copy.
set -eu
target=prod
while [ "$#" -gt 0 ]; do
  case "$1" in
    --target) [ "$#" -ge 2 ] || { echo "imperium-verify-commit: --target needs prod or test" >&2; exit 2; }; target=$2; shift 2 ;;
    --) shift; break ;;
    -*) echo "imperium-verify-commit: unknown option $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
case "$target" in prod|test) ;; *) echo "imperium-verify-commit: --target must be prod or test" >&2; exit 2 ;; esac
want="${1:-}"
dir="${2:-${IMPERIUM_APP_DIR:-/opt/imperium/app}}"
# grep matches line by line: an argument with a second line must not pass on its first
case "$want" in
  *'
'*) echo "imperium-verify-commit: the first argument must be one line" >&2; exit 2 ;;
esac
# the kind of the first argument: a final tag, a candidate tag, or a full commit id
kind=
if printf '%s' "$want" | grep -Eq '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'; then
  kind=final
elif printf '%s' "$want" | grep -Eq '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)-(beta|rc)\.[1-9][0-9]*$'; then
  kind=candidate
elif printf '%s' "$want" | grep -Eq '^[0-9a-f]{40}$'; then
  kind=commit
else
  echo "imperium-verify-commit: the first argument must be a release tag (vX.Y.Z or vX.Y.Z-beta.N / -rc.N; an alpha is never deployed) or a full commit id (40 lower-case hex digits)" >&2
  exit 2
fi
if [ "$target" = prod ] && [ "$kind" != final ]; then
  echo "imperium-verify-commit: production takes a final tag vX.Y.Z only (this is a $kind); use --target test for a candidate tag or a commit id" >&2
  exit 2
fi
[ -d "$dir" ] || { echo "imperium-verify-commit: no such folder" >&2; exit 2; }
# the checkout belongs to another user than the one running this: tell git it is the one folder meant (no global setting is changed)
git_in() { git -c "safe.directory=$dir" -C "$dir" "$@"; }
have=$(git_in rev-parse --verify HEAD 2>/dev/null) || { echo "imperium-verify-commit: the folder is not a git checkout" >&2; exit 1; }
if [ "$kind" = commit ]; then
  id=$want
  label=$want
  stage=none
  echo "tag      (none: a commit id, test target only)"
else
  label=$want
  stage=final
  [ "$kind" = final ] || stage=${want#*-}
  type=$(git_in cat-file -t "refs/tags/$want" 2>/dev/null) || { echo "imperium-verify-commit: the tag $want is not in this checkout (run: git fetch origin --tags)" >&2; exit 1; }
  [ "$type" = tag ] || { echo "imperium-verify-commit: $want is not an annotated tag; a release tag must be one" >&2; exit 1; }
  id=$(git_in rev-parse --verify "refs/tags/$want^{commit}" 2>/dev/null) || { echo "imperium-verify-commit: cannot resolve the tag $want" >&2; exit 1; }
  # resolved a second time: a tag that resolves differently a moment later is refused (Requirement 34)
  again=$(git_in rev-parse --verify "refs/tags/$want^{commit}" 2>/dev/null) || again=
  [ "$again" = "$id" ] || { echo "imperium-verify-commit: the tag $want resolves differently a moment later; do not deploy" >&2; exit 1; }
  echo "tag      $want (annotated)"
fi
echo "commit   $id"
git_in rev-parse --verify --quiet refs/remotes/origin/main >/dev/null 2>&1 || { echo "imperium-verify-commit: origin/main is not in this checkout (run: git fetch origin)" >&2; exit 1; }
if git_in merge-base --is-ancestor "$id" refs/remotes/origin/main 2>/dev/null; then
  echo "on main  yes"
else
  echo "on main  no" >&2
  echo "imperium-verify-commit: $label ($id) is not on origin/main" >&2
  exit 1
fi
echo "stage    $stage"
if [ "$have" != "$id" ]; then
  echo "imperium-verify-commit: the checkout is at $have, not at $id ($label)" >&2
  exit 1
fi
if [ -n "$(git_in status --porcelain --untracked-files=all 2>/dev/null)" ]; then
  echo "imperium-verify-commit: the checkout has changed or untracked files: it is not exactly $label ($id)" >&2
  exit 1
fi
echo "imperium-verify-commit: ok $label $id"
