#!/usr/bin/env bash
# Prove that check-public-safe.sh rejects each RFC1918 range and accepts
# look-alikes.
#
# Addresses are assembled from their octets at run time, so this file holds none
# and the check does not trip over its own test.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

mkdir "$tmp/tools"
cp "$here/check-public-safe.sh" "$tmp/tools/"
git -C "$tmp" init --quiet

ip() { printf '%s\n' "$@" | paste -s -d . -; }

fail=0
expect() { # <caught|clean> <label> <line>
  local want="$1" label="$2" line="$3" got=clean out status=0
  printf '%s\n' "$line" > "$tmp/sample.txt"
  git -C "$tmp" -c core.autocrlf=false add sample.txt
  out="$(bash "$tmp/tools/check-public-safe.sh" 2>&1)" || status=$?
  if [ "$status" -ne 0 ]; then
    case "$out" in
      *'[FAIL] private IPv4'*) got=caught ;;
      *) got="error (exit $status)" ;;
    esac
  fi
  if [ "$got" = "$want" ]; then
    printf 'ok    %-6s %s\n' "$want" "$label"
  else
    printf 'FAIL  %s: wanted %s, got %s\n' "$label" "$want" "$got"
    fail=1
  fi
}

expect caught '10/8 in a sentence'        "host $(ip 10 1 2 3) is up"
expect caught '10/8 alone on a line'      "$(ip 10 0 0 1)"
expect caught '10/8 upper bound'          "gw=$(ip 10 255 255 255)"
expect caught '10/8 ending a sentence'    "connect to $(ip 10 1 2 3)."
expect caught '10/8 with a prefix length' "route $(ip 10 0 0 0)/8"
expect caught '10/8 in a URL'             "http://$(ip 10 1 2 3):8080/x"
expect caught '192.168/16'                "host $(ip 192 168 1 5) is up"
expect caught '192.168/16 ending a sentence' "connect to $(ip 192 168 1 5)."
expect caught '172.16/12 lower bound'     "host $(ip 172 16 0 1) is up"
expect caught '172.16/12 upper bound'     "host $(ip 172 31 255 254) is up"
expect caught '172.16/12 ending a sentence' "connect to $(ip 172 20 4 9)."

expect clean  'public, first octet 11'    "host $(ip 11 1 2 3)"
expect clean  'public, first octet 110'   "host $(ip 110 1 2 3)"
expect clean  'public, below 172.16'      "host $(ip 172 15 0 1)"
expect clean  'public, above 172.31'      "host $(ip 172 32 0 1)"
expect clean  'public, next to 192.168'   "host $(ip 192 169 0 1)"
expect clean  'three-part version'        "version $(ip 10 1 2)"
expect clean  'five-part version'         "version $(ip 10 1 2 3 4)"
expect clean  'Windows build number'      "build $(ip 10 0 19041 1)"

if [ "$fail" -ne 0 ]; then
  echo "test-check-public-safe: FAILED"
  exit 1
fi
echo "test-check-public-safe: passed"
