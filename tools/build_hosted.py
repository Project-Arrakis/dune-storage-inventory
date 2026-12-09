#!/usr/bin/env python3
"""Phase B of the hosted Player Portal: one hosted-style dataset per player the operator names. Nothing is hosted.

  python tools/build_hosted.py --players data/hosted-players.json     data/hosted/<random>.json and index.json
  python tools/build_hosted.py --players FILE --out DIR --root DIR    other folders
  python tools/build_hosted.py --players FILE --revoked FILE           the pilot server's revoked list (see below)
  python tools/build_hosted.py --players FILE --ignore-missing-index   build even though index.json is lost (see below)

FILE is JSON: {"players": ["<server folder name>", ...]}, the names of the server folders (each is one
character on one server) that the operator decides to build by hand. At most 10 players (the pilot's size,
docs/HOSTED-PORTAL-DECISIONS.md). A name that is not a server folder is reported and skipped.

What is different from tools/build_portal.py (docs/HOSTED-PORTAL-THREAT-MODEL.md, section 9):
  * a stricter allow-list: of the guild only its name, the member COUNT and the viewer's own role are kept; no other
    member's name, role, level, status or last seen, and no list of who is online;
  * no `person` key (it links one character to others and stays an operator-side convenience);
  * only bases the viewer owns are kept (a base row that is not "Owned", or says nothing about ownership, is dropped), so
    nobody else's base or position can come through a shared base;
  * vehicles fail closed the same way: a vehicle row is kept only when the row itself says the viewer owns it (ownership
    "Owned", access "owner" or relationship "owner", and no owner-like field that says otherwise). The real portal feed
    carries no ownership field on a vehicle, so its vehicles are dropped and the problems list says how many. Care package
    rows carry no owner field today (unconfirmed: the history was empty); a row that carries one is kept only when it says
    the viewer owns it;
  * a dataset is checked after it is cut (key names compared without case, `_` or `-`, any key that ends in "id", and a
    Steam-id-shaped number in any text), and one that fails is not written at all;
  * the files are named by random tokens, never by a character, a server or a player, and index.json (kept on this
    computer, in data/, which git ignores) is the only place that says whose a file is.

--revoked FILE is the revoked list the pilot server (tools/hosted_pilot.py) keeps, {"revoked": ["<token>.json", ...]}: the
files of players who chose "unlink and delete my data". A player whose file name is on it is NOT written again (a warning names
the server folder and says to take that player off the players list), and a revoked name is never given to anyone else. Without
this, the next push would write a deleted player's data back. It defaults to data/hosted-revoked.json when that file exists.

A revoked player is REMEMBERED in index.json, not only on the revoked list: the row {"label", "fp", "file", "revoked": true} is
carried forward on every build. A server folder whose label matches such a row (a changed character or address does not help), or
whose fingerprint matches it (a renamed folder does not help; a folder that names no console and no character has no identity, so it
is matched by label only), is refused with a warning that names the folder. The operator lifts it only by deleting that row from
index.json by hand. If index.json is missing or unreadable while the revoked list has entries, nothing is built (exit 1): the memory
is gone, and a fresh start would write a deleted player again. --ignore-missing-index says "I accept that" and builds anyway.

It reads only files already on this computer. It starts no server, calls neither Steam nor the console, and holds no key.
"""
import argparse, copy, datetime, hashlib, json, os, re, secrets, sys, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import build_portal, fetch_feed, servers  # noqa: E402

MAX_PLAYERS = 10  # the pilot's size: up to 10 linked players per server
INDEX = "index.json"
TOKEN_FILE = re.compile(r"[0-9a-f]{32}\.json")
# Keys that must never appear anywhere in a hosted dataset, compared in lower case without `_` or `-`: other players, ids,
# permissions, height. Any key that ends in "id" is forbidden too.
# A hosted dataset keeps no position of any kind (decided 2026-12-03): a base or a vehicle is said to stand in a region NAME (tools/regions.py),
# never at a place. The allow-list already cuts every such key; these names are the second lock, so a feed or an allow-list that ever lets one
# through stops the dataset instead of publishing it (here when it is cut, in the collector's re-check, and in the server's re-check on serving).
POSITION_KEYS = {"x", "y", "z", "pos", "posx", "posy", "posz", "position", "positions", "coord", "coords", "coordinate", "coordinates",
                 "location", "lat", "lon", "lng", "latitude", "longitude", "yaw"}
FORBIDDEN = {"members", "onlinemembers", "person", "permissions", "sharedwith", "lastseenby"} | POSITION_KEYS
STEAM_ID = re.compile(r"7656119[0-9]{10}")  # the shape of a 17-digit Steam id, wherever it hides in a text
STEAM_LOW, STEAM_HIGH = 7656119 * 10 ** 10, 7656120 * 10 ** 10 - 1  # the same shape as a number


# An id written to look like something else is still an id to a reader (issue 359): other digits (full-width, Arabic-Indic and the like), a
# space, dash, dot, comma or any other mark between the digits, or a zero-width, combining or other invisible character inside the run. The
# text is tested again as a normalised copy: NFKC, every digit as 0-9, marks and invisible characters taken out, and whatever is no letter
# between two digits taken out.
# console_api.id_shaped and build_hosted.id_shaped are the same function (tests/test_collector_shaped_names.py pins the two together).
_BETWEEN_DIGITS = re.compile(r"(?<=[0-9])[\W_\u115f\u1160\u3164\uffa0]+(?=[0-9])")  # anything but a letter or a digit (and the blank Hangul letters)


def id_shaped(value):
    """True when the text holds the shape of a platform id as written, or once it is written plainly (see above): NFKC, a digit of any
    script (or style) as 0-9, marks and format and control characters taken out, then anything that is no letter between two digits taken
    out. Not a text: False. Not covered: a reversed id (behind a right-to-left override) and letters written for digits (O, l)."""
    if not isinstance(value, str):
        return False
    if STEAM_ID.search(value):
        return True
    text = unicodedata.normalize("NFKC", value)
    if not text.isascii():
        text = "".join("" if unicodedata.category(c) in ("Mn", "Me", "Cf", "Cc") else
                       str(unicodedata.digit(c, "")) if c.isdigit() else c for c in text)
    return bool(STEAM_ID.search(_BETWEEN_DIGITS.sub("", text)))


def _norm(key):
    return str(key).casefold().replace("_", "").replace("-", "")


def _bad_key(key, inner):
    k = _norm(key)
    if k == "person":
        return inner is not None
    return k in FORBIDDEN or k.endswith("id")


# What a row may say about whose it is, and the value that means "the viewer's own" (compared without case).
OWNER_CLAIMS = {"ownership": "owned", "access": "owner", "relationship": "owner"}


def owns(row):
    """True when the row itself says it is the viewer's own, False when it says anything else about whose it is (or has an
    owner-like field this tool cannot read, such as a name), None when it says nothing about ownership at all."""
    says = []
    for key, value in row.items():
        k = _norm(key)
        if k in OWNER_CLAIMS:
            says.append(isinstance(value, str) and value.strip().casefold() == OWNER_CLAIMS[k])
        elif "owner" in k or "owned" in k:
            says.append(False)
    return all(says) if says else None


def own_only(feed, notes):
    """The feed with every vehicle row that does not say it is the viewer's own dropped, and every care package row that
    carries an owner field that does not say so. Returns a copy; one line per cut goes to notes (counts only, no names).
    Vehicles that are all dropped for saying nothing are left out of the feed, not shown as an empty list: the portal's
    "not reported, never zero" rule."""
    feed = copy.deepcopy(feed)
    player = feed["player"] if isinstance(feed.get("player"), dict) else feed
    rows = player.get("vehicles")
    if isinstance(rows, list):
        kept = [v for v in rows if isinstance(v, dict) and owns(v) is True]
        if len(kept) != len(rows):
            notes.append("%d vehicle row%s dropped: the row does not say the viewer owns it" % (len(rows) - len(kept), "" if len(rows) - len(kept) == 1 else "s"))
        if kept or not rows:
            player["vehicles"] = kept
        else:
            del player["vehicles"]
    care = player.get("carePackages")
    history = care.get("history") if isinstance(care, dict) else None
    if isinstance(history, list):
        kept = [h for h in history if isinstance(h, dict) and owns(h) is not False]
        if len(kept) != len(history):
            notes.append("%d care package row%s dropped: the row carries an owner field that does not say the viewer owns it"
                         % (len(history) - len(kept), "" if len(history) - len(kept) == 1 else "s"))
        care["history"] = kept
    return feed


def hosted_allow():
    """ALLOW with the guild cut down to its name, the member count and the viewer's own role. Vehicle cargo stays, its item key
    templateId (a forbidden hosted key, issue 95) is renamed to item after the cut (rename_cargo_items)."""
    allow = copy.deepcopy(build_portal.ALLOW)
    allow["guild"] = {"name": True, "role": True, "membershipCount": True}
    return allow


HOSTED_ALLOW = hosted_allow()


def steam_number(value):
    """True for a number (an int, or an integral float) in the range of 17-digit Steam ids, whatever its sign, or whose digits hold the shape
    of one (a longer number, a negative one). A bool is not a number here. console_api._amount says the same for what the collector copies."""
    if isinstance(value, bool):
        return False
    if isinstance(value, float):
        if not (value == value and abs(value) != float("inf") and value.is_integer()):
            return False
        value = int(value)
    if isinstance(value, int):
        return STEAM_LOW <= abs(value) <= STEAM_HIGH or bool(STEAM_ID.search(str(abs(value))))
    return False


def forbidden_keys(value, path="", found=None):
    """The paths of forbidden keys, and of texts or numbers shaped like a Steam id, anywhere in value (never the value itself).
    `person` is allowed only as null. The hosted server's own re-check of a dataset calls this same function."""
    found = [] if found is None else found
    if isinstance(value, dict):
        for key, inner in value.items():
            here = "%s.%s" % (path, key) if path else str(key)
            if _bad_key(key, inner):
                found.append(here)
            forbidden_keys(inner, here, found)
    elif isinstance(value, list):
        for n, inner in enumerate(value):
            forbidden_keys(inner, "%s[%d]" % (path, n), found)
    elif isinstance(value, str) and id_shaped(value):
        found.append(path + " (a text shaped like a Steam id)")
    elif steam_number(value):
        found.append(path + " (a number shaped like a Steam id)")
    return found


def scrub_positions(value):
    """(a copy of a dataset with every position key taken out at any depth, how many keys were taken out). Used once by the collector on the
    datasets an earlier version of it built (they still carry x and y), so that the forbidden-key lock does not leave the players of those
    datasets with nothing until each one is built again. Nothing is added or changed but `mapEnabled`, which is set to false when a position
    was taken out (a page that still asks for the map is told there is none)."""
    removed = [0]

    def walk(v):
        if isinstance(v, dict):
            out = {}
            for key, inner in v.items():
                if _norm(key) in POSITION_KEYS:
                    removed[0] += 1
                else:
                    out[key] = walk(inner)
            return out
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v

    clean = walk(value)
    if removed[0] and isinstance(clean, dict) and "mapEnabled" in clean:
        clean["mapEnabled"] = False
    return clean, removed[0]


def count_members(feed):
    """The feed with the guild's member count filled in from its member list when it carried none, so cutting the list
    away does not lose the count. Returns a copy; the feed is not changed."""
    feed = copy.deepcopy(feed)
    player = feed["player"] if isinstance(feed.get("player"), dict) else feed
    guild = player.get("guild")
    if isinstance(guild, dict) and guild.get("membershipCount") is None and isinstance(guild.get("members"), list):
        guild["membershipCount"] = len(guild["members"])
    return feed


ITEM_KEY = re.compile(r"[A-Za-z0-9_.:-]{1,80}")  # an item's template name as the page maps it to a picture and a name
MAX_STORAGE_BASES, MAX_BOXES, MAX_BOX_ROWS, MAX_STORAGE_ROWS = 60, 400, 400, 10000  # the last is for all boxes together (kept well under the pilot's one-file size limit)


def rename_cargo_items(player):
    """Vehicle cargo rows say item instead of templateId (the id-ending key is forbidden in a hosted dataset); a row whose template
    name is not a plain word is dropped. Changes the player section it is given."""
    for vehicle in player.get("vehicles") or []:
        cargo = vehicle.get("cargo") if isinstance(vehicle, dict) else None
        rows = cargo.get("items") if isinstance(cargo, dict) else None
        if not isinstance(rows, list):
            continue
        out = []
        for row in rows:
            if not isinstance(row, dict) or "templateId" not in row:
                continue
            name = row.pop("templateId")
            if isinstance(name, str) and ITEM_KEY.fullmatch(name):
                out.append({"item": name, **row})
        cargo["items"] = out


def _count(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if float(value).is_integer() and abs(value) < 10 ** 15 else None


def storage_view(feed):
    """The viewer's base storage for a hosted dataset, or None when the feed carries none: {"bases": [{"name", "map", "sietch",
    "containers": [{"name", "type"?, "group"?, "maxSlots"?, "items": [{"item", "quality", "quantity", "stacks", "lowestDurabilityPercent"?, "augmentCount"?}]}]}],
    "truncated": bool}. Only bases the feed itself calls Owned (the collector reads a base only when its owner list names the
    viewer or an id the operator confirmed); no id of a base or a box is kept, nor a position. Counts only, in order of the feed."""
    player = feed.get("player") if isinstance(feed, dict) and isinstance(feed.get("player"), dict) else None
    storage = player.get("storage") if player else None
    if not isinstance(storage, dict) or not isinstance(storage.get("containers"), list) or not isinstance(storage.get("items"), list):
        return None
    by_box, cut = {}, False
    for row in storage["items"]:
        if not (isinstance(row, dict) and isinstance(row.get("containerId"), str) and isinstance(row.get("templateId"), str)
                and ITEM_KEY.fullmatch(row["templateId"])):
            continue
        quantity, quality = _count(row.get("quantity")), _count(row.get("qualityLevel"))
        if quantity is None or quality is None:
            continue
        item = {"item": row["templateId"], "quality": quality, "quantity": quantity, "stacks": _count(row.get("stackCount"))}
        for key in ("lowestDurabilityPercent", "augmentCount"):
            if _count(row.get(key)) is not None:
                item[key] = row[key]
        by_box.setdefault(row["containerId"], []).append(item)
    boxes, seen = {}, set()
    if len(storage["containers"]) > MAX_BOXES * 10:
        cut = True  # boxes past the read limit are not looked at: say so
    for box in storage["containers"][:MAX_BOXES * 10]:
        if isinstance(box, dict) and isinstance(box.get("baseId"), str) and isinstance(box.get("id"), str) and box["id"] not in seen:
            seen.add(box["id"])  # one box id twice would merge two boxes' items under one name
            boxes.setdefault(box["baseId"], []).append(box)
    candidates = [b for b in player.get("bases") or []
                  if isinstance(b, dict) and isinstance(b.get("id"), str) and str(b.get("ownership", "")).casefold() == "owned"]
    if not candidates:
        return None  # no base with an id in the feed (the console's tab list replaced them): storage is not reported, not empty
    text = lambda v: v[:build_portal.MAX_TEXT] if isinstance(v, str) else None
    bases, rows = [], 0
    for base in candidates:
        if len(bases) >= MAX_STORAGE_BASES:
            cut = True
            break
        containers = []
        for box in boxes.get(base["id"], []):
            if len(containers) >= MAX_BOXES:
                cut = True
                break
            items = by_box.get(box["id"], [])
            if len(items) > MAX_BOX_ROWS:
                items, cut = items[:MAX_BOX_ROWS], True
            if rows + len(items) > MAX_STORAGE_ROWS:
                items, cut = items[:max(0, MAX_STORAGE_ROWS - rows)], True
            rows += len(items)
            row = {"name": str(box.get("name") or "Storage")[:build_portal.MAX_TEXT], "items": items}
            # the kind of building, its group and its room (slot capacity), when the feed has them; a name is cut like any text, a number must be a count
            for key in ("type", "group"):
                if text(box.get(key)):
                    row[key] = text(box[key])
            if _count(box.get("maxSlots")) is not None and box["maxSlots"] >= 0:
                row["maxSlots"] = box["maxSlots"]
            containers.append(row)
        bases.append({"name": str(base.get("name") or "")[:build_portal.MAX_TEXT], "map": text(base.get("map")),
                      "sietch": text(base.get("sietch")), "containers": containers})
    return {"bases": bases, "truncated": bool(storage.get("truncated")) or cut}


REGION_OK = re.compile(r"[^0-9\x00-\x1f\x7f]{1,60}")  # a region is a short text with no digit and no control character: a name can never hold a position
DEEP_DESERT = re.compile(r"deep[\s_-]*desert", re.IGNORECASE)


def clean_regions(player):
    """The region of each base and vehicle is a name and nothing else (tools/regions.py gives it): one that holds a digit, a control
    character or is not a short text is dropped (the page then shows the map's name), and a row on the Deep Desert says exactly
    "Deep Desert", whatever the feed said, so no grid cell or place can ride in on a feed."""
    for part in ("bases", "vehicles"):
        for row in player.get(part) if isinstance(player.get(part), list) else []:
            if not isinstance(row, dict) or "region" not in row:
                continue
            region = row["region"]
            if isinstance(region, str) and (DEEP_DESERT.search(region) or DEEP_DESERT.search(str(row.get("map") or ""))):
                row["region"] = "Deep Desert"
            elif not (isinstance(region, str) and REGION_OK.fullmatch(region.strip())):
                del row["region"]
            else:
                row["region"] = region.strip()


_AUTO = object()


def hosted_dataset(feed, config, number, label, console=None, notes=None, storage=_AUTO):
    """One player's hosted dataset, or raise ValueError (also when the finished dataset holds a forbidden key). What was
    dropped for not being provably the viewer's own is named in notes (a list), counts only. storage: the viewer's base storage
    from storage_view(), read from the feed itself when not given (the collector gives it, because its feed's bases are replaced
    by the console's tabs before this is called); None leaves it out ("not reported", never zero)."""
    if not isinstance(feed, dict):
        raise ValueError("the feed is not a JSON object")
    notes = [] if notes is None else notes
    if storage is _AUTO:
        storage = storage_view(feed)
    data = build_portal.dataset(own_only(count_members(feed), notes), config, number, label, console, allow=HOSTED_ALLOW)
    data["person"] = None
    player = data.get("player") or {}
    rename_cargo_items(player)
    clean_regions(player)
    if storage is not None:
        player["storage"] = storage
        data["player"] = player
    if isinstance(player.get("bases"), list):  # a base the viewer does not own is someone else's data, name and position
        player["bases"] = [b for b in player["bases"] if isinstance(b, dict) and str(b.get("ownership", "")).casefold() == "owned"]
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
    out, seen = [], set()
    for n in names:
        if os.path.normcase(n.strip()) not in seen:  # folder names match as the file system matches them
            seen.add(os.path.normcase(n.strip()))
            out.append(n.strip())
    if len(out) > MAX_PLAYERS:
        raise ValueError("at most %d players (the pilot's size); the file names %d" % (MAX_PLAYERS, len(out)))
    return out


def fingerprint(config):
    """A hash of who a folder points at (source, address, character, player id), so a folder re-pointed at someone else
    does not keep the old player's file name. Only the hash is stored."""
    who = {k: config.get(k) for k in ("source", "url", "character", "playerId", "portal")}
    return hashlib.sha256(json.dumps(who, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:32]


def read_index_rows(out):
    """(state, rows) from index.json: state is "ok", "missing" or "unreadable"; rows are its row objects (non-objects dropped)."""
    path = os.path.join(out, INDEX)
    if not os.path.exists(path):
        return "missing", []
    try:
        with open(path, encoding="utf-8-sig") as f:
            rows = json.load(f).get("players")
        if not isinstance(rows, list):
            raise ValueError("no players list")
    except (OSError, ValueError, AttributeError, RecursionError):
        return "unreadable", []
    return "ok", [r for r in rows if isinstance(r, dict)]


def old_tokens(out, rows=None):
    """(folder name, fingerprint) -> token file from the last index.json, so a player keeps the same file name between
    runs. A file named by more than one row is ignored (the index was edited or damaged), and so is a row without a fingerprint.
    A row marked revoked never gives its file name back."""
    if rows is None:
        rows = read_index_rows(out)[1]
    rows = [r for r in rows if TOKEN_FILE.fullmatch(str(r.get("file", "")))]
    files = [r["file"] for r in rows]
    return {(os.path.normcase(str(r.get("label"))), r.get("fp")): r["file"] for r in rows
            if not r.get("revoked") and files.count(r["file"]) == 1 and isinstance(r.get("fp"), str)}


IDENTITY_KEYS = ("url", "character", "playerId", "portal")


def has_identity(config):
    """True when the folder names a console, a character or a player id. Without one (a plain file folder) the fingerprint is
    the same for every such folder, so it says nothing about who the folder is and only the label can match."""
    return any(config.get(k) not in (None, "") for k in IDENTITY_KEYS)


def revoked_rows(rows, revoked):
    """The rows of the old index that stay forever: those marked revoked, and those whose file is on the revoked list. Each is
    cut down to {"label", "fp", "file", "revoked": true} (whatever of the first three the old row had), without repeats."""
    out, seen = [], set()
    for r in rows:
        if not (r.get("revoked") or str(r.get("file", "")) in revoked):
            continue
        row = {k: r[k] for k in ("label", "fp", "file") if isinstance(r.get(k), str)}
        if not row:
            continue
        row["revoked"] = True
        key = tuple(sorted(row.items()))
        if key not in seen:
            seen.add(key)
            out.append(row)
    return out


def read_revoked(path):
    """The set of revoked token file names in the pilot server's list. A file that is not there means none; one that is there
    but cannot be read raises ValueError (writing on without knowing could write a deleted player's data back)."""
    if not path or not os.path.exists(path):
        return set()
    try:
        with open(path, encoding="utf-8-sig") as f:
            value = json.load(f)
        names = value.get("revoked") if isinstance(value, dict) else None
        if not isinstance(names, list):
            raise ValueError("no revoked list")
    except (OSError, ValueError, RecursionError) as e:
        raise ValueError("the revoked list %s cannot be read (%s)" % (path, type(e).__name__))
    return {n for n in names if isinstance(n, str) and TOKEN_FILE.fullmatch(n)}


def build(root, out, wanted, now=None, problems=None, revoked=frozenset(), ignore_missing_index=False):
    """Write one hosted dataset per wanted server folder and index.json. Returns the number written. A player whose last file
    name is in `revoked` is skipped with a problem line, a row for them ({"revoked": true}) is carried in index.json from then on,
    and no revoked name is ever used for a file. A folder that matches a carried revoked row by label or fingerprint is refused.
    When index.json is missing or unreadable and `revoked` has entries, nothing is written and 0 is returned, unless
    ignore_missing_index."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    problems = [] if problems is None else problems
    revoked = set(revoked)
    state, old_rows = read_index_rows(out)
    if state == "unreadable" or (state != "ok" and revoked):
        if not ignore_missing_index:
            problems.append("REFUSED: index.json in %s is %s, and the revoked list names %d deleted dataset%s. index.json is where deleted "
                            "players are remembered, so nothing is built (a fresh start would write a deleted player again). Restore index.json "
                            "from a backup; or, only if you accept that risk, say --ignore-missing-index"
                            % (out, state, len(revoked), "" if len(revoked) == 1 else "s"))
            return 0
        problems.append("index.json in %s is %s: building anyway (--ignore-missing-index); a deleted player may be written again" % (out, state))
    found, bad = servers.load(root, only=wanted)  # a name in `wanted` that matches no folder is reported here
    problems.extend(bad)
    by_name = {os.path.normcase(s["name"]): s for s in found}
    previous = old_tokens(out, old_rows)
    carried = revoked_rows(old_rows, revoked)
    revoked |= {r["file"] for r in carried if "file" in r}
    gone_labels = {os.path.normcase(r["label"]) for r in carried if "label" in r}
    gone_fps = {r["fp"] for r in carried if "fp" in r}
    os.makedirs(out, exist_ok=True)
    rows, keep = [], set()
    for number, name in enumerate(wanted, 1):
        server = by_name.get(os.path.normcase(name))
        if server is None:
            if not any(p.startswith(name + ":") for p in bad):  # not already explained by servers.load
                problems.append("%s: server is disabled or unusable, skipped" % name)
            continue
        fp = fingerprint(server["config"])
        last = previous.get((os.path.normcase(server["name"]), fp))
        if last in revoked:
            problems.append("%s: not written, this player deleted their data (the file name is on the revoked list); take this "
                            "server folder off the players list to stop this warning" % name)
            carried.extend(revoked_rows([{"label": server["name"], "fp": fp, "file": last}], revoked))
            continue
        if os.path.normcase(server["name"]) in gone_labels or (fp in gone_fps and has_identity(server["config"])):
            problems.append("%s: not written, this server folder matches a player who deleted their data (index.json holds a revoked "
                            "row for it); take it off the players list. To let it back, delete that row from index.json by hand" % name)
            continue
        try:
            feed = build_portal.server_feed(server, problems)
            if feed is None:
                continue
            notes = []
            data = hosted_dataset(feed, server["config"], number, "Server %d" % number,
                                  build_portal.console_numbers(server, problems), notes)
            problems.extend("%s: %s" % (name, n) for n in notes)
        except (OSError, ValueError, RecursionError) as e:
            problems.append("%s: not written (%s: %s)" % (name, type(e).__name__, e))
            continue
        token = last
        while not token or token in keep or token in revoked:
            token = secrets.token_hex(16) + ".json"
        fetch_feed.write_atomic(os.path.join(out, token), json.dumps(data, indent=1, allow_nan=False).encode("utf-8"))
        keep.add(token)
        rows.append({"label": server["name"], "file": token, "fp": fp})
    seen, forever = set(), []
    for r in carried:  # the memory of who was deleted: written on every build, lifted only by hand
        key = tuple(sorted(r.items()))
        if key not in seen:
            seen.add(key)
            forever.append(r)
    index = {"schema": 1, "generated": now.isoformat(timespec="seconds"), "players": rows + forever}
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
    ap.add_argument("--revoked", help="the pilot server's revoked list (default: data/hosted-revoked.json when it exists)")
    ap.add_argument("--ignore-missing-index", action="store_true",
                    help="build even though index.json is missing or unreadable while the revoked list has entries (a deleted player may be written again)")
    a = ap.parse_args(argv)
    try:
        wanted = read_players(a.players)
    except (OSError, ValueError) as e:
        sys.exit("players file: %s" % e)
    default = os.path.join("data", "hosted-revoked.json")
    try:
        revoked = read_revoked(a.revoked or (default if os.path.exists(default) else None))
    except ValueError as e:
        sys.exit(str(e))
    problems = []
    if not os.path.abspath(a.out).startswith(os.path.abspath("data") + os.sep):
        problems.append("%s is outside data/, which git ignores: index.json names the characters, keep it out of any commit" % a.out)
    count = build(a.root, a.out, wanted, problems=problems, revoked=revoked,
                  ignore_missing_index=a.ignore_missing_index)
    for problem in problems:
        print("WARNING:", problem, file=sys.stderr)
    print("%d hosted dataset%s written to %s (nothing is hosted; index.json says whose each file is)" % (count, "" if count == 1 else "s", a.out))
    sys.exit(0 if count else 1)


if __name__ == "__main__":
    main()
