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
report() { # <label> <grep-args...>
  local label="$1"; shift
  local hits
  if hits=$(git grep -n -I -E "$@" -- . ':!tools/check-public-safe.sh' 2>/dev/null); then
    printf '\n[FAIL] %s\n%s\n' "$label" "$hits"
    fail=1
  fi
}

# Player identifiers: the game's FLS handles render as Name#12345.
report 'player identifier (Name#NNNN)' '[A-Za-z][A-Za-z0-9_]{2,}#[0-9]{4,}'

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
