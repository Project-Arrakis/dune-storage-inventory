import contextlib, datetime, io, json, os, shutil, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_page, build_portal, servers  # noqa: E402

NOW = datetime.datetime(2026, 11, 30, 12, tzinfo=datetime.timezone.utc)
CATALOG = {"source": "test", "columns": ["id", "name", "group", "volume", "maxStack"],
           "items": [["Oil", "Fuel Cell", "Fuel", 0.5, 500]]}

# Values that must never reach a dataset (ids, other players) or the Ledger (anything personal beyond storage).
# They are built from parts so that no public-safety scan reads them as real.
STEAM, ACCOUNT, PERMISSIONS, OTHER_MEMBER = "7656" + "1198000000001", "acct-" + "4711", "perm-" + "list-9", "Other" + "Member"
MEMBER_ID, MEMBER_SEEN = "member-" + "id-5", "seen-" + "yesterday"
BASE_X, VEHICLE_ID, JOURNEY_NAME = 7123456, "veh-" + "id-8", "Secret" + "Journey"


def whole_feed():
    return {"server": {"name": "Example Server"}, "observedAt": "2026-11-30T10:00:00Z", "playtimeSeconds": 3600,
            "mapEnabled": True, "extraTopLevel": "NEW-TOP-LEVEL-FIELD",
            "player": {
                "steamId": STEAM, "accountId": ACCOUNT, "somethingNew": "NEW-SECTION-VALUE",
                "overview": {"characterName": "Tester", "level": 5, "faction": "Atreides", "guild": "Guild A",
                             "online": True, "steamId": STEAM, "homeSietch": {"name": "Sietch X", "partitionId": 9},
                             "map": "Hagga Basin", "x": 1, "y": 2, "z": 3},
                "wallet": {"solaris": 90817263, "intel": 17, "factionReputation": [{"faction": "Atreides", "reputation": 99}]},
                "specializations": {"unspentSkillPoints": 2, "purchasedKeystones": ["KEYSTONE-LIST"],
                                    "skills": [{"id": "SKILL-ID", "name": "Shown skill", "type": "Ability", "rank": 1, "maxRank": 3,
                                                "unlockedBy": "NEW-SKILL-FIELD"}],
                                    "tracks": [{"name": "Combat", "level": 4, "xp": 90, "trackId": "TRACK-ID"}]},
                "journeys": {"completed": [{"name": JOURNEY_NAME}, {"name": JOURNEY_NAME}], "current": [], "remaining": 3},
                "vehicles": [{"id": VEHICLE_ID, "type": "Buggy", "condition_percent": 50, "fuel_percent": 60,
                              "map": "Hagga Basin", "x": 11, "y": 22, "z": BASE_X}],
                "bases": [{"id": "b1", "name": "Home", "type": "Permanent base", "ownership": "Owned", "buildingCount": 10,
                           "generatorCount": 1, "generatorRuntimeSeconds": 7200, "permissions": [PERMISSIONS],
                           "x": 11, "y": 22, "z": BASE_X, "waterContainers": [{"stored": 1, "capacity": 2, "percent": 50, "id": "w1"}]}],
                "guild": {"name": "Guild A", "role": "Leader", "membershipCount": 2,
                          "members": [{"name": OTHER_MEMBER, "role": "Member", "level": 7, "status": "Online", "id": MEMBER_ID,
                              "steamId": STEAM, "lastSeen": MEMBER_SEEN}], "onlineMembers": [OTHER_MEMBER]},
                "serverInfo": {"name": "Example Server", "transfers": {"worldClosingSoon": False}, "address": "203.0.113.9"},
                "landsraad": {"board": [{"house_name": "Hidden House"}]},
                "storage": {"truncated": False, "containers": [{"id": "c1", "name": "Chest", "map": "M"}],
                            "items": [{"containerId": "c1", "templateId": "Oil", "qualityLevel": 0, "quantity": 5}]},
            }}


class ConsoleNumbers(unittest.TestCase):
    OWN = {"xp": 100, "level": 7, "health": 250.5, "maxHealthEstimated": True, "solarisWallet": 5,
           "steamId": STEAM, "extra": "NEW-FIELD", "level2": {"nested": "NEW-NESTED"}}

    def test_only_the_named_numbers_reach_the_dataset(self):
        data = build_portal.dataset(whole_feed(), {}, 1, "S", self.OWN)
        self.assertEqual(data["player"]["console"], {"xp": 100, "level": 7, "health": 250.5,
                                                     "maxHealthEstimated": True, "solarisWallet": 5})
        self.assertNotIn(STEAM, json.dumps(data))

    def test_without_console_numbers_the_dataset_has_no_console_section(self):
        self.assertNotIn("console", build_portal.dataset(whole_feed(), {}, 1, "S")["player"])
        self.assertNotIn("console", build_portal.dataset(whole_feed(), {}, 1, "S", {"unknown": 1})["player"])


class Folders(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work)
        self.root, self.out = os.path.join(self.work, "servers"), os.path.join(self.work, "portal")
        os.mkdir(self.root)

    def add(self, name, config, **files):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        with open(os.path.join(folder, "server.json"), "w", encoding="utf-8") as f:
            json.dump(config, f)
        for file_name, value in files.items():
            with open(os.path.join(folder, file_name), "w", encoding="utf-8") as f:
                json.dump(value, f)
        return folder

    def build(self):
        problems = []
        count = build_portal.build_all(self.root, self.out, NOW, problems)
        return count, problems

    def read(self, name):
        with open(os.path.join(self.out, name), encoding="utf-8") as f:
            return json.load(f)


class Scrubbing(unittest.TestCase):
    def test_only_named_fields_pass(self):
        spec = {"a": True, "b": {"c": True}, "rows": [{"n": True}]}
        value = {"a": 1, "x": 2, "b": {"c": "t", "d": 1}, "rows": [{"n": 1, "id": 7}, "junk", {"id": 8}]}
        self.assertEqual(build_portal.scrub(value, spec), {"a": 1, "b": {"c": "t"}, "rows": [{"n": 1}, {}]})

    def test_a_list_or_object_where_a_value_is_expected_is_dropped(self):
        self.assertIsNone(build_portal.scrub({"x": 1}, True))
        self.assertIsNone(build_portal.scrub([1], True))
        self.assertIsNone(build_portal.scrub("text", {"a": True}))
        self.assertIsNone(build_portal.scrub({"a": 1}, [{"a": True}]))

    def test_an_empty_row_spec_keeps_only_how_many(self):
        self.assertEqual(build_portal.scrub([{"name": "a"}, {"name": "b"}], [{}]), [{}, {}])

    def test_text_is_cut_and_nulls_are_kept(self):
        self.assertEqual(len(build_portal.scrub("x" * 5000, True)), build_portal.MAX_TEXT)
        self.assertEqual(build_portal.scrub({"a": None}, {"a": True}), {"a": None})

    def test_rows_are_capped(self):
        rows = build_portal.scrub([{"n": 1}] * (build_portal.MAX_ROWS + 50), [{"n": True}])
        self.assertEqual(len(rows), build_portal.MAX_ROWS)


class Building(Folders):
    def test_one_dataset_per_server_and_a_profile_that_only_lists_them(self):
        self.add("one", {"source": "file", "person": "Alt One"}, **{"feed.json": whole_feed()})
        self.add("two", {"source": "file"}, **{"feed.json": whole_feed()})
        count, problems = self.build()
        self.assertEqual((count, problems), (2, []))
        profile = self.read("profile.json")
        self.assertEqual(profile["datasets"], [{"id": "d1", "file": "d1.json"}, {"id": "d2", "file": "d2.json"}])
        self.assertEqual(set(profile), {"schema", "generated", "datasets"})
        self.assertEqual(self.read("d1.json")["person"], "Alt One")
        self.assertIsNone(self.read("d2.json")["person"])
        self.assertEqual(self.read("d1.json")["player"]["wallet"], {"solaris": 90817263, "intel": 17})

    def test_the_allow_list_decides_not_the_feed(self):
        self.add("one", {"source": "file"}, **{"feed.json": whole_feed()})
        self.build()
        text = json.dumps(self.read("d1.json"))
        for never in (STEAM, ACCOUNT, PERMISSIONS, MEMBER_ID, MEMBER_SEEN, str(BASE_X), VEHICLE_ID, JOURNEY_NAME, "NEW-SECTION-VALUE",
                      "NEW-TOP-LEVEL-FIELD", "SKILL-ID", "NEW-SKILL-FIELD", "KEYSTONE-LIST", "TRACK-ID", "Hidden House", "203.0.113.9", "partitionId", "factionReputation",
                      '"id"', "storage", "containerId", "lastSeen\": \"" + MEMBER_SEEN):
            self.assertNotIn(never, text)
        player = self.read("d1.json")["player"]
        self.assertEqual(player["journeys"], {"completed": [{}, {}], "current": [], "remaining": 3})
        self.assertEqual(player["specializations"], {"unspentSkillPoints": 2,
                                                     "skills": [{"name": "Shown skill", "type": "Ability", "rank": 1, "maxRank": 3}],
                                                     "tracks": [{"name": "Combat", "level": 4, "xp": 90}]})
        # the guild keeps what the portal shows the player, including other members' name, role, level and status, and no id
        self.assertEqual(player["guild"], {"name": "Guild A", "role": "Leader", "membershipCount": 2,
                                           "members": [{"name": OTHER_MEMBER, "role": "Member", "level": 7, "status": "Online"}],
                                           "onlineMembers": [OTHER_MEMBER]})

    def test_the_ledger_never_gets_personal_data(self):
        """The same feed that fills the portal must leave nothing personal in the Ledger page."""
        self.add("one", {"source": "file"}, **{"feed.json": whole_feed()})
        catalog_path = os.path.join(self.work, "items.json")
        with open(catalog_path, "w") as f:
            json.dump(CATALOG, f)
        out = os.path.join(self.work, "ledger.html")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            build_page.build_all(self.root, catalog_path, out)
        with open(out, encoding="utf-8") as f:
            page = f.read()
        for never in (STEAM, ACCOUNT, PERMISSIONS, OTHER_MEMBER, str(BASE_X), VEHICLE_ID, JOURNEY_NAME, "90817263", "Shown skill", "Combat",
                      "Hidden House", "Tester", "Guild A", "Leader", "203.0.113.9", "Sietch X"):
            self.assertNotIn(never, page)
        self.assertIn("Fuel Cell", page)  # it still shows storage

    def test_a_storage_only_api_server_gets_a_dataset_with_its_character(self):
        storage_only = {"player": {"storage": whole_feed()["player"]["storage"]}, "server": {"name": "Console Server"}}
        self.add("console.example.com", {"source": "api", "url": "https://console.example.com", "character": "From Config"},
                 **{"feed.json": storage_only})
        self.assertEqual(self.build()[0], 1)
        data = self.read("d1.json")
        self.assertEqual(data["player"]["overview"]["characterName"], "From Config")
        self.assertEqual(data["server"]["name"], "Console Server")
        self.assertEqual(list(data["player"]), ["overview"])  # no storage rows: slice 1 shows none

    def test_an_api_server_with_a_portal_block_uses_the_player_feed(self):
        self.add("console.example.com", {"source": "api", "url": "https://console.example.com", "character": "Tester",
                                         "portal": {"serverId": "abc-123"}},
                 **{"feed.json": {"player": {"storage": whole_feed()["player"]["storage"]}},
                    "portal-feed.json": whole_feed()})
        self.assertEqual(self.build()[0], 1)
        self.assertEqual(self.read("d1.json")["player"]["wallet"]["solaris"], 90817263)

    def test_the_console_parts_fill_a_server_that_has_only_a_console_and_are_cut_like_any_feed(self):
        storage_only = {"player": {"overview": {"characterName": "Tester"}, "bases": [{"id": "5", "name": "Old", "ownership": "Owned"}],
                                   "storage": whole_feed()["player"]["storage"]}, "server": {"name": "Console Server"}}
        parts = {"observedAt": "2026-11-30T10:00:00+00:00", "playtimeSeconds": 7200, "player": {
            "overview": {"faction": "Atreides", "guild": "Guild A", "online": False, "steamId": STEAM},
            "bases": [{"name": "New", "ownership": "Owned", "buildingCount": 9, "id": "NEW-BASE-ID", "permissions": [PERMISSIONS]}],
            "vehicles": [{"type": "Buggy", "name": "Hopper", "condition_percent": 80, "fuel_percent": None, "id": VEHICLE_ID}],
            "storage": {"items": [{"templateId": "NEW-STORAGE"}]}}}
        self.add("console.example.com", {"source": "api", "url": "https://console.example.com", "character": "Tester"},
                 **{"feed.json": storage_only, "console-portal.json": parts})
        self.assertEqual(self.build(), (1, []))
        data = self.read("d1.json")
        text = json.dumps(data)
        for never in (STEAM, PERMISSIONS, VEHICLE_ID, "NEW-BASE-ID", "NEW-STORAGE", "storage", '"id"'):
            self.assertNotIn(never, text)
        self.assertEqual(data["playtimeSeconds"], 7200)
        self.assertEqual(data["player"]["overview"], {"characterName": "Tester", "faction": "Atreides", "guild": "Guild A", "online": False})
        self.assertEqual(data["player"]["bases"], [{"name": "New", "ownership": "Owned", "buildingCount": 9}])  # the console's richer list wins
        self.assertEqual(data["player"]["vehicles"], [{"type": "Buggy", "name": "Hopper", "condition_percent": 80, "fuel_percent": None}])

    def test_a_feed_that_is_not_an_object_does_not_stop_the_build(self):
        self.assertEqual(build_portal.with_console_parts([1, 2], {"player": {}}), [1, 2])
        self.add("console.example.com", {"source": "api", "url": "https://console.example.com", "character": "Tester"},
                 **{"feed.json": [1, 2], "console-portal.json": {"player": {"vehicles": []}}})
        self.add("two", {"source": "file"}, **{"feed.json": whole_feed()})
        count, problems = self.build()
        self.assertEqual(count, 1)
        self.assertTrue(any("not usable" in p for p in problems), problems)

    def test_landsraad_joins_your_contribution_to_its_house_and_keeps_no_id(self):
        feed = whole_feed()
        feed["player"]["landsraad"] = {
            "term": {"term_id": "7", "end_time": "2026-12-01T09:55:00Z", "reigning_faction": "Atreides", "active_decree": "D", "extraKey": "NEW-LAND"},
            "tasks": [{"task_id": "20", "board_index": 1, "display_name": "Second", "goal_amount": 10, "faction_progress": 4, "completed": False,
                       "winning_faction": "", "sysselraad": False, "house_name": "NEW-HOUSE"},
                      {"task_id": "10", "board_index": 0, "display_name": "First", "goal_amount": 10, "faction_progress": 10, "completed": True,
                       "winning_faction": "Harkonnen", "sysselraad": True}],
            "rewards": [{"task_id": "10", "threshold": 500, "template_id": "B", "amount": 2, "row_locator": "NEW-ROW"},
                        {"task_id": "10", "threshold": 250, "template_id": "A", "amount": 1}],
            "contributions": [{"taskId": "20", "amount": 30}, {"taskId": "999", "amount": 5}]}
        data = build_portal.dataset(feed, {}, 1, "S")["player"]["landsraad"]
        text = json.dumps(data)
        for never in ("NEW-LAND", "NEW-HOUSE", "NEW-ROW", "task", "999", '"20"', '"10"'):
            self.assertNotIn(never, text)
        self.assertEqual([(h["name"], h["mine"], h["winner"], h["special"]) for h in data["houses"]],
                         [("First", 0, "Harkonnen", True), ("Second", 30, None, False)])  # you gave nothing to First: 0, known
        self.assertEqual([t["threshold"] for t in data["houses"][0]["tiers"]], [250, 500])
        self.assertIs(data["contributionsKnown"], True)
        self.assertEqual(data["term"]["number"], "7")

    def test_the_three_tabs_carry_nothing_about_other_players(self):
        """Landsraad, Skills and Specializations are the player's own: a top-contributor list, another player's row or a name in
        any of their sections never reaches the dataset (parity pass 2, issue 63)."""
        rival = "Rival" + "Pilot"
        feed = whole_feed()
        feed["player"]["landsraad"] = {
            "term": {"term_id": "7", "reigning_faction": "Atreides", "topContributors": [{"name": rival, "amount": 9}]},
            "tasks": [{"task_id": "10", "board_index": 0, "display_name": "First", "goal_amount": 10, "faction_progress": 10,
                       "topContributors": [{"name": rival}], "players": [{"name": rival}], "faction_contributors": {"Atreides": [rival]}}],
            "rewards": [{"task_id": "10", "threshold": 250, "template_id": "A", "amount": 1}],
            "contributions": [{"taskId": "10", "amount": 30, "player_name": rival, "player_id": "42"}],
            "topContributors": [{"name": rival, "amount": 99}], "players": [rival]}
        feed["player"]["specializations"]["players"] = [{"name": rival}]
        feed["player"]["specializations"]["skills"][0]["owners"] = [rival]
        text = json.dumps(build_portal.dataset(feed, {}, 1, "S")["player"])
        self.assertNotIn(rival, text)
        self.assertNotIn("player_id", text)
        self.assertIn("First", text)

    def test_skill_points_spent_are_kept_per_skill_and_in_total_and_nothing_else_of_a_module(self):
        feed = whole_feed()
        spec = feed["player"]["specializations"]
        spec["spentSkillPoints"] = 6
        spec["skills"][0].update({"pointsSpent": 6, "module_id": "Skills.Ability.Shown"})
        out = build_portal.dataset(feed, {}, 1, "S")["player"]["specializations"]
        self.assertEqual(out["spentSkillPoints"], 6)
        self.assertEqual(out["skills"][0]["pointsSpent"], 6)
        self.assertNotIn("module_id", json.dumps(out))

    def test_what_counts_as_your_contributions_being_known(self):
        board = {"tasks": [{"task_id": 20, "board_index": 0, "display_name": "A", "goal_amount": 5}, {"board_index": 1, "display_name": "no id"}]}
        mine = lambda contributions: [h["mine"] for h in build_portal.landsraad_view(dict(board, contributions=contributions))["houses"]]
        self.assertEqual(mine([]), [0])  # sent, and empty: you gave nothing
        self.assertEqual(mine([{"task_id": "20", "amount": "30"}, {"taskId": 20.0, "amount": 5}]), [35])  # either key, numbers as text
        view = build_portal.landsraad_view(dict(board, contributions=[{"task_id": None, "amount": 3}, {"amount": "x"}]))
        self.assertIs(view["contributionsKnown"], False)  # rows that could not be read are not "you gave nothing"
        self.assertEqual([h["mine"] for h in view["houses"]], [None])
        self.assertIs(build_portal.landsraad_view(board)["contributionsKnown"], False)  # not sent at all
        self.assertEqual(len(build_portal.landsraad_view(board)["houses"]), 1)  # the house with no id never joins others

    def test_thresholds_given_as_text_are_numbers_in_order(self):
        view = build_portal.landsraad_view({"tasks": [{"task_id": "1", "display_name": "A"}], "rewards": [
            {"task_id": "1", "threshold": "500", "amount": 2}, {"task_id": "1", "threshold": 250, "amount": "1"}]})
        self.assertEqual([(t["threshold"], t["amount"]) for t in view["houses"][0]["tiers"]], [(250, 1), (500, 2)])

    def test_market_keeps_named_fields_only_and_no_ids(self):
        feed = whole_feed()
        feed["player"]["exchangeOverview"] = {"available": True, "evaluatedAt": "2026-11-30T09:00:00Z", "extra": "NEW-KEY", "items": [
            {"templateId": "NEW-TEMPLATE", "displayName": "A", "qualityLevel": 2, "listingCount": 2, "totalUnits": 10, "lowestPrice": 5, "maxUnitPrice": 9},
            {"templateId": "NEW-TEMPLATE-2", "displayName": "B", "listingCount": 3, "totalUnits": 4, "lowestPrice": 7}]}
        feed["player"]["marketBot"] = {"enabled": True, "buybackPercent": 60, "buybackPriceBasis": "lowest_price", "maxBuys": 5, "exchangeId": "NEW-EXCHANGE",
            "listings": [{"orderId": "NEW-ORDER", "templateId": "NEW-T", "displayName": "Mine", "qualityLevel": 1, "itemPrice": 9, "stackSize": 3,
                          "resultLabel": "Listed", "detail": "NEW-DETAIL"}], "history": []}
        data = build_portal.dataset(feed, {}, 1, "S")["player"]["market"]
        text = json.dumps(data)
        for never in ("NEW-", "orderId", "templateId", "detail"):
            self.assertNotIn(never, text)
        self.assertEqual(data["exchange"], {"listings": 5, "uniqueItems": 2})  # a feed has no stats: added up from the items
        self.assertEqual([(i["name"], i["lowest"]) for i in data["items"]], [("A", 5), ("B", 7)])
        self.assertEqual(data["yours"]["listings"][0]["name"], "Mine")
        self.assertEqual(data["bot"]["percent"], 60)

    def test_a_partial_item_list_gives_no_total_and_a_negative_number_is_not_shown(self):
        feed = whole_feed()
        feed["player"]["exchangeOverview"] = {"itemsTotal": 5, "items": [{"displayName": "A", "listingCount": 2, "lowestPrice": -1}]}
        data = build_portal.dataset(feed, {}, 1, "S")["player"]["market"]
        self.assertNotIn("listings", data["exchange"] or {})  # 1 of 5 items: not the exchange's total
        self.assertEqual(data["itemsTotal"], 5)
        self.assertIsNone(data["items"][0]["lowest"])

    def test_market_never_turns_a_missing_number_into_zero_and_has_no_yours_without_a_list(self):
        feed = whole_feed()
        feed["player"]["exchangeOverview"] = {"items": [{"displayName": "A", "listingCount": 2}, {"displayName": "B"}]}
        feed["player"]["marketBot"] = {"enabled": False}
        data = build_portal.dataset(feed, {}, 1, "S")["player"]["market"]
        self.assertNotIn("listings", data["exchange"] or {})  # B has no count: the sum is unknown, not 2
        self.assertIsNone(data["items"][1]["listings"])
        self.assertIsNone(data["bot"]["percent"])
        self.assertIs(data["bot"]["enabled"], False)
        self.assertNotIn("yours", data)
        feed["player"]["marketBot"] = {"buybackPercent": 5}
        self.assertIsNone(build_portal.dataset(feed, {}, 1, "S")["player"]["market"]["bot"]["enabled"])  # not said: not "off"  # not sent: not "you have none"
        self.assertIsNone(build_portal.market_view({"exchangeOverview": {"items": []}, "marketBot": "x"}))

    def test_server_info_and_care_packages_keep_named_fields_only(self):
        feed = whole_feed()
        feed["player"]["serverInfo"] = {"name": "S", "serverIp": "NEW-IP", "status": {"running": True, "ready": True, "playersOnline": 4, "capacity": 20,
                                                                                      "address": "NEW-ADDR", "maps": [{"name": "M", "status": "up", "port": 1, "id": "NEW-ID"}]},
                                        "messageOfTheDay": {"enabled": True, "title": "T", "message": "M", "secret": "NEW-S"},
                                        "restart": {"enabled": True, "localTime": "04:30", "notifyMinutes": 15, "file": "NEW-F"},
                                        "transfers": {"outgoingAllowed": True, "worldClosingSoon": False, "extra": "NEW-X"}}
        feed["player"]["carePackages"] = {"enabled": True, "history": [{"id": "NEW-CP", "timestamp": "2026-11-28T00:00:00Z", "status": "ok",
                                                                         "kitName": "K", "summary": "S", "account_id": "NEW-A"}]}
        player = build_portal.dataset(feed, {}, 1, "S")["player"]
        text = json.dumps(player)
        for never in ("NEW-IP", "NEW-ADDR", "NEW-ID", "NEW-S", "NEW-F", "NEW-X", "NEW-CP", "NEW-A", "serverIp", "port"):
            self.assertNotIn(never, text)
        self.assertEqual(player["serverInfo"]["status"]["maps"], [{"name": "M", "status": "up"}])
        self.assertEqual(player["carePackages"]["history"][0]["kitName"], "K")
        self.assertNotIn("messageCut", player["serverInfo"]["messageOfTheDay"])
        feed["player"]["serverInfo"]["messageOfTheDay"]["message"] = "m" * 500
        cut = build_portal.dataset(feed, {}, 1, "S")["player"]["serverInfo"]["messageOfTheDay"]
        self.assertEqual((len(cut["message"]), cut.get("messageCut")), (200, True))  # the page can say it was cut

    def test_no_position_is_kept_for_bases_and_vehicles_only_the_map_name(self):
        feed = whole_feed()
        feed["player"]["vehicles"] = [{"type": "Buggy", "map": "M", "x": 1.5, "y": "2", "z": 9, "id": "NEW-V"}]
        feed["player"]["bases"] = [{"name": "B", "map": "M", "x": 3, "y": 4, "z": 8, "baseId": "NEW-B"}]
        player = build_portal.dataset(feed, {}, 1, "S")["player"]
        for row in (player["vehicles"][0], player["bases"][0]):
            self.assertEqual(row["map"], "M")  # which map stays, the coordinates do not
            for never in ("x", "y", "z"):
                self.assertNotIn(never, row)
        text = json.dumps([player["vehicles"], player["bases"]])
        for never in ("NEW-V", "NEW-B", '"z"'):
            self.assertNotIn(never, text)

    def test_vehicle_cargo_keeps_only_its_named_numbers(self):
        feed = whole_feed()
        feed["player"]["vehicles"] = [{"type": "Buggy", "cargo": {"maxSlots": 30, "usedSlots": 2, "inventoryId": "NEW-INV", "items": [
            {"templateId": "Oil", "qualityLevel": 0, "quantity": 7, "stackCount": 1, "lowestDurabilityPercent": 20.0, "augmentCount": 2,
             "itemId": "NEW-ITEM", "name": "NEW-NAME"}]}}]
        player = build_portal.dataset(feed, {}, 1, "S")["player"]
        self.assertEqual(player["vehicles"][0]["cargo"], {"maxSlots": 30, "usedSlots": 2, "items": [
            {"templateId": "Oil", "qualityLevel": 0, "quantity": 7, "stackCount": 1, "lowestDurabilityPercent": 20.0, "augmentCount": 2}]})
        for never in ("NEW-INV", "NEW-ITEM", "NEW-NAME"):
            self.assertNotIn(never, json.dumps(player))

    def test_a_board_without_tasks_or_in_another_shape_gives_no_section(self):
        self.assertNotIn("landsraad", build_portal.dataset(whole_feed(), {}, 1, "S")["player"])  # whole_feed has {"board": [...]}
        self.assertIsNone(build_portal.landsraad_view({"tasks": []}))
        self.assertIsNone(build_portal.landsraad_view("text"))

    def test_a_server_with_a_portal_feed_ignores_console_parts(self):
        self.add("console.example.com", {"source": "api", "url": "https://console.example.com", "character": "Tester",
                                         "portal": {"serverId": "abc-123"}},
                 **{"feed.json": {"player": {"storage": whole_feed()["player"]["storage"]}}, "portal-feed.json": whole_feed(),
                    "console-portal.json": {"player": {"vehicles": [{"type": "Console only"}]}}})
        self.assertEqual(self.build()[0], 1)
        self.assertNotIn("Console only", json.dumps(self.read("d1.json")))

    def test_a_console_part_file_that_is_not_usable_is_named_and_the_rest_still_builds(self):
        self.add("console.example.com", {"source": "api", "url": "https://console.example.com", "character": "Tester"},
                 **{"feed.json": {"player": {"storage": whole_feed()["player"]["storage"]}}})
        with open(os.path.join(self.root, "console.example.com", "console-portal.json"), "w") as f:
            f.write("{not json")
        count, problems = self.build()
        self.assertEqual(count, 1)
        self.assertTrue(any("console-portal.json not usable" in p for p in problems), problems)

    def test_a_server_whose_player_feed_is_missing_still_gets_its_console_character(self):
        self.add("console.example.com", {"source": "api", "url": "https://console.example.com", "character": "From Config",
                                         "portal": {"serverId": "abc-123"}},
                 **{"feed.json": {"player": {"storage": whole_feed()["player"]["storage"]}}})
        self.assertEqual(self.build()[0], 1)
        self.assertEqual(self.read("d1.json")["player"]["overview"]["characterName"], "From Config")

    def test_nan_and_infinity_never_reach_the_file(self):
        feed = whole_feed()
        feed["playtimeSeconds"] = float("nan")
        feed["player"]["wallet"]["solaris"] = float("inf")
        self.add("a", {"source": "file"}, **{"feed.json": feed})
        self.assertEqual(self.build()[0], 1)
        with open(os.path.join(self.out, "d1.json"), encoding="utf-8") as f:
            text = f.read()
        json.loads(text, parse_constant=lambda c: self.fail("not JSON: " + c))
        self.assertNotIn("solaris", text)

    def test_label_wins_then_the_servers_own_name_then_a_number(self):
        self.add("a", {"source": "file", "label": "My Label"}, **{"feed.json": whole_feed()})
        bare = whole_feed()
        bare.pop("server")
        bare["player"].pop("serverInfo")
        self.add("b", {"source": "file"}, **{"feed.json": bare})
        self.build()
        self.assertEqual(self.read("d1.json")["server"]["name"], "My Label")
        self.assertEqual(self.read("d2.json")["server"]["name"], "Server 2")

    def test_folder_names_and_paths_are_not_in_any_output(self):
        self.add("console.example.com", {"source": "file"}, **{"feed.json": whole_feed()})
        self.build()
        for name in os.listdir(self.out):
            with open(os.path.join(self.out, name), encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn("console.example.com", text)
            self.assertNotIn(self.work, text)

    def test_stale_datasets_go_and_other_files_stay(self):
        self.add("a", {"source": "file"}, **{"feed.json": whole_feed()})
        self.add("b", {"source": "file"}, **{"feed.json": whole_feed()})
        self.build()
        with open(os.path.join(self.out, "notes.json"), "w") as f:
            f.write("{}")
        shutil.rmtree(os.path.join(self.root, "b"))
        self.build()
        self.assertEqual(sorted(os.listdir(self.out)), ["d1.json", "notes.json", "profile.json"])

    def test_a_bad_feed_is_reported_and_the_others_carry_on(self):
        self.add("a", {"source": "file"}, **{"feed.json": whole_feed()})
        folder = self.add("b", {"source": "file"})
        with open(os.path.join(folder, "feed.json"), "w") as f:
            f.write("not json")
        self.add("c", {"source": "file"})  # no feed yet
        count, problems = self.build()
        self.assertEqual(count, 1)
        self.assertEqual(len(problems), 2)
        self.assertTrue(any("b: feed not usable" in p for p in problems))
        self.assertTrue(any("c: no feed saved yet" in p for p in problems))

    def test_a_bare_player_feed_works_too(self):
        self.add("a", {"source": "file"}, **{"feed.json": whole_feed()["player"]})
        self.assertEqual(self.build()[0], 1)
        self.assertEqual(self.read("d1.json")["player"]["overview"]["characterName"], "Tester")

    def test_no_output_files_are_left_half_written(self):
        self.add("a", {"source": "file"}, **{"feed.json": whole_feed()})
        self.build()
        self.assertFalse([n for n in os.listdir(self.out) if n.endswith(".tmp")])


class Config(unittest.TestCase):
    def check(self, **extra):
        servers.check(dict({"source": "api", "url": "https://c.example.com", "character": "T"}, **extra))

    def test_person_and_portal_are_accepted(self):
        self.check(person="Alt", portal={"serverId": "abc-1"})
        servers.check({"source": "file", "person": "Alt"})

    def test_person_must_be_short_text(self):
        for bad in ("", "  ", 5, "x" * 41):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.check(person=bad)

    def test_portal_block_is_checked(self):
        for bad in ({}, {"serverId": ""}, {"serverId": "a b"}, {"serverId": "ok", "x": 1}, "text", {"serverId": 5}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.check(portal=bad)

    def test_portal_block_only_goes_with_api(self):
        with self.assertRaises(ValueError):
            servers.check({"source": "portal", "serverId": "abc", "portal": {"serverId": "abc"}})
        with self.assertRaises(ValueError):
            servers.check({"source": "file", "portal": {"serverId": "abc"}})


if __name__ == "__main__":
    unittest.main()
