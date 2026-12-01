#!/usr/bin/env python3
"""Phase B of the hosted Player Portal: one hosted-style dataset per player the operator names. Nothing is hosted.

  python tools/build_hosted.py --players data/hosted-players.json     data/hosted/<random>.json and index.json
  python tools/build_hosted.py --players FILE --out DIR --root DIR    other folders

FILE is JSON: {"players": ["<server folder name>", ...]}, the names of the server folders (each is one
character on one server) that the operator decides to build by hand. At most 10 players (the pilot's size,
docs/HOSTED-PORTAL-DECISIONS.md). A name that is not a server folder is reported and skipped.

What is different from tools/build_portal.py (docs/HOSTED-PORTAL-THREAT-MODEL.md, section 9):
  * a stricter allow-list: of the guild only its name, the member COUNT and the viewer's own role are kept; no other
    member's name, role, level, status or last seen, and no list of who is online;
  * no `person` key (it links one character to others and stays an operator-side convenience);
  * a dataset is checked after it is cut, and one holding a key that must never appear is not written at all;
  * the files are named by random tokens, never by a character, a server or a player, and index.json (kept on this
    computer, in data/, which git ignores) is the only place that says whose a file is.

It reads only files already on this computer. It starts no server, calls neither Steam nor the console, and holds no key.
"""
import argparse, copy, datetime, json, os, re, secrets, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import build_portal, fetch_feed, servers  # noqa: E402

MAX_PLAYERS = 10  # the pilot's size: up to 10 linked players per server
INDEX = "index.json"
TOKEN_FILE = re.compile(r"[0-9a-f]{32}\.json")
# Keys that must never appear anywhere in a hosted dataset: other players, ids, permissions, height.
FORBIDDEN = {"members", "onlineMembers", "person", "z", "id", "steamId", "accountId", "playerId", "actor_id", "permissions",
             "shared_with", "lastSeenBy"}


def hosted_allow():
    """ALLOW with the guild cut down to its name, the member count and the viewer's own role."""
    allow = copy.deepcopy(build_portal.ALLOW)
    allow["guild"] = {"name": True, "role": True, "membershipCount": True}
    return allow


HOSTED_ALLOW = hosted_allow()


def forbidden_keys(value, path="", found=None):
    """The paths of forbidden keys anywhere in value. `person` is allowed only as null."""
    found = [] if found is None else found
    if isinstance(value, dict):
        for key, inner in value.items():
            here = "%s.%s" % (path, key) if path else key
            if key in FORBIDDEN and not (key == "person" and inner is None):
                found.append(here)
            forbidden_keys(inner, here, found)
    elif isinstance(value, list):
        for n, inner in enumerate(value):
            forbidden_keys(inner, "%s[%d]" % (path, n), found)
    return found


def count_members(feed):
    """The feed with the guild's member count filled in from its member list when it carried none, so cutting the list
    away does not lose the count. Returns a copy; the feed is not changed."""
    feed = copy.deepcopy(feed)
    player = feed["player"] if isinstance(feed.get("player"), dict) else feed
    guild = player.get("guild")
    if isinstance(guild, dict) and guild.get("membershipCount") is None and isinstance(guild.get("members"), list):
        guild["membershipCount"] = len(guild["members"])
    return feed


def hosted_dataset(feed, config, number, label, console=None):
    """One player's hosted dataset, or raise ValueError (also when the finished dataset holds a forbidden key)."""
    if not isinstance(feed, dict):
        raise ValueError("the feed is not a JSON object")
    data = build_portal.dataset(count_members(feed), config, number, label, console, allow=HOSTED_ALLOW)
    data["person"] = None
    bad = forbidden_keys(data)
    if bad:
        raise ValueError("a hosted dataset would hold a forbidden key (%s)" % ", ".join(bad))
    return data


def read_players(path):
    """The player names from the operator's file, in order, without repeats."""
    with open(path, encoding="utf-8-sig") as f:
        value = json.load(f)
    names = value.get("players") if isinstance(value, dict) else None
    if not isinstance(names, list) or not all(isinstance(n, str) and n.strip() for n in names):
        raise ValueError('the file must be {"players": ["<server folder name>", ...]}')
    out = []
    for n in names:
        if n.strip() not in out:
            out.append(n.strip())
    if len(out) > MAX_PLAYERS:
        raise ValueError("at most %d players (the pilot's size); the file names %d" % (MAX_PLAYERS, len(out)))
    return out


def old_tokens(out):
    """label -> token file from the last index.json, so a player keeps the same file name between runs."""
    try:
        with open(os.path.join(out, INDEX), encoding="utf-8") as f:
            rows = json.load(f).get("players", [])
        return {r["label"]: r["file"] for r in rows if isinstance(r, dict) and TOKEN_FILE.fullmatch(str(r.get("file", "")))}
    except (OSError, ValueError, AttributeError, KeyError):
        return {}


def build(root, out, wanted, now=None, problems=None):
    """Write one hosted dataset per wanted server folder and index.json. Returns the number written."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    problems = [] if problems is None else problems
    found, bad = servers.load(root)
    problems.extend(bad)
    by_name = {s["name"]: s for s in found}
    previous = old_tokens(out)
    os.makedirs(out, exist_ok=True)
    rows, keep = [], set()
    for number, name in enumerate(wanted, 1):
        server = by_name.get(name)
        if server is None:
            problems.append("%s: no such server folder, skipped" % name)
            continue
        try:
            feed = build_portal.server_feed(server, problems)
            if feed is None:
                continue
            data = hosted_dataset(feed, server["config"], number, "Server %d" % number,
                                  build_portal.console_numbers(server, problems))
        except (OSError, ValueError, RecursionError) as e:
            problems.append("%s: not written (%s: %s)" % (name, type(e).__name__, e))
            continue
        token = previous.get(name) or secrets.token_hex(16) + ".json"
        fetch_feed.write_atomic(os.path.join(out, token), json.dumps(data, indent=1, allow_nan=False).encode("utf-8"))
        keep.add(token)
        rows.append({"label": name, "file": token})
    index = {"schema": 1, "generated": now.isoformat(timespec="seconds"), "players": rows}
    fetch_feed.write_atomic(os.path.join(out, INDEX), json.dumps(index, indent=1).encode("utf-8"))
    for leftover in os.listdir(out):  # only files this tool names: a random token
        if TOKEN_FILE.fullmatch(leftover) and leftover not in keep:
            os.remove(os.path.join(out, leftover))
    return len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--players", required=True, help='JSON file: {"players": ["<server folder name>", ...]}')
    ap.add_argument("--root", default=os.path.join("data", "servers"))
    ap.add_argument("--out", default=os.path.join("data", "hosted"))
    a = ap.parse_args(argv)
    try:
        wanted = read_players(a.players)
    except (OSError, ValueError) as e:
        sys.exit("players file: %s" % e)
    problems = []
    count = build(a.root, a.out, wanted, problems=problems)
    for problem in problems:
        print("WARNING:", problem, file=sys.stderr)
    print("%d hosted dataset%s written to %s (nothing is hosted; index.json says whose each file is)" % (count, "" if count == 1 else "s", a.out))
    sys.exit(0 if count else 1)


if __name__ == "__main__":
    main()
