"""Phase B of the hosted portal: per-player datasets with the stricter allow-list, and the two-player leak test.

Every marker below is built from parts so that no public-safety scan reads it as real.
"""
import contextlib, copy, io, json, os, re, secrets, shutil, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_hosted, build_portal  # noqa: E402


def feed(tag, n):
    """A feed full of markers that belong to player `tag` only: own values (shown) and other people's values (never)."""
    return {"server": {"name": "Example Server"}, "observedAt": "2026-11-30T10:00:00Z", "playtimeSeconds": 3600, "mapEnabled": True,
            "player": {
                "steamId": tag + "-steam", "accountId": tag + "-acct",
                "overview": {"characterName": "Char" + tag, "level": 5, "faction": "Atreides", "guild": "Guild" + tag, "online": True,
                             "map": "Hagga Basin", "x": 100 + n, "y": 200 + n, "z": 7000 + n, "steamId": tag + "-steam"},
                "wallet": {"solaris": 1000 + n, "intel": 10 + n},
                "vehicles": [{"id": tag + "-veh", "type": "Buggy", "name": "Veh" + tag, "ownership": "Owned", "condition_percent": 50,
                              "fuel_percent": 60, "map": "Hagga Basin", "x": 300 + n, "y": 400 + n, "z": 1}],
                "bases": [{"id": tag + "-base", "name": "Base" + tag, "type": "Permanent base", "ownership": "Owned", "buildingCount": 10,
                           "x": 500 + n, "y": 600 + n, "z": 2, "permissions": [tag + "-perm"], "shared_with": [{"name": "Friend" + tag}]}],
                "guild": {"name": "Guild" + tag, "role": "Leader", "membershipCount": 3,
                          "members": [{"name": "MateA" + tag, "role": "Officer" + tag, "level": 40 + n, "status": "Online" + tag,
                                       "id": tag + "-mid", "lastSeen": "seen" + tag},
                                      {"name": "MateB" + tag, "role": "Member", "level": 3, "status": "Offline"}],
                          "onlineMembers": ["MateA" + tag]},
                "serverInfo": {"name": "Example Server", "transfers": {"worldClosingSoon": False}},
            }}


# What belongs to one player only, as text that could be found in the other's file.
def markers(tag):
    return ["Char" + tag, "Guild" + tag, "Veh" + tag, "Base" + tag, "MateA" + tag, "MateB" + tag, "Officer" + tag, "Online" + tag,
            "seen" + tag, "Friend" + tag, tag + "-steam", tag + "-acct", tag + "-veh", tag + "-base", tag + "-perm", tag + "-mid"]


class Hosted(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work)
        self.root, self.out = os.path.join(self.work, "servers"), os.path.join(self.work, "hosted")
        os.mkdir(self.root)

    def add(self, name, value, config=None):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        with open(os.path.join(folder, "server.json"), "w", encoding="utf-8") as f:
            json.dump(config or {"source": "file"}, f)
        with open(os.path.join(folder, "feed.json"), "w", encoding="utf-8") as f:
            json.dump(value, f)

    def build(self, wanted):
        problems = []
        count = build_hosted.build(self.root, self.out, wanted, problems=problems)
        return count, problems

    def index_rows(self):
        with open(os.path.join(self.out, "index.json"), encoding="utf-8") as f:
            return json.load(f)["players"]

    def files(self):
        """The live rows of index.json (a row marked revoked has no file) and their file texts, by label."""
        rows = [r for r in self.index_rows() if not r.get("revoked")]
        out = {}
        for r in rows:
            with open(os.path.join(self.out, r["file"]), encoding="utf-8") as f:
                out[r["label"]] = f.read()
        return rows, out

    def test_two_players_never_see_a_trace_of_each_other(self):
        # the other player is INSIDE alpha's feed: a guild mate, a co-owner, the owner of a shared base, a care package kit name
        alpha = feed("Aaa", 1)
        alpha["player"]["guild"]["members"].append({"name": "CharBbb", "role": "OfficerBbb", "level": 99, "status": "OnlineBbb", "id": "Bbb-mid"})
        alpha["player"]["guild"]["onlineMembers"].append("CharBbb")
        alpha["player"]["bases"].append({"id": "Bbb-base", "name": "BaseBbb", "type": "Permanent base", "ownership": "Shared",
                                         "x": 501, "y": 601, "permissions": ["Bbb-perm"], "shared_with": [{"name": "CharBbb"}]})
        alpha["player"]["bases"][0]["shared_with"] = [{"name": "CharBbb"}]
        alpha["player"]["vehicles"] += [{"id": "Bbb-veh", "type": "Buggy", "name": "VehBbb", "ownership": "Shared", "x": 1, "y": 2},
                                        {"id": "Bbb-veh2", "type": "Buggy", "name": "VehBbb2", "x": 3, "y": 4}]
        self.add("alpha", alpha, {"source": "file", "person": "Alt" + "Aaa"})
        self.add("beta", feed("Bbb", 2), {"source": "file", "person": "Alt" + "Bbb"})
        count, problems = self.build(["alpha", "beta"])
        self.assertEqual(count, 2)
        self.assertEqual(problems, ["alpha: 2 vehicle rows dropped: the row does not say the viewer owns it"])  # counts, no names
        rows, text = self.files()
        for mine, theirs in (("alpha", "Bbb"), ("beta", "Aaa")):
            for marker in markers(theirs):
                self.assertNotIn(marker, text[mine], "%s's file holds %s" % (mine, marker))
                self.assertNotIn(marker, " ".join(problems), "an error text names %s" % marker)
        self.assertEqual([b["name"] for b in json.loads(text["alpha"])["player"]["bases"]], ["BaseAaa"])  # not the shared one
        self.assertEqual([v["name"] for v in json.loads(text["alpha"])["player"]["vehicles"]], ["VehAaa"])  # nor the shared or unsaid vehicle
        self.assertNotIn("VehBbb2", text["alpha"])
        # and a player's own file holds their own shown values (the check is not vacuous) but none of the forbidden ones
        data = json.loads(text["alpha"])
        self.assertIn("CharAaa", text["alpha"])
        self.assertIn("BaseAaa", text["alpha"])
        for never in ("MateAAaa", "MateBAaa", "OfficerAaa", "OnlineAaa", "seenAaa", "FriendAaa", "Aaa-steam", "Aaa-acct", "Aaa-veh", "Aaa-base", "Aaa-perm", "Aaa-mid", "AltAaa"):
            self.assertNotIn(never, text["alpha"])
        self.assertEqual(build_hosted.forbidden_keys(data), [])
        self.assertIsNone(data["person"])
        self.assertNotIn("7001", text["alpha"])  # the height of the character's position
        self.assertNotIn("x", data["player"]["overview"])  # no position of any kind is kept (the map is dropped)
        self.assertNotIn("y", data["player"]["overview"])
        self.assertEqual(data["player"]["overview"]["map"], "Hagga Basin")  # the map's name stays: where, not the coordinates
        self.assertIs(data["mapEnabled"], False)  # a page that still asks for the map is told there is none

    def test_the_platform_id_and_name_never_reach_a_dataset(self):
        # the console's profile carries them (a real console, 2026-12-01); the feed should not, and if one ever does, the hosted
        # allow-list still drops them wherever they sit
        sid = "7656119" + "0123456789"
        alpha = feed("Aaa", 1)
        alpha["player"]["platform_id"] = sid
        alpha["player"]["platform_name"] = "Steam"
        alpha["player"]["overview"].update({"platform_id": sid, "platformName": "Steam", "platformId": sid})
        alpha["player"]["wallet"]["platform_id"] = sid
        alpha["player"]["vehicles"][0]["platform_id"] = sid
        alpha["player"]["bases"][0]["platform_name"] = "Steam"
        self.add("alpha", alpha)
        count, problems = self.build(["alpha"])
        self.assertEqual(count, 1, problems)
        _, text = self.files()
        for never in (sid, "platform_id", "platform_name", "platformId", "platformName"):
            self.assertNotIn(never, text["alpha"], never)
        self.assertNotIn(sid, " ".join(problems))
        self.assertEqual(build_hosted.forbidden_keys(json.loads(text["alpha"])), [])
        # the check itself fires on both shapes, so the allow-list is not the only line of defence
        self.assertEqual(build_hosted.forbidden_keys({"a": {"platform_id": sid}}), ["a.platform_id", "a.platform_id (a text shaped like a Steam id)"])
        self.assertEqual(build_hosted.forbidden_keys({"a": {"platform_name": "Steam"}}), [])  # a name alone is cut by the allow-list, not this check
        self.assertEqual(build_hosted.forbidden_keys({"a": ["x " + sid + " y"]}), ["a[0] (a text shaped like a Steam id)"])

    def test_a_text_shaped_like_a_steam_id_stops_the_dataset_and_is_not_repeated(self):
        sid = "7656119" + "0123456789"
        alpha = feed("Aaa", 1)
        alpha["player"]["overview"]["characterName"] = "Name " + sid  # a name that holds one
        self.add("alpha", alpha)
        count, problems = self.build(["alpha"])
        self.assertEqual(count, 0)
        self.assertEqual(len(problems), 1)
        self.assertNotIn(sid, problems[0])  # the path is named, never the text
        self.assertFalse(os.path.exists(os.path.join(self.out, "index.json")) and self.files()[0])

    def test_a_vehicle_with_cargo_builds_and_its_items_say_item(self):
        """Issues 95 and 99: the cargo item key templateId is a forbidden hosted key, so the rows say item."""
        f = feed("A", 1)
        f["player"]["vehicles"][0]["cargo"] = {"maxSlots": 30, "usedSlots": 2, "items": [
            {"templateId": "SpiceMelange", "qualityLevel": 0, "quantity": 5, "stackCount": 1, "lowestDurabilityPercent": 80},
            {"templateId": "bad name!", "qualityLevel": 0, "quantity": 1, "stackCount": 1}]}
        data = build_hosted.hosted_dataset(f, {}, 1, "Server 1")
        (vehicle,) = data["player"]["vehicles"]
        self.assertEqual(vehicle["name"], "VehA")
        self.assertEqual(vehicle["cargo"]["maxSlots"], 30)
        self.assertEqual(vehicle["cargo"]["items"], [{"item": "SpiceMelange", "qualityLevel": 0, "quantity": 5, "stackCount": 1,
                                                      "lowestDurabilityPercent": 80}])  # the row with a strange name is dropped
        self.assertNotIn("templateId", json.dumps(data))

    def storage_feed(self):
        f = feed("A", 1)
        f["player"]["bases"] = [
            {"id": "5", "name": "BaseAaa", "map": "HaggaBasin", "ownership": "Owned", "partitionId": 1, "sietch": "Sietch One"},
            {"id": "6", "name": "Shared", "map": "HaggaBasin", "ownership": "Shared", "partitionId": 1, "sietch": "Sietch One"}]
        f["player"]["storage"] = {"truncated": False, "containers": [
            {"id": "900", "name": "Box One", "map": "HaggaBasin", "baseId": "5", "itemTypes": 2, "totalQuantity": 12},
            {"id": "901", "name": "Box Two", "map": "HaggaBasin", "baseId": "5", "itemTypes": 0, "totalQuantity": 0},
            {"id": "902", "name": "Other Box", "map": "HaggaBasin", "baseId": "6", "itemTypes": 1, "totalQuantity": 3}], "items": [
            {"containerId": "900", "containerName": "Box One", "map": "HaggaBasin", "templateId": "SpiceMelange", "qualityLevel": 0,
             "quantity": 10, "stackCount": 1},
            {"containerId": "900", "containerName": "Box One", "map": "HaggaBasin", "templateId": "T6RangeFinder", "qualityLevel": 6,
             "quantity": 2, "stackCount": 2, "lowestDurabilityPercent": 75, "augmentCount": 1},
            {"containerId": "902", "containerName": "Other Box", "map": "HaggaBasin", "templateId": "NotMine", "qualityLevel": 0,
             "quantity": 3, "stackCount": 1}]}
        return f

    def test_carried_items_and_reputation_are_kept_and_an_id_key_is_cut(self):
        feed = {"observedAt": "2026-12-03T10:00:00+00:00", "player": {"overview": {"characterName": "Bbb"},
                "inventory": {"maxSlots": 40, "maxVolume": 225, "truncated": False,
                              "rows": [{"item": "Oil", "name": "Spice Oil", "stacks": 3, "kind": "Backpack", "templateId": "X"}]},
                "reputation": [{"faction": "Atreides", "reputation": 5, "rank": 1, "factionId": 9}]}}
        player = build_hosted.hosted_dataset(feed, {}, 1, "S", None, storage=None)["player"]
        self.assertEqual(player["inventory"]["rows"], [{"item": "Oil", "name": "Spice Oil", "stacks": 3, "kind": "Backpack"}])
        self.assertEqual(player["reputation"], [{"faction": "Atreides", "reputation": 5, "rank": 1}])

    def test_journey_is_kept_and_an_id_key_is_cut(self):
        group = {"total": 2, "complete": 1, "truncated": False, "rows": [{"name": "Intro", "key": "DA_MQ_Intro", "status": "Complete", "parentId": "P"}]}
        feed = {"observedAt": "2026-12-03T10:00:00+00:00", "player": {"overview": {"characterName": "Bbb"}, "journey": {"story": group}}}
        player = build_hosted.hosted_dataset(feed, {}, 1, "S", None, storage=None)["player"]
        self.assertEqual(player["journey"]["story"]["rows"], [{"name": "Intro", "key": "DA_MQ_Intro", "status": "Complete"}])

    def test_customizations_are_kept_and_an_id_key_is_cut(self):
        feed = {"observedAt": "2026-12-03T10:00:00+00:00", "player": {"overview": {"characterName": "Bbb"},
                "customizations": {"total": 66, "unlocked": 1, "pending": 0, "truncated": False, "groups": [{"name": "Atreides", "total": 14, "unlocked": 1, "groupId": "g"}],
                                   "rows": [{"item": "AtreHelmet", "name": "Helmet", "group": "Atreides", "status": "Unlocked", "itemId": "x"}]}}}
        player = build_hosted.hosted_dataset(feed, {}, 1, "S", None, storage=None)["player"]
        self.assertEqual(player["customizations"]["rows"], [{"item": "AtreHelmet", "name": "Helmet", "group": "Atreides", "status": "Unlocked"}])
        self.assertEqual(player["customizations"]["groups"], [{"name": "Atreides", "total": 14, "unlocked": 1}])

    def test_research_is_kept_and_an_id_key_is_cut(self):
        feed = {"observedAt": "2026-12-03T10:00:00+00:00", "player": {"overview": {"characterName": "Bbb"},
                "research": {"total": 5, "purchased": 1, "missingUnlock": 0, "truncated": False,
                             "rows": [{"key": "K", "name": "Name", "state": "Purchased", "unlocked": True, "unlockId": "U", "recipeId": "R"}]}}}
        player = build_hosted.hosted_dataset(feed, {}, 1, "S", None, storage=None)["player"]
        self.assertEqual(player["research"]["rows"], [{"key": "K", "name": "Name", "state": "Purchased", "unlocked": True}])

    def test_crafting_and_building_sets_are_kept_and_an_id_key_is_cut(self):
        feed = {"observedAt": "2026-12-03T10:00:00+00:00", "player": {"overview": {"characterName": "Bbb"},
                "crafting": {"total": 9, "unlocked": 1, "truncated": False, "rows": [{"recipe": "R", "name": "Recipe", "recipeId": "R"}]},
                "buildingSets": {"total": 4, "owned": 1, "pending": 0, "truncated": False,
                                 "rows": [{"item": "S", "name": "Set", "status": "Owned", "itemId": "S", "image": "/x.png"}]}}}
        player = build_hosted.hosted_dataset(feed, {}, 1, "S", None, storage=None)["player"]
        self.assertEqual(player["crafting"]["rows"], [{"recipe": "R", "name": "Recipe"}])
        self.assertEqual(player["buildingSets"]["rows"], [{"item": "S", "name": "Set", "status": "Owned"}])

    def test_the_storage_of_the_viewers_own_bases_is_id_free_and_only_theirs(self):
        data = build_hosted.hosted_dataset(self.storage_feed(), {}, 1, "Server 1")
        storage = data["player"]["storage"]
        self.assertEqual(storage["truncated"], False)
        (base,) = storage["bases"]  # the shared base and its box are not the viewer's
        self.assertEqual((base["name"], base["map"], base["sietch"]), ("BaseAaa", "HaggaBasin", "Sietch One"))
        self.assertEqual([c["name"] for c in base["containers"]], ["Box One", "Box Two"])
        self.assertEqual(base["containers"][0]["items"], [
            {"item": "SpiceMelange", "quality": 0, "quantity": 10, "stacks": 1},
            {"item": "T6RangeFinder", "quality": 6, "quantity": 2, "stacks": 2, "lowestDurabilityPercent": 75, "augmentCount": 1}])
        self.assertEqual(base["containers"][1]["items"], [])
        text = json.dumps(data)
        for private in ("NotMine", "Other Box", "900", "901", "902", "containerId", "baseId", "templateId", "partitionId"):
            self.assertNotIn(private, text)
        self.assertEqual(build_hosted.forbidden_keys(data), [])

    def test_no_storage_in_the_feed_leaves_the_section_out_not_empty(self):
        f = feed("A", 1)
        self.assertNotIn("storage", build_hosted.hosted_dataset(f, {}, 1, "Server 1")["player"])
        self.assertNotIn("storage", build_hosted.hosted_dataset(f, {}, 1, "Server 1", storage=None)["player"])

    def test_a_feed_with_no_base_ids_leaves_storage_out_and_caps_set_truncated(self):
        f = self.storage_feed()
        for b in f["player"]["bases"]:
            del b["id"]
        self.assertNotIn("storage", build_hosted.hosted_dataset(f, {}, 1, "Server 1")["player"])  # not reported, not empty
        f = self.storage_feed()
        f["player"]["storage"]["containers"].append({"id": "900", "name": "Twin", "baseId": "5"})  # the same box id twice: ignored
        with mock.patch.object(build_hosted, "MAX_STORAGE_ROWS", 1):
            storage = build_hosted.hosted_dataset(f, {}, 1, "Server 1")["player"]["storage"]
        self.assertTrue(storage["truncated"])
        self.assertEqual(sum(len(c["items"]) for c in storage["bases"][0]["containers"]), 1)
        self.assertEqual([c["name"] for c in storage["bases"][0]["containers"]], ["Box One", "Box Two"])

    def test_boxes_past_the_read_limit_set_truncated(self):
        f = self.storage_feed()
        self.assertFalse(build_hosted.storage_view(f)["truncated"])
        with mock.patch.object(build_hosted, "MAX_BOXES", 0):  # the read limit is ten times the box cap: zero reads none
            self.assertTrue(build_hosted.storage_view(f)["truncated"])

    def test_the_row_cap_keeps_a_full_dataset_well_under_the_file_limit(self):
        """Review: rows times the longest item name must stay far below the pilot's one-file limit, written as the collector writes it."""
        item = {"item": "A" * 80, "quality": 5, "quantity": 99999, "stacks": 999, "lowestDurabilityPercent": 100, "augmentCount": 9}
        text = json.dumps({"rows": [item] * build_hosted.MAX_STORAGE_ROWS}, indent=1)
        self.assertLess(len(text), 4 << 20)

    def test_every_character_section_at_its_cap_with_the_longest_text_stays_under_the_file_limit(self):
        """The console sections (carried items, recipes, sets, research, journey) at their row caps, every text at its cut length, plus
        the largest storage: written as the collector writes it, the whole dataset must stay below 90% of the pilot's one-file limit (a larger one is refused, and the player gets no update)."""
        import console_api, hosted_pilot
        text = lambda n: "A" * n
        feed = {"observedAt": "2026-12-03T10:00:00+00:00", "player": {"overview": {"characterName": "Bbb"},
                "inventory": {"maxSlots": 40, "maxVolume": 225, "truncated": True, "rows": [
                    {"item": text(120), "name": text(120), "category": text(60), "stacks": 99999, "quality": 6, "slot": 999, "kind": "Schematics",
                     "durability": 100.5, "maxDurability": 100.5}] * console_api.MAX_INVENTORY_ROWS},
                "crafting": {"total": 9999, "unlocked": 9999, "truncated": True, "rows": [
                    {"recipe": text(120), "name": text(120), "category": text(40), "source": text(40), "quality": 6}] * console_api.MAX_RECIPE_ROWS},
                "buildingSets": {"total": 9999, "owned": 9999, "pending": 0, "truncated": True, "rows": [
                    {"item": text(120), "name": text(120), "group": text(60), "status": "Owned"}] * console_api.MAX_BUILDING_SET_ROWS},
                "customizations": {"total": 9999, "unlocked": 9999, "pending": 0, "truncated": True,
                                   "groups": [{"name": text(60), "total": 9999, "unlocked": 9999}] * 50, "rows": [
                    {"item": text(120), "name": text(120), "group": text(60), "status": "Unlocked"}] * console_api.MAX_CUSTOMIZATION_ROWS},
                "research": {"total": 9999, "purchased": 9999, "missingUnlock": 0, "truncated": True, "rows": [
                    {"key": text(120), "name": text(120), "category": text(40), "group": text(60), "type": text(40), "state": text(20),
                     "isNew": True, "unlocked": True}] * console_api.MAX_RESEARCH_ROWS},
                "journey": {g: {"total": 9999, "complete": 9999, "truncated": True, "rows": [
                    {"name": text(120), "key": text(120), "depth": 9, "status": text(20), "pendingReward": True}] * console_api.MAX_JOURNEY_ROWS}
                            for g in ("story", "contract", "codex", "tutorial")}}}
        item = {"item": text(80), "quality": 5, "quantity": 99999, "stacks": 999, "lowestDurabilityPercent": 100, "augmentCount": 9}
        storage = {"truncated": True, "bases": [], "rows": [item] * build_hosted.MAX_STORAGE_ROWS}
        data = build_hosted.hosted_dataset(feed, {}, 1, "S", None, storage=storage)
        size = len(json.dumps(data, indent=1))
        self.assertLess(size, hosted_pilot.MAX_DATASET * 90 // 100, "the whole dataset is %d bytes" % size)
        self.assertEqual(len(data["player"]["inventory"]["rows"]), console_api.MAX_INVENTORY_ROWS)  # build_portal's own cap does not cut below the readers'

    def test_strange_storage_rows_are_dropped_not_copied(self):
        f = self.storage_feed()
        f["player"]["storage"]["items"] += [
            {"containerId": "900", "templateId": "has space", "qualityLevel": 0, "quantity": 1},
            {"containerId": "900", "templateId": "Fine", "qualityLevel": "x", "quantity": 1},
            {"containerId": "900", "templateId": "Fine", "qualityLevel": 0, "quantity": True},
            {"containerId": 900, "templateId": "Fine", "qualityLevel": 0, "quantity": 1}, "junk", 7]
        f["player"]["storage"]["containers"] += [{"id": 5, "baseId": "5"}, "junk", None]
        items = build_hosted.hosted_dataset(f, {}, 1, "Server 1")["player"]["storage"]["bases"][0]["containers"][0]["items"]
        self.assertEqual([i["item"] for i in items], ["SpiceMelange", "T6RangeFinder"])

    def test_the_guild_is_a_name_a_count_and_the_viewers_own_role(self):
        self.add("alpha", feed("Aaa", 1))
        self.build(["alpha"])
        _, text = self.files()
        guild = json.loads(text["alpha"])["player"]["guild"]
        self.assertEqual(guild, {"name": "GuildAaa", "role": "Leader", "membershipCount": 3})

    def test_a_missing_count_is_filled_in_from_the_member_list_before_the_list_is_cut(self):
        value = feed("Aaa", 1)
        del value["player"]["guild"]["membershipCount"]
        self.add("alpha", value)
        self.build(["alpha"])
        _, text = self.files()
        self.assertEqual(json.loads(text["alpha"])["player"]["guild"]["membershipCount"], 2)
        self.assertNotIn("MateAAaa", text["alpha"])

    def test_a_base_that_is_not_owned_or_says_nothing_about_ownership_is_dropped(self):
        value = feed("Aaa", 1)
        value["player"]["bases"] += [{"name": "BaseShared", "ownership": "Shared", "x": 1, "y": 2},
                                     {"name": "BaseUnsaid", "x": 3, "y": 4},
                                     {"name": "BaseLower", "ownership": "owned", "x": 5, "y": 6}]
        self.add("alpha", value)
        self.build(["alpha"])
        _, text = self.files()
        names = [b["name"] for b in json.loads(text["alpha"])["player"]["bases"]]
        self.assertEqual(names, ["BaseAaa", "BaseLower"])

    def test_a_player_whose_file_was_revoked_is_not_written_again(self):
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        self.build(["alpha", "beta"])
        rows, _ = self.files()
        by = {r["label"]: r["file"] for r in rows}
        problems = []
        count = build_hosted.build(self.root, self.out, ["alpha", "beta"], problems=problems, revoked={by["alpha"]})
        self.assertEqual(count, 1)
        self.assertFalse(os.path.exists(os.path.join(self.out, by["alpha"])))  # the old file is cleared away too
        rows, text = self.files()
        self.assertEqual({r["label"]: r["file"] for r in rows}, {"beta": by["beta"]})  # the other player keeps their file name
        self.assertEqual(len(problems), 1)
        self.assertIn("alpha", problems[0])  # the folder, never a person
        self.assertIn("revoked", problems[0])
        self.assertEqual([m for m in markers("Aaa") if m in problems[0]], [])
        self.assertNotIn(by["alpha"], problems[0])

    def test_a_revoked_name_is_never_given_to_anyone_else(self):
        self.add("alpha", feed("Aaa", 1))
        revoked = secrets.token_hex(16) + ".json"
        names = iter([revoked[:-5], secrets.token_hex(16)])
        real = build_hosted.secrets.token_hex
        build_hosted.secrets.token_hex = lambda n: next(names)
        self.addCleanup(setattr, build_hosted.secrets, "token_hex", real)
        count = build_hosted.build(self.root, self.out, ["alpha"], revoked={revoked}, ignore_missing_index=True)  # no index yet
        self.assertEqual(count, 1)
        written = [r["file"] for r in self.files()[0]]
        self.assertNotIn(revoked, written)
        self.assertFalse(os.path.exists(os.path.join(self.out, revoked)))

    def test_the_command_line_reads_the_revoked_list_and_warns_by_folder_name(self):
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        players = os.path.join(self.work, "players.json")
        with open(players, "w", encoding="utf-8") as f:
            json.dump({"players": ["alpha", "beta"]}, f)
        self.build(["alpha", "beta"])
        gone = [r["file"] for r in self.files()[0] if r["label"] == "alpha"][0]
        revoked = os.path.join(self.work, "revoked.json")
        with open(revoked, "w", encoding="utf-8") as f:
            json.dump({"revoked": [gone, "not-a-token", 5]}, f)
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            build_hosted.main(["--players", players, "--root", self.root, "--out", self.out, "--revoked", revoked])
        self.assertEqual(stop.exception.code, 0)  # one player was still written
        self.assertIn("WARNING: alpha: not written", err.getvalue())
        self.assertIn("1 hosted dataset written", out.getvalue())
        self.assertEqual([r["label"] for r in self.files()[0]], ["beta"])

    def disk_text(self):
        """Everything in the output folder except index.json, as one text."""
        text = ""
        for name in os.listdir(self.out):
            if name != "index.json":
                with open(os.path.join(self.out, name), encoding="utf-8") as f:
                    text += f.read()
        return text

    def alpha_token(self):
        return [r["file"] for r in self.index_rows() if r["label"] == "alpha" and not r.get("revoked")][0]

    def test_a_deleted_player_is_never_written_again_over_three_builds(self):
        # the reviewer's sequence: build, revoke, build, build (and one more, with the revoked list no longer naming the file)
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        self.build(["alpha", "beta"])
        gone = self.alpha_token()
        beta = [r["file"] for r in self.files()[0] if r["label"] == "beta"][0]
        count = build_hosted.build(self.root, self.out, ["alpha", "beta"], problems=[], revoked={gone})  # build 2
        self.assertEqual(count, 1)
        mark = [r for r in self.index_rows() if r.get("revoked")]
        self.assertEqual(len(mark), 1)
        self.assertEqual((mark[0]["label"], mark[0]["file"], mark[0]["revoked"]), ("alpha", gone, True))
        self.assertEqual(mark[0]["fp"], build_hosted.fingerprint({"source": "file"}))
        for listed in ({gone}, {gone}, set(), set()):  # builds 3 to 6: the list names the file, then no longer does
            problems = []
            count = build_hosted.build(self.root, self.out, ["alpha", "beta"], problems=problems, revoked=listed)
            self.assertEqual(count, 1)
            self.assertNotIn("Aaa", self.disk_text())  # nothing of the deleted player is on disk
            self.assertEqual([r["label"] for r in self.files()[0]], ["beta"])
            self.assertEqual(self.files()[0][0]["file"], beta)  # the other player keeps their file name
            self.assertEqual(len([r for r in self.index_rows() if r.get("revoked")]), 1)  # the mark stays, once
            self.assertEqual(len(problems), 1)
            self.assertTrue(problems[0].startswith("alpha: not written"), problems)  # the folder, never a person
            self.assertEqual([m for m in markers("Aaa") if m in problems[0]], [])
            self.assertNotIn(gone, problems[0])
        self.assertFalse(os.path.exists(os.path.join(self.out, gone)))

    def test_a_revoked_row_is_kept_when_the_folder_leaves_the_players_list(self):
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        self.build(["alpha", "beta"])
        gone = self.alpha_token()
        build_hosted.build(self.root, self.out, ["beta"], revoked={gone})  # alpha is not even wanted now
        self.assertEqual([(r["label"], r["file"]) for r in self.index_rows() if r.get("revoked")], [("alpha", gone)])
        problems = []
        self.assertEqual(build_hosted.build(self.root, self.out, ["alpha", "beta"], problems=problems), 1)  # later: back on the list
        self.assertEqual(len(problems), 1)
        self.assertNotIn("Aaa", self.disk_text())

    def test_a_folder_with_the_same_label_but_another_character_is_still_refused(self):
        console = {"source": "api", "url": "https://console.example.com", "character": "One"}
        self.add("alpha", feed("Aaa", 1), console)
        self.build(["alpha"])
        gone = self.alpha_token()
        build_hosted.build(self.root, self.out, ["alpha"], revoked={gone})
        with open(os.path.join(self.root, "alpha", "server.json"), "w", encoding="utf-8") as f:
            json.dump(dict(console, character="Two"), f)  # the fingerprint changes, the label does not
        problems = []
        self.assertEqual(build_hosted.build(self.root, self.out, ["alpha"], problems=problems), 0)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("alpha: not written"))
        self.assertIn("by hand", problems[0])
        self.assertEqual([f for f in os.listdir(self.out) if f != "index.json"], [])

    def test_a_renamed_folder_with_the_same_fingerprint_is_still_refused(self):
        console = {"source": "api", "url": "https://console.example.com", "character": "One"}
        self.add("alpha", feed("Aaa", 1), console)
        self.build(["alpha"])
        build_hosted.build(self.root, self.out, ["alpha"], revoked={self.alpha_token()})
        os.rename(os.path.join(self.root, "alpha"), os.path.join(self.root, "gamma"))  # another label, the same console and character
        problems = []
        self.assertEqual(build_hosted.build(self.root, self.out, ["gamma"], problems=problems), 0)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("gamma: not written"))
        self.assertEqual([f for f in os.listdir(self.out) if f != "index.json"], [])

    def test_the_operator_lifts_a_refusal_by_deleting_the_row_by_hand(self):
        self.add("alpha", feed("Aaa", 1))
        self.build(["alpha"])
        gone = self.alpha_token()
        build_hosted.build(self.root, self.out, ["alpha"], revoked={gone})
        path = os.path.join(self.out, "index.json")
        with open(path, encoding="utf-8") as f:
            index = json.load(f)
        index["players"] = [r for r in index["players"] if not r.get("revoked")]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(index, f)
        self.assertEqual(build_hosted.build(self.root, self.out, ["alpha"], revoked=set()), 1)
        self.assertNotEqual(self.alpha_token(), gone)  # the old name is not reused

    def test_a_lost_or_damaged_index_with_a_revoked_list_builds_nothing(self):
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        self.build(["alpha", "beta"])
        gone = self.alpha_token()
        before = sorted(os.listdir(self.out))
        index = os.path.join(self.out, "index.json")
        for how in ("missing", "unreadable", "no list"):
            if how == "missing":
                os.remove(index)
            else:
                with open(index, "w", encoding="utf-8") as f:
                    f.write("{ not json" if how == "unreadable" else '{"players": 5}')
            problems = []
            self.assertEqual(build_hosted.build(self.root, self.out, ["alpha", "beta"], problems=problems, revoked={gone}), 0, how)
            self.assertEqual(len(problems), 1, how)
            self.assertTrue(problems[0].startswith("REFUSED"), problems)
            self.assertIn("--ignore-missing-index", problems[0])
            self.assertNotIn("alpha", problems[0])
            self.assertEqual(sorted(os.listdir(self.out)), [n for n in before if n != "index.json"] if how == "missing" else before, how)
        # without revoked entries a missing index is an ordinary first build
        os.remove(index)
        self.assertEqual(build_hosted.build(self.root, self.out, ["alpha", "beta"], revoked=set()), 2)

    def test_a_damaged_index_builds_nothing_even_when_the_revoked_list_is_empty(self):
        # the memory of deleted players lives in index.json: a damaged one must never be rewritten from scratch, whatever the
        # revoked list holds (it may simply not have been copied back yet)
        self.add("alpha", feed("Aaa", 1))
        self.build(["alpha"])
        before = self.alpha_token()
        index = os.path.join(self.out, "index.json")
        with open(index, "w", encoding="utf-8") as f:
            f.write("{ not json")
        problems = []
        self.assertEqual(build_hosted.build(self.root, self.out, ["alpha"], problems=problems, revoked=set()), 0)
        self.assertIn("REFUSED", problems[0])
        with open(index, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{ not json")  # left exactly as found
        self.assertTrue(os.path.exists(os.path.join(self.out, before)))
        problems = []
        self.assertEqual(build_hosted.build(self.root, self.out, ["alpha"], problems=problems, revoked=set(), ignore_missing_index=True), 1)

    def test_an_index_saved_with_a_byte_order_mark_is_still_read(self):
        self.add("alpha", feed("Aaa", 1))
        self.build(["alpha"])
        token = self.alpha_token()
        index = os.path.join(self.out, "index.json")
        with open(index, "rb") as f:
            raw = f.read()
        with open(index, "wb") as f:
            f.write(b"\xef\xbb\xbf" + raw)  # what a hand edit in a Windows editor can leave
        problems = []
        self.assertEqual(build_hosted.build(self.root, self.out, ["alpha"], problems=problems, revoked=set()), 1)
        self.assertEqual(problems, [])
        self.assertEqual(self.alpha_token(), token)  # the same file name: the index was understood

    def test_the_flag_builds_anyway_and_says_so(self):
        self.add("alpha", feed("Aaa", 1))
        self.build(["alpha"])
        gone = self.alpha_token()
        os.remove(os.path.join(self.out, "index.json"))
        problems = []
        count = build_hosted.build(self.root, self.out, ["alpha"], problems=problems, revoked={gone}, ignore_missing_index=True)
        self.assertEqual(count, 1)
        self.assertEqual(len(problems), 1)
        self.assertIn("building anyway", problems[0])
        self.assertNotEqual(self.alpha_token(), gone)  # still never the revoked name

    def test_the_command_line_refuses_a_lost_index_and_the_flag_lifts_it(self):
        self.add("alpha", feed("Aaa", 1))
        players = os.path.join(self.work, "players.json")
        with open(players, "w", encoding="utf-8") as f:
            json.dump({"players": ["alpha"]}, f)
        self.build(["alpha"])
        revoked = os.path.join(self.work, "revoked.json")
        with open(revoked, "w", encoding="utf-8") as f:
            json.dump({"revoked": [self.alpha_token()]}, f)
        os.remove(os.path.join(self.out, "index.json"))
        argv = ["--players", players, "--root", self.root, "--out", self.out, "--revoked", revoked]
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            build_hosted.main(argv)
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("WARNING: REFUSED", err.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.out, "index.json")))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
            build_hosted.main(argv + ["--ignore-missing-index"])
        self.assertEqual(stop.exception.code, 0)

    def test_the_revoked_list_is_read_strictly(self):
        path = os.path.join(self.work, "revoked.json")
        self.assertEqual(build_hosted.read_revoked(None), set())
        self.assertEqual(build_hosted.read_revoked(path), set())  # no file: nothing revoked
        good = secrets.token_hex(16) + ".json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"revoked": [good, "../x.json", 5, "A" * 32 + ".json"]}, f)
        self.assertEqual(build_hosted.read_revoked(path), {good})
        for bad in ("{ not json", "[]", '{"revoked": "x"}'):
            with open(path, "w", encoding="utf-8") as f:
                f.write(bad)
            with self.assertRaises(ValueError):  # a list that cannot be read stops the build rather than guessing
                build_hosted.read_revoked(path)

    def test_a_vehicle_is_kept_only_when_its_own_row_says_the_viewer_owns_it(self):
        value = feed("Aaa", 1)
        value["player"]["vehicles"] = [
            {"name": "VehOwnedWord", "ownership": "owned", "x": 1, "y": 2},
            {"name": "VehAccess", "access": "Owner", "x": 3, "y": 4},
            {"name": "VehRelationship", "relationship": "OWNER", "x": 5, "y": 6},
            {"name": "VehShared", "ownership": "Shared", "x": 7, "y": 8},
            {"name": "VehCoOwner", "access": "co-owner", "x": 9, "y": 10},
            {"name": "VehSaysNothing", "x": 11, "y": 12},
            {"name": "VehMixed", "ownership": "Owned", "access": "shared", "x": 13, "y": 14},
            {"name": "VehOwnerName", "ownership": "Owned", "owner": "SomeoneElse", "x": 15, "y": 16},
            {"name": "VehNotAText", "ownership": True, "x": 17, "y": 18},
            "not a row"]
        self.add("alpha", value)
        count, problems = self.build(["alpha"])
        self.assertEqual(count, 1)
        _, text = self.files()
        names = [v["name"] for v in json.loads(text["alpha"])["player"]["vehicles"]]
        self.assertEqual(names, ["VehOwnedWord", "VehAccess", "VehRelationship"])
        self.assertEqual(sum("vehicle rows dropped" in p for p in problems), 1, problems)
        self.assertIn("7 vehicle rows dropped", " ".join(problems))
        self.assertNotIn("SomeoneElse", " ".join(problems) + text["alpha"])  # the problems list holds counts, never names

    def test_a_feed_whose_vehicles_say_nothing_about_ownership_reports_no_vehicles_not_none_owned(self):
        # the real Atrium portal feed: vehicle rows with no ownership field at all
        value = feed("Aaa", 1)
        value["player"]["vehicles"] = [{"id": "v%d" % n, "name": "Veh%d" % n, "type": "Buggy", "condition_percent": 50, "fuel_percent": 10,
                                        "max_fuel": 100, "modules": [], "map": "Hagga Basin", "partition_id": 1, "x": n, "y": n, "z": n}
                                       for n in range(3)]
        self.add("alpha", value)
        count, problems = self.build(["alpha"])
        self.assertEqual(count, 1)
        _, text = self.files()
        self.assertNotIn("vehicles", json.loads(text["alpha"])["player"])  # left out, not an empty list
        self.assertTrue(any("alpha: 3 vehicle rows dropped" in p for p in problems), problems)
        for n in range(3):
            self.assertNotIn("Veh%d" % n, text["alpha"])

    def test_a_player_with_no_vehicles_keeps_an_empty_list_and_no_note(self):
        value = feed("Aaa", 1)
        value["player"]["vehicles"] = []
        self.add("alpha", value)
        count, problems = self.build(["alpha"])
        self.assertEqual((count, problems), (1, []))
        _, text = self.files()
        self.assertEqual(json.loads(text["alpha"])["player"]["vehicles"], [])

    def test_console_sourced_vehicles_keep_working(self):
        # what console_api.portal_player writes for a vehicle the console marked as the character's own
        import console_api
        rows = [{"type": "Buggy", "name": "VehConsole", "relationship": "Owner", "condition_percent": 80, "fuel_percent": 5, "map": "Hagga Basin",
                 "x": 1, "y": 2}]
        fake = _FakeConsole(rows)
        player = console_api.portal_player(fake, "Someone")["player"]
        self.assertEqual(player["vehicles"][0]["ownership"], "Owned")
        value = {"observedAt": "2026-11-30T10:00:00Z", "player": {"overview": {"characterName": "CharAaa"}, "vehicles": player["vehicles"]}}
        notes = []
        data = build_hosted.hosted_dataset(value, {}, 1, "S", None, notes)
        self.assertEqual([v["name"] for v in data["player"]["vehicles"]], ["VehConsole"])
        self.assertEqual(notes, [])

    def test_a_care_package_row_with_an_owner_field_is_kept_only_when_it_says_the_viewer_owns_it(self):
        value = feed("Aaa", 1)
        value["player"]["carePackages"] = {"enabled": True, "history": [
            {"timestamp": "2026-11-30T10:00:00Z", "status": "Delivered", "kitName": "KitMine"},
            {"timestamp": "2026-11-30T11:00:00Z", "status": "Delivered", "kitName": "KitOwned", "ownership": "Owned"},
            {"timestamp": "2026-11-30T12:00:00Z", "status": "Delivered", "kitName": "KitOther", "owner": "SomeoneElse"},
            {"timestamp": "2026-11-30T13:00:00Z", "status": "Delivered", "kitName": "KitShared", "access": "shared"}]}
        self.add("alpha", value)
        count, problems = self.build(["alpha"])
        self.assertEqual(count, 1)
        _, text = self.files()
        kits = [h["kitName"] for h in json.loads(text["alpha"])["player"]["carePackages"]["history"]]
        self.assertEqual(kits, ["KitMine", "KitOwned"])  # a row with no owner field at all is the viewer's own history
        self.assertIn("2 care package rows dropped", " ".join(problems))
        self.assertNotIn("SomeoneElse", " ".join(problems) + text["alpha"])

    def test_the_input_feed_is_not_changed(self):
        value = feed("Aaa", 1)
        del value["player"]["guild"]["membershipCount"]
        before = copy.deepcopy(value)
        build_hosted.hosted_dataset(value, {}, 1, "S")
        self.assertEqual(value, before)

    def test_files_are_named_by_random_tokens_and_keep_their_name_between_runs(self):
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        self.build(["alpha", "beta"])
        first = [{"label": r["label"], "file": r["file"]} for r in self.files()[0]]
        for row in first:
            self.assertRegex(row["file"], r"^[0-9a-f]{32}\.json$")
            for word in ("alpha", "beta", "Aaa", "Bbb"):
                self.assertNotIn(word, row["file"])
        self.assertNotEqual(first[0]["file"], first[1]["file"])
        self.build(["alpha", "beta"])
        again = [{"label": r["label"], "file": r["file"]} for r in self.files()[0]]
        self.assertEqual(first, again)

    def test_a_folder_pointed_at_someone_else_gets_a_new_file_name(self):
        self.add("alpha", feed("Aaa", 1), {"source": "api", "url": "https://console.example.com", "character": "One"})
        self.build(["alpha"])
        old = self.files()[0][0]["file"]
        with open(os.path.join(self.root, "alpha", "server.json"), "w", encoding="utf-8") as f:
            json.dump({"source": "api", "url": "https://console.example.com", "character": "Two"}, f)
        self.build(["alpha"])
        new = self.files()[0][0]["file"]
        self.assertNotEqual(old, new)
        self.assertFalse(os.path.exists(os.path.join(self.out, old)))

    def test_an_index_that_names_one_file_twice_is_not_trusted(self):
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        self.build(["alpha", "beta"])
        path = os.path.join(self.out, "index.json")
        with open(path, encoding="utf-8") as f:
            index = json.load(f)
        index["players"][1]["file"] = index["players"][0]["file"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(index, f)
        self.build(["alpha", "beta"])
        rows, text = self.files()
        self.assertNotEqual(rows[0]["file"], rows[1]["file"])
        self.assertIn("CharAaa", text["alpha"])
        self.assertNotIn("CharBbb", text["alpha"])
        self.assertIn("CharBbb", text["beta"])

    @unittest.skipUnless(os.path.normcase("A") == "a", "folder names are case-sensitive here")
    def test_names_match_as_the_file_system_matches_them(self):
        self.add("alpha", feed("Aaa", 1))
        count, problems = self.build(["Alpha"])
        self.assertEqual((count, problems), (1, []))

    def test_a_player_taken_off_the_list_loses_their_file(self):
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        self.build(["alpha", "beta"])
        rows, _ = self.files()
        beta_file = [r["file"] for r in rows if r["label"] == "beta"][0]
        self.build(["alpha"])
        self.assertFalse(os.path.exists(os.path.join(self.out, beta_file)))
        self.assertEqual([r["label"] for r in self.files()[0]], ["alpha"])

    def test_an_unknown_name_is_reported_and_skipped(self):
        self.add("alpha", feed("Aaa", 1))
        count, problems = self.build(["alpha", "nobody"])
        self.assertEqual(count, 1)
        self.assertTrue(any("nobody" in p and "no such server folder" in p for p in problems))

    def test_a_dataset_that_would_hold_a_forbidden_key_is_not_written(self):
        original = build_hosted.HOSTED_ALLOW
        widened = copy.deepcopy(original)
        widened["guild"] = copy.deepcopy(build_portal.ALLOW["guild"])  # as if someone widened the allow-list by mistake
        build_hosted.HOSTED_ALLOW = widened
        self.addCleanup(setattr, build_hosted, "HOSTED_ALLOW", original)
        self.add("alpha", feed("Aaa", 1))
        count, problems = self.build(["alpha"])
        self.assertEqual(count, 0)
        self.assertTrue(any("forbidden key" in p for p in problems), problems)
        self.assertEqual(
            [f for f in os.listdir(self.out) if f != "index.json"], [])

    def test_the_players_file_is_checked(self):
        path = os.path.join(self.work, "players.json")
        for bad in ('{"players": "alpha"}', '{"players": [1]}', "[]", '{"players": ["%s"]}' % "x", ):
            with open(path, "w", encoding="utf-8") as f:
                f.write(bad)
            if bad == '{"players": ["x"]}':
                self.assertEqual(build_hosted.read_players(path), ["x"])
            else:
                with self.assertRaises(ValueError):
                    build_hosted.read_players(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"players": ["p%d" % i for i in range(build_hosted.MAX_PLAYERS + 1)]}, f)
        with self.assertRaises(ValueError):
            build_hosted.read_players(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"players": ["a", " a ", "b"]}, f)
        self.assertEqual(build_hosted.read_players(path), ["a", "b"])  # no repeats

    def test_an_output_folder_outside_data_gets_a_warning(self):
        self.add("alpha", feed("Aaa", 1))
        players = os.path.join(self.work, "players.json")
        with open(players, "w", encoding="utf-8") as f:
            json.dump({"players": ["alpha"]}, f)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            build_hosted.main(["--players", players, "--root", self.root, "--out", self.out])
        self.assertIn("outside data/", err.getvalue())

    def test_the_command_line_writes_and_says_nothing_is_hosted(self):
        self.add("alpha", feed("Aaa", 1))
        players = os.path.join(self.work, "players.json")
        with open(players, "w", encoding="utf-8") as f:
            json.dump({"players": ["alpha"]}, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            build_hosted.main(["--players", players, "--root", self.root, "--out", self.out])
        self.assertEqual(stop.exception.code, 0)
        self.assertIn("nothing is hosted", out.getvalue())


class _FakeConsole:
    """The few console answers portal_player needs for a character with one vehicle; every other route says no."""
    def __init__(self, vehicles):
        self.vehicles = vehicles

    def get(self, path, params=None):
        if path == "/api/players/search":
            return 200, {"rows": [{"actor_id": "501", "character_name": "Someone", "online_status": "offline"}]}
        if path.endswith("/vehicles"):
            return 200, {"capabilities": {"vehicles": True}, "rows": self.vehicles}
        return 404, {}


class Check(unittest.TestCase):
    def test_key_names_are_compared_without_case_or_separators_and_any_id_key_is_refused(self):
        for key in ("Members", "steam_id", "player_id", "ID", "base_id", "owner_id", "guildId", "steamID", "Shared-With", "permissions"):
            self.assertEqual(len(build_hosted.forbidden_keys({key: 1})), 1, key)
        for key in ("name", "region", "map", "membershipCount", "generatorRuntimeSeconds", "level", "role"):
            self.assertEqual(build_hosted.forbidden_keys({key: 1}), [], key)
        for key in ("x", "y", "Z", "position", "Pos_X", "coordinates", "latitude"):  # no position of any kind (tests/test_no_position.py has the rest)
            self.assertEqual(len(build_hosted.forbidden_keys({key: 1})), 1, key)
        self.assertEqual(build_hosted.forbidden_keys({"person": None}), [])
        self.assertEqual(len(build_hosted.forbidden_keys({"person": "Someone"})), 1)

    def test_a_steam_id_shaped_text_is_refused_wherever_it_is(self):
        shaped = "7656" + "1190000000001"
        self.assertEqual(len(build_hosted.forbidden_keys({"vehicles": [{"name": shaped}]})), 1)
        self.assertEqual(len(build_hosted.forbidden_keys({"a": {"b": ["x " + shaped + " y"]}})), 1)
        self.assertEqual(build_hosted.forbidden_keys({"name": "76561198 is not long enough"}), [])

    def test_a_number_shaped_like_a_steam_id_is_refused_wherever_it_is(self):
        shaped = 7656119 * 10 ** 10 + 123
        low, high = build_hosted.STEAM_LOW, build_hosted.STEAM_HIGH
        self.assertEqual((low, high), (7656119 * 10 ** 10, 7656119 * 10 ** 10 + 9999999999))  # the bounds keep the value they had when they were written as literals
        for value in (shaped, low, high, float(shaped), -shaped, int(str(shaped) + "0")):  # a negative or longer number holds the id too (issue 303)
            found = build_hosted.forbidden_keys({"a": {"count": value}})
            self.assertEqual(found, ["a.count (a number shaped like a Steam id)"], value)
            self.assertNotIn(str(shaped), " ".join(found))  # the path, never the number
        self.assertEqual(len(build_hosted.forbidden_keys({"a": [1, [shaped], {"n": shaped}]})), 2)  # nested in lists
        self.assertEqual(len(build_hosted.forbidden_keys([shaped])), 1)
        for value in (low - 1, high + 1, 0, 1234567, 1.5e12, True, False, None, float("nan"), float("inf"), float(low - 10 ** 4)):
            self.assertEqual(build_hosted.forbidden_keys({"a": value}), [], value)

    def test_a_dataset_with_a_numeric_steam_id_is_not_written(self):
        value = feed("Aaa", 1)
        value["player"]["wallet"]["solaris"] = 7656119 * 10 ** 10 + 5  # an allowed numeric field
        self.assertEqual(len(build_hosted.forbidden_keys(build_hosted.build_portal.dataset(value, {}, 1, "S", None, allow=build_hosted.HOSTED_ALLOW))), 1)
        with self.assertRaises(ValueError) as stop:
            build_hosted.hosted_dataset(value, {}, 1, "S")
        self.assertNotIn("7656119", str(stop.exception))  # the id is not repeated in the error


class Allowlist(unittest.TestCase):
    def test_the_hosted_allow_list_only_narrows_the_private_one(self):
        def paths(spec, prefix=""):
            if isinstance(spec, dict):
                return {p for k, v in spec.items() for p in ({prefix + k} | paths(v, prefix + k + "."))}
            if isinstance(spec, list):
                return paths(spec[0], prefix + "[].")
            return set()
        self.assertEqual(paths(build_hosted.HOSTED_ALLOW) - paths(build_portal.ALLOW), set())
        removed = paths(build_portal.ALLOW) - paths(build_hosted.HOSTED_ALLOW)
        self.assertEqual(removed, {"guild.members", "guild.members.[].name", "guild.members.[].role", "guild.members.[].level",
                                   "guild.members.[].status", "guild.onlineMembers"})

    def test_the_private_build_is_unchanged(self):
        self.assertIn("members", build_portal.ALLOW["guild"])
        self.assertNotIn("members", build_hosted.HOSTED_ALLOW["guild"])

    def test_the_sample_datasets_pass_the_forbidden_key_check_apart_from_the_guild_roster(self):
        for n in (1, 2, 3):
            with open(os.path.join(ROOT, "portal", "sample", "d%d.json" % n), encoding="utf-8") as f:
                data = json.load(f)
            found = [p for p in build_hosted.forbidden_keys(data) if "members" not in p.lower() and not p.startswith("person")]
            # The classic page's own Live Map tests still draw the positions of these invented samples (the page side is issue 125; the hosted server never serves the
            # samples). Exactly those keys are excused here and no others: a position anywhere else in a sample, or a position key of another name, fails.
            classic = [p for p in found if re.fullmatch(r"player\.(overview|vehicles\[[0-9]+\]|bases\[[0-9]+\])\.[xy]", p)]
            self.assertEqual([p for p in found if p not in classic], [], "sample d%d" % n)


if __name__ == "__main__":
    unittest.main()
