"""A stand-in for a Dune console on localhost, with made-up bases and boxes."""
import copy, json, ssl, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

KEY = "dak_test_made-up-key"

BASES = [
    {"base_id": 5, "name": "Example Base A", "map": "HaggaBasin", "owner_name": "Tester", "partition_id": 1,
     "partitionMap": "Survival_1", "shared_with": [{"name": "SomeoneElse"}], "x": 1, "y": 2, "z": 3},
    {"base_id": 6, "name": "Totem_Patent", "map": "HaggaBasin", "owner_name": "tester", "partition_id": 2,
     "partitionMap": "Survival_1"},
    {"base_id": 7, "name": "Leftover Base", "map": "HaggaBasin", "owner_name": "Tester", "partition_id": 0,
     "partitionMap": ""},
    {"base_id": 8, "name": "Neighbour Base", "map": "HaggaBasin", "owner_name": "Other", "partition_id": 1,
     "partitionMap": "Survival_1"},
]
BOXES = {
    5: [{"placeableId": "987601", "name": "Refined Out", "typeName": "Medium Storage",
         "items": [{"templateId": "Oil", "quantity": 12}]},
        {"placeableId": "987602", "name": "", "typeName": "Storage Container", "items": []}],
    6: [{"placeableId": "987603", "name": "", "typeName": "Storage Container",
         "items": [{"templateId": "Blade", "quantity": 1}]}],
}
SLOTS = {
    "987601": [{"templateId": "Oil", "quantity": 7, "qualityLevel": 0},
               {"templateId": "Oil", "quantity": 5, "qualityLevel": 0}],
    "987603": [{"templateId": "Blade", "quantity": 1, "qualityLevel": 3}],
}
# The platform id a real console puts on the player profile, as made-up text built from parts (never a real id).
STEAM_TEST_ID = "7656119" + "0123456789"
PLAYER_ROUTES = {
    "progression": {"capabilities": {"progression": True}, "xp": "229266", "level": 189,
                    "totalSkillPoints": "194", "unspentSkillPoints": "6"},
    "vitals": {"capabilities": {"vitals": True}, "currentHealth": "260.0", "maxHealth": 260, "maxHealthEstimated": True,
               "hydration": 100, "maxHydration": 100, "spiceAddictionLevel": 0, "maxSpiceAddictionLevel": 10,
               "coldLevel": 41.5, "maxColdLevel": 100, "maxColdLevelEstimated": True, "frostbiteStage": 1, "frostbiteStageName": "Chilled",
               "frostbiteStacks": 2, "frostbiteThresholds": [0.33, 0.7], "heatExhaustion": 12.5, "maxHeatExhaustion": 100, "sunstroke": False,
               "actorId": "NOT-COPIED"},
    "intel": {"capabilities": {"intel": True}, "intel": "2125", "maxIntel": 2779},
    "solaris-coin": {"capabilities": {"solarisCoin": True}, "total": 0},
    "processed-ice": {"capabilities": {"processedIce": True}, "total": "12345"},
    "currency": {"capabilities": {"currency": True}, "rows": [
        {"currency_id": 1, "balance": "100097031961", "label": "Solari Credit"},
        {"currency_id": 2, "balance": "100063230", "label": "House Credit"},
        {"currency_id": 3, "balance": 5, "label": "Scrip"}]},
}
# What the character's tabs read (marker texts that must never reach a dataset are spelled NOT-COPIED).
TAB_ROUTES = {
    "": {"capabilities": {"inventory": True}, "player": {
        "actor_id": "501", "account_id": "NOT-COPIED", "fls_id": "NOT-COPIED", "character_name": "Tester", "map": "HaggaBasin",
        "platform_id": STEAM_TEST_ID, "platform_name": "Steam",
        "online_status": "Offline", "faction": "Atreides", "faction_assigned": True, "guild": "Example Guild"}},
    "position": {"capabilities": {"position": True}, "position": {"actor_id": "NOT-COPIED", "map": "HaggaBasin", "serial": "NOT-COPIED",
                                                                  "x": 1000.5, "y": -2000, "z": 30, "yaw": 1}},
    "specs": {"capabilities": {"specs": True}, "unspentPoints": 3, "rows": [
        {"player_id": 1, "track_type": "Combat", "xp_amount": 5000, "level": 12, "keystone_count": 4, "keystone_total": 41,
         "keystones": [{"name": "Keystone One", "owned": True}, {"name": "Keystone Two", "owned": False}]},
        {"player_id": 1, "track_type": "Crafting", "xp_amount": 100, "level": 2, "keystone_count": 0, "keystone_total": 41}],
        "skillModules": [{"module_id": "Skills.Ability.AssaultSeeker", "skill_points_spent": 6, "level": 3, "max_level": 3},
                         {"module_id": "Skills.Passive.IronGrip", "skill_points_spent": 0, "level": 0, "max_level": 5},
                         {"module_id": "../NOT-COPIED", "level": 1, "max_level": 1}]},
    "inventory": {"capabilities": {"inventory": True}, "maxSlots": 40, "maxVolume": 225, "rows": [
        {"id": "NOT-COPIED", "template_id": "Oil", "item_name": "Spice Oil", "category": "Resources", "source": "x", "stack_size": 12,
         "quality_level": 0, "position_index": 3, "inventory_id": "NOT-COPIED", "inventory_type": 0, "current_durability": None,
         "max_durability": None, "augments": ["T1_Augment_Test", "../NOT-COPIED", 5]},
        {"id": "NOT-COPIED", "template_id": "Blade", "item_name": "", "category": "Weapons", "stack_size": 1, "quality_level": 3,
         "position_index": 0, "inventory_id": "NOT-COPIED", "inventory_type": 1, "current_durability": "87.5", "max_durability": 100},
        {"template_id": "Pistol", "item_name": "", "category": "Weapons", "stack_size": 1, "quality_level": 2, "position_index": 1, "inventory_type": 15},
        {"template_id": "Plan", "stack_size": 1, "inventory_type": 30}, {"template_id": "", "stack_size": 5}]},
    "crafting-recipes": {"capabilities": {"craftingRecipes": True}, "player": {"actorId": "NOT-COPIED"}, "rows": [
        {"recipeId": "Schematic_Buggy", "displayName": "Buggy", "category": "Vehicles", "source": "Schematics", "qualityLevel": 0, "unlocked": True},
        {"recipeId": "Schematic_Rifle", "displayName": "Rifle", "category": "Combat", "source": "Schematics", "qualityLevel": 0, "unlocked": False},
        {"recipeId": "Totem_Patent", "displayName": "Totem", "category": "Construction", "source": "Building Patents", "qualityLevel": 0, "unlocked": True}]},
    "building-unlocks": {"capabilities": {"buildingUnlockOwnership": True, "buildingUnlockPending": True}, "rows": [
        {"id": "SetA", "itemId": "SetA", "name": "Atreides Set", "category": "Buildings", "source": "x", "image": "/NOT-COPIED.png", "group": "Houses", "status": "Owned"},
        {"id": "SetB", "itemId": "SetB", "name": "Harkonnen Set", "group": "Houses", "status": "Pending"},
        {"id": "SetC", "itemId": "SetC", "name": "Ixian Set", "group": "Houses", "status": "Available"}]},
    "research-items": {"capabilities": {"researchItems": True}, "player": {"actorId": "NOT-COPIED"}, "rows": [
        {"itemKey": "Sandbike_Mk1", "displayName": "Sandbike Mk1", "category": "Vehicles", "productGroup": "Sandbike", "type": "Vehicle",
         "unlockedState": "Purchased", "isNew": False, "recipeId": "NOT-COPIED", "unlockId": "NOT-COPIED", "researchPurchased": True,
         "needsUnlockRepair": False, "unlocked": True},
        {"itemKey": "Stillsuit_Mk2", "displayName": "Stillsuit Mk2", "category": "Water Discipline", "productGroup": "Stillsuit", "type": "Armor",
         "unlockedState": "Purchased", "isNew": True, "researchPurchased": True, "needsUnlockRepair": True, "unlocked": False},
        {"itemKey": "Rifle_Mk3", "displayName": "Rifle Mk3", "category": "Combat", "unlockedState": "Missing", "researchPurchased": False,
         "needsUnlockRepair": False, "unlocked": False}]},
    "journey": {"capabilities": {"journey": True}, "player": {"actorId": "NOT-COPIED"}, "rows": {
        "story": [{"id": "DA_MQ_Intro", "name": "Intro", "rawName": "DA_MQ_Intro", "category": "Story", "depth": 0, "parentId": "", "status": "Complete",
                   "complete": True, "revealed": True, "pendingReward": True, "tags": 3, "dependency": ""},
                  {"id": "DA_MQ_Next", "name": "Next", "rawName": "DA_MQ_Next", "category": "Story", "depth": 1, "parentId": "DA_MQ_Intro",
                   "status": "Revealed", "complete": False, "revealed": True, "pendingReward": False, "tags": 1, "dependency": "DA_MQ_Intro"},
                  {"id": "DA_MQ_Later", "name": "Later", "rawName": "DA_MQ_Later", "category": "Story", "depth": 1, "parentId": "DA_MQ_Intro",
                   "status": "Incomplete", "complete": False, "revealed": False, "pendingReward": False, "tags": 0}],
        "contract": [{"id": "DA_CT_One", "name": "One", "rawName": "One", "category": "Contract", "depth": 0, "status": "Complete", "complete": True}],
        "codex": [], "tutorial": [{"id": "9", "name": "Move", "rawName": "Move", "category": "Tutorial", "depth": 0, "parentId": "", "status": "Complete",
                                   "complete": True, "state": 2, "tags": 0},
                                  {"id": "10", "name": "Fight", "rawName": "Fight", "category": "Tutorial", "depth": 0, "parentId": "", "status": "Not Started",
                                   "complete": False, "state": None, "tags": 0}]}},
    "customizations": {"capabilities": {"customizationOwnership": True, "customizationPending": True}, "libraryAvailable": True, "libraryCount": 3,
        "groups": [{"id": "NOT-COPIED", "name": "Atreides", "count": 2}, {"id": "NOT-COPIED", "name": "Smuggler", "count": 1}], "rows": [
        {"id": "NOT-COPIED", "itemId": "AtreHelmet", "name": "Atreides Helmet", "group": "Atreides", "groupId": "NOT-COPIED", "image": "/NOT-COPIED.png", "status": "Unlocked"},
        {"id": "NOT-COPIED", "itemId": "AtreTop", "name": "Atreides Top", "group": "Atreides", "groupId": "NOT-COPIED", "status": "Available"},
        {"id": "NOT-COPIED", "itemId": "SmugBoots", "name": "Smuggler Boots", "group": "Smuggler", "groupId": "NOT-COPIED", "status": "Pending"}]},
    "factions": {"capabilities": {"factions": True, "factionNames": True, "factionRanks": True},
                 "player": {"actorId": "NOT-COPIED", "controllerId": "NOT-COPIED"}, "rows": [
        {"faction_id": "NOT-COPIED", "faction_name": "Atreides", "reputation_amount": 4200, "estimated_rank": 3,
         "current_rank_limit": 2, "reputation_in_sync": True, "component_reputation_amount": 4200},
        {"faction_id": "NOT-COPIED", "faction_name": "Harkonnen", "reputation_amount": "0", "estimated_rank": 0}]},
    "vehicles": {"capabilities": {"vehicles": True}, "rows": [
        {"id": "4001", "name": "Sand Hopper", "type": "Buggy", "owner": "Tester", "relationship": "Owner", "condition_percent": 90,
         "condition_estimated": True, "fuel_percent": None, "map": "HaggaBasin", "x": "5000.5", "y": 6000, "z": "NOT-COPIED", "shared_with": [{"name": "NOT-COPIED"}]},
        {"id": "NOT-COPIED", "name": "Borrowed", "type": "Scout Ornithopter", "owner": "SomeoneElse", "relationship": "Co-owner",
         "condition_percent": 10, "fuel_percent": 5, "map": "HaggaBasin"}]},
    "bases": {"capabilities": {"bases": True}, "rows": [
        {"base_id": "5", "name": "Example Base A", "base_type": "Advanced Sub-Fief", "owner_name": "NOT-COPIED", "relationship": "Owner",
         "map": "HaggaBasin", "partition_id": 1, "partitionMap": "Survival_1", "piece_count": 1192, "placeable_count": 120,
         "generatorCount": 16, "fuelCells": 5882, "generatorRuntimeSeconds": 1303200, "generatorFuelCapacity": 9600, "generatorFuelCapacityComplete": False, "x": "-98000.25", "y": 45000, "z": "NOT-COPIED", "shared_with": [{"name": "NOT-COPIED"}]},
        {"base_id": "9", "name": "Totem_Patent", "base_type": "Fief", "relationship": "Owner", "map": "HaggaBasin",
         "partition_id": 2, "partitionMap": "Survival_1", "piece_count": 4},
        {"base_id": "7", "name": "Leftover Base", "relationship": "Owner", "partition_id": 0, "partitionMap": ""},
        {"base_id": "8", "name": "Neighbour Base", "relationship": "Co-owner", "partition_id": 1, "partitionMap": "Survival_1"}]},
}
LANDSRAAD = {"capabilities": {"landsraad": True, "playerContributions": True},
             "term": {"term_id": "52", "start_time": "2026-11-24 09:55:00.154188+00", "end_time": "2026-12-01 09:55:00+00", "test_term": False,
                      "reigning_faction": "Atreides", "active_decree": "SpecialVendorActive_Armor", "elected_decree": "", "winning_faction": ""},
             "decrees": [{"id": "1", "name": "NOT-COPIED", "weight": 1.5}],
             "tasks": [{"task_id": "484", "board_index": 1, "house_name": "DA_HouseNOT-COPIED", "display_name": "Lindaren", "goal_amount": 7000,
                        "completed": False, "winning_faction": "", "sysselraad": False, "faction_progress": 10},
                       {"task_id": "483", "board_index": 0, "house_name": "x", "display_name": "Atrea", "goal_amount": 5000,
                        "completed": True, "winning_faction": "Atreides", "sysselraad": False, "faction_progress": 5000}],
             "rewards": [{"row_locator": "NOT-COPIED", "task_id": "484", "threshold": 500, "template_id": "T6RangeFinder", "amount": 25},
                         {"row_locator": "NOT-COPIED", "task_id": "484", "threshold": 250, "template_id": "SpiceMelange", "amount": 5}]}
# what the console's terms and decrees routes answer (final key names; no key ends in "id"); the names are made up
LANDSRAAD_TERMS = {"capabilities": {"landsraad": True, "terms": True, "factionContributions": True}, "limit": 12, "terms": [
    {"number": 52, "current": True, "startTime": "2026-11-24 09:55:00.154188+00", "endTime": "2026-12-01 09:55:00+00", "testTerm": False,
     "reigningFaction": "Atreides", "activeDecree": "SpecialVendorActive_Armor", "electedDecree": None, "winningFaction": None,
     "houseCount": 25, "housesCompleted": 7,
     "factions": [{"name": "Atreides", "progress": 52000, "housesWon": 4}, {"name": "Harkonnen", "progress": 31000, "housesWon": 3}],
     "houses": [{"name": "Lindaren", "completed": False, "winningFaction": None}, {"name": "Atrea", "completed": True, "winningFaction": "Atreides"}]},
    {"number": 51, "current": False, "startTime": "2026-11-17 09:55:00+00", "endTime": "2026-11-24 09:55:00+00", "testTerm": False,
     "reigningFaction": "Harkonnen", "activeDecree": "MeleeDamageIncreased", "electedDecree": "SpecialVendorActive_Armor", "winningFaction": "Harkonnen",
     "houseCount": 25, "housesCompleted": 25,
     "factions": [{"name": "Atreides", "progress": 90000, "housesWon": 11}, {"name": "Harkonnen", "progress": 120000, "housesWon": 14}],
     "houses": [{"name": "Lindaren", "completed": True, "winningFaction": "Harkonnen"}]}]}
LANDSRAAD_DECREES = {"capabilities": {"landsraad": True, "decrees": True, "rotation": True}, "term": 52,
                     "rotation": ["SpecialVendorActive_Armor", "MeleeDamageIncreased"], "decrees": [
    {"name": "SpecialVendorActive_Armor", "weight": 1.5, "disabled": False, "inRotation": True, "active": True, "elected": False},
    {"name": "MeleeDamageIncreased", "weight": 1, "disabled": False, "inRotation": True, "active": False, "elected": False},
    {"name": "FavoredSurvivors", "weight": 1, "disabled": True, "inRotation": False, "active": False, "elected": False}]}
EXCHANGE_STATS = {"capabilities": {"exchange": True}, "totalListings": 40, "botListings": 9, "playerListings": 31, "uniqueItems": 3, "extra": "NOT-COPIED"}
EXCHANGE_BUYBACK = {"capabilities": {"exchangeMarket": True}, "plan": "NOT-COPIED", "buyback": {
    "enabled": True, "intervalMinutes": 30, "exchangeId": "NOT-COPIED-ID", "buybackPercent": 60, "buybackPriceBasis": "lowest_price",
    "maxBuys": 25, "lastRunAt": "2026-11-30 08:30:00+00", "lastRunStatus": "ok", "lastRunDetail": "NOT-COPIED-DETAIL"}}


def exchange_rows(count):
    return [{"template_id": "NOT-COPIED-%d" % n, "quality_level": 2, "display_name": "Item %d" % n, "category": "x", "tier": 1, "lowest_price": 10 + n,
             "total_stock": 100 + n, "npc_stock": 0, "listing_count": 1 + n % 3, "icon": "NOT-COPIED"} for n in range(count)]


GUILDS = [{"guild_id": "77", "guild_name": "Example Guild", "member_count": 3, "guild_description": "NOT-COPIED"},
          {"guild_id": "78", "guild_name": "Example Guild Two", "member_count": 9}]
GUILD_MEMBERS = [{"character_name": "Tester", "player_id": "NOT-COPIED", "role_id": 1},
                 {"character_name": "Friend One", "player_id": "NOT-COPIED", "role_id": 3}]
GUILD_MEMBERS_BY_GUILD = {"77": GUILD_MEMBERS}  # guild id -> the rows of its member route (a test may patch more in)
TABLE = ("DIMENSION  DISPLAY NAME    PASSWORD\n"
         "0          Sietch Example  (unset)\n"
         "1          Sietch Sample   (set)\n")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # connections stay open, as on a real console

    def setup(self):
        super().setup()
        self.server.console.connections += 1

    def log_message(self, *args):
        pass

    def reply(self, status, body, headers=()):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
        if self.server.console.hang_up:  # close without saying so, like an idle timeout
            self.close_connection = True

    def do_GET(self):
        console = self.server.console
        console.requests.append((self.command, self.path))
        if self.headers.get("Authorization") != "Bearer " + KEY:
            return self.reply(401, {"error": "Invalid API key."})
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        for key in (self.path, url.path):  # one exact request, or every request to a path
            if key in console.override:
                return self.reply(*console.override[key])
        if console.limit_once:
            console.limit_once = False
            return self.reply(429, {}, [("retry-after", "3")])
        found = url.path.strip("/").split("/")
        if found == ["api", "players", "deleted-characters"]:  # never a character's tab: a console without the route answers 404
            if console.deleted is None:
                return self.reply(404, {})
            return self.reply(*console.deleted) if isinstance(console.deleted, tuple) else self.reply(200, console.deleted)
        if len(found) == 4 and found[:2] == ["api", "vehicles"] and found[3] == "storage" and found[2] in console.vehicle_storage:
            answer = console.vehicle_storage[found[2]]
            return self.reply(*answer) if isinstance(answer, tuple) else self.reply(200, answer)
        if len(found) == 4 and found[:2] == ["api", "bases"] and found[3] == "water" and found[2] in console.water:
            return self.reply(*console.water[found[2]]) if isinstance(console.water[found[2]], tuple) else self.reply(200, console.water[found[2]])
        if url.path == "/api/bases":  # two to a page, and no total count
            page = int(query["page"])
            return self.reply(200, {"capabilities": {"bases": True}, "rows": console.bases[page * 2:page * 2 + 2]})
        if url.path == "/api/bases/permission-candidates":  # every character whose name holds q
            wanted = query.get("q", "").lower()
            return self.reply(200, {"supported": True, "rows": [
                {"playerId": player, "name": name} for player, name in console.characters if wanted in name.lower()]})
        if url.path == "/api/server/status":
            if console.title is None:
                return self.reply(403, {"error": "This key may not do that."})
            return self.reply(200, {"schemaVersion": 1, "ok": True, "stdout": "",
                                    "data": {"summary": {"title": console.title, "overall": "Ready", "region": "Europe", "mode": "Survival",
                                                         "serverIp": "NOT-COPIED-IP", "battlegroup": "NOT-COPIED-BG",
                                                         "population": {"current": 3, "capacity": 40}},
                                             "listeners": [{"name": "NOT-COPIED-LISTENER", "port": 7777}],
                                             "containers": [{"name": "NOT-COPIED-CONTAINER", "status": "up"}],
                                             "gameServers": [{"map": "Survival_1", "status": "Ready", "uptime": "2d 4h"},
                                                             {"map": "DeepDesert_1", "status": "Starting", "uptime": ""}]}})
        if url.path == "/api/sietches/dimensions":
            # row for row: the table's names belong to partitions 1 and 2
            return self.reply(200, {"exitCode": 0, "stderr": "",
                                    "stdout": "1\n2\n" if query.get("ids") else TABLE})
        parts = url.path.strip("/").split("/")
        if parts[:2] == ["api", "players"] and console.players is not None:  # the character's own numbers
            if parts[2:] == ["search"]:
                wanted = query.get("q", "").lower()
                console.searches.append(wanted)
                found = [(actor, name) for actor, name in console.players if wanted in name.lower()]
                # like the real console: at most search_cap rows whatever page or pageSize says, and the counts it holds
                return self.reply(200, dict({"capabilities": {"players": True}} if console.omit_totals else {"capabilities": {"players": True}, "totalCount": len(found), "totalPlayers": len(console.players)}, rows=[
                    dict({"actor_id": actor, "character_name": name, "fls_id": "NOT-COPIED", "last_seen": "2026-11-29 12:34:56.789+00",
                          "online_status": "Offline", "total_playtime_seconds": "7200"},
                         **({"account_id": console.account_ids[actor]} if actor in console.account_ids else {}))  # the real console's row carries it; the default rows do not
                    for actor, name in found[:console.search_cap]]))
            if len(parts) == 4 and parts[3] in PLAYER_ROUTES:
                return self.reply(200, PLAYER_ROUTES[parts[3]])
            if len(parts) in (3, 4) and (parts[3] if len(parts) == 4 else "") in TAB_ROUTES and console.tabs:
                console.tab_queries.append((parts[3] if len(parts) == 4 else "", query))
                route = parts[3] if len(parts) == 4 else ""
                body = console.actor_tabs.get(parts[2], {}).get(route, TAB_ROUTES[route])  # one character's own answer, when a test gives it
                if len(parts) == 3 and parts[2] in console.platforms:  # this character's own platform fields (None leaves one out)
                    body = copy.deepcopy(body)
                    body["player"]["actor_id"] = parts[2]  # the profile says whose it is
                    body["player"].update(console.platforms[parts[2]])
                    body["player"] = {k: v for k, v in body["player"].items() if v is not None}
                return self.reply(200, body)
        if url.path == "/api/exchange/stats" and console.tabs:
            return self.reply(200, EXCHANGE_STATS)
        if url.path == "/api/exchange/market" and console.tabs:
            return self.reply(200, EXCHANGE_BUYBACK)
        if url.path == "/api/exchange/items" and console.tabs:
            page, size = int(query.get("page", 0)), int(query.get("pageSize", 50))
            rows = exchange_rows(console.exchange_items)
            console.tab_queries.append(("exchange-items", query))
            return self.reply(200, {"capabilities": {"exchange": True}, "rows": rows[page * size:(page + 1) * size], "totalCount": len(rows), "totalItems": len(rows), "categories": []})
        if parts == ["api", "admin", "landsraad"] and console.tabs:
            return self.reply(200, LANDSRAAD)
        if parts == ["api", "admin", "landsraad", "terms"] and console.tabs:
            console.tab_queries.append(("landsraad-terms", query))
            return self.reply(200, LANDSRAAD_TERMS)
        if parts == ["api", "admin", "landsraad", "decrees"] and console.tabs:
            return self.reply(200, LANDSRAAD_DECREES)
        if parts == ["api", "guilds"] and console.tabs:
            wanted = query.get("q", "").lower()
            return self.reply(200, {"capabilities": {"guilds": True}, "rows": [g for g in GUILDS if wanted in g["guild_name"].lower()]})
        if parts[:2] == ["api", "guilds"] and parts[3:] == ["members"] and console.tabs and parts[2] in GUILD_MEMBERS_BY_GUILD:
            return self.reply(200, {"capabilities": {"guildMembers": True}, "rows": GUILD_MEMBERS_BY_GUILD[parts[2]]})
        if parts[:2] == ["api", "bases"] and parts[3:] == ["permissions"]:
            base_id = int(parts[2])
            entries = [{"playerId": player, "name": "Made Up", "rank": rank, "label": "x", "canonical": True}
                       for player, rank in console.rosters.get(base_id, [])]
            return self.reply(200, {"supported": True, "baseId": base_id, "claimed": bool(entries),
                                    "entries": entries})
        if parts[:2] == ["api", "bases"] and parts[3] == "inventory":
            return self.reply(200, {"supported": True, "containers": BOXES.get(int(parts[2]), [])})
        if parts[:2] == ["api", "bases"] and parts[3] == "containers":
            if parts[4] not in SLOTS:
                return self.reply(200, {"supported": True, "found": False, "inventories": []})
            return self.reply(200, {"supported": True, "found": True, "inventories": [{"slots": SLOTS[parts[4]]}]})
        self.reply(404, {})

    def refuse(self):
        self.server.console.requests.append((self.command, self.path))
        self.reply(405, {})

    do_POST = do_PUT = do_PATCH = do_DELETE = refuse


class FakeConsole:
    def __init__(self, certificate=None, key_file=None):
        self.requests, self.override, self.limit_once, self.bases = [], {}, False, list(BASES)
        self.connections, self.hang_up, self.title = 0, False, None  # title: what the status answer says
        self.players = None  # [(actor id, character name)] once the players routes are switched on
        self.search_cap = 50  # rows one player search answers at most (the real console ignores paging)
        self.account_ids = {}  # actor id -> account number to put in that character's search row (none by default)
        self.omit_totals = False  # a console that gives no counts
        self.searches = []  # the search texts asked, in order
        self.exchange_items = 3
        self.vehicle_storage = {}  # vehicle id (text) -> the answer of that vehicle's cargo route (or a (status, body) pair)
        self.water = {}  # base id (text) -> the answer of that base's water route (or a (status, body) pair)
        self.deleted = None  # the answer of the deleted-characters route (or a (status, body) pair); None: the route does not exist
        self.platforms = {}  # actor id -> fields that replace the profile's platform_id / platform_name for that character
        self.actor_tabs = {}  # actor id -> {route ("" is the profile) -> answer}: replaces the shared TAB_ROUTES answer for that character
        self.tabs, self.tab_queries = False, []  # tabs: also answer the profile, position, specs, vehicles, bases and guild routes
        self.characters = [("101", "Tester"), ("102", "Other"), ("103", "Tester Two")]
        # who may use each base: (player id, rank), rank 1 being the owner
        self.rosters = {5: [("101", 1), ("102", 2)], 6: [("101", 1)], 7: [("101", 1)], 8: [("102", 1)]}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.console = self
        self.server.handle_error = lambda *args: None
        if certificate:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certificate, key_file)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "%s://127.0.0.1:%d" % ("https" if certificate else "http", self.server.server_address[1])

    def close(self):
        self.server.shutdown()
        self.server.server_close()
