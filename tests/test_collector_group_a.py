"""Group A of issue 129 (children of 155): fields the Console already returns, now carried by the collector.

Each field family is read through a stand-in console, then through the hosted build, and checked three ways: the value arrives, a made-up
id never does (by key: no key that ends in "id"; by value: no text or number shaped like a platform id), and a value the console does not
give is left out, never 0. Every planted marker is built from parts so that no public-safety scan reads it as real.
"""
import copy, json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import build_hosted, build_portal, console_api  # noqa: E402
from console_api import Console  # noqa: E402
from fake_console import KEY, FakeConsole  # noqa: E402

SID = "7656119" + "0123456789"  # shaped like a platform id (made up)
SID_NUMBER = 7656119 * 10 ** 10 + 77


def ends_in_id(value, path=""):
    """The paths of keys that end in "id" (lower case, without _ or -) anywhere in value."""
    found = []
    if isinstance(value, dict):
        for key, inner in value.items():
            if str(key).casefold().replace("_", "").replace("-", "").endswith("id"):
                found.append(path + "." + str(key))
            found += ends_in_id(inner, path + "." + str(key))
    elif isinstance(value, list):
        for n, inner in enumerate(value):
            found += ends_in_id(inner, "%s[%d]" % (path, n))
    return found


class Setup(unittest.TestCase):
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.fake.players = [("101", "Tester")]
        self.fake.tabs = True
        self.console = Console(self.fake.url, KEY, sleep=lambda s: None)
        self.addCleanup(self.console.close)
        self.notes = []

    def tab(self, route, body):
        self.fake.actor_tabs.setdefault("101", {})[route] = body

    def player(self):
        return console_api.portal_player(self.console, "Tester", self.notes.append)["player"]

    def status(self):
        return console_api.player_status(self.console, "Tester")


class Skills(Setup):
    def specs(self, modules):
        self.tab("specs", {"capabilities": {"specs": True}, "unspentPoints": 1, "rows": [], "skillModules": modules})
        return self.player()["specializations"]["skills"]

    def test_the_module_tag_is_carried_as_module(self):
        skills = self.specs([{"module_id": "Skills.Ability.AssaultSeeker", "skill_points_spent": 6, "level": 3, "max_level": 3}])
        self.assertEqual(skills[0]["module"], "Skills.Ability.AssaultSeeker")
        self.assertEqual(skills[0]["name"], "Assault Seeker")
        self.assertNotIn("module_id", json.dumps(skills))

    def test_a_tag_shaped_like_a_platform_id_is_not_carried_and_neither_is_its_skill(self):
        skills = self.specs([{"module_id": "Skills.Ability.A" + SID, "skill_points_spent": 6, "level": 3, "max_level": 3},
                             {"module_id": "Skills.Passive.IronGrip", "skill_points_spent": 2, "level": 1, "max_level": 5}])
        self.assertEqual([s["module"] for s in skills], ["Skills.Passive.IronGrip"])
        self.assertNotIn(SID, json.dumps(skills))


class Inventory(Setup):
    def inventory(self, augments):
        self.tab("inventory", {"capabilities": {"inventory": True}, "maxSlots": 40, "maxVolume": 225, "rows": [
            {"id": "NOT-COPIED", "template_id": "Blade", "stack_size": 1, "quality_level": 3, "position_index": 0, "inventory_type": 1,
             "augments": augments}]})
        return self.player()["inventory"]["rows"][0]

    def test_augments_are_the_games_names_without_repeats(self):
        row = self.inventory(["T1_Augment_Damage", "T2_Augment_Reload", "T1_Augment_Damage"])
        self.assertEqual(row["augments"], ["T1_Augment_Damage", "T2_Augment_Reload"])

    def test_an_item_without_augments_has_no_key_and_a_bad_entry_is_dropped(self):
        for value in ([], None, "T1_Augment_X", [5, None, "../x", "a b", {"id": 1}, SID, "T1_Augment_" + SID]):
            self.assertNotIn("augments", self.inventory(value), value)

    def test_at_most_twenty_augments(self):
        self.assertEqual(len(self.inventory(["T1_Augment_%d" % n for n in range(40)])["augments"]), 20)


class Currencies(Setup):
    def wallet(self, rows):
        self.fake.override["/api/players/101/currency"] = (200, {"capabilities": {"currency": True}, "rows": rows})
        return self.status()

    def test_every_currency_the_route_returns_is_carried_by_label_and_balance(self):
        out = self.wallet([{"currency_id": 1, "balance": "100097031961", "label": "Solari Credit"}, {"currency_id": 2, "balance": 63, "label": "House Credit"},
                           {"currency_id": 3, "balance": 5, "label": "Scrip"}, {"currency_id": 9, "balance": 0, "label": "Currency 9"}])
        self.assertEqual(out["currencies"], [{"label": "Solari Credit", "balance": 100097031961}, {"label": "House Credit", "balance": 63},
                                             {"label": "Scrip", "balance": 5}, {"label": "Currency 9", "balance": 0}])
        self.assertEqual(out["solarisWallet"], 100097031961)  # the two named wallets keep their own keys
        self.assertEqual(ends_in_id(out), [])

    def test_a_row_without_a_number_or_a_label_shaped_like_a_platform_id_is_left_out(self):
        out = self.wallet([{"currency_id": 1, "balance": None, "label": "Scrip"}, {"currency_id": 2, "balance": 5, "label": "Cash " + SID},
                           {"currency_id": 3, "balance": SID_NUMBER, "label": "Odd"}, {"currency_id": 4, "balance": 7, "label": "Fine"}, "junk"])
        self.assertEqual(out["currencies"], [{"label": "Fine", "balance": 7}])

    def test_no_row_no_key(self):
        self.assertNotIn("currencies", self.wallet([]))


class Vehicles(Setup):
    def vehicle(self, **more):
        row = {"id": "4001", "name": "Sand Hopper", "type": "Buggy", "owner": "Tester", "relationship": "Owner", "condition_percent": 90,
               "condition_estimated": False, "fuel_percent": 40, "map": "HaggaBasin", "x": 1, "y": 2}
        row.update(more)
        self.tab("vehicles", {"capabilities": {"vehicles": True}, "rows": [row]})
        return self.player()["vehicles"][0]

    def test_fuel_tank_state_time_and_parts(self):
        v = self.vehicle(current_fuel="123.5", max_fuel=300, lifecycle_state="VehicleBackup", stored_at="2026-12-01 08:00:00.5+00", modules=[
            {"templateId": "Buggy_Engine_Mk1", "name": "Engine", "condition": 80, "maxCondition": 100, "maxInferred": False, "conditionPercent": 80, "isStorage": False},
            {"templateId": "Buggy_Cargo", "name": "Cargo Rack", "condition": None, "maxCondition": None, "conditionPercent": None, "isStorage": True}])
        self.assertEqual((v["fuel"], v["max_fuel"], v["fuel_percent"]), (123.5, 300, 40))
        self.assertEqual((v["lifecycle_state"], v["stored_at"]), ("VehicleBackup", "2026-12-01T08:00:00+00:00"))
        self.assertEqual(v["modules"], [{"item": "Buggy_Engine_Mk1", "name": "Engine", "condition": 80, "max_condition": 100, "condition_percent": 80, "estimated": False},
                                        {"item": "Buggy_Cargo", "name": "Cargo Rack"}])
        self.assertEqual(ends_in_id(v), [])
        self.assertNotIn("templateId", json.dumps(v))

    def test_what_the_console_does_not_say_is_left_out_not_zero(self):
        v = self.vehicle(current_fuel=None, max_fuel=None, lifecycle_state=None, stored_at=None, modules=[])
        for key in ("fuel", "max_fuel", "lifecycle_state", "stored_at", "modules"):
            self.assertNotIn(key, v, key)
        v = self.vehicle(current_fuel=50, max_fuel=None)  # a tank the console cannot tell is not guessed
        self.assertEqual(v["fuel"], 50)
        self.assertNotIn("max_fuel", v)

    def test_values_shaped_like_platform_ids_are_not_carried(self):
        v = self.vehicle(current_fuel=SID_NUMBER, max_fuel=SID_NUMBER, lifecycle_state=SID, stored_at=SID, modules=[
            {"templateId": SID, "name": "x"}, {"templateId": "Fine", "name": "Part " + SID, "condition": SID_NUMBER}])
        self.assertEqual(json.dumps(v).count(SID), 0)
        self.assertEqual(v["modules"], [{"item": "Fine"}])
        for key in ("fuel", "max_fuel", "lifecycle_state", "stored_at"):
            self.assertNotIn(key, v, key)


class Cargo(Setup):
    def hold(self, **more):
        base = {"supported": True, "found": True, "vehicleId": "4001", "maxSlots": 30, "usedSlots": 3, "maxVolume": 100, "currentVolume": 12.5,
                "volumeComplete": True, "slots": [
                    {"itemId": "9001", "templateId": "Oil", "positionIndex": 4, "quantity": 7, "qualityLevel": 0},
                    {"itemId": "9002", "templateId": "Oil", "positionIndex": 1, "quantity": 5, "qualityLevel": 0},
                    {"itemId": "9003", "templateId": "Blade", "positionIndex": None, "quantity": 1, "qualityLevel": 2}]}
        base.update(more)
        self.fake.vehicle_storage["4001"] = base
        return self.player()["vehicles"][0]["cargo"]

    def test_volume_and_slot_numbers(self):
        cargo = self.hold()
        self.assertEqual((cargo["maxVolume"], cargo["currentVolume"], cargo["volumeComplete"]), (100, 12.5, True))
        rows = {r["templateId"]: r for r in cargo["items"]}
        self.assertEqual(rows["Oil"]["slots"], [1, 4])
        self.assertNotIn("slots", rows["Blade"])  # no position given: none made up

    def test_an_incomplete_sum_says_so_and_a_missing_volume_is_left_out(self):
        self.assertFalse(self.hold(volumeComplete=False)["volumeComplete"])
        cargo = self.hold(maxVolume=None, currentVolume=None, volumeComplete=None)
        for key in ("maxVolume", "currentVolume", "volumeComplete"):
            self.assertNotIn(key, cargo)

    def test_a_volume_shaped_like_a_platform_id_is_not_carried(self):
        cargo = self.hold(maxVolume=SID_NUMBER, currentVolume=SID_NUMBER)
        self.assertEqual({"maxVolume", "currentVolume", "volumeComplete"} & set(cargo), set())


class Bases(Setup):
    def bases(self, water=None, **row):
        self.tab("bases", {"capabilities": {"bases": True}, "rows": [dict(
            {"base_id": "5", "name": "Example Base A", "base_type": "Fief", "relationship": "Owner", "map": "HaggaBasin", "partition_id": 1,
             "partitionMap": "Survival_1", "generatorCount": 4, "fuelCells": 100, "generatorRuntimeSeconds": 86400 * 3}, **row)]})
        if water is not None:
            self.fake.water["5"] = {"supported": True, "baseId": 5, "containers": water}
        return self.player()["bases"][0]

    def test_water_is_summed_over_cisterns_and_towers_only(self):
        base = self.bases([
            {"type": "waterCistern", "name": "Water Cistern", "count": 2, "stored": 100, "capacity": 200, "percent": 50},
            {"type": "largeWaterCistern", "name": "Large Water Cistern", "count": 1, "stored": 1000, "capacity": 3000, "percent": 33.3},
            {"type": "waterTower", "name": "Water Tower", "count": 1, "stored": 500, "capacity": 800, "percent": 62.5},
            {"type": "windtrap", "name": "Windtrap", "count": 4, "stored": 90, "capacity": 120, "percent": 75},
            {"type": "bloodWaterExtractor", "name": "Blood Purifier", "count": 1, "stored": 7, "capacity": 1000, "percent": 0.7}])
        self.assertEqual((base["waterStored"], base["waterCapacity"]), (1600, 4000))  # the windtrap and the purifier are not in it
        self.assertEqual([t["type"] for t in base["waterContainers"]], ["waterCistern", "largeWaterCistern", "waterTower", "windtrap", "bloodWaterExtractor"])
        self.assertEqual(base["waterContainers"][0]["count"], 2)

    def test_a_base_with_only_windtraps_or_unknown_kinds_has_no_total_not_zero(self):
        for water in ([{"type": "windtrap", "count": 4, "stored": 90, "capacity": 120}], [{"type": "mysteryTank", "stored": 1, "capacity": 2}],
                      [{"stored": 1, "capacity": 2}]):
            base = self.bases(water)
            self.assertNotIn("waterStored", base, water)
            self.assertNotIn("waterCapacity", base, water)
            self.assertIn("waterContainers", base)

    def test_power_totals_and_the_unstocked_count(self):
        base = self.bases(generatorUnstockedCount=1)
        self.assertEqual((base["generatorCount"], base["fuelCells"], base["generatorRuntimeSeconds"], base["generatorUnstockedCount"]), (4, 100, 259200, 1))
        self.assertNotIn("generatorUnstockedCount", self.bases())  # the console did not say: not 0
        self.assertEqual(ends_in_id(base), [])


class Containers(Setup):
    def feed(self, boxes):
        self.fake.override["/api/bases/5/inventory"] = (200, {"supported": True, "containers": boxes})
        return console_api.fetch(self.console, "Tester")

    def test_type_group_and_room_are_carried_where_the_console_gives_them(self):
        feed = self.feed([{"placeableId": "987601", "name": "Pantry", "typeName": "Medium Storage Container", "group": "storage", "maxSlots": 80,
                           "items": [{"templateId": "Oil", "quantity": 12}]},
                          {"placeableId": "987602", "name": "", "typeName": "Large Ore Refinery", "group": "refining", "maxSlots": 0, "items": []},
                          {"placeableId": "987603", "name": "", "typeName": "Chest", "items": []}])
        boxes = {c["id"]: c for c in feed["player"]["storage"]["containers"]}
        self.assertEqual((boxes["987601"]["type"], boxes["987601"]["group"], boxes["987601"]["maxSlots"]), ("Medium Storage Container", "storage", 80))
        self.assertEqual(boxes["987602"]["maxSlots"], 0)  # a real zero is kept
        self.assertEqual({"type", "group", "maxSlots"} & set(boxes["987603"]), {"type"})  # no group or room given: none made up

    def test_a_value_the_console_gives_wrongly_is_not_carried(self):
        feed = self.feed([{"placeableId": "987601", "typeName": "Box " + SID, "group": "../x", "maxSlots": -3, "items": []},
                          {"placeableId": "987602", "typeName": 5, "group": SID, "maxSlots": "many", "items": []}])
        mine = [c for c in feed["player"]["storage"]["containers"] if c["id"] in ("987601", "987602")]
        self.assertEqual(len(mine), 2)
        for box in mine:
            self.assertEqual({"type", "group", "maxSlots"} & set(box), set(), box)

    def test_the_hosted_storage_view_carries_them_and_no_id(self):
        feed = self.feed([{"placeableId": "987601", "name": "Pantry", "typeName": "Chest", "group": "storage", "maxSlots": 40, "items": []}])
        view = build_hosted.storage_view(feed)
        box = view["bases"][0]["containers"][0]
        self.assertEqual(box, {"name": "Pantry", "type": "Chest", "group": "storage", "maxSlots": 40, "items": []})
        self.assertEqual(ends_in_id(view), [])
        self.assertEqual(build_hosted.forbidden_keys(view), [])


class Hosted(Setup):
    """The whole path the collector takes: the console's answers, the tabs, the hosted allow-list and the checks of a finished dataset."""

    def dataset(self):
        feed = console_api.fetch(self.console, "Tester", player_id="101", bases_optional=True)
        storage = build_hosted.storage_view(feed)
        tabs = console_api.portal_player(self.console, "Tester")
        status = console_api.player_status(self.console, "Tester")
        feed = build_portal.with_console_parts(feed, tabs)
        return build_hosted.hosted_dataset(feed, {}, 1, "Server 1", status, storage=storage)

    def full(self):
        self.tab("specs", {"capabilities": {"specs": True}, "unspentPoints": 1, "rows": [], "skillModules": [
            {"module_id": "Skills.Ability.AssaultSeeker", "skill_points_spent": 6, "level": 3, "max_level": 3}]})
        self.tab("inventory", {"capabilities": {"inventory": True}, "maxSlots": 40, "maxVolume": 225, "rows": [
            {"template_id": "Blade", "stack_size": 1, "inventory_type": 1, "augments": ["T1_Augment_Damage"]}]})
        self.tab("vehicles", {"capabilities": {"vehicles": True}, "rows": [
            {"id": "4001", "name": "Hopper", "type": "Buggy", "relationship": "Owner", "condition_percent": 90, "fuel_percent": 40, "map": "HaggaBasin",
             "current_fuel": 120, "max_fuel": 300, "lifecycle_state": "Travel", "stored_at": "2026-12-01 08:00:00+00",
             "modules": [{"templateId": "Buggy_Engine", "name": "Engine", "condition": 80, "maxCondition": 100, "conditionPercent": 80}]}]})
        self.fake.vehicle_storage["4001"] = {"supported": True, "found": True, "maxSlots": 30, "usedSlots": 1, "maxVolume": 100, "currentVolume": 7,
                                              "volumeComplete": True, "slots": [{"templateId": "Oil", "positionIndex": 2, "quantity": 7, "qualityLevel": 0}]}
        self.tab("bases", {"capabilities": {"bases": True}, "rows": [
            {"base_id": "5", "name": "Example Base A", "base_type": "Fief", "relationship": "Owner", "map": "HaggaBasin", "partition_id": 1,
             "partitionMap": "Survival_1", "generatorCount": 4, "fuelCells": 100, "generatorRuntimeSeconds": 259200, "generatorUnstockedCount": 1}]})
        self.fake.water["5"] = {"supported": True, "baseId": 5, "containers": [
            {"type": "waterCistern", "count": 2, "stored": 100, "capacity": 200, "percent": 50}, {"type": "windtrap", "count": 4, "stored": 9, "capacity": 12}]}
        self.fake.override["/api/players/101/currency"] = (200, {"capabilities": {"currency": True}, "rows": [
            {"currency_id": 1, "balance": 5, "label": "Scrip"}]})
        self.fake.override["/api/bases/5/inventory"] = (200, {"supported": True, "containers": [
            {"placeableId": "987601", "name": "Pantry", "typeName": "Chest", "group": "storage", "maxSlots": 40, "items": [{"templateId": "Oil", "quantity": 12}]}]})

    def test_every_new_field_reaches_the_hosted_dataset_and_no_id_does(self):
        self.full()
        data = self.dataset()
        player = data["player"]
        self.assertEqual(player["specializations"]["skills"][0]["module"], "Skills.Ability.AssaultSeeker")
        self.assertEqual(player["inventory"]["rows"][0]["augments"], ["T1_Augment_Damage"])
        self.assertEqual(player["console"]["currencies"], [{"label": "Scrip", "balance": 5}])
        (vehicle,) = player["vehicles"]
        self.assertEqual((vehicle["fuel"], vehicle["max_fuel"], vehicle["lifecycle_state"], vehicle["stored_at"]), (120, 300, "Travel", "2026-12-01T08:00:00+00:00"))
        self.assertEqual(vehicle["modules"][0]["item"], "Buggy_Engine")
        self.assertEqual((vehicle["cargo"]["maxVolume"], vehicle["cargo"]["currentVolume"], vehicle["cargo"]["items"][0]["slots"]), (100, 7, [2]))
        (base,) = player["bases"]
        self.assertEqual((base["waterStored"], base["waterCapacity"], base["generatorUnstockedCount"]), (100, 200, 1))
        box = player["storage"]["bases"][0]["containers"][0]
        self.assertEqual((box["type"], box["group"], box["maxSlots"]), ("Chest", "storage", 40))
        self.assertEqual(ends_in_id(data), [])
        self.assertEqual(build_hosted.forbidden_keys(data), [])
        text = json.dumps(data)
        for private in ("4001", "9001", "987601", "NOT-COPIED", "templateId", "module_id", "currency_id", "partition"):
            self.assertNotIn(private, text, private)

    def test_the_new_keys_are_on_the_hosted_allow_list(self):
        allow = build_hosted.HOSTED_ALLOW
        self.assertIn("module", allow["specializations"]["skills"][0])
        self.assertIn("augments", allow["inventory"]["rows"][0])
        self.assertIn("currencies", build_portal.CONSOLE)
        for key in ("fuel", "max_fuel", "fuel_percent", "lifecycle_state", "stored_at", "modules"):
            self.assertIn(key, allow["vehicles"][0], key)
        for key in ("maxVolume", "currentVolume", "volumeComplete"):
            self.assertIn(key, allow["vehicles"][0]["cargo"], key)
        self.assertIn("slots", allow["vehicles"][0]["cargo"]["items"][0])
        for key in ("waterStored", "waterCapacity", "generatorUnstockedCount", "generatorRuntimeSeconds", "fuelCells", "generatorCount"):
            self.assertIn(key, allow["bases"][0], key)

    def test_a_value_shaped_like_a_platform_id_in_any_new_field_stops_the_dataset(self):
        """Defence in depth: the collector keeps such values out at the source (above); if one arrived by another way the build still refuses it."""
        base = {"player": {"overview": {"characterName": "T"}, "vehicles": [{"ownership": "Owned", "type": "Buggy", "name": "V"}],
                           "bases": [{"name": "B", "ownership": "Owned"}], "inventory": {"rows": [{"item": "Blade"}]},
                           "specializations": {"skills": [{"name": "S"}]}}}
        plants = [(("specializations", "skills", 0, "module"), SID), (("inventory", "rows", 0, "augments"), [SID]),
                  (("vehicles", 0, "fuel"), SID_NUMBER), (("vehicles", 0, "max_fuel"), SID_NUMBER), (("vehicles", 0, "lifecycle_state"), SID),
                  (("vehicles", 0, "stored_at"), SID), (("vehicles", 0, "modules"), [{"item": SID}]), (("vehicles", 0, "modules"), [{"condition": SID_NUMBER}]),
                  (("vehicles", 0, "cargo"), {"maxVolume": SID_NUMBER}), (("vehicles", 0, "cargo"), {"currentVolume": SID_NUMBER}),
                  (("vehicles", 0, "cargo"), {"items": [{"templateId": "Oil", "slots": [SID_NUMBER]}]}),
                  (("bases", 0, "waterStored"), SID_NUMBER), (("bases", 0, "waterCapacity"), SID_NUMBER),
                  (("bases", 0, "generatorUnstockedCount"), SID_NUMBER), (("bases", 0, "waterContainers"), [{"type": SID, "stored": 1, "capacity": 2}])]
        for path, value in plants:
            f = copy.deepcopy(base)
            node = f["player"]
            for step in path[:-1]:
                node = node[step]
            node[path[-1]] = value
            with self.assertRaises(ValueError, msg=path) as stop:
                build_hosted.hosted_dataset(f, {}, 1, "S")
            self.assertNotIn(SID, str(stop.exception))
        consoles = [{"currencies": [{"label": SID, "balance": 1}]}, {"currencies": [{"label": "x", "balance": SID_NUMBER}]}]
        for console in consoles:
            with self.assertRaises(ValueError):
                build_hosted.hosted_dataset(copy.deepcopy(base), {}, 1, "S", console)
        storage = {"bases": [{"name": "B", "map": None, "sietch": None, "containers": [{"name": "c", "type": SID, "items": []}]}], "truncated": False}
        with self.assertRaises(ValueError):
            build_hosted.hosted_dataset(copy.deepcopy(base), {}, 1, "S", storage=storage)

    def test_the_clean_feed_of_the_same_shape_builds(self):
        base = {"player": {"overview": {"characterName": "T"}, "vehicles": [{"ownership": "Owned", "type": "Buggy", "name": "V", "fuel": 5, "max_fuel": 9,
                                                                             "modules": [{"item": "Part", "condition": 1}]}],
                           "bases": [{"name": "B", "ownership": "Owned", "waterStored": 1, "waterCapacity": 2}]}}
        data = build_hosted.hosted_dataset(base, {}, 1, "S")
        self.assertEqual(data["player"]["vehicles"][0]["modules"], [{"item": "Part", "condition": 1}])


if __name__ == "__main__":
    unittest.main()
