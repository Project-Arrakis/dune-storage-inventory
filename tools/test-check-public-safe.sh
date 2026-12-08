#!/usr/bin/env bash
# Prove that check-public-safe.sh rejects each kind of private value and accepts
# look-alikes.
#
# Samples are assembled from their parts at run time, so this file holds none
# and the check does not trip over its own test.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

mkdir "$tmp/tools"
cp "$here/check-public-safe.sh" "$tmp/tools/"
git -C "$tmp" init --quiet

join() { # <separator> <part>...
  local sep="$1" out="${2-}" part
  shift "$(($# > 1 ? 2 : 1))"
  for part in "$@"; do out="$out$sep$part"; done
  printf '%s\n' "$out"
}
ip() { join . "$@"; }
v6() { join : "$@"; }
uuid() { join - "$@"; }
key() { join _ dak "$@"; }
sid() { join '' 7656119 "$@"; }  # a Steam-shaped id: 7656119 and ten more digits
handle() { join "#" "$@"; }      # a player handle: a name, a hash sign, digits
mail() { join @ "$@"; }
test_prefix='76561190'           # the one made-up id prefix the check lets through (the same as in the check)

fail=0
kind='' # the report a "caught" sample must raise
expect() { # <caught|clean> <label> <line>
  local want="$1" label="$2" line="$3" got=clean out status=0
  printf '%s\n' "$line" > "$tmp/sample.txt"
  git -C "$tmp" -c core.autocrlf=false add sample.txt
  out="$(bash "$tmp/tools/check-public-safe.sh" 2>&1)" || status=$?
  if [ "$status" -ne 0 ]; then
    case "$out" in
      *"[FAIL] $kind"*) got=caught ;;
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

kind='private IPv4 address'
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

kind='shared IPv4 address (100.64/10)'
expect caught '100.64/10 lower bound'     "host $(ip 100 64 0 1) is up"
expect caught '100.64/10 upper bound'     "host $(ip 100 127 255 254) is up"
expect caught '100.64/10 in a URL'        "http://$(ip 100 101 12 7):8088/x"
expect caught '100.64/10 ending a sentence' "connect to $(ip 100 99 1 2)."
expect clean  'public, below 100.64'      "host $(ip 100 63 255 255)"
expect clean  'public, above 100.127'     "host $(ip 100 128 0 1)"
expect clean  'five-part version at 100'  "version $(ip 100 64 1 2 3)"

kind='private IPv6 address'
expect caught 'unique-local, short form'  "host $(v6 fd00 '' 1) is up"
expect caught 'unique-local in a URL'     "https://[$(v6 fd7a 115c a1e0 '' 5)]:8443"
expect caught 'unique-local, fc, capitals' "$(v6 FC12 3456 789A 1 2 3 4 5)"
expect clean  'public IPv6'               "host $(v6 2001 db8 '' 1)"
expect clean  'public IPv6 with an fd group' "host $(v6 2001 db8 fd00 '' 1)"
expect clean  'link-local IPv6'           "host $(v6 fe80 '' 1)"
expect clean  'hardware address'          "mac $(v6 fc 34 97 12 ab cd)"

kind='tailnet host name'
expect caught 'tailnet name in a URL'     "https://$(ip box tail1234 ts net):8443"
expect caught 'tailnet name ending a sentence' "open $(ip box tail1234 ts net)."
expect caught 'tailnet name in capitals'  "$(ip BOX TAIL1234 TS NET)"
expect clean  'longer last part'          "see $(ip example ts network)"
expect clean  'part of a longer domain'   "see $(ip example ts net example com)"
expect clean  'the wildcard in prose'     "names under *.$(ip ts net)"

kind='console API key'
secret='AbCd-efGh''_ijKlmnOpQrstUvwxYz0123456789ABCde' # made up; split for the secret scan
expect caught 'console key'               "export KEY=$(key 1a2b3c4d "$secret")"
expect caught 'console key in a header'   "Authorization: Bearer $(key 00ff00ff "$secret")"
expect clean  'key placeholder'           "$(key '<id>' '<secret>')"
expect clean  'made-up test key'          "$(key test made-up-key)"

kind='portal server id (UUID)'
expect caught 'server id'                 "--server-id $(uuid 1a2b3c4d 1111 2222 3333 abcdefabcdef)"
expect caught 'server id in capitals'     "$(uuid 1A2B3C4D 1111 2222 3333 ABCDEFABCDEF)"
expect clean  'server id placeholder'     "--server-id <uuid>"
expect clean  'commit id'                 "uses: x/y@3d3c42e5aac5ba805825da76410c181273ba90b1"

kind='player identifier (Name#NNNN)'
expect caught 'handle in a sentence'      "player $(handle Someone 12345) joined"
expect caught 'handle alone on a line'    "$(handle Ab_c9 0001)"
expect caught 'handle with a long number' "$(handle Someone 123456789)"
expect clean  'too few digits'            "player $(handle Someone 123)"
expect clean  'name too short'            "player $(handle ab 12345)"
expect clean  'no name before the sign'   "colour #123456 and issue #4711"
expect clean  'placeholder'               "player <fls-id>"

kind='email address'
expect caught 'plain address'             "write to $(mail someone example.com)"
expect caught 'address with plus and dots' "$(mail first.last+tag mail.example.org)"
expect caught 'address ending a sentence' "mail $(mail someone example.com)."
expect clean  'no dot after the host'     "ssh $(mail user localhost)"
expect clean  'scoped package name'       "npm i $(mail '' scope/pkg)"
expect clean  'pinned commit'             "uses: x/y$(mail '' 3d3c42e5aac5ba805825da76410c181273ba90b1)"
expect clean  'placeholder'               "mail <address>"

# Steam ids: seven fixed digits and ten more, not inside a longer run of digits. Only the made-up test prefix passes.
kind='Steam id (17 digits, 7656119...)'
expect caught 'id in a sentence'          "player $(sid 8000000001) joined"
expect caught 'id alone on a line'        "$(sid 8000000001)"
expect caught 'id, other digits'          "$(sid 1234567890)"
expect caught 'id at the top of the range' "$(sid 9999999999)"
expect caught 'id in a URL'               "https://example.test/openid/id/$(sid 8000000001)/x"
expect caught 'id in quotes'              "{\"s\":\"$(sid 8000000001)\"}"
expect caught 'id ending a sentence'      "see $(sid 8000000001)."
expect caught 'id after a letter'         "id$(sid 8000000001)"
expect caught 'real id next to a made-up one' "$(sid 0000000001) and $(sid 8000000001)"
expect clean  'the made-up test prefix'   "player $(sid 0000000001)"
expect clean  'made-up id in a sentence'  "see $(sid 0123456789)."
expect clean  'made-up id in a URL'       "https://example.test/openid/id/$(sid 0000000999)"
expect clean  'sixteen digits'            "$(sid 800000000)"
expect clean  'eighteen digits'           "$(sid 80000000012)"
expect clean  'digit before the id'       "1$(sid 8000000001)"
expect clean  'other first seven digits'  "7656118$(join '' 8000000001)"
expect clean  'the prefix alone'          "ids start with 7656119"

# The made-up prefix in the check and the one used above are the same text.
if grep -q "^steam_test_prefix='$test_prefix'\$" "$tmp/tools/check-public-safe.sh"; then
  printf 'ok    prefix the allow-list holds the one made-up test prefix\n'
else
  printf 'FAIL  the allow-list in the check is not the made-up test prefix\n'
  fail=1
fi

# A search that cannot run is an error, never "clean": outside a repository git grep fails, and the check must say so.
norepo="$(mktemp -d)"
mkdir "$norepo/tools"
cp "$here/check-public-safe.sh" "$norepo/tools/"
status=0
out="$(GIT_CEILING_DIRECTORIES="$norepo/.." bash "$norepo/tools/check-public-safe.sh" 2>&1)" || status=$?
rm -rf "$norepo"
if [ "$status" -ne 0 ] && [[ "$out" == *"the search failed"* ]] && [[ "$out" != *"check-public-safe: clean"* ]]; then
  printf 'ok    error  a failed search is an error, not "clean"\n'
else
  printf 'FAIL  a failed search was not reported as an error (exit %s)\n' "$status"
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  echo "test-check-public-safe: FAILED"
  exit 1
fi
echo "test-check-public-safe: passed"
