#!/usr/bin/env bash
# Fail if tracked files contain material that should not be public.
#
# This repository may be public. Inventory data comes from a live player account, so
# it is easy to paste in an operator identifier or an internal address without
# noticing. Run this before publishing anything and in CI.
#
# Patterns are deliberately GENERIC -- writing the literal values here would put
# the very strings we are trying to remove back into a public file.
set -euo pipefail

cd "$(dirname "$0")/.."

fail=0
# git grep exits 0 on a match, 1 on none and 2 or more on an error (a bad pattern, no repository, an unreadable index).
# Only 1 means "clean"; an error stops the check, because a search that did not run found nothing and proves nothing.
search_failed() { # <label> <status>
  printf '\n[ERROR] %s: the search failed (git grep exit %s); the check cannot say the files are clean\n' "$1" "$2" >&2
  exit 2
}
report() { # <label> <grep-args...>
  local label="$1"; shift
  local hits status=0
  hits=$(git grep -n -I -E "$@" -- . ':!tools/check-public-safe.sh') || status=$?
  case "$status" in
    0) printf '\n[FAIL] %s\n%s\n' "$label" "$hits"; fail=1 ;;
    1) ;;
    *) search_failed "$label" "$status" ;;
  esac
}

# Player identifiers: the game's FLS handles render as Name#12345.
report 'player identifier (Name#NNNN)' '[A-Za-z][A-Za-z0-9_]{2,}#[0-9]{4,}'

# Steam ids: 17 digits, 7656119 and ten more, not part of a longer run of digits. The one id prefix the tests may use is
# made up and listed here; nothing else of this shape may be tracked. A hit is reported by place only, so that a real id
# is never copied into a build log.
steam_test_prefix='76561190'
steam_label='Steam id (17 digits, 7656119...)'
steam_status=0
steam_hits=$(git grep -n -I -o -E '(^|[^0-9])7656119[0-9]{10}([^0-9]|$)' -- . ':!tools/check-public-safe.sh') || steam_status=$?
case "$steam_status" in
  0)
    # one line per match: <path>:<line>:<the match, with at most one boundary character on each side>
    steam_hits=$(printf '%s\n' "$steam_hits" | { grep -v -E ":[^0-9]?${steam_test_prefix}[0-9]{9}[^0-9]?\$" || true; } | cut -d: -f1,2 | sort -u)
    if [ -n "$steam_hits" ]; then
      printf '\n[FAIL] %s (place only; the value is not shown)\n%s\n' "$steam_label" "$steam_hits"
      fail=1
    fi
    ;;
  1) ;;
  *) search_failed "$steam_label" "$steam_status" ;;
esac

# RFC1918 addresses: internal topology. Each prefix is spelled out to two octets
# so that the shared tail always completes exactly four. The end boundary lets a
# sentence-ending period through but rejects a fifth numeric part.
end='([^0-9.]|\.([^0-9]|$)|$)'
report 'private IPv4 address' '(^|[^0-9.])(192\.168|10\.[0-9]{1,3})(\.[0-9]{1,3}){2}'"$end"
report 'private IPv4 address (172.16/12)' '(^|[^0-9.])172\.(1[6-9]|2[0-9]|3[01])(\.[0-9]{1,3}){2}'"$end"

# Shared address space, 100.64/10: carrier-grade NAT, and Tailscale's addresses.
report 'shared IPv4 address (100.64/10)' '(^|[^0-9.])100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])(\.[0-9]{1,3}){2}'"$end"

# IPv6 unique-local addresses: a first group of four hex digits starting fc or fd,
# then at least one more colon.
report 'private IPv6 address' '(^|[^0-9A-Za-z:])[fF][cCdD][0-9a-fA-F]{2}:[0-9a-fA-F]{0,4}:'

# Tailscale host names.
report 'tailnet host name' '[A-Za-z0-9-]\.[Tt][Ss]\.[Nn][Ee][Tt]($|[^A-Za-z0-9.-]|\.($|[^A-Za-z0-9]))'

# Console API keys: dak_, eight hex digits, _, then the secret.
report 'console API key' 'dak_[0-9a-f]{8}_[A-Za-z0-9_-]{20,}'

# Player Portal server ids are UUIDs; any UUID is refused.
report 'portal server id (UUID)' '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'

# Email addresses.
report 'email address' '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'

if [ "$fail" -ne 0 ]; then
  cat <<'MSG'

Replace the values above with placeholders such as <fls-id>, <character>,
<server-id>, <api-key>, <dev-vm-ip> or <scan-host>. Keep host ALIASES (they carry no address and the
operational docs need them); redact what identifies a person or a network.

Note: redaction limits future exposure only. Anything already pushed remains in
git history.
MSG
  exit 1
fi
echo "check-public-safe: clean"
