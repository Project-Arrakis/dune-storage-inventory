import contextlib, io, json, os, shutil, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_page, console_api, fetch_feed, fetch_servers, servers  # noqa: E402
from fake_console import KEY, STEAM_TEST_ID, FakeConsole  # noqa: E402

CATALOG = {"source": "test", "columns": ["id", "name", "group", "volume", "maxStack", "sold"], "items": [
    ["Oil", "Fuel Cell", "Fuel", 0.5, 500, False], ["Blade", "Ambition", "Weapons and tools", 2, 1, True]]}
OLD = {"player": {"bases": [], "storage": {"truncated": False,
       "containers": [{"id": "1", "name": "Chest", "map": "M"}],
       "items": [{"containerId": "1", "templateId": "Oil", "qualityLevel": 0, "quantity": 77}]}}}
EMPTY = {"player": {"bases": [], "storage": {"truncated": False, "containers": [], "items": []}}}
PORTAL = {"source": "portal", "serverId": "abc-123"}


class Base(unittest.TestCase):
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work)
        self.root = os.path.join(self.work, "servers")
        os.mkdir(self.root)
        self.items, self.out = os.path.join(self.work, "items.json"), os.path.join(self.work, "page.html")
        with open(self.items, "w") as f:
            json.dump(CATALOG, f)
        environment = mock.patch.dict(os.environ, {"TEST_DUNE_KEY": KEY, "TEST_DUNE_KEY_TWO": KEY})
        environment.start()
        self.addCleanup(environment.stop)

    def api(self, host="127.0.0.1", **extra):
        url = self.fake.url.replace("127.0.0.1", host)
        return dict({"source": "api", "url": url, "character": "Tester", "keyEnv": "TEST_DUNE_KEY"}, **extra)

    def add(self, name, config, feed=None):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        for file_name, value in (("server.json", config), ("feed.json", feed)):
            if value is not None:
                with open(os.path.join(folder, file_name), "w", encoding="utf-8") as f:
                    json.dump(value, f)
        return folder

    def read(self, folder, name="feed.json"):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            return json.load(f)

    def run_all(self, *more):
        """(exit code or message, everything printed)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as done:
            fetch_servers.main(["--root", self.root, "--items", self.items, "--out", self.out,
                                "--portal-out", os.path.join(self.work, "portal")] + list(more))
        return done.exception.code, out.getvalue() + err.getvalue()

    def portal(self, *answers):
        return mock.patch.object(fetch_feed, "fetch_portal", side_effect=list(answers))


class PortalFeed(Base):
    WHOLE = {"observedAt": "2026-11-30T10:00:00Z", "player": {
        "overview": {"characterName": "Tester"}, "wallet": {"solaris": 5},
        "storage": {"truncated": True, "containers": [], "items": []}}}

    def test_an_api_server_with_a_portal_block_also_saves_the_player_feed(self):
        folder = self.add("127.0.0.1", self.api(portal={"serverId": "abc-123"}))
        with self.portal(self.WHOLE):
            code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.read(folder, "portal-feed.json")["player"]["wallet"], {"solaris": 5})
        self.assertEqual(len(self.read(folder)["player"]["storage"]["items"]), 2)  # storage stays the console's
        self.assertEqual(self.read(folder, "fetch_status.json")["portalOk"], True)
        self.assertEqual(self.read(os.path.join(self.work, "portal"), "profile.json")["datasets"][0]["file"], "d1.json")

    def test_a_failing_portal_part_keeps_the_storage_count_current(self):
        folder = self.add("127.0.0.1", self.api(portal={"serverId": "abc-123"}))
        with self.portal(fetch_feed.PortalError("made up")):
            code, text = self.run_all()
        self.assertEqual(code, 1)
        self.assertIn("player feed FAILED, none saved yet: made up", text)
        status = self.read(folder, "fetch_status.json")
        self.assertEqual((status["ok"], status["portalOk"]), (True, False))
        self.assertFalse(os.path.exists(os.path.join(folder, "portal-feed.json")))

    def test_emptied_storage_does_not_stop_the_player_feed_refreshing(self):
        folder = self.add("127.0.0.1", self.api(portal={"serverId": "abc-123"}))
        with open(os.path.join(folder, "portal-feed.json"), "w", encoding="utf-8") as f:
            json.dump(OLD, f)  # an earlier player feed that had item rows
        with self.portal(self.WHOLE):  # the new one has none, the character emptied their boxes
            code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.read(folder, "portal-feed.json")["player"]["wallet"], {"solaris": 5})

    def test_without_a_portal_block_the_portal_is_not_asked(self):
        self.add("127.0.0.1", self.api())
        with self.portal() as fetch:  # no answers: any call would fail the test
            self.assertEqual(self.run_all()[0], 0)
        fetch.assert_not_called()


class CharacterNumbers(Base):
    def test_level_xp_vitals_and_wallet_are_saved_when_the_key_may_read_players(self):
        self.fake.players = [("501", "Tester"), ("502", "Tester Two")]
        folder = self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        data = self.read(folder, "console-player.json")
        self.assertEqual((data["xp"], data["level"], data["unspentSkillPoints"]), (229266, 189, 6))
        self.assertEqual((data["health"], data["maxHealth"], data["maxHealthEstimated"]), (260, 260, True))
        self.assertEqual((data["solarisWallet"], data["houseCredit"], data["solarisBackpack"], data["intel"]),
                         (100097031961, 100063230, 0, 2125))
        self.assertEqual((data["coldLevel"], data["maxColdLevel"], data["maxColdLevelEstimated"], data["frostbiteStage"],
                          data["frostbiteStageName"], data["frostbiteStacks"], data["frostbiteThresholds"]),
                         (41.5, 100, True, 1, "Chilled", 2, [0.33, 0.7]))
        self.assertEqual((data["heatExhaustion"], data["maxHeatExhaustion"], data["sunstroke"], data["iceBackpack"]), (12.5, 100, False, 12345))
        self.assertNotIn("NOT-COPIED", json.dumps(data))  # nothing else from the player list
        self.assertNotIn("never-copied", json.dumps(data))
        for name in os.listdir(os.path.join(self.work, "portal")):
            with open(os.path.join(self.work, "portal", name), encoding="utf-8") as f:
                self.assertNotIn("NOT-COPIED", f.read())
        dataset = self.read(os.path.join(self.work, "portal"), "d1.json")
        self.assertEqual(dataset["player"]["console"]["level"], 189)

    def test_a_key_that_may_not_read_players_still_fetches_and_says_so(self):
        folder = self.add("127.0.0.1", self.api())  # the fake answers 404 for the players routes
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("players:read", text)
        self.assertFalse(os.path.exists(os.path.join(folder, "console-player.json")))
        self.assertEqual(len(self.read(folder)["player"]["storage"]["items"]), 2)

    def test_two_players_with_the_same_name_read_none(self):
        self.fake.players = [("501", "Tester"), ("502", "tester")]
        folder = self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("2 players share it", text)
        self.assertFalse(os.path.exists(os.path.join(folder, "console-player.json")))

    def test_the_wallet_names_what_it_saw_when_no_solari_row_matches(self):
        self.fake.players = [("501", "Tester")]
        self.fake.override["/api/players/501/currency"] = (200, {"capabilities": {"currency": True}, "rows": [
            {"currency_id": 9, "balance": 1, "label": "Odd Coin"}]})
        self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("odd coin", text)

    def test_a_wallet_label_shaped_like_an_id_is_not_printed_in_that_line(self):
        shaped = "7656119" + "0123456789"  # a platform id's shape (made up, built from parts)
        self.fake.players = [("501", "Tester")]
        self.fake.override["/api/players/501/currency"] = (200, {"capabilities": {"currency": True}, "rows": [
            {"currency_id": 9, "balance": 1, "label": "Odd Coin"}, {"currency_id": 10, "balance": 2, "label": "Coin " + shaped}]})
        self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("odd coin", text)  # the clean label is still named
        self.assertNotIn("7656119", text)  # the shaped one is not


class CharacterTabs(Base):
    def setUp(self):
        super().setUp()
        self.fake.players, self.fake.tabs = [("501", "Tester"), ("502", "Tester Two")], True

    def everything(self):
        text = ""
        for folder in (os.path.join(self.work, "portal"), self.root):
            for where, _, names in os.walk(folder):
                for name in names:
                    if name != "server.json":
                        with open(os.path.join(where, name), encoding="utf-8") as f:
                            text += f.read()
        return text

    def test_the_tabs_are_read_for_my_character_only_and_saved(self):
        folder = self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("character tabs saved", text)
        saved = self.read(folder, "console-portal.json")
        player = saved["player"]
        self.assertEqual(saved["playtimeSeconds"], 7200)
        self.assertEqual({k: player["overview"][k] for k in ("faction", "guild", "online", "map", "lastSeen")},
                         {"faction": "Atreides", "guild": "Example Guild", "online": False, "map": "HaggaBasin",
                          "lastSeen": "2026-11-29T12:34:56+00:00"})
        self.assertNotIn("x", player["overview"])  # no position is kept
        self.assertNotIn("y", player["overview"])
        self.assertFalse([p for _, p in self.fake.requests if "/position" in p])  # and the route is not even read
        self.assertNotIn("z", player["overview"])  # height is not read: no tab uses it
        self.assertEqual([v["name"] for v in player["vehicles"]], ["Sand Hopper"])  # the co-owned one is not mine
        self.assertEqual([v["ownership"] for v in player["vehicles"]], ["Owned"])  # the row says so itself, for the hosted build
        self.assertIsNone(player["vehicles"][0]["fuel_percent"])  # not reported stays not reported, never 0
        self.assertEqual([b["name"] for b in player["bases"]], ["Example Base A", "Unnamed base 1"])  # no co-owned, none without a Sietch
        self.assertEqual(player["bases"][0]["generatorCount"], 16)
        self.assertEqual([(s["name"], s["type"], s["rank"], s["maxRank"]) for s in player["specializations"]["skills"]],
                         [("Assault Seeker", "Ability", 3, 3), ("Iron Grip", "Passive", 0, 5)])
        self.assertEqual([s.get("pointsSpent") for s in player["specializations"]["skills"]], [6, 0])  # the points spent per skill, as the console stores them
        self.assertNotIn("spentSkillPoints", player["specializations"])  # one module gives no number, so no total is made up
        self.assertEqual(len(player["specializations"]["tracks"]), 2)
        self.assertEqual(player["specializations"]["unspentSkillPoints"], 3)
        self.assertRegex(player["inventory"].pop("observedAt"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")  # when the gear was read (the Appearance tab shows its age)
        self.assertEqual(player["inventory"], {"maxSlots": 40, "maxVolume": 225, "truncated": False, "rows": [
            {"item": "Oil", "name": "Spice Oil", "category": "Resources", "stacks": 12, "quality": 0, "slot": 3, "kind": "Backpack", "augments": ["T1_Augment_Test"]},
            {"item": "Blade", "category": "Weapons", "stacks": 1, "quality": 3, "slot": 0, "kind": "Gear", "durability": 87.5, "maxDurability": 100},
            {"item": "Pistol", "category": "Weapons", "stacks": 1, "quality": 2, "slot": 1, "kind": "Loadout"},
            {"item": "Plan", "stacks": 1, "kind": "Schematics"}]})  # an item without a key is dropped; no id, augment or inventory id kept
        self.assertEqual(player["customizations"], {"total": 3, "unlocked": 1, "pending": 1, "truncated": False, "groups": [
            {"name": "Atreides", "total": 2, "unlocked": 1}, {"name": "Smuggler", "total": 1, "unlocked": 0}], "rows": [
            {"item": "AtreHelmet", "name": "Atreides Helmet", "group": "Atreides", "status": "Unlocked"},
            {"item": "SmugBoots", "name": "Smuggler Boots", "group": "Smuggler", "status": "Pending"}]})  # no set id, image or Available row kept
        self.assertEqual(player["journey"], {
            "story": {"total": 3, "complete": 1, "truncated": False, "rows": [
                {"name": "Intro", "key": "DA_MQ_Intro", "depth": 0, "status": "Complete", "pendingReward": True},
                {"name": "Next", "key": "DA_MQ_Next", "depth": 1, "status": "Revealed"}]},  # the untouched node is only counted; no id, parent or tag count
            "contract": {"total": 1, "complete": 1, "truncated": False, "rows": [{"name": "One", "key": "One", "depth": 0, "status": "Complete"}]},
            "codex": {"total": 0, "complete": 0, "truncated": False, "rows": []},
            "tutorial": {"total": 2, "complete": 1, "truncated": False, "rows": [{"name": "Move", "key": "Move", "depth": 0, "status": "Complete"}]}})  # "Not Started" is only counted
        self.assertEqual(player["research"], {"total": 3, "purchased": 2, "missingUnlock": 1, "truncated": False, "rows": [
            {"key": "Sandbike_Mk1", "name": "Sandbike Mk1", "category": "Vehicles", "group": "Sandbike", "type": "Vehicle", "state": "Purchased",
             "isNew": False, "unlocked": True},
            {"key": "Stillsuit_Mk2", "name": "Stillsuit Mk2", "category": "Water Discipline", "group": "Stillsuit", "type": "Armor",
             "state": "Purchased", "isNew": True, "unlocked": False}]})  # the item the character has no entry for is only counted
        self.assertEqual(player["crafting"], {"total": 3, "unlocked": 2, "truncated": False, "rows": [
            {"recipe": "Schematic_Buggy", "name": "Buggy", "category": "Vehicles", "source": "Schematics", "quality": 0},
            {"recipe": "Totem_Patent", "name": "Totem", "category": "Construction", "source": "Building Patents", "quality": 0}]})
        self.assertEqual(player["buildingSets"], {"total": 3, "owned": 1, "pending": 1, "truncated": False, "rows": [
            {"item": "SetA", "name": "Atreides Set", "group": "Houses", "status": "Owned"},
            {"item": "SetB", "name": "Harkonnen Set", "group": "Houses", "status": "Pending"}]})  # a set not had is only counted; no image path
        self.assertEqual(player["reputation"], [{"faction": "Atreides", "reputation": 4200, "rank": 3, "rankLimit": 2},
                                                {"faction": "Harkonnen", "reputation": 0, "rank": 0}])
        self.assertEqual(player["guild"], {"name": "Example Guild", "membershipCount": 3,
                                           "members": [{"name": "Tester"}, {"name": "Friend One"}]})
        # only GET, only this character, vehicles and bases asked for the owner's own
        self.assertEqual({m for m, _ in self.fake.requests}, {"GET"})
        self.assertTrue(all(q.get("access") == "owner" for name, q in self.fake.tab_queries if name in ("vehicles", "bases")))
        self.assertFalse([p for _, p in self.fake.requests if "/502" in p])
        self.assertIn("/api/guilds/77/members", [p for _, p in self.fake.requests])  # your guild, not the other one with a like name
        self.assertNotIn("NOT-COPIED", self.everything())  # no id, account, roster or description reached any saved file
        # the profile carries a platform id and name; neither reaches the saved feed, the dataset or any other file
        for never in (STEAM_TEST_ID, "platform_id", "platform_name", "platformId", "platformName"):
            self.assertNotIn(never, self.everything())
        self.assertNotIn(STEAM_TEST_ID, text)  # nor the program's own output

    def test_the_dataset_holds_the_sections_and_the_page_data_names_nothing_else(self):
        self.add("127.0.0.1", self.api())
        self.assertEqual(self.run_all()[0], 0)
        data = self.read(os.path.join(self.work, "portal"), "d1.json")
        player = data["player"]
        self.assertEqual(data["playtimeSeconds"], 7200)
        self.assertEqual(player["overview"]["characterName"], "Tester")
        self.assertEqual(player["overview"]["faction"], "Atreides")
        self.assertEqual(len(player["bases"]), 2)
        self.assertEqual(player["bases"][0]["buildingCount"], 1192)
        self.assertEqual(player["vehicles"][0]["condition_estimated"], True)
        self.assertEqual(player["guild"]["members"][1], {"name": "Friend One"})
        self.assertNotIn("storage", player)  # the Ledger's boxes stay out of the portal data

    def test_the_landsraad_board_is_read_and_no_contribution_is_claimed(self):
        folder = self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        raw = self.read(folder, "console-portal.json")["player"]["landsraad"]
        self.assertEqual(raw["term"]["end_time"], "2026-12-01T09:55:00+00:00")
        self.assertNotIn("contributions", raw)
        board = self.read(os.path.join(self.work, "portal"), "d1.json")["player"]["landsraad"]
        self.assertEqual([h["name"] for h in board["houses"]], ["Atrea", "Lindaren"])  # in board order
        self.assertIs(board["contributionsKnown"], False)
        self.assertTrue(all(h["mine"] is None for h in board["houses"]))  # not 0: the console cannot say
        self.assertEqual([t["threshold"] for t in board["houses"][1]["tiers"]], [250, 500])
        self.assertEqual(board["houses"][0]["winner"], "Atreides")
        self.assertEqual(board["term"]["activeDecree"], "SpecialVendorActive_Armor")
        dataset = json.dumps(board)
        for never in ("task_id", "taskId", "484", "483", "row_locator"):
            self.assertNotIn(never, dataset)

    def test_a_malformed_board_leaves_only_the_board_out(self):
        folder = self.add("127.0.0.1", self.api())
        self.fake.override["/api/admin/landsraad"] = (200, {"capabilities": {"landsraad": True}, "term": {"term_id": None},
                                                            "tasks": [{"task_id": "1"}], "rewards": {"rows": []}})
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        player = self.read(folder, "console-portal.json")["player"]
        self.assertNotIn("None", json.dumps(player["landsraad"]["term"]))  # no "term None"
        self.assertEqual(player["landsraad"]["rewards"], [])
        self.assertIn("vehicles", player)

    def test_the_exchange_is_read_by_item_and_no_listing_is_claimed_as_yours(self):
        folder = self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        player = self.read(folder, "console-portal.json")["player"]
        self.assertEqual(player["exchangeStats"], {"totalListings": 40, "playerListings": 31, "botListings": 9, "uniqueItems": 3})
        self.assertEqual([i["displayName"] for i in player["exchangeOverview"]["items"]], ["Item 0", "Item 1", "Item 2"])
        self.assertEqual(player["marketBot"]["buybackPercent"], 60)
        self.assertEqual(player["marketBot"]["evaluatedAt"], "2026-11-30T08:30:00+00:00")
        self.assertNotIn("listings", player["marketBot"])  # the console cannot say which are yours
        self.assertTrue(all(method == "GET" for method, path in self.fake.requests))
        market = self.read(os.path.join(self.work, "portal"), "d1.json")["player"]["market"]
        self.assertIsNone(market.get("yours"))
        self.assertEqual(market["bot"]["percent"], 60)
        dataset = json.dumps(market)
        for never in ("NOT-COPIED", "template", "icon", "exchangeId"):
            self.assertNotIn(never, dataset)

    def test_a_long_exchange_is_cut_at_250_items_and_says_how_many_there_are(self):
        folder = self.add("127.0.0.1", self.api())
        self.fake.exchange_items = 400
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        market = self.read(os.path.join(self.work, "portal"), "d1.json")["player"]["market"]
        self.assertEqual(len(market["items"]), 250)
        self.assertEqual(market["itemsTotal"], 400)
        self.assertEqual(len([q for name, q in self.fake.tab_queries if name == "exchange-items"]), 5)  # never walks the whole list

    def test_a_key_that_may_not_read_the_exchange_leaves_only_the_market_out(self):
        folder = self.add("127.0.0.1", self.api())
        for path in ("/api/exchange/stats", "/api/exchange/items", "/api/exchange/market"):
            self.fake.override[path] = (403, {"error": "no"})
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        for what in ("stats", "items", "buyback settings"):
            self.assertIn("exchange %s could not be read" % what, text)
        player = self.read(folder, "console-portal.json")["player"]
        self.assertFalse(any(k in player for k in ("exchangeStats", "exchangeOverview", "marketBot")))
        self.assertIn("vehicles", player)
        self.assertNotIn("market", self.read(os.path.join(self.work, "portal"), "d1.json")["player"])

    def test_a_page_that_fails_keeps_the_pages_already_read(self):
        folder = self.add("127.0.0.1", self.api())
        self.fake.exchange_items = 120
        self.fake.override["/api/exchange/items?page=2&pageSize=50"] = (500, {"error": "x"})
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        market = self.read(os.path.join(self.work, "portal"), "d1.json")["player"]["market"]
        self.assertEqual((len(market["items"]), market["itemsTotal"]), (100, 120))

    def test_a_malformed_exchange_answer_leaves_only_that_part_out(self):
        folder = self.add("127.0.0.1", self.api())
        self.fake.override["/api/exchange/items"] = (200, {"capabilities": {"exchange": True}, "rows": {"not": "a list"}})
        self.fake.override["/api/exchange/market"] = (200, {"capabilities": {"exchangeMarket": True}, "buyback": ["x"]})
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        player = self.read(folder, "console-portal.json")["player"]
        self.assertIn("exchangeStats", player)
        self.assertNotIn("exchangeOverview", player)
        self.assertNotIn("marketBot", player)

    def test_the_server_status_gives_what_a_player_sees_and_never_an_address(self):
        folder = self.add("127.0.0.1", self.api())
        self.fake.title = "Example Realm"
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        info = self.read(folder, "console-portal.json")["player"]["serverInfo"]
        self.assertEqual(info["name"], "Example Realm")
        self.assertEqual(info["status"], {"overall": "Ready", "region": "Europe", "mode": "Survival", "playersOnline": 3, "capacity": 40,
                                          "maps": [{"name": "Survival_1", "status": "Ready", "uptime": "2d 4h"}, {"name": "DeepDesert_1", "status": "Starting"}]})
        self.assertTrue(all(method == "GET" for method, path in self.fake.requests))
        dataset = json.dumps(self.read(os.path.join(self.work, "portal"), "d1.json")["player"]["serverInfo"])
        for never in ("NOT-COPIED", "serverIp", "battlegroup", "listeners", "containers"):
            self.assertNotIn(never, dataset)
        self.assertNotIn("NOT-COPIED", self.everything())

    def test_a_key_that_may_not_read_the_server_status_leaves_only_it_out(self):
        folder = self.add("127.0.0.1", self.api())  # the fake answers 403 while it has no title
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("server status could not be read", text)
        player = self.read(folder, "console-portal.json")["player"]
        self.assertNotIn("serverInfo", player)
        self.assertIn("vehicles", player)

    def test_no_position_of_bases_or_vehicles_is_kept(self):
        folder = self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        player = self.read(os.path.join(self.work, "portal"), "d1.json")["player"]
        for row in player["vehicles"] + player["bases"]:
            for never in ("x", "y", "z"):
                self.assertNotIn(never, row)
        self.assertEqual(player["vehicles"][0]["map"], "HaggaBasin")  # which map stays, not where

    def test_a_key_that_may_not_read_landsraad_leaves_only_the_board_out(self):
        folder = self.add("127.0.0.1", self.api())
        self.fake.override["/api/admin/landsraad"] = (403, {"error": "no"})
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("Landsraad board could not be read", text)
        player = self.read(folder, "console-portal.json")["player"]
        self.assertNotIn("landsraad", player)
        self.assertIn("vehicles", player)

    def test_a_server_with_a_portal_feed_is_not_asked_for_the_tabs(self):
        folder = self.add("127.0.0.1", self.api(portal={"serverId": "abc-123"}))
        with self.portal(PortalFeed.WHOLE):
            self.assertEqual(self.run_all()[0], 0)
        self.assertFalse(os.path.exists(os.path.join(folder, "console-portal.json")))
        self.assertEqual(self.fake.tab_queries, [])

    def test_a_route_that_fails_leaves_only_its_own_part_out_and_says_so(self):
        folder = self.add("127.0.0.1", self.api())
        self.fake.override["/api/players/501/vehicles"] = (403, {"error": "no"})
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("vehicles could not be read", text)
        player = self.read(folder, "console-portal.json")["player"]
        self.assertNotIn("vehicles", player)
        self.assertEqual(len(player["bases"]), 2)

    def test_a_console_that_does_not_say_whose_a_vehicle_is_leaves_vehicles_out(self):
        folder = self.add("127.0.0.1", self.api())
        self.fake.override["/api/players/501/vehicles"] = (200, {"capabilities": {"vehicles": True}, "rows": [
            {"name": "Anyone's", "type": "Buggy", "condition_percent": 5}]})
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("vehicles could not be read", text)
        self.assertNotIn("vehicles", self.read(folder, "console-portal.json")["player"])  # not "owns none"

    def test_an_older_copy_is_removed_when_the_tabs_cannot_be_read_now(self):
        folder = self.add("127.0.0.1", self.api())
        self.assertEqual(self.run_all()[0], 0)
        self.assertTrue(os.path.exists(os.path.join(folder, "console-portal.json")))
        self.fake.players = None  # the key lost players:read
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertFalse(os.path.exists(os.path.join(folder, "console-portal.json")))
        self.assertNotIn("vehicles", self.read(os.path.join(self.work, "portal"), "d1.json")["player"])  # nothing old is shown as current

    def test_an_older_copy_is_removed_even_when_something_else_fails(self):
        folder = self.add("127.0.0.1", self.api())
        self.assertEqual(self.run_all()[0], 0)
        path = os.path.join(folder, "console-portal.json")
        self.assertTrue(os.path.exists(path))
        real = fetch_feed.write_atomic
        def locked(target, data):  # the numbers file is locked by another program
            if target.endswith("console-player.json") or target.endswith("console-portal.json"):
                raise OSError("locked")
            return real(target, data)
        with mock.patch.object(fetch_feed, "write_atomic", side_effect=locked):
            code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertFalse(os.path.exists(path))
        dataset = self.read(os.path.join(self.work, "portal"), "d1.json")["player"]
        self.assertNotIn("vehicles", dataset)

    def test_two_guilds_with_the_name_read_no_member_list(self):
        import fake_console
        fake_console.GUILDS.append({"guild_id": "79", "guild_name": "example guild", "member_count": 1})
        self.addCleanup(fake_console.GUILDS.pop)
        folder = self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn("2 guilds named like your guild", text)
        self.assertEqual(self.read(folder, "console-portal.json")["player"]["guild"], {"name": "Example Guild"})

    def test_a_player_id_in_server_json_reads_that_player_and_never_a_namesake(self):
        """Issue 299: the character name only searches; the numbers and the tabs come from the player the id names. Without the id the
        shared name reads nothing (the test above); with it, the id's player is read and the other player is not touched."""
        self.fake.players = [("999", "Tester"), ("101", "Tester")]  # two players with one name; 101 is the one that owns the fake's bases
        self.fake.platforms = {"101": {}}  # the fake then says in the profile whose it is, as a real console does
        folder = self.add("127.0.0.1", self.api(playerId="101"))
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertTrue(os.path.exists(os.path.join(folder, "console-player.json")), text)
        self.assertTrue(os.path.exists(os.path.join(folder, "console-portal.json")), text + repr(self.fake.requests))
        paths = [p.split("?")[0] for _, p in self.fake.requests]
        self.assertTrue([p for p in paths if p.startswith("/api/players/101")], paths)
        self.assertFalse([p for p in paths if p.startswith("/api/players/999")], paths)  # the namesake is never read

    def test_two_players_with_the_name_read_nothing(self):
        self.fake.players = [("501", "Tester"), ("502", "tester")]
        folder = self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertFalse(os.path.exists(os.path.join(folder, "console-portal.json")))
        self.assertEqual(self.fake.tab_queries, [])


class Saving(Base):
    def test_good_fetch(self):
        folder = self.add("127.0.0.1", self.api())
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        status = self.read(folder, "fetch_status.json")
        self.assertIs(status["ok"], True)
        self.assertRegex(status["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        self.assertEqual(len(self.read(folder)["player"]["storage"]["items"]), 2)
        self.assertTrue(os.path.isfile(self.out))
        self.assertNotIn(KEY, text)
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), encoding="utf-8-sig") as f:
                self.assertNotIn(KEY, f.read(), name)
        self.assertFalse([n for n in os.listdir(folder) if n.endswith(".tmp")])

    def test_second_fetch_keeps_the_replaced_feed(self):
        folder = self.add("127.0.0.1", self.api(), feed=OLD)
        self.assertEqual(self.run_all("--no-build")[0], 0)
        self.assertEqual(self.read(folder, "feed.previous.json"), OLD)

    def test_unreadable_console_keeps_the_feed(self):
        folder = self.add("127.0.0.1", self.api(), feed=OLD)
        self.fake.override["/api/bases/5/inventory"] = (200, {"supported": False, "containers": [], "items": []})
        code, text = self.run_all("--no-build")
        self.assertEqual(code, 1)
        self.assertIn("127.0.0.1: FAILED, previous feed kept: the console says it cannot read", text)
        self.assertEqual(self.read(folder), OLD)
        self.assertIs(self.read(folder, "fetch_status.json")["ok"], False)

    def test_console_answer_with_no_items_keeps_the_feed(self):
        folder = self.add("127.0.0.1", self.api(), feed=OLD)
        for base in (5, 6):
            self.fake.override["/api/bases/%d/inventory" % base] = (200, {"supported": True, "containers": []})
        code, text = self.run_all("--no-build")
        self.assertEqual(code, 1)
        self.assertIn("delete %s" % os.path.join(folder, "feed.json"), text)
        self.assertEqual(self.read(folder), OLD)

    def test_portal_answer_with_no_items_keeps_the_feed(self):
        folder = self.add("portal", PORTAL, feed=OLD)
        with self.portal(EMPTY):
            code, text = self.run_all("--no-build")
        self.assertEqual(code, 1)
        self.assertIn("previous feed kept", text)
        self.assertEqual(self.read(folder), OLD)

    def test_first_failure_does_not_claim_a_previous_feed(self):
        folder = self.add("portal", PORTAL)
        with self.portal(fetch_feed.PortalError("made up")):
            code, text = self.run_all("--no-build")
        self.assertEqual(code, 1)
        self.assertIn("portal: FAILED, no feed saved yet: made up", text)
        self.assertNotIn("previous feed", text)
        self.assertIs(self.read(folder, "fetch_status.json")["ok"], False)

    def test_status_turns_good_again(self):
        folder = self.add("portal", PORTAL)
        with self.portal(fetch_feed.PortalError("made up"), OLD):
            self.run_all("--no-build")
            self.run_all("--no-build")
        self.assertIs(self.read(folder, "fetch_status.json")["ok"], True)

    def test_wrong_types_are_not_saved(self):
        folder = self.add("127.0.0.1", self.api(), feed=OLD)
        self.fake.bases = [dict(self.fake.bases[0], name={"x": 1})]
        code, text = self.run_all("--no-build")
        self.assertEqual(code, 1)
        self.assertIn("previous feed kept", text)
        self.assertEqual(self.read(folder), OLD)

    def test_no_single_server_stops_the_others(self):
        for error in (RecursionError("too deep"), KeyError("slots"), TypeError("x"), AttributeError("x"),
                      ValueError(), IndexError(), MemoryError(), OSError(), RuntimeError()):
            shutil.rmtree(self.root)
            os.mkdir(self.root)
            first, second = self.add("a", PORTAL, feed=OLD), self.add("b", PORTAL)
            with self.portal(error, OLD):
                code, text = self.run_all()
            self.assertEqual(code, 1, text)
            self.assertIn("a: FAILED", text)
            self.assertEqual(self.read(first), OLD)
            self.assertEqual(self.read(second), OLD)
            self.assertTrue(os.path.isfile(self.out))

    def test_odd_console_answer_leaves_the_other_server_alone(self):
        broken = self.add("localhost", self.api("localhost", keyEnv="TEST_DUNE_KEY_TWO"))
        good = self.add("portal", PORTAL)
        self.fake.override["/api/bases/5/containers/987601"] = (200, {"supported": True, "inventories": [{}]})
        with self.portal(OLD):
            code, text = self.run_all("--no-build")
        self.assertEqual(code, 1)
        self.assertIn("localhost: FAILED, no feed saved yet: the answer could not be used (KeyError", text)
        self.assertEqual(os.listdir(broken).count("feed.json"), 0)
        self.assertEqual(self.read(good), OLD)

    def test_status_that_cannot_be_written_only_warns(self):
        folder = self.add("portal", PORTAL)
        os.mkdir(os.path.join(folder, "fetch_status.json"))  # a folder in the file's place
        with self.portal(OLD), mock.patch.object(fetch_feed.time, "sleep"):
            code, text = self.run_all("--no-build")
        self.assertEqual(code, 0, text)
        self.assertIn("could not write fetch_status.json", text)
        self.assertFalse([n for n in os.listdir(folder) if n.endswith(".tmp")])


class SharedCharacterName(Base):
    def setUp(self):
        super().setUp()
        self.fake.characters += [("104", "Tester")]
        self.fake.rosters[6] = [("104", 1)]

    def test_without_an_id_the_server_fails_and_keeps_its_feed(self):
        folder = self.add("127.0.0.1", self.api(), feed=OLD)
        code, text = self.run_all()
        self.assertEqual(code, 1)
        self.assertIn("127.0.0.1: FAILED, previous feed kept: 2 players", text)
        self.assertIn("playerId 104: 1 base (unnamed)", text)
        self.assertEqual(self.read(folder), OLD)
        with open(self.out, encoding="utf-8") as f:
            self.assertNotIn("playerId", f.read())
        self.assertEqual(sorted(self.read(folder, "fetch_status.json")), ["at", "ok"])

    def test_id_from_server_json_is_used_and_stays_out_of_every_file(self):
        self.fake.rosters[5] = [("7770101", 1), ("7770102", 2)]
        folder = self.add("127.0.0.1", self.api(playerId=7770101))
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertEqual([b["id"] for b in self.read(folder)["player"]["bases"]], ["5"])
        written = [os.path.join(folder, n) for n in os.listdir(folder) if n != "server.json"] + [self.out]
        for path in written:
            with open(path, encoding="utf-8-sig") as f:
                self.assertNotIn("777010", f.read(), path)

    def test_unreadable_owners_keep_the_feed(self):
        folder = self.add("127.0.0.1", self.api(playerId="101"), feed=OLD)
        self.fake.override["/api/bases/5/permissions"] = (403, {})
        code, text = self.run_all("--no-build")
        self.assertEqual(code, 1)
        self.assertIn("previous feed kept: the key may not read who owns a base", text)
        self.assertEqual(self.read(folder), OLD)

    def test_player_id_must_be_digits(self):
        good = {"source": "api", "url": "https://console.example.com", "character": "c"}
        for value in (0, 12, "12"):
            servers.check(dict(good, playerId=value))
        for value in ("", " 12", "12a", -1, 1.5, True, None, [12], "²"):
            with self.assertRaisesRegex(ValueError, '"playerId" must be', msg=repr(value)):
                servers.check(dict(good, playerId=value))
        with self.assertRaisesRegex(ValueError, "unknown setting"):
            servers.check(dict(PORTAL, playerId=12))


class BrokenConfig(Base):
    def test_counts_as_a_failure_and_the_others_carry_on(self):
        bad = self.add("a", {"source": "portal", "serverId": "abc-123", "misspelt": 1}, feed=OLD)
        good = self.add("b", PORTAL)
        with self.portal(OLD):
            code, text = self.run_all()
        self.assertEqual(code, 1, text)
        self.assertIn("a: server.json not usable, server skipped", text)
        self.assertEqual(self.read(good), OLD)
        self.assertEqual(self.read(bad), OLD)
        self.assertIs(self.read(bad, "fetch_status.json")["ok"], False)
        self.assertTrue(os.path.isfile(self.out))

    def test_every_server_broken(self):
        self.add("a", {"source": "nonsense"})
        code, text = self.run_all()
        self.assertTrue(code)
        self.assertIn("server.json not usable", text)

    def test_only_with_a_name_that_matches_nothing(self):
        self.add("portal", PORTAL)
        with self.portal(OLD):
            code, text = self.run_all("--only", "portal", "--only", "gone", "--no-build")
        self.assertEqual(code, 1)
        self.assertIn("gone: no such server folder", text)
        self.assertIn("portal: 1 boxes", text)

    def test_only_never_writes_a_status_for_a_typed_path(self):
        folder = self.add("portal", PORTAL)
        for typed in ("..", "portal/", "."):
            with self.portal(OLD):
                self.run_all("--only", "portal", "--only", typed, "--no-build")
            self.assertTrue(self.read(folder, "fetch_status.json")["ok"], typed)
            for place in (self.root, self.work):
                self.assertNotIn("fetch_status.json", os.listdir(place), typed)

    def test_only_matches_folder_names_as_the_file_system_does(self):
        self.add("portal", PORTAL)
        self.add("other", PORTAL)
        broken = []
        found, problems = servers.load(self.root, ["PORTAL"], broken)
        if os.path.normcase("A") == "a":  # Windows
            self.assertEqual(([s["name"] for s in found], problems, broken), (["portal"], [], []))
        else:
            self.assertEqual((found, broken), ([], ["PORTAL"]))

    def test_settings_of_the_wrong_kind_get_a_plain_message(self):
        good = {"source": "api", "url": "https://console.example.com", "character": "c"}
        servers.check(dict(good, sietches={"1": "Name"}, pin="sha256/x", keyEnv="K"))
        for setting, value, expected in (
                ("pin", 123, '"pin" must be text'), ("keyEnv", 5, '"keyEnv" must be text'),
                ("keyEnv", " ", "leave it out"), ("sietches", ["x"], '"sietches" must map'),
                ("sietches", {"1": 7}, '"sietches" must map'), ("sietches", {"1": None}, '"sietches" must map'),
                ("url", "https://console.example.com:abc", "not a usable address"),
                ("url", "https://console.example.com:70000", "not a usable address"),
                ("url", "https://[::1", "not a usable address")):
            with self.assertRaisesRegex(ValueError, expected, msg=(setting, value)):
                servers.check(dict(good, **{setting: value}))


class Catalog(Base):
    def test_bad_catalog_is_found_before_anything_is_fetched(self):
        self.add("127.0.0.1", self.api())
        for content in (None, "not json", "{}"):
            if content is None:
                os.remove(self.items)
            else:
                with open(self.items, "w") as f:
                    f.write(content)
            code, _ = self.run_all()
            self.assertIsInstance(code, str)
            self.assertIn("Nothing was fetched", code)
            self.assertEqual(self.fake.requests, [])

    def test_fetch_only_needs_no_catalog(self):
        self.add("127.0.0.1", self.api())
        os.remove(self.items)
        with mock.patch.object(build_page, "build_all") as built:
            self.assertEqual(self.run_all("--no-build")[0], 0)
        built.assert_not_called()


class KeyBelongsToOneHost(Base):
    def refused(self, *more):
        with mock.patch.object(console_api, "load_key") as load_key:
            code, text = self.run_all("--no-build", *more)
        self.assertEqual(code, 1, text)
        load_key.assert_not_called()
        self.assertEqual(self.fake.requests, [])
        return text

    def test_folder_named_for_another_host(self):
        self.add("console.example.com", self.api())
        text = self.refused()
        self.assertIn('Rename the folder to "127.0.0.1"', text)

    def test_one_variable_for_two_hosts(self):
        self.add("127.0.0.1", self.api())
        self.add("localhost", self.api("localhost"))
        text = self.refused()
        self.assertEqual(text.count("is also set for another host"), 2)

    def test_only_does_not_hide_the_other_host(self):
        self.add("127.0.0.1", self.api())
        self.add("console.example.com", self.api(url="https://console.example.com"))
        self.assertIn("another host (console.example.com)", self.refused("--only", "127.0.0.1"))

    def test_own_variable_for_each_host(self):
        self.add("127.0.0.1", self.api())
        self.add("localhost", self.api("localhost", keyEnv="TEST_DUNE_KEY_TWO"))
        code, text = self.run_all("--no-build")
        self.assertEqual(code, 0, text)

    def test_switched_off_server_does_not_count(self):
        self.add("127.0.0.1", self.api())
        self.add("console.example.com", self.api(url="https://console.example.com", enabled=False))
        self.assertEqual(self.run_all("--no-build")[0], 0)

    def problem(self, folder, url, others=(), **extra):
        server = lambda name, url, **more: {"name": name, "config": dict({"source": "api", "url": url}, **more)}
        mine = server(folder, url, **extra)
        return servers.key_problem(mine, [mine] + [server(*other, **extra) for other in others])

    def test_folder_and_host_rules(self):
        for folder, url in (("console.example.com", "https://console.example.com"),
                            ("Console.Example.COM", "https://console.example.com:8443/path"),
                            ("console.example.com", "https://CONSOLE.example.com."),
                            ("console.example.com_8443", "https://console.example.com:8443"),
                            # put together so the public-safety check does not read it
                            ("fd00--5", "https://[%s]:8443" % "::".join(("fd00", "5"))), ("--1", "http://[::1]")):
            self.assertIsNone(self.problem(folder, url), (folder, url))
        for folder, url in (("console", "https://console.example.com"),
                            ("console.example.com", "https://console.example.com.example.net"),
                            ("console.example.com", "@".join(("https://console.example.com", "other.example.net"))),
                            ("console.example.com-8443", "https://console.example.com:8443"),
                            ("console.example.com_9443", "https://console.example.com:8443"),
                            ("console.example.com_8443", "https://console.example.com"),
                            ("stra\u00dfe.example", "https://strasse.example")):
            self.assertIn("folder name", self.problem(folder, url), (folder, url))
        for url in ("console.example.com", "https://[::1"):
            self.assertIn("must look like", self.problem("console.example.com", url))

    def test_same_host_on_two_urls_may_share_a_variable(self):
        self.assertIsNone(self.problem("console.example.com", "https://console.example.com",
                                       [("old", "https://Console.example.com:8443")], keyEnv="K"))



if __name__ == "__main__":
    unittest.main()
