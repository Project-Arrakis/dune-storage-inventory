#!/usr/bin/env python3
"""Write the private portal's data: one file per character per server, and a profile listing them.

  python tools/build_portal.py                  data/portal/profile.json, d1.json, d2.json, ...
  python tools/build_portal.py --out DIR        another folder

Each dataset holds one character on one server and nothing from any other. A field gets in only if
it is named in ALLOW below, so a new field in a feed never reaches the page by itself, and no id
(player, account, base, vehicle, container) and no permission list is ever copied. The profile is
only the list of datasets the page may show. Nothing here is read by the Smuggler's Ledger, and the
portal pages are served on this computer only (tools/serve_page.py).
"""
import argparse, datetime, json, math, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import fetch_feed, servers  # noqa: E402

SCHEMA = 1
MAX_FEED = 64 << 20
MAX_TEXT = 200
MAX_ROWS = 2000

# What the page may read, section by section. True keeps a text, number or yes/no; a dict keeps
# those named fields; [spec] is a list whose rows are cut the same way; [{}] keeps only how many.
ALLOW = {
    "overview": {"characterName": True, "level": True, "faction": True, "guild": True, "online": True,
                 "lastSeen": True, "homeSietch": {"name": True}, "map": True},
    "wallet": {"solaris": True, "intel": True},
    "specializations": {"unspentSkillPoints": True, "unspentPoints": True, "spentSkillPoints": True,
                        "tracks": [{"name": True, "level": True, "xp": True, "keystones": True, "keystoneTotal": True,
                                    "keystoneList": [{"name": True, "owned": True}]}],
                        "skills": [{"name": True, "type": True, "module": True, "rank": True, "maxRank": True, "specialization": True, "pointsSpent": True}]},
    "journeys": {"completed": [{}], "current": [{}], "remaining": True},
    # What the character carries and its faction standing (console_api.player_inventory and player_reputation); no id of any kind.
    "inventory": {"maxSlots": True, "maxVolume": True, "truncated": True, "observedAt": True,
                  "rows": [{"item": True, "name": True, "category": True, "stacks": True, "quality": True, "slot": True,
                            "kind": True, "durability": True, "maxDurability": True, "augments": [True]}]},
    # The look settings the game stores and the Console strips (tools/look_reader.py): hood shown, Eyes of Ibad, and each worn or hotbar item's
    # applied armor variant and swatch (named variant and swatch here: the hosted build refuses a key that ends in "id").
    "look": {"observedAt": True, "helmetShown": True, "eyesOfIbad": True,
             "items": [{"item": True, "kind": True, "slot": True, "variant": True, "swatch": True}]},
    "reputation": [{"faction": True, "reputation": True, "rank": True, "rankLimit": True}],
    # The recipes and building sets the character has (the catalogs are only counted: total, and unlocked or owned).
    "crafting": {"total": True, "unlocked": True, "truncated": True,
                 "rows": [{"recipe": True, "name": True, "category": True, "source": True, "quality": True}]},
    "journey": {g: {"total": True, "complete": True, "truncated": True,
                    "rows": [{"name": True, "key": True, "depth": True, "status": True, "pendingReward": True}]}
                for g in ("story", "contract", "codex", "tutorial")},
    "customizations": {"total": True, "unlocked": True, "pending": True, "truncated": True,
                       "groups": [{"name": True, "total": True, "unlocked": True}],
                       "rows": [{"item": True, "name": True, "group": True, "status": True}]},
    "research": {"total": True, "purchased": True, "missingUnlock": True, "truncated": True,
                 "rows": [{"key": True, "name": True, "category": True, "group": True, "type": True, "state": True, "isNew": True,
                           "unlocked": True}]},
    "buildingSets": {"total": True, "owned": True, "pending": True, "truncated": True,
                     "rows": [{"item": True, "name": True, "group": True, "status": True}]},
    "vehicles": [{"type": True, "name": True, "condition_percent": True, "condition_estimated": True,
                  "fuel_percent": True, "map": True, "region": True,  # region: a name only (tools/regions.py)
                  # fuel held, tank size, the game's state, when stored, and the parts (the part's key is carried as item)
                  "fuel": True, "max_fuel": True, "lifecycle_state": True, "stored_at": True, "stored_reason": True,
                  "modules": [{"item": True, "name": True, "condition": True, "max_condition": True, "condition_percent": True, "estimated": True}],
                  "cargo": {"maxSlots": True, "usedSlots": True, "maxVolume": True, "currentVolume": True, "volumeComplete": True,
                            "items": [{"templateId": True, "qualityLevel": True, "quantity": True, "stackCount": True,
                                       "lowestDurabilityPercent": True, "augmentCount": True, "slots": [True]}]}}],
    "bases": [{"name": True, "type": True, "ownership": True, "map": True, "region": True, "buildingCount": True,
               "placeableCount": True, "generatorCount": True, "fuelCells": True, "generatorRuntimeSeconds": True,
               "generatorFuelCapacity": True, "generatorFuelCapacityComplete": True, "generatorUnstockedCount": True, "waterStored": True, "waterCapacity": True,
               "waterContainers": [{"stored": True, "capacity": True, "percent": True, "type": True, "count": True}]}],
    # Other members' names, roles, levels and status are what the portal itself shows the player; nothing else
    # about them (no id, last seen, position) is read.
    "guild": {"name": True, "role": True, "membershipCount": True,
              "members": [{"name": True, "role": True, "level": True, "status": True}], "onlineMembers": [True]},
    # What the server tells every player: its state, the message of the day, the restart schedule and the transfer rules.
    # The console's address, ports, containers and battlegroup are never named here.
    "serverInfo": {"name": True,
                   "status": {"running": True, "ready": True, "playersOnline": True, "capacity": True, "sietches": True, "version": True,
                              "overall": True, "region": True, "mode": True, "maps": [{"name": True, "status": True, "uptime": True}]},
                   "messageOfTheDay": {"enabled": True, "title": True, "message": True},
                   "restart": {"enabled": True, "localTime": True, "notifyMinutes": True},
                   "transfers": {"outgoingAllowed": True, "incomingPolicy": True, "freeFrom": True, "freeTo": True,
                                 "worldClosed": True, "worldClosingSoon": True}},
    # Your own care packages (no id): when, which kit and how it went.
    "carePackages": {"enabled": True, "history": [{"timestamp": True, "status": True, "kitName": True, "summary": True}]},
}

# The character's own numbers that fetch_servers.py reads from the console (console_api.player_status): the same
# rule, an allow-list. They are kept apart from the player feed, so a feed can never carry them by accident.
CONSOLE = {"xp": True, "level": True, "unspentSkillPoints": True, "totalSkillPoints": True, "maxIntel": True, "health": True, "maxHealth": True,
           "maxHealthEstimated": True, "hydration": True, "maxHydration": True, "spiceAddiction": True,
           "maxSpiceAddiction": True, "intel": True, "solarisWallet": True, "houseCredit": True,
           "solarisBackpack": True, "iceBackpack": True, "currencies": [{"label": True, "balance": True}], "coldLevel": True, "maxColdLevel": True, "maxColdLevelEstimated": True,
           "frostbiteStage": True, "frostbiteStageName": True, "frostbiteStacks": True, "frostbiteThresholds": [True],
           "heatExhaustion": True, "maxHeatExhaustion": True, "sunstroke": True, "observedAt": True}


# The Landsraad board as a feed or the console gives it. It is read with this list, then rebuilt as the dataset's own
# "landsraad" section below, where no task id is kept: the ids only join your contribution to its house.
LANDSRAAD_RAW = {
    "term": {"term_id": True, "termId": True, "start_time": True, "end_time": True, "reigning_faction": True,
             "active_decree": True, "elected_decree": True, "winning_faction": True},
    "tasks": [{"task_id": True, "board_index": True, "display_name": True, "goal_amount": True, "faction_progress": True,
               "completed": True, "winning_faction": True, "sysselraad": True}],
    "rewards": [{"task_id": True, "threshold": True, "template_id": True, "amount": True}],
    "contributions": [{"taskId": True, "task_id": True, "amount": True}],
    # earlier terms, the decree pool and the rotation (the console's terms and decrees routes): names and numbers, no id
    "terms": [{"number": True, "current": True, "startsAt": True, "endsAt": True, "reigningFaction": True, "activeDecree": True,
               "electedDecree": True, "winningFaction": True, "houseCount": True, "housesCompleted": True,
               "factions": [{"name": True, "progress": True, "housesWon": True}],
               "houses": [{"name": True, "completed": True, "winningFaction": True}]}],
    "decreePool": [{"name": True, "weight": True, "disabled": True, "inRotation": True, "active": True, "elected": True}],
    "rotation": [True],
}
MAX_HOUSES = 100
MAX_TERMS = 12


MARKET_RAW = {
    "exchangeStats": {"totalListings": True, "playerListings": True, "botListings": True, "uniqueItems": True},
    "exchangeOverview": {"available": True, "evaluatedAt": True, "itemsTotal": True,
                         "items": [{"displayName": True, "qualityLevel": True, "listingCount": True, "totalUnits": True, "lowestPrice": True}]},
    "marketBot": {"enabled": True, "buybackPercent": True, "buybackPriceBasis": True, "maxBuys": True, "evaluatedAt": True,
                  "lastRunStatus": True, "listingsTruncated": True,
                  "listings": [{"displayName": True, "qualityLevel": True, "itemPrice": True, "stackSize": True, "resultLabel": True}],
                  "history": [{"displayName": True, "qualityLevel": True, "itemPrice": True, "stackSize": True, "resultLabel": True, "at": True}]},
}
MAX_ITEMS = 250


def _count(value):
    """A number that is not negative, else None (a price or a count below 0 is not one we can show)."""
    n = _number(value)
    return n if n is not None and n >= 0 else None


def market_view(player):
    """The Market section of a dataset from a feed's or console's exchange parts, or None when there are none.

    No seller, order or template id is read. Your listings are only given when the source sent them (a feed); a console
    cannot say which are yours, so `yours` is None there and nothing is shown as an empty list."""
    raw = {k: player.get(k) for k in MARKET_RAW if isinstance(player.get(k), dict)}
    cut = scrub(raw, MARKET_RAW) if raw else None
    if not cut:
        return None
    row = lambda e: {"name": e.get("displayName"), "quality": _count(e.get("qualityLevel")),
                     "price": _count(e.get("itemPrice")), "quantity": _count(e.get("stackSize")), "result": e.get("resultLabel"), "at": e.get("at")}
    over, stats, bot = cut.get("exchangeOverview") or {}, cut.get("exchangeStats") or {}, cut.get("marketBot")
    items = [{"name": i.get("displayName"), "quality": _count(i.get("qualityLevel")), "listings": _count(i.get("listingCount")),
              "units": _count(i.get("totalUnits")), "lowest": _count(i.get("lowestPrice"))}
             for i in over.get("items", [])[:MAX_ITEMS] if i.get("displayName")]
    exchange = {"listings": _count(stats.get("totalListings")), "playerListings": _count(stats.get("playerListings")),
                "botListings": _count(stats.get("botListings")), "uniqueItems": _count(stats.get("uniqueItems"))}
    total = _count(over.get("itemsTotal"))
    # no total: the number of items held is the total only when the list is shorter than the most a feed carries (so it was read to its end);
    # a list cut at that number has an unknown total, which is "not reported" (None), never the number held (issue 360)
    total = (len(items) if len(items) < MAX_ITEMS else None) if total is None else max(total, len(items))
    if all(v is None for v in exchange.values()) and items and len(items) == total:
        # a feed has the item list only: add it up, but only when the list is the whole exchange
        exchange["listings"] = sum(i["listings"] for i in items) if all(i["listings"] is not None for i in items) else None
        exchange["uniqueItems"] = total
    out = {"exchange": {k: v for k, v in exchange.items() if v is not None} or None,
           "items": items, "itemsTotal": total,
           "itemsAsOf": over.get("evaluatedAt") or None}
    if bot:
        out["bot"] = {"enabled": bot.get("enabled") if isinstance(bot.get("enabled"), bool) else None, "percent": _number(bot.get("buybackPercent")), "basis": bot.get("buybackPriceBasis") or None,
                      "maxBuys": _number(bot.get("maxBuys")), "lastRun": bot.get("evaluatedAt") or None, "status": bot.get("lastRunStatus") or None}
        if isinstance(bot.get("listings"), list):
            out["yours"] = {"listings": [row(e) for e in bot["listings"][:250]], "history": [row(e) for e in (bot.get("history") or [])[:100]],
                            "truncated": bot.get("listingsTruncated") is True}
    if not (out["exchange"] or items or out.get("bot")):
        return None
    return out


def _key(value):
    """A task id as plain digits, or None (an id that is not, or is missing, never joins another row)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value) if isinstance(value, (int, str)) else ""
    return text if re.fullmatch(r"[0-9]{1,20}", text) else None


def _number(value):
    """A number from a number or a numeric text, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,18}(\.[0-9]{1,6})?", value.strip()):
        value = float(value)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return int(value) if float(value).is_integer() else value
    return None


def landsraad_view(raw):
    """The Landsraad section of a dataset from a feed's or console's board, or None when there is no board.

    mine is your contribution to a house; None when the source cannot say (the console has no such route), 0 when it
    can say and you gave nothing."""
    board = scrub(raw, LANDSRAAD_RAW) if isinstance(raw, dict) else None
    if not board or not board.get("tasks"):
        return None
    term = board.get("term") or {}
    rows = board.get("contributions") or []
    given = {}
    for row in rows:
        key, amount = _key(row.get("taskId", row.get("task_id"))), _number(row.get("amount"))
        if key is not None and amount is not None:
            given[key] = given.get(key, 0) + amount
    # known only when the source really sent your contributions: a list that is empty, or has rows we could read
    known = isinstance(raw.get("contributions"), list) and (not raw["contributions"] or bool(given))
    tiers = {}
    for r in board.get("rewards") or []:
        key = _key(r.get("task_id"))
        if key is not None:
            tiers.setdefault(key, []).append({"threshold": _number(r.get("threshold")), "amount": _number(r.get("amount")), "item": r.get("template_id")})
    houses = []
    for t in sorted(board["tasks"], key=lambda t: t.get("board_index") if isinstance(t.get("board_index"), (int, float)) else 10 ** 9)[:MAX_HOUSES]:
        key = _key(t.get("task_id"))
        if key is None:
            continue
        houses.append({"name": t.get("display_name"), "board": t.get("board_index"), "goal": t.get("goal_amount"),
                       "progress": t.get("faction_progress"), "completed": t.get("completed") is True,
                       "winner": t.get("winning_faction") or None, "special": t.get("sysselraad") is True,
                       "mine": (given.get(key, 0) if known else None),
                       "tiers": sorted(({k: v for k, v in x.items() if v is not None} for x in tiers.get(key, [])),
                                       key=lambda x: x.get("threshold", 0) if isinstance(x.get("threshold"), (int, float)) else 0)[:20]})
    view = {"term": {"number": term.get("term_id") if term.get("term_id") is not None else term.get("termId"),
                     "startsAt": term.get("start_time"), "endsAt": term.get("end_time"),
                     "reigningFaction": term.get("reigning_faction") or None, "activeDecree": term.get("active_decree") or None,
                     "electedDecree": term.get("elected_decree") or None, "winningFaction": term.get("winning_faction") or None},
            "houses": houses, "contributionsKnown": known}
    # kept only when the source sent them; an empty list is not kept (it says nothing was read)
    if board.get("terms"):
        view["terms"] = board["terms"][:MAX_TERMS]
    if board.get("decreePool"):
        view["decreePool"] = board["decreePool"]
    if board.get("rotation"):
        view["rotation"] = board["rotation"]
    return view


def scrub(value, spec):
    """value cut down to spec; None if nothing of it is allowed."""
    if spec is True:
        if isinstance(value, str):
            return value[:MAX_TEXT]
        if isinstance(value, float) and not math.isfinite(value):
            return None  # NaN and Infinity are not JSON, and the page could not read them
        return value if isinstance(value, (int, float, bool)) or value is None else None
    if isinstance(spec, dict):
        if not isinstance(value, dict):
            return None
        if not spec:
            return {}
        cut = {k: scrub(value[k], sub) for k, sub in spec.items() if k in value}
        return {k: v for k, v in cut.items() if v is not None or value[k] is None}
    if isinstance(spec, list):
        if not isinstance(value, list):
            return None
        rows = [scrub(row, spec[0]) for row in value[:MAX_ROWS]]
        return [row for row in rows if row is not None]
    return None


def with_console_parts(feed, extra):
    """feed (a console's storage feed) with the player sections the console also gave (console-portal.json).

    The sections are not trusted any more than a feed is: dataset() cuts them with ALLOW like everything else."""
    if (not isinstance(feed, dict) or not isinstance(extra, dict) or not isinstance(extra.get("player"), dict)
            or not isinstance(feed.get("player"), dict)):
        return feed
    player = dict(feed["player"])
    for name, value in extra["player"].items():
        if name == "overview" and isinstance(value, dict) and isinstance(player.get("overview"), dict):
            player["overview"] = {**player["overview"], **value}
        else:
            player[name] = value
    merged = {**feed, "player": player}
    if "playtimeSeconds" in extra:
        merged["playtimeSeconds"] = extra["playtimeSeconds"]
    return merged


def dataset(feed, config, number, label, console=None, allow=None):
    """One character's dataset from its feed, or raise ValueError. feed may be wrapped ({player}) or bare.
    console: the character's numbers from the console, or None. allow: the allow-list to cut with (default ALLOW)."""
    allow = ALLOW if allow is None else allow
    if not isinstance(feed, dict):
        raise ValueError("the feed is not a JSON object")
    wrapped = isinstance(feed.get("player"), dict)
    player = feed["player"] if wrapped else feed
    top = feed if wrapped else {}
    cut = {name: scrub(player[name], spec) for name, spec in allow.items() if name in player}
    cut = {k: v for k, v in cut.items() if v is not None}
    board = landsraad_view(player.get("landsraad"))
    if board:
        cut["landsraad"] = board
    market = market_view(player)
    if market:
        cut["market"] = market
    motd = ((player.get("serverInfo") or {}).get("messageOfTheDay") if isinstance(player.get("serverInfo"), dict) else None)
    kept = (cut.get("serverInfo") or {}).get("messageOfTheDay") if isinstance(cut.get("serverInfo"), dict) else None
    if isinstance(motd, dict) and isinstance(motd.get("message"), str) and len(motd["message"]) > MAX_TEXT and isinstance(kept, dict):
        kept["messageCut"] = True  # the page says the message was cut, not that it ends here
    own = scrub(console, CONSOLE) if isinstance(console, dict) else None
    if own:
        cut["console"] = own
    overview = cut.setdefault("overview", {})
    character = overview.get("characterName") or (config.get("character") or "").strip()
    overview["characterName"] = character or "Character %d" % number
    server = top.get("server") if isinstance(top.get("server"), dict) else {}
    name = (config.get("label") or "").strip() or str(server.get("name") or (cut.get("serverInfo") or {}).get("name") or "") or label
    observed = top.get("observedAt")
    playtime = top.get("playtimeSeconds")
    if isinstance(playtime, float) and not math.isfinite(playtime):
        playtime = None
    return {"schema": SCHEMA,
            "server": {"name": name[:MAX_TEXT]},
            "person": (config.get("person") or "").strip()[:40] or None,
            "observedAt": observed if isinstance(observed, str) else "",
            "playtimeSeconds": playtime if isinstance(playtime, (int, float)) and not isinstance(playtime, bool) else None,
            "mapEnabled": False,  # positions are no longer kept, so there is no map to show (a page that still asks gets "no")
            "player": cut}


def console_numbers(server, problems):
    """The numbers fetch_servers.py saved from the console for this server, or None (none yet is not a problem)."""
    path = servers.console_player_path(server)
    if not path or not os.path.isfile(path):
        return None
    try:
        if os.path.getsize(path) > 1 << 20:
            raise ValueError("the file is larger than 1 MB")
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError, RecursionError) as e:
        problems.append("%s: console-player.json not usable, so level and vitals are left out (%s)" % (server["name"], e))
        return None


def console_parts(server, problems):
    """The player sections fetch_servers.py saved from the console for this server (console-portal.json), or None."""
    path = servers.console_portal_path(server)
    if not path or not os.path.isfile(path):
        return None
    try:
        if os.path.getsize(path) > 8 << 20:
            raise ValueError("the file is larger than 8 MB")
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError, RecursionError) as e:
        problems.append("%s: console-portal.json not usable, so the character tabs are left out (%s)" % (server["name"], e))
        return None


def server_feed(server, problems):
    """The feed to cut for this server (its portal feed, else its console feed with the console's parts), or None
    after saying why in problems."""
    path = servers.portal_feed_path(server)
    # a storage-only server (api without a portal block) still shows up, with what the console gives
    if not path or not os.path.isfile(path):  # no player feed (yet): the console's feed.json still gives a character
        path = os.path.join(server["folder"], "feed.json")
    if not os.path.isfile(path):
        problems.append("%s: no feed saved yet, no portal data" % server["name"])
        return None
    if os.path.getsize(path) > MAX_FEED:
        raise ValueError("the feed is larger than %d MB" % (MAX_FEED >> 20))
    with open(path, encoding="utf-8-sig") as f:
        feed = json.load(f)
    if path == os.path.join(server["folder"], "feed.json") and servers.console_portal_path(server):
        feed = with_console_parts(feed, console_parts(server, problems))
    return feed


def build_all(root, out, now=None, problems=None):
    """Write every usable server's dataset and the profile. Returns the number of datasets."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    found, bad = servers.load(root)
    problems = [] if problems is None else problems
    problems.extend(bad)
    entries = []
    for number, server in enumerate(found, 1):
        try:
            feed = server_feed(server, problems)
            if feed is None:
                continue
            entries.append(dataset(feed, server["config"], number, "Server %d" % number, console_numbers(server, problems)))
        except (OSError, ValueError, RecursionError) as e:
            problems.append("%s: feed not usable for the portal (%s: %s)" % (server["name"], type(e).__name__, e))
    os.makedirs(out, exist_ok=True)
    keep = set()
    listed = []
    for n, entry in enumerate(entries, 1):
        name = "d%d.json" % n
        fetch_feed.write_atomic(os.path.join(out, name), json.dumps(entry, indent=1, allow_nan=False).encode("utf-8"))
        keep.add(name)
        listed.append({"id": "d%d" % n, "file": name})
    profile = {"schema": SCHEMA, "generated": now.isoformat(timespec="seconds"), "datasets": listed}
    fetch_feed.write_atomic(os.path.join(out, "profile.json"), json.dumps(profile, indent=1).encode("utf-8"))
    for leftover in os.listdir(out):  # only files this tool names: d<number>.json
        if re.fullmatch(r"d[0-9]+\.json", leftover) and leftover not in keep:
            os.remove(os.path.join(out, leftover))
    return len(listed)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join("data", "servers"))
    ap.add_argument("--out", default=os.path.join("data", "portal"))
    a = ap.parse_args(argv)
    problems = []
    count = build_all(a.root, a.out, problems=problems)
    for problem in problems:
        print("WARNING:", problem, file=sys.stderr)
    print("%d character%s written to %s" % (count, "" if count == 1 else "s", a.out))
    sys.exit(0 if count else 1)


if __name__ == "__main__":
    main()
