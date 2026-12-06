"""Region names for bases and vehicles (issue 177, part of 129), through the stand-in console and the hosted build.

The collector works the name out from the console row's own map and position and carries only the name. Checked: the name arrives, the
Deep Desert is exactly "Deep Desert", a stored vehicle and a row with no map have none, a region the console itself sends is not read, no
region holds a digit, no coordinate-shaped value rides along, and the field does not depend on the position keys (the change that drops
them leaves it as it is).
"""
import copy, json, os, re, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import build_hosted, build_portal, console_api  # noqa: E402
from test_collector_group_a import SID, SID_NUMBER, Setup, ends_in_id  # noqa: E402

# positions whose region the console's own query gives (see test_regions.py)
RIFT = (140000, -240000)       # Hagga Rift
WALL = (-400000, -420000)      # Western Shield Wall
SOUTH = (-130000, 210000)      # Hagga Basin South
ODD = 987654.5                 # a coordinate that must never be found in a region


def coordinate_shaped(text):
    return re.search(r"[0-9]", text) is not None


class Rows(Setup):
    def vehicles(self, *rows):
        self.tab("vehicles", {"capabilities": {"vehicles": True}, "rows": [dict(
            {"id": "4001", "name": "Sand Hopper", "type": "Buggy", "relationship": "Owner", "condition_percent": 90, "map": "HaggaBasin",
             "x": RIFT[0], "y": RIFT[1], "z": 3}, **r) for r in rows]})
        return self.player()["vehicles"]

    def bases(self, *rows):
        self.tab("bases", {"capabilities": {"bases": True}, "rows": [dict(
            {"base_id": "5", "name": "Example Base A", "base_type": "Fief", "relationship": "Owner", "map": "HaggaBasin", "partition_id": 1,
             "partitionMap": "Survival_1", "x": WALL[0], "y": WALL[1], "z": 3}, **r) for r in rows]})
        return self.player()["bases"]


class Vehicles(Rows):
    def test_a_vehicle_on_the_hagga_basin_has_the_name_of_its_region(self):
        a, b = self.vehicles({}, {"id": "4002", "name": "Scout", "x": SOUTH[0], "y": SOUTH[1]})
        self.assertEqual((a["region"], b["region"]), ("Hagga Rift", "Hagga Basin South"))

    def test_a_vehicle_in_the_deep_desert_says_deep_desert_and_nothing_finer(self):
        for spelling in ("DeepDesert", "DeepDesert_1"):
            (v,) = self.vehicles({"map": spelling, "x": 693699, "y": 866212})
            self.assertEqual(v["region"], "Deep Desert", spelling)

    def test_a_vehicle_with_no_position_gets_the_maps_own_name(self):
        (v,) = self.vehicles({"x": None, "y": None})
        self.assertEqual(v["region"], "Hagga Basin")

    def test_a_vehicle_on_a_map_with_no_regions_gets_the_maps_own_name(self):
        (v,) = self.vehicles({"map": "Arrakeen", "x": 3622, "y": -3222})
        self.assertEqual(v["region"], "Arrakeen")

    def test_a_vehicle_with_no_map_has_no_region_key(self):
        (v,) = self.vehicles({"map": None})
        self.assertNotIn("region", v)

    def test_a_stored_vehicle_has_no_region_and_no_position(self):
        for state in ("VehicleBackup", "VehicleRecovery"):
            (v,) = self.vehicles({"lifecycle_state": state})
            for key in ("region", "x", "y"):
                self.assertNotIn(key, v, (state, key))

    def test_a_region_the_console_sends_itself_is_not_read(self):
        (v,) = self.vehicles({"region": "Grid G5 near %s" % ODD})
        self.assertEqual(v["region"], "Hagga Rift")
        (v,) = self.vehicles({"region": "Somewhere Else"})
        self.assertEqual(v["region"], "Hagga Rift")


class Bases(Rows):
    def test_a_base_has_the_name_of_its_region(self):
        (b,) = self.bases({})
        self.assertEqual(b["region"], "Western Shield Wall")

    def test_a_base_in_the_deep_desert_says_deep_desert(self):
        (b,) = self.bases({"map": "DeepDesert", "x": -755998, "y": 906988})
        self.assertEqual(b["region"], "Deep Desert")

    def test_a_base_with_a_text_position_gets_the_same_region(self):
        (b,) = self.bases({"x": "-400000", "y": "-420000.0"})
        self.assertEqual(b["region"], "Western Shield Wall")

    def test_a_base_with_no_map_has_no_region_key(self):
        (b,) = self.bases({"map": None})
        self.assertNotIn("region", b)

    def test_a_region_the_console_sends_itself_is_not_read(self):
        (b,) = self.bases({"region": "Windtrap Basin"})
        self.assertEqual(b["region"], "Western Shield Wall")


class Dataset(Rows):
    def feed(self):
        self.vehicles({}, {"id": "4002", "name": "Scout", "map": "DeepDesert", "x": 693699, "y": 866212})
        self.bases({}, {"base_id": "6", "name": "Outpost", "x": SOUTH[0], "y": SOUTH[1]})
        return {"player": self.player()}

    def test_region_is_on_the_allow_lists(self):
        self.assertIn("region", build_portal.ALLOW["bases"][0])
        self.assertIn("region", build_portal.ALLOW["vehicles"][0])
        self.assertIn("region", build_hosted.HOSTED_ALLOW["bases"][0])
        self.assertIn("region", build_hosted.HOSTED_ALLOW["vehicles"][0])
        for section in build_portal.ALLOW:  # and nowhere else: the server's own region (serverInfo.status) is a different thing
            if section not in ("bases", "vehicles", "serverInfo"):
                self.assertNotIn("region", json.dumps(build_portal.ALLOW[section]), section)

    def test_the_hosted_dataset_carries_the_region_and_passes_the_forbidden_key_scan(self):
        data = build_hosted.hosted_dataset(self.feed(), {}, 1, "S")
        self.assertEqual(build_hosted.forbidden_keys(data), [])
        self.assertEqual(ends_in_id(data), [])
        self.assertEqual([v["region"] for v in data["player"]["vehicles"]], ["Hagga Rift", "Deep Desert"])
        self.assertEqual([b["region"] for b in data["player"]["bases"]], ["Western Shield Wall", "Hagga Basin South"])

    def test_no_region_holds_a_digit_or_a_coordinate_and_none_is_a_number(self):
        data = build_hosted.hosted_dataset(self.feed(), {}, 1, "S")
        regions = [r["region"] for part in ("bases", "vehicles") for r in data["player"][part]]
        self.assertEqual(len(regions), 4)
        for region in regions:
            self.assertIsInstance(region, str)
            self.assertFalse(coordinate_shaped(region), region)
        text = json.dumps(regions)
        for position in (RIFT, WALL, SOUTH, (693699, 866212)):
            for number in position:
                self.assertNotIn(str(abs(number)), text)

    def test_the_region_does_not_depend_on_the_position_keys(self):
        """The change that drops x and y from the dataset must leave the region as it is: the name is worked out from the console row,
        and the allow list entry is its own key."""
        allow = copy.deepcopy(build_hosted.HOSTED_ALLOW)
        for part in ("bases", "vehicles"):
            for key in ("x", "y"):
                allow[part][0].pop(key, None)
        data = build_portal.dataset(build_hosted.own_only(self.feed(), []), {}, 1, "S", allow=allow)
        rows = data["player"]["bases"] + data["player"]["vehicles"]
        for row in rows:
            self.assertNotIn("x", row)
            self.assertNotIn("y", row)
        self.assertEqual([r["region"] for r in data["player"]["vehicles"]], ["Hagga Rift", "Deep Desert"])
        self.assertEqual([r["region"] for r in data["player"]["bases"]], ["Western Shield Wall", "Hagga Basin South"])

    def test_a_planted_odd_coordinate_never_comes_out_in_a_region(self):
        self.vehicles({"x": ODD, "y": -ODD})
        self.bases({"x": ODD, "y": -ODD})
        data = build_hosted.hosted_dataset({"player": self.player()}, {}, 1, "S")
        for row in data["player"]["vehicles"] + data["player"]["bases"]:
            self.assertNotIn("987654", str(row["region"]))


class CleanRegions(unittest.TestCase):
    """What the hosted build does with a region that a feed brings that did not come from the collector."""

    def build(self, vehicle=None, base=None):
        feed = {"player": {"overview": {"characterName": "T"},
                           "vehicles": [dict({"ownership": "Owned", "type": "Buggy", "name": "V", "map": "HaggaBasin"}, **(vehicle or {}))],
                           "bases": [dict({"name": "B", "ownership": "Owned", "map": "HaggaBasin"}, **(base or {}))]}}
        return build_hosted.hosted_dataset(feed, {}, 1, "S")["player"]

    def test_a_name_is_kept_as_it_is(self):
        p = self.build({"region": "Hagga Rift"}, {"region": " Sheol "})
        self.assertEqual((p["vehicles"][0]["region"], p["bases"][0]["region"]), ("Hagga Rift", "Sheol"))

    def test_a_region_with_a_digit_a_control_character_or_the_wrong_type_is_dropped(self):
        for bad in ("Grid G5", "Near 12345, 6789", "Rift 7", "Rift\n", "Rift\x00", "", "   ", "A" * 61, 5, 1.5, None, True, ["Hagga Rift"], {"name": "x"}):
            p = self.build({"region": bad}, {"region": bad})
            self.assertNotIn("region", p["vehicles"][0], repr(bad))
            self.assertNotIn("region", p["bases"][0], repr(bad))

    def test_a_deep_desert_row_says_exactly_deep_desert_whatever_the_feed_said(self):
        for text in ("Deep Desert G5 (-1234, 5678)", "Deep Desert", "deep_desert H7", "Somewhere", "Grid 7"):
            p = self.build({"map": "DeepDesert_1", "region": text}, {"map": "Deep Desert", "region": text})
            self.assertEqual((p["vehicles"][0]["region"], p["bases"][0]["region"]), ("Deep Desert", "Deep Desert"), text)
        p = self.build({"region": "Deep Desert Basin 4"}, {"region": "Deep Desert Basin 4"})  # on another map's row, the text itself names it
        self.assertEqual(p["vehicles"][0]["region"], "Deep Desert")

    def test_a_region_in_any_other_section_is_not_carried(self):
        feed = {"player": {"overview": {"characterName": "T", "region": "Hagga Rift"}, "inventory": {"rows": [{"item": "Blade", "region": "Sheol"}]},
                           "journey": {"story": {"rows": [{"name": "A", "region": "Sheol"}]}}}}
        text = json.dumps(build_hosted.hosted_dataset(feed, {}, 1, "S"))
        self.assertNotIn("Hagga Rift", text)
        self.assertNotIn("Sheol", text)

    def test_a_region_shaped_like_a_platform_id_stops_the_dataset(self):
        feed = {"player": {"overview": {"characterName": "T"}, "vehicles": [{"ownership": "Owned", "type": "Buggy", "name": "V", "region": SID}]}}
        data = build_hosted.hosted_dataset(feed, {}, 1, "S")  # a digit run: dropped, so nothing of it is left
        self.assertNotIn(SID, json.dumps(data))
        feed["player"]["vehicles"][0]["region"] = SID_NUMBER
        self.assertNotIn(str(SID_NUMBER), json.dumps(build_hosted.hosted_dataset(feed, {}, 1, "S")))


if __name__ == "__main__":
    unittest.main()
