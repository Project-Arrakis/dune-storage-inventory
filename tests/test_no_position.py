"""No position is kept anywhere downstream of the collector (decision 2026-12-03: "drop live map", "yes, drop positions from the data too").

The collector may read a base's or a vehicle's map and position from the console for an instant, to work out the region NAME (tools/regions.py). Nothing
of the position may be kept: not in the dataset, not in the collector's log or notes, not in a file it writes, not in what the server re-checks. These tests
plant positions of every shape (keys x, y, z, position, coordinates, lat, location, and a text that reads like coordinates) in the console's rows, in a feed
and in a dataset, and check at every stage that none comes out, that the stages that cut it (the allow-list, the forbidden-key lock, the position scan of the
test layer) each fire on a planted failure, and that the region name still comes out right from a position that is gone the moment it is used.

The position rule of the test layer is portal/tests/fixtures/scan-rules.json (positionKeys, positionValues); the Node side is portal/tests/scan.test.mjs.
Every planted number is odd on purpose, so a copy of it anywhere is found by value.
"""
import json, os, random, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import build_hosted, build_portal, regions  # noqa: E402
from portal_scan import POSITION_SENTINELS, RULES, norm, plant_position, position_findings  # noqa: E402
from test_collector_group_a import Setup  # noqa: E402
from test_hosted_collector import SID_A, Rig, vehicle_row  # noqa: E402

RIFT = (140000, -240000)   # Hagga Rift
WALL = (-400000, -420000)  # Western Shield Wall
EXTRAS = {"position": {"x": 987654.25, "y": -876543.5}, "coordinates": [987654.25, -876543.5], "posX": 987654.25, "lat": 765432.75, "location": "987654, -876543", "z": 765432.75}


def keys_of(allow, found=None):
    """Every key named anywhere in an allow-list."""
    found = set() if found is None else found
    if isinstance(allow, dict):
        for key, inner in allow.items():
            found.add(key)
            keys_of(inner, found)
    elif isinstance(allow, list):
        for inner in allow:
            keys_of(inner, found)
    return found


class Rules(unittest.TestCase):
    """The rules themselves, and that each of them fires on what it exists for (so a clean run is not a blind spot)."""

    def test_the_test_layer_and_the_hosted_lock_name_the_same_position_keys(self):
        self.assertEqual(set(RULES["positionKeys"]), set(build_hosted.POSITION_KEYS))
        self.assertTrue(build_hosted.POSITION_KEYS <= build_hosted.FORBIDDEN)

    def test_no_key_of_any_allow_list_is_a_position_key(self):
        for name, allow in (("the private allow-list", build_portal.ALLOW), ("the hosted allow-list", build_hosted.HOSTED_ALLOW)):
            bad = sorted(k for k in keys_of(allow) if norm(k) in RULES["positionKeys"])
            self.assertEqual(bad, [], name)

    def test_PLANTED_every_position_key_in_every_spelling_is_found_at_any_depth_by_the_scan_and_by_the_lock(self):
        for key in ("x", "Y", "z", "pos", "pos_x", "Pos-Y", "position", "Positions", "coord", "coords", "coordinate", "Coordinates", "location", "lat", "lon", "lng", "latitude", "Longitude", "yaw"):
            value = {"player": {"bases": [{"name": "B", key: 1}]}}
            self.assertEqual(len(position_findings(value)), 1, key)
            self.assertEqual(len(build_hosted.forbidden_keys(value)), 1, key)

    def test_PLANTED_a_text_that_reads_like_coordinates_is_found(self):
        for text in ("-98000, 45000", "98,000 / 45,000", "1000.5;-2000", "x=12", "Y: -5", "at (987654, -876543)", "Lat=5"):
            self.assertTrue(position_findings({"a": {"name": text}}), text)
        self.assertTrue(position_findings({"x=12": 1}))  # in a key too

    def test_what_a_clean_dataset_legitimately_carries_is_not_a_finding(self):
        clean = {"player": {"bases": [{"name": "Hagga Rift Outpost", "map": "HaggaBasin", "region": "Hagga Rift", "buildingCount": 1192, "waterStored": 500000, "waterCapacity": 3000000}],
                            "overview": {"level": 30, "lastSeen": "2026-12-02T10:00:00+00:00"}, "text": "40 of 40, 12 of 30", "version": "1.6.0.1", "ratio": 0.5}}
        self.assertEqual(position_findings(clean), [])
        self.assertEqual(build_hosted.forbidden_keys(clean), [])

    def test_PLANTED_the_plant_itself_is_found_everywhere_it_is_put(self):
        data = {"player": {"overview": {"characterName": "A"}, "bases": [{"name": "B"}], "vehicles": [{"name": "V"}]}}
        self.assertEqual(position_findings(data), [])
        found = position_findings(plant_position(data))
        self.assertGreaterEqual(len(found), 5 * 8)  # five objects, eight planted fields each (some are found by key and by shape both)
        self.assertGreaterEqual(len(build_hosted.forbidden_keys(plant_position(data))), 5 * 7)


class Collector(Setup):
    """From the console's rows (which carry a position) to the player section the collector builds."""

    def rows(self, route, base, **extra):
        return {"capabilities": {route: True}, "rows": [dict(base, **extra)]}

    def build(self, x, y, **extra):
        vehicle = {"id": "4001", "name": "Sand Hopper", "type": "Buggy", "relationship": "Owner", "condition_percent": 90, "map": "HaggaBasin", "x": x, "y": y, **EXTRAS, **extra}
        base = {"base_id": "5", "name": "Example Base A", "base_type": "Fief", "relationship": "Owner", "map": "HaggaBasin", "partition_id": 1,
                "partitionMap": "Survival_1", "x": x, "y": y, **EXTRAS, **extra}
        self.tab("vehicles", self.rows("vehicles", vehicle))
        self.tab("bases", self.rows("bases", base))
        return self.player()

    def test_the_region_comes_out_right_from_a_position_that_is_not_kept(self):
        player = self.build(*RIFT)
        self.assertEqual(player["vehicles"][0]["region"], "Hagga Rift")
        self.assertEqual(player["bases"][0]["region"], "Hagga Rift")
        player = self.build(*WALL)
        self.assertEqual((player["vehicles"][0]["region"], player["bases"][0]["region"]), ("Western Shield Wall", "Western Shield Wall"))

    def test_nothing_of_the_position_is_in_the_player_section_the_notes_or_the_dataset(self):
        player = self.build(*RIFT)
        for row in player["vehicles"] + player["bases"]:
            self.assertEqual([k for k in row if norm(k) in RULES["positionKeys"]], [], row)
        self.assertEqual(position_findings(player), [])
        text = json.dumps(player) + "\n".join(self.notes)
        for number in POSITION_SENTINELS + ("140000", "240000"):  # the planted odd numbers and the real position the region was worked out from
            self.assertNotIn(number, text, number)
        data = build_hosted.hosted_dataset({"player": player}, {}, 1, "S")
        self.assertEqual(position_findings(data), [])
        for number in POSITION_SENTINELS + ("140000", "240000"):
            self.assertNotIn(number, json.dumps(data), number)
        self.assertEqual([v["region"] for v in data["player"]["vehicles"]], ["Hagga Rift"])

    def test_the_overview_has_no_position_and_the_position_route_is_never_asked(self):
        self.build(*RIFT)
        overview = self.player()["overview"]
        self.assertEqual([k for k in overview if norm(k) in RULES["positionKeys"]], [])
        self.assertFalse([p for _, p in self.fake.requests if "/position" in p], "the console's position route was read")

    def test_a_row_the_console_gave_only_text_coordinates_keeps_nothing_either(self):
        player = self.build("140000.5", "-240000.25", **{"coords": "140000.5,-240000.25"})
        self.assertEqual(position_findings(player), [])
        self.assertNotIn("140000", json.dumps(player))
        self.assertEqual(player["bases"][0]["region"], "Hagga Rift")


class Hosted(unittest.TestCase):
    """The hosted build: the allow-list cuts a position, and if it ever did not, the lock stops the dataset."""

    def feed(self):
        return {"player": {"overview": {"characterName": "T"},
                           "vehicles": [{"ownership": "Owned", "type": "Buggy", "name": "V", "map": "HaggaBasin", "region": "Hagga Rift", "x": 140000, "y": -240000, **EXTRAS}],
                           "bases": [{"name": "B", "ownership": "Owned", "map": "HaggaBasin", "region": "Hagga Rift", "x": 140000, "y": -240000, **EXTRAS}]}}

    def test_a_planted_position_in_every_object_of_a_feed_never_reaches_the_dataset(self):
        data = build_hosted.hosted_dataset(plant_position(self.feed()), {}, 1, "S")
        self.assertEqual(position_findings(data), [])
        self.assertEqual(build_hosted.forbidden_keys(data), [])
        text = json.dumps(data)
        for number in POSITION_SENTINELS + ("140000", "240000"):
            self.assertNotIn(number, text, number)
        self.assertIs(data["mapEnabled"], False)
        self.assertEqual(data["player"]["bases"][0]["region"], "Hagga Rift")

    def test_PLANTED_an_allow_list_that_lets_a_position_through_stops_the_dataset(self):
        for key in ("x", "y", "position", "coordinates", "lat", "posX", "location", "z"):
            allow = json.loads(json.dumps(build_hosted.HOSTED_ALLOW))
            allow["vehicles"][0][key] = {"position": {"x": True}, "coordinates": [True]}.get(key, True)
            allow["bases"][0][key] = allow["vehicles"][0][key]
            with mock.patch.object(build_hosted, "HOSTED_ALLOW", allow):
                with self.assertRaises(ValueError, msg=key) as caught:
                    build_hosted.hosted_dataset(self.feed(), {}, 1, "S")
            self.assertIn("forbidden key", str(caught.exception), key)

    def test_PLANTED_the_servers_re_check_refuses_a_dataset_that_holds_a_position(self):
        clean = build_hosted.hosted_dataset(self.feed(), {}, 1, "S")
        self.assertEqual(build_hosted.forbidden_keys(clean), [])  # the same function the collector's final check and the server's check on serving call
        tainted = json.loads(json.dumps(clean))
        tainted["player"]["bases"][0]["x"] = 987654.25
        tainted["player"]["overview"]["position"] = {"x": 1, "y": 2}
        found = build_hosted.forbidden_keys(tainted)
        self.assertIn("player.bases[0].x", found)
        self.assertIn("player.overview.position", found)


class Regions(unittest.TestCase):
    """The region is all that is left of a position: a name from a short fixed list, whatever the position."""

    def test_whatever_position_is_given_only_a_name_of_the_fixed_list_comes_out(self):
        allowed = set(regions._NAMES["HaggaBasin"].values()) | {"Hagga Basin", "Deep Desert", "Arrakeen", "Harko Village"}
        self.assertEqual(len(regions._NAMES["HaggaBasin"]), 12)
        rnd = random.Random(20261206)
        seen = set()
        for _ in range(6000):
            game_map = rnd.choice(("HaggaBasin", "DeepDesert_1", "Arrakeen", "HarkoVillage"))
            x = rnd.choice((rnd.uniform(-5e5, 5e5), rnd.randint(-10**6, 10**6), rnd.uniform(-1e12, 1e12), float("nan"), None, "12"))
            y = rnd.choice((rnd.uniform(-5e5, 5e5), rnd.randint(-10**6, 10**6), rnd.uniform(-1e12, 1e12), float("inf"), None, "34"))
            got = regions.region_of(game_map, x, y)
            self.assertIn(got, allowed, (game_map, x, y))
            self.assertNotRegex(got, r"[0-9]")
            seen.add(got)
        self.assertLessEqual(len(seen), len(allowed))

    def test_two_positions_in_one_cell_give_the_same_name_so_the_name_cannot_tell_them_apart(self):
        a = regions.region_of("HaggaBasin", RIFT[0], RIFT[1])
        for dx, dy in ((1, 0), (0, 1), (-7, 13), (250, -250), (0.5, 0.25)):
            self.assertEqual(regions.region_of("HaggaBasin", RIFT[0] + dx, RIFT[1] + dy), a, (dx, dy))
        self.assertEqual({regions.region_of("DeepDesert_1", x, y) for x in (-9e5, 0, 9e5) for y in (-9e5, 0, 9e5)}, {"Deep Desert"})


class Through(unittest.TestCase):
    """The collector end to end (the fake console, the build, the files it writes, its log): the console's rows carry a planted position, and no byte the collector
    leaves behind holds any of it."""

    def test_no_file_no_log_line_and_no_dataset_holds_the_position_and_the_region_is_right(self):
        rig = Rig(self)
        for row in rig.fake.actor_tabs["101"]["bases"]["rows"] + rig.fake.actor_tabs["101"]["vehicles"]["rows"]:
            row.update(EXTRAS, x=RIFT[0], y=RIFT[1])
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual(counts["built"], 1, rig.logbuf.getvalue())
        everything = rig.every_file_text().decode("utf-8", errors="replace")
        for number in POSITION_SENTINELS:  # every byte the collector left behind (the real numbers are checked in the dataset and the log: a clock value in a state file could hold six digits by chance)
            self.assertNotIn(number, everything, number)
        (text,) = rig.dataset_texts().values()
        for number in ("140000", "240000"):
            self.assertNotIn(number, text + rig.logbuf.getvalue(), number)
        data = json.loads(text)
        self.assertEqual(position_findings(data), [])
        self.assertEqual(build_hosted.forbidden_keys(data), [])
        self.assertEqual([b["region"] for b in data["player"]["bases"]], ["Hagga Rift"])
        self.assertEqual([v["region"] for v in data["player"]["vehicles"]], ["Hagga Rift"])
        self.assertIs(data["mapEnabled"], False)
        self.assertFalse([p for _, p in rig.fake.requests if "/position" in p], "the console's position route was read")


if __name__ == "__main__":
    unittest.main()
