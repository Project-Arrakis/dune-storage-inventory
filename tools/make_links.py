#!/usr/bin/env python3
"""Build the hosted pilot's link table (Steam id -> dataset file) from the console, read-only, on the operator's own machine.

  python tools/make_links.py --players data/hosted-players.json     data/hosted-links.json
  python tools/make_links.py --players FILE --show-tail            also say how each Steam id ENDS (last four digits)
  python tools/make_links.py --players FILE --replace              overwrite a link table that already exists

FILE is the same players file tools/build_hosted.py reads: {"players": ["<server folder name>", ...]}, at most 10. Run
tools/build_hosted.py first: its data/hosted/index.json says which dataset file belongs to which server folder.

For each folder the tool takes the player id ("playerId" in the folder's server.json, the actor id), makes ONE GET on
/api/players/<actor id> (the player profile, a players:read route) and reads `platform_name` and `platform_id` from the answer.
It NEVER looks a player up by character name: the operator's rule is that a name alone is never a link (two players can share a
name), so a folder whose server.json has no "playerId" is skipped with a message that names the folder, and the console is not
contacted for it. (Issue 299: this tool used to fall back to a name search.)
Only the platform "Steam" with a 17-digit Steam id counts: a
missing, malformed or other-platform value skips that player, with a warning that names the folder and never the id. The
result is the table tools/hosted_pilot.py reads:

  {"links": [{"steam_id": "<17 digits>", "dataset": "<32 hex>.json", "status": "active", "note": "..."}]}

Several folders that resolve to the same Steam id (several characters or servers of one person) each make an ordinary active row:
the pilot serves them all to that player, in the order of the players file. Only a DATASET that two different Steam ids resolve
to is a dispute: every row for it is written with "status": "disputed" and a note saying so, and the pilot shows neither
claimant anything until the operator decides (nothing is merged silently).

A player who deleted their data is never linked again, by three checks: the dataset's file name on the revoked list; a row marked
"revoked" in index.json (build_hosted.py writes it; it matches the folder by label or fingerprint); and, when the revoked list
(the pilot's state file) also holds a pepper and tombstones, a Steam id whose hash sha256(pepper + ":" + id) is a tombstone. The
warning names the folder, never the id. A list without those keys (an older format) is read as before.

Safety, in this order:
  * GET only. The key comes from the folder's api.key (Windows-encrypted) or its keyEnv variable, as for every console tool;
    it is never printed. Nothing here posts, writes to the console or calls the addon bridge. The key stays on this computer.
  * A Steam id is personal data. It is never printed or logged: the output says how many rows were made and which FOLDERS
    were skipped and why. --show-tail prints the last four digits only, after "ends". Every message is also scrubbed of any
    run of 15 or more digits. The ids are written to ONE file, under data/ (git ignores it); the tool refuses a path outside
    data/ and refuses to overwrite a table you already have unless you say --replace (the old one is kept beside it).
  * At most 10 players, one profile read each, with a pause between players (--pause, default one second) and the usual wait
    when the console says 429.
"""
import argparse, hashlib, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import build_hosted, console_api, fetch_feed, servers  # noqa: E402

STEAM_ID = re.compile(r"7656119[0-9]{10}")  # the shape of a 17-digit Steam id (the same shape the hosted check refuses)
LONG_DIGITS = 15  # a player id this long is a Steam id (or nonsense), never a console number
LONG_NUMBER = re.compile(r"[0-9]{%d,}" % LONG_DIGITS)
HEX64 = re.compile(r"[0-9a-fA-F]{64}")
DEFAULT_OUT = os.path.join("data", "hosted-links.json")


def scrub(text):
    """The text without any long run of digits, so no message can carry an id even by accident."""
    return LONG_NUMBER.sub("<number>", str(text))


def read_index_rows(hosted):
    """The row objects of data/hosted/index.json, or raise ValueError."""
    path = os.path.join(hosted, build_hosted.INDEX)
    try:
        with open(path, encoding="utf-8-sig") as f:
            rows = json.load(f).get("players")
    except (OSError, ValueError, AttributeError, RecursionError):
        raise ValueError("%s cannot be read: run tools/build_hosted.py first" % path)
    if not isinstance(rows, list):
        raise ValueError("%s has no players list: run tools/build_hosted.py again" % path)
    return [r for r in rows if isinstance(r, dict)]


def read_index(hosted):
    """{folder name (as the file system compares it): index row} from data/hosted/index.json, or raise ValueError. A row marked
    revoked is not in it (see revoked_marks)."""
    out = {}
    for row in read_index_rows(hosted):
        if not row.get("revoked") and isinstance(row.get("label"), str) and build_hosted.TOKEN_FILE.fullmatch(str(row.get("file", ""))):
            out[os.path.normcase(row["label"])] = row
    return out


def revoked_marks(rows):
    """(labels, fingerprints) of the rows that build_hosted marked "revoked" (a player deleted their data)."""
    gone = [r for r in rows if r.get("revoked")]
    return ({os.path.normcase(r["label"]) for r in gone if isinstance(r.get("label"), str)},
            {r["fp"] for r in gone if isinstance(r.get("fp"), str)})


def read_tombstones(path):
    """(pepper, set of tombstones) from the pilot server's state file, or ("", empty set) when the file is not there or has no
    tombstones (an older format). A tombstone is sha256(pepper + ":" + Steam id) in hex. A file that has tombstones but no usable
    pepper, or one that cannot be read, raises ValueError: linking on without knowing could link a deleted player again."""
    if not path or not os.path.exists(path):
        return "", frozenset()
    try:
        with open(path, encoding="utf-8-sig") as f:
            value = json.load(f)
    except (OSError, ValueError, RecursionError) as e:
        raise ValueError("the revoked list %s cannot be read (%s)" % (path, type(e).__name__))
    if not isinstance(value, dict) or value.get("tombstones") in (None, []):
        return "", frozenset()
    pepper, tombs = value.get("pepper"), value.get("tombstones")
    if not (isinstance(pepper, str) and HEX64.fullmatch(pepper) and isinstance(tombs, list)):
        raise ValueError("the revoked list %s has tombstones but no usable pepper; it is damaged" % path)
    return pepper, frozenset(t.casefold() for t in tombs if isinstance(t, str) and HEX64.fullmatch(t.casefold()))


def tombstoned(sid, tombstones):
    """True when this Steam id hashes to one of the tombstones (a player who deleted their data on the host)."""
    pepper, tombs = tombstones
    return bool(tombs) and hashlib.sha256((pepper + ":" + sid).encode("utf-8")).hexdigest() in tombs


def platform_of(console, actor_id):
    """(Steam id, None) from the player's profile, or (None, why). One GET; the id never appears in `why`."""
    status, data = console.get("/api/players/%s" % actor_id)
    if status in (401, 403, 404):
        return None, "the key may not read the player profile (it needs players:read)"
    player = data.get("player") if status == 200 and isinstance(data, dict) else None
    if not isinstance(player, dict):
        return None, "unexpected answer from the player profile"
    if player.get("actor_id") is not None and str(player["actor_id"]) != str(actor_id):
        return None, "the profile is for a different character"
    name, platform = player.get("platform_name"), player.get("platform_id")
    if not isinstance(name, str) or name.strip().casefold() != "steam":
        return None, "the console does not say this player is on Steam"
    if not isinstance(platform, str) or not STEAM_ID.fullmatch(platform):
        return None, "the console's platform id is missing or is not a Steam id"
    return platform, None


def resolve(server, everyone):
    """(Steam id, None), or (None, why), for one api server folder. Never raises for a console problem."""
    config, name = server["config"], server["name"]
    if config.get("playerId") is None:  # no name search, ever (issue 299): nothing is sent to the console for this folder
        return None, ('server.json has no "playerId": this tool never finds a Steam id by character name, so add the player id '
                      '(digits, such as "playerId": "12") to that folder in server.json, then run tools/build_hosted.py again '
                      "(the dataset is tied to the folder's player id, so a folder that gains one needs a new build before it can be linked)")
    if len(str(config["playerId"]).strip()) >= LONG_DIGITS:  # a Steam id typed here would go into the request path and the console's access log
        return None, ('"playerId" in server.json is too long to be a console player id (it looks like a Steam id): put the short '
                      'player number of the console there; no request was made')
    why = servers.key_problem(server, everyone)
    if why:
        return None, why
    try:
        key = console_api.load_key(os.path.join(server["folder"], "api.key"), config.get("keyEnv"))
        console = console_api.Console(config["url"], key, config.get("pin"), config.get("allowHttp", False))
        try:
            return platform_of(console, str(int(config["playerId"])))
        finally:
            console.close()
    except console_api.ConsoleError as e:
        return None, str(e)
    except (OSError, ValueError, TypeError, AttributeError, RecursionError) as e:
        return None, "the answer could not be used (%s)" % type(e).__name__


def make(root, hosted, wanted, problems, revoked=frozenset(), pause=1.0, sleep=time.sleep, say=None, tombstones=("", frozenset())):
    """The link rows for the wanted server folders, in order. Problems (folder names and reasons, never an id) go to `problems`.
    say(folder, steam id, disputed) is called for each row made (the caller decides what, if anything, to print).
    tombstones is (pepper, set of hashes) from read_tombstones: a player whose Steam id hashes to one gets no row."""
    index = read_index(hosted)
    gone_labels, gone_fps = revoked_marks(read_index_rows(hosted))
    found, bad = servers.load(root, only=wanted)
    problems.extend(bad)
    everyone, _ = servers.load(root)  # the key check looks at every configured server, not only the wanted ones
    by_name = {os.path.normcase(s["name"]): s for s in found}
    resolved, asked = [], 0
    for name in wanted:
        server = by_name.get(os.path.normcase(name))
        if server is None:
            if not any(p.startswith(name + ":") for p in bad):
                problems.append("%s: server is disabled or unusable, skipped" % name)
            continue
        if os.path.normcase(server["name"]) in gone_labels or (
                build_hosted.has_identity(server["config"]) and build_hosted.fingerprint(server["config"]) in gone_fps):
            problems.append("%s: index.json marks this server folder revoked (a player deleted their data); no link made. To let it back, "
                            "delete that row from index.json by hand" % name)
            continue
        if server["config"]["source"] != "api":
            problems.append("%s: not a console (api) server, so it has no player profile to read; skipped" % name)
            continue
        row = index.get(os.path.normcase(server["name"]))
        if row is None:
            problems.append("%s: no dataset for this folder in index.json; run tools/build_hosted.py first, skipped" % name)
            continue
        if row.get("fp") != build_hosted.fingerprint(server["config"]):
            problems.append("%s: the dataset in index.json was built for a different console or character; run tools/build_hosted.py again, skipped" % name)
            continue
        if row["file"] in revoked:
            problems.append("%s: this player deleted their data (the dataset is on the revoked list); no link made" % name)
            continue
        if asked:
            sleep(pause)  # courtesy between players
        asked += 1
        sid, why = resolve(server, everyone)
        if why:
            problems.append("%s: no link made: %s" % (name, why))
            continue
        if tombstoned(sid, tombstones):
            problems.append("%s: this player deleted their data (the host's revoked list holds a tombstone for them); no link made" % name)
            continue
        resolved.append((server["name"], sid, row["file"]))
    # Several datasets for ONE Steam id are normal (several characters or servers of one person): one active row each. Only a
    # dataset that two DIFFERENT Steam ids resolve to is a dispute.
    claimants = {}
    for folder, sid, token in resolved:
        claimants.setdefault(token, set()).add(sid)
    rows, seen = [], {}
    for folder, sid, token in resolved:
        if (sid, token) in seen:  # two folders that point at the same dataset for the same Steam id are one row
            problems.append("%s and %s: both point at the same dataset under the same Steam id; one row made (check that the second folder is not a copy)"
                            % (seen[(sid, token)], folder))
            continue
        seen[(sid, token)] = folder
        disputed = len(claimants[token]) > 1
        # the note travels to the host with the table, so it names no server folder (a folder is named after a console's address)
        if disputed:
            note = "DISPUTED: two Steam ids resolved to this dataset; frozen until the operator decides (the tool's warning names the folders)"
        else:
            note = "made by tools/make_links.py"
        rows.append({"steam_id": sid, "dataset": token, "status": "disputed" if disputed else "active", "note": note})
        if say:
            say(folder, sid, disputed)
    for token, sids in claimants.items():
        if len(sids) > 1:
            problems.append("%s: resolve to different Steam ids for the same dataset; every row for it is marked disputed (frozen), the operator decides"
                            % " and ".join(sorted(f for f, _, t in resolved if t == token)))
    return rows


def inside_data(path):
    return os.path.abspath(path).startswith(os.path.abspath("data") + os.sep)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Build the hosted pilot's link table (Steam id -> dataset file) from the console, read only. A player is found by the "
                    "player id (\"playerId\" in the folder's server.json) and never by character name: a name alone is never a link, so a "
                    "folder without a \"playerId\" is skipped and the console is not asked about it.")
    ap.add_argument("--players", required=True, help='JSON file: {"players": ["<server folder name>", ...]} (the file build_hosted reads)')
    ap.add_argument("--root", default=os.path.join("data", "servers"))
    ap.add_argument("--hosted", default=os.path.join("data", "hosted"), help="the folder build_hosted wrote (it holds index.json)")
    ap.add_argument("--out", default=DEFAULT_OUT, help="the link table to write; must be inside data/")
    ap.add_argument("--revoked", help="the pilot server's revoked list (default: data/hosted-revoked.json when it exists)")
    ap.add_argument("--replace", action="store_true", help="overwrite an existing link table (the old one is kept as *.previous.json)")
    ap.add_argument("--show-tail", action="store_true", help="say how each Steam id ends (last four digits only)")
    ap.add_argument("--pause", type=float, default=1.0, help="seconds to wait between players (default 1)")
    a = ap.parse_args(argv)
    if not inside_data(a.out):
        sys.exit("%s is outside data/: the link table holds Steam ids and must stay where git ignores it" % a.out)
    if os.path.exists(a.out) and not a.replace:
        sys.exit("%s already exists. It may hold rows you made or edited by hand; say --replace to overwrite it (the old one is kept beside it)" % a.out)
    try:
        wanted = build_hosted.read_players(a.players)
    except (OSError, ValueError) as e:
        sys.exit("players file: %s" % scrub(e))
    default = os.path.join("data", "hosted-revoked.json")
    try:
        state = a.revoked or (default if os.path.exists(default) else None)
        revoked = build_hosted.read_revoked(state)
        tombstones = read_tombstones(state)
        problems = []
        tails = []

        def say(folder, sid, disputed):
            tails.append("%s: %s%s" % (folder, "DISPUTED, frozen" if disputed else "linked",
                                       " (Steam id ends %s)" % sid[-4:] if a.show_tail else ""))

        rows = make(a.root, a.hosted, wanted, problems, revoked, max(0.0, a.pause), say=say, tombstones=tombstones)
    except ValueError as e:
        sys.exit(scrub(e))
    for line in tails:
        print(scrub(line))
    for problem in problems:
        print("WARNING:", scrub(problem), file=sys.stderr)
    if not rows:
        print("no link rows made; nothing written", file=sys.stderr)
        sys.exit(1)
    previous = None
    if os.path.exists(a.out):  # only reachable with --replace
        base, ext = os.path.splitext(a.out)
        previous = base + ".previous" + ext
        with open(a.out, "rb") as f:
            fetch_feed.write_atomic(previous, f.read())
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    fetch_feed.write_atomic(a.out, json.dumps({"links": rows}, indent=1).encode("utf-8"))
    frozen = sum(r["status"] == "disputed" for r in rows)
    print("%d link row%s written to %s%s (the file holds Steam ids: git ignores data/; copy it only to the host the pilot runs on)"
          % (len(rows), "" if len(rows) == 1 else "s", a.out, ", %d marked disputed" % frozen if frozen else ""))
    if previous:
        print("REMINDER: %s holds the old table, with Steam ids; check the new table, then delete that file (it is never deleted for you)" % previous)
    sys.exit(0)


if __name__ == "__main__":
    main()
