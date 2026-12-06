"""Group A2 of issue 129 (children of 168): the fields the Console added for the portal, now carried by the collector.

Landsraad earlier terms and the decree pool, the keystone names of each specialization, the character's stored vehicles and the fuel
capacity of a base's generators. Each is read through a stand-in console, then through the hosted build, and checked three ways: the
value arrives, a made-up id never does (by key: no key that ends in "id"; by value: no text or number shaped like a platform id), and a
value the console does not give is left out, never 0. Every planted marker is built from parts so that no public-safety scan reads it as real.
"""
import copy, json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import build_hosted, build_portal, console_api, hosted_collector  # noqa: E402
from console_api import Console  # noqa: E402
from fake_console import KEY, FakeConsole, LANDSRAAD_DECREES, LANDSRAAD_TERMS  # noqa: E402
from test_collector_group_a import SID, SID_NUMBER, Setup, ends_in_id  # noqa: E402


class Landsraad(Setup):
    def board(self):
        return self.player()["landsraad"]

    def test_the_two_routes_are_on_the_allow_list_on_the_landsraad_scope_and_nothing_near_them_is(self):
        for path in ("/api/admin/landsraad/terms", "/api/admin/landsraad/decrees"):
            self.assertEqual(hosted_collector.scope_of(path), "Landsraad", path)
        for path in ("/api/admin/landsraad/reset", "/api/admin/landsraad/terms/5", "/api/admin/landsraad/decrees/1/disable",
                     "/api/admin/landsraad/contributions"):
            self.assertIsNone(hosted_collector.scope_of(path), path)

    def test_earlier_terms_arrive_with_names_and_numbers(self):
        terms = self.board()["terms"]
        self.assertEqual([t["number"] for t in terms], [52, 51])  # newest first, as the console sends them
        now, before = terms
        self.assertIs(now["current"], True)
        self.assertEqual((before["reigningFaction"], before["winningFaction"], before["activeDecree"], before["electedDecree"]),
                         ("Harkonnen", "Harkonnen", "MeleeDamageIncreased", "SpecialVendorActive_Armor"))
        self.assertEqual((before["houseCount"], before["housesCompleted"]), (25, 25))
        self.assertEqual(before["factions"], [{"name": "Atreides", "progress": 90000, "housesWon": 11}, {"name": "Harkonnen", "progress": 120000, "housesWon": 14}])
        self.assertEqual(before["houses"], [{"name": "Lindaren", "completed": True, "winningFaction": "Harkonnen"}])
        self.assertEqual(before["endsAt"], "2026-11-24T09:55:00+00:00")
        self.assertNotIn("winningFaction", now)  # the console sent none for the running term: left out, not "None"
        self.assertEqual(now["houses"][0], {"name": "Lindaren", "completed": False})

    def test_the_request_asks_for_twelve_terms(self):
        self.board()
        self.assertIn(("landsraad-terms", {"limit": "12"}), self.fake.tab_queries)

    def test_the_decree_pool_and_the_rotation_arrive(self):
        board = self.board()
        self.assertEqual(board["decreePool"][0], {"name": "SpecialVendorActive_Armor", "weight": 1.5, "disabled": False, "inRotation": True,
                                                  "active": True, "elected": False})
        self.assertEqual(board["decreePool"][2]["disabled"], True)
        self.assertEqual(board["rotation"], ["SpecialVendorActive_Armor", "MeleeDamageIncreased"])

    def test_no_id_by_key_or_by_value_reaches_the_board(self):
        board = self.board()
        for part in ("terms", "decreePool", "rotation"):  # the overview's own rows carry a task number; the dataset's view drops it (below)
            self.assertEqual(ends_in_id(board[part]), [], part)
        text = json.dumps({k: board[k] for k in ("terms", "decreePool", "rotation")})
        for private in ("task_id", "taskId", "row_locator", "NOT-COPIED"):
            self.assertNotIn(private, text, private)
        view = build_portal.landsraad_view(board)
        self.assertEqual(ends_in_id(view), [])
        self.assertEqual(build_hosted.forbidden_keys(view), [])

    def test_a_console_without_the_routes_leaves_only_those_parts_out(self):
        for path in ("/api/admin/landsraad/terms", "/api/admin/landsraad/decrees"):
            self.fake.override[path] = (404, {"error": "no"})
        board = self.board()
        self.assertNotIn("terms", board)
        self.assertNotIn("decreePool", board)
        self.assertEqual(len(board["tasks"]), 2)  # the overview board is read as before

    def test_a_route_that_says_it_cannot_leaves_nothing_in(self):
        self.fake.override["/api/admin/landsraad/terms"] = (200, {"capabilities": {"landsraad": False, "terms": False}, "reason": "no tables", "terms": []})
        self.fake.override["/api/admin/landsraad/decrees"] = (200, {"capabilities": {"landsraad": True, "decrees": False, "rotation": False}, "rotation": ["X"], "decrees": []})
        board = self.board()
        for key in ("terms", "decreePool", "rotation"):
            self.assertNotIn(key, board, key)

    def test_bad_rows_are_left_out_and_no_faction_none(self):
        terms = copy.deepcopy(LANDSRAAD_TERMS)
        terms["terms"] = [{"number": None, "houseCount": 3}, "junk", {"number": 50, "reigningFaction": "None", "winningFaction": "", "houseCount": "25",
                                                                       "factions": [{"name": "None", "progress": 1}, {"name": "Atreides", "progress": "7"}, "x"],
                                                                       "houses": [{"name": "", "completed": True}, {"name": "Hagal", "completed": "yes"}]}]
        self.fake.override["/api/admin/landsraad/terms"] = (200, terms)
        (term,) = self.board()["terms"]
        self.assertEqual(term, {"number": 50, "houseCount": 25, "factions": [{"name": "Atreides", "progress": 7}], "houses": [{"name": "Hagal"}]})

    def test_names_and_numbers_shaped_like_platform_ids_are_not_carried(self):
        terms = copy.deepcopy(LANDSRAAD_TERMS)
        terms["terms"] = [{"number": 49, "reigningFaction": "F" + SID, "activeDecree": "D" + SID, "houseCount": SID_NUMBER, "housesCompleted": 1,
                           "factions": [{"name": "Atreides", "progress": SID_NUMBER, "housesWon": 2}, {"name": SID, "progress": 3}],
                           "houses": [{"name": "H" + SID, "completed": True}, {"name": "Ecaz", "completed": True, "winningFaction": SID}]}]
        decrees = copy.deepcopy(LANDSRAAD_DECREES)
        decrees["rotation"] = [SID, "Fine"]
        decrees["decrees"] = [{"name": "N" + SID, "weight": 1}, {"name": "Good", "weight": SID_NUMBER, "disabled": False}]
        self.fake.override["/api/admin/landsraad/terms"] = (200, terms)
        self.fake.override["/api/admin/landsraad/decrees"] = (200, decrees)
        board = self.board()
        self.assertEqual(json.dumps(board).count(SID), 0)
        self.assertEqual(board["terms"], [{"number": 49, "housesCompleted": 1, "factions": [{"name": "Atreides", "housesWon": 2}], "houses": [{"name": "Ecaz", "completed": True}]}])
        self.assertEqual(board["decreePool"], [{"name": "Good", "disabled": False}])
        self.assertEqual(board["rotation"], ["Fine"])

    def test_the_view_keeps_twelve_terms_and_only_what_was_read(self):
        raw = {"term": {"term_id": "1"}, "tasks": [{"task_id": "1", "display_name": "A"}], "rewards": [],
               "terms": [{"number": n} for n in range(30)], "decreePool": [], "rotation": []}
        view = build_portal.landsraad_view(raw)
        self.assertEqual(len(view["terms"]), 12)
        self.assertNotIn("decreePool", view)  # an empty list says nothing was read
        self.assertNotIn("rotation", view)
        self.assertNotIn("terms", build_portal.landsraad_view({k: v for k, v in raw.items() if k != "terms"}))

    def test_the_view_cuts_unlisted_keys_from_the_new_parts(self):
        raw = {"term": {}, "tasks": [{"task_id": "1", "display_name": "A"}],
               "terms": [{"number": 3, "termId": "9", "houses": [{"name": "A", "houseId": 4}], "factions": [{"name": "F", "playerId": 5}]}],
               "decreePool": [{"name": "D", "decreeId": 7}]}
        view = build_portal.landsraad_view(raw)
        self.assertEqual(view["terms"], [{"number": 3, "houses": [{"name": "A"}], "factions": [{"name": "F"}]}])
        self.assertEqual(view["decreePool"], [{"name": "D"}])


class Keystones(Setup):
    def tracks(self, rows):
        self.tab("specs", {"capabilities": {"specs": True}, "unspentPoints": 1, "rows": rows, "skillModules": []})
        return self.player()["specializations"]["tracks"]

    def test_the_names_and_whether_each_is_owned_arrive_next_to_the_count(self):
        (t,) = self.tracks([{"player_id": 1, "track_type": "Combat", "xp_amount": 1, "level": 2, "keystone_count": 1, "keystone_total": 3,
                             "has_keystone": True, "keystones": [{"name": "Keystone One", "owned": True}, {"name": "Keystone Two", "owned": False}]}])
        self.assertEqual(t["keystoneList"], [{"name": "Keystone One", "owned": True}, {"name": "Keystone Two", "owned": False}])
        self.assertEqual((t["keystones"], t["keystoneTotal"]), (1, 3))  # the count keys are as before
        self.assertEqual(ends_in_id(t), [])
        self.assertNotIn("player_id", json.dumps(t))

    def test_no_list_sent_means_no_key_and_an_empty_list_stays_empty(self):
        (t,) = self.tracks([{"track_type": "Combat", "keystone_count": 1, "keystone_total": 3}])
        self.assertNotIn("keystoneList", t)
        (t,) = self.tracks([{"track_type": "Combat", "keystones": []}])
        self.assertEqual(t["keystoneList"], [])
        (t,) = self.tracks([{"track_type": "Combat", "keystones": "junk"}])
        self.assertNotIn("keystoneList", t)

    def test_a_name_shaped_like_a_platform_id_or_a_row_without_a_name_is_dropped_and_owned_is_never_guessed(self):
        (t,) = self.tracks([{"track_type": "Combat", "keystones": [{"name": "K" + SID, "owned": True}, {"name": "", "owned": True}, "x", {"owned": True},
                                                                   {"name": "Fine"}, {"name": "Odd", "owned": "yes"}]}])
        self.assertEqual(t["keystoneList"], [{"name": "Fine", "owned": False}, {"name": "Odd", "owned": False}])
        self.assertNotIn(SID, json.dumps(t))


class StoredVehicles(Setup):
    def vehicles(self, *rows):
        self.tab("vehicles", {"capabilities": {"vehicles": True}, "rows": list(rows)})
        return self.player()["vehicles"]

    def row(self, **more):
        row = {"id": "4001", "name": "Sand Hopper", "type": "Buggy", "relationship": "Owner", "condition_percent": 90, "fuel_percent": 40,
               "map": "HaggaBasin", "x": 1, "y": 2, "z": 3, "partition_id": 7, "current_fuel": 10, "max_fuel": 100, "lifecycle_state": "Travel"}
        row.update(more)
        return row

    def test_a_recovery_vehicle_carries_its_state_time_and_reason_and_no_position(self):
        v, w = self.vehicles(self.row(), self.row(id="4002", name="Scout", lifecycle_state="VehicleRecovery", stored_at="2026-12-03 10:00:00+00",
                                                  stored_reason="Abandoned"))
        self.assertEqual((w["lifecycle_state"], w["stored_at"], w["stored_reason"]), ("VehicleRecovery", "2026-12-03T10:00:00+00:00", "Abandoned"))
        for key in ("x", "y", "z", "partition_id"):
            self.assertNotIn(key, w, key)
        self.assertEqual(w["map"], "HaggaBasin")  # the region name stays
        for key in ("x", "y", "z"):  # a standing vehicle keeps no position either: only the name of its region
            self.assertNotIn(key, v, key)
        self.assertIn("region", v)
        self.assertNotIn("region", w)  # a stored vehicle is not in the world: no region
        self.assertNotIn("stored_reason", v)

    def test_a_backup_vehicle_has_no_time_and_no_reason_and_no_key_is_made_up(self):
        (w,) = self.vehicles(self.row(lifecycle_state="VehicleBackup", stored_at=None, stored_reason=None))
        self.assertEqual(w["lifecycle_state"], "VehicleBackup")
        for key in ("stored_at", "stored_reason", "x", "y"):
            self.assertNotIn(key, w, key)

    def test_no_cargo_is_read_for_a_stored_vehicle(self):
        self.fake.vehicle_storage["4001"] = {"supported": True, "found": True, "maxSlots": 30, "usedSlots": 0, "maxVolume": 100, "currentVolume": 0,
                                              "volumeComplete": True, "slots": []}
        self.fake.vehicle_storage["4002"] = dict(self.fake.vehicle_storage["4001"])
        v, w = self.vehicles(self.row(), self.row(id="4002", lifecycle_state="VehicleBackup"))
        self.assertIn("cargo", v)
        self.assertNotIn("cargo", w)
        asked = [r for r in self.fake.requests if "/api/vehicles/4002/" in str(r)]
        self.assertEqual(asked, [])

    def test_a_stored_vehicle_is_known_by_the_games_word_only(self):
        for state in ("vehiclebackup", " VehicleRecovery "):
            (w,) = self.vehicles(self.row(lifecycle_state=state))
            self.assertNotIn("region", w, state)
        (w,) = self.vehicles(self.row(lifecycle_state="VehicleStored"))  # not a stored state of the game: it stands in the world, so it has a region (and still no position)
        self.assertIn("region", w)
        self.assertNotIn("x", w)

    def test_a_reason_shaped_like_a_platform_id_is_not_carried_and_no_id_key_arrives(self):
        (w,) = self.vehicles(self.row(lifecycle_state="VehicleRecovery", stored_reason="Why " + SID))
        self.assertNotIn("stored_reason", w)
        self.assertEqual(json.dumps(w).count(SID), 0)
        self.assertEqual(ends_in_id(w), [])

    def test_a_stored_vehicle_of_someone_else_is_still_not_mine(self):
        rows = self.vehicles(self.row(lifecycle_state="VehicleRecovery"), self.row(id="4009", relationship="Co-owner", lifecycle_state="VehicleRecovery"))
        self.assertEqual(len(rows), 1)


class FuelCapacity(Setup):
    def base(self, **row):
        self.tab("bases", {"capabilities": {"bases": True}, "rows": [dict(
            {"base_id": "5", "name": "Example Base A", "base_type": "Fief", "relationship": "Owner", "map": "HaggaBasin", "partition_id": 1,
             "partitionMap": "Survival_1", "generatorCount": 4, "fuelCells": 100, "generatorRuntimeSeconds": 86400 * 3}, **row)]})
        return self.player()["bases"][0]

    def test_capacity_and_whether_it_is_complete_arrive_with_the_held_fuel(self):
        b = self.base(generatorFuelCapacity=400, generatorFuelCapacityComplete=True)
        self.assertEqual((b["fuelCells"], b["generatorFuelCapacity"], b["generatorFuelCapacityComplete"], b["generatorRuntimeSeconds"]), (100, 400, True, 259200))
        b = self.base(generatorFuelCapacity=400, generatorFuelCapacityComplete=False)
        self.assertIs(b["generatorFuelCapacityComplete"], False)  # a floor, and the data says so

    def test_what_the_console_does_not_say_is_left_out_not_zero(self):
        b = self.base()
        self.assertNotIn("generatorFuelCapacity", b)
        self.assertNotIn("generatorFuelCapacityComplete", b)
        b = self.base(generatorFuelCapacity=None, generatorFuelCapacityComplete="yes", generators=[{"type": "x", "fuelCapacity": 5}])
        self.assertNotIn("generatorFuelCapacity", b)
        self.assertNotIn("generatorFuelCapacityComplete", b)
        self.assertNotIn("generators", b)  # the per-generator rows are not carried: the totals are all the page needs

    def test_a_capacity_shaped_like_a_platform_id_is_not_carried(self):
        b = self.base(generatorFuelCapacity=SID_NUMBER, generatorFuelCapacityComplete=True)
        self.assertNotIn("generatorFuelCapacity", b)

    def test_no_id_key_arrives(self):
        self.assertEqual(ends_in_id(self.base(generatorFuelCapacity=1, generatorFuelCapacityComplete=True)), [])


class Hosted(Setup):
    """The whole path: the console's answers, the tabs, the hosted allow-list and the checks of a finished dataset."""

    def dataset(self):
        feed = console_api.fetch(self.console, "Tester", player_id="101", bases_optional=True)
        storage = build_hosted.storage_view(feed)
        tabs = console_api.portal_player(self.console, "Tester")
        status = console_api.player_status(self.console, "Tester")
        feed = build_portal.with_console_parts(feed, tabs)
        return build_hosted.hosted_dataset(feed, {}, 1, "Server 1", status, storage=storage)

    def test_every_new_field_reaches_the_hosted_dataset_and_no_id_does(self):
        self.tab("specs", {"capabilities": {"specs": True}, "unspentPoints": 1, "skillModules": [], "rows": [
            {"track_type": "Combat", "xp_amount": 1, "level": 2, "keystone_count": 1, "keystone_total": 2,
             "keystones": [{"name": "Keystone One", "owned": True}, {"name": "Keystone Two", "owned": False}]}]})
        self.tab("vehicles", {"capabilities": {"vehicles": True}, "rows": [
            {"id": "4001", "name": "Hopper", "type": "Buggy", "relationship": "Owner", "lifecycle_state": "Travel", "map": "HaggaBasin", "x": 1, "y": 2},
            {"id": "4002", "name": "Scout", "type": "Ornithopter", "relationship": "Owner", "lifecycle_state": "VehicleRecovery", "map": "HaggaBasin",
             "x": 3, "y": 4, "stored_at": "2026-12-03 10:00:00+00", "stored_reason": "Abandoned"}]})
        self.tab("bases", {"capabilities": {"bases": True}, "rows": [
            {"base_id": "5", "name": "Example Base A", "base_type": "Fief", "relationship": "Owner", "map": "HaggaBasin", "partition_id": 1,
             "partitionMap": "Survival_1", "generatorCount": 4, "fuelCells": 100, "generatorRuntimeSeconds": 259200, "generatorFuelCapacity": 400, "generatorFuelCapacityComplete": False}]})
        data = self.dataset()
        player = data["player"]
        board = player["landsraad"]
        self.assertEqual([t["number"] for t in board["terms"]], [52, 51])
        self.assertEqual(board["rotation"], ["SpecialVendorActive_Armor", "MeleeDamageIncreased"])
        self.assertEqual(len(board["decreePool"]), 3)
        self.assertEqual(player["specializations"]["tracks"][0]["keystoneList"][0], {"name": "Keystone One", "owned": True})
        standing, stored = player["vehicles"]
        self.assertEqual((stored["lifecycle_state"], stored["stored_reason"]), ("VehicleRecovery", "Abandoned"))
        self.assertNotIn("x", stored)
        (base,) = player["bases"]
        self.assertEqual((base["generatorFuelCapacity"], base["generatorFuelCapacityComplete"]), (400, False))
        self.assertEqual(ends_in_id(data), [])
        self.assertEqual(build_hosted.forbidden_keys(data), [])
        text = json.dumps(data)
        for private in ("4001", "4002", "NOT-COPIED", "task_id", "partition"):
            self.assertNotIn(private, text, private)

    def test_the_new_keys_are_on_the_hosted_allow_list(self):
        allow = build_hosted.HOSTED_ALLOW
        self.assertIn("keystoneList", allow["specializations"]["tracks"][0])
        self.assertEqual(sorted(allow["specializations"]["tracks"][0]["keystoneList"][0]), ["name", "owned"])
        self.assertIn("stored_reason", allow["vehicles"][0])
        for key in ("generatorFuelCapacity", "generatorFuelCapacityComplete"):
            self.assertIn(key, allow["bases"][0], key)
        for key in ("terms", "decreePool", "rotation"):
            self.assertIn(key, build_portal.LANDSRAAD_RAW, key)

    def test_a_value_shaped_like_a_platform_id_in_any_new_field_stops_the_dataset(self):
        """Defence in depth: the collector keeps such values out at the source (above); if one arrived by another way the build still refuses it."""
        base = {"player": {"overview": {"characterName": "T"}, "vehicles": [{"ownership": "Owned", "type": "Buggy", "name": "V"}],
                           "bases": [{"name": "B", "ownership": "Owned"}],
                           "specializations": {"tracks": [{"name": "Combat"}]},
                           "landsraad": {"term": {}, "tasks": [{"task_id": "1", "display_name": "A"}]}}}
        plants = [(("specializations", "tracks", 0, "keystoneList"), [{"name": SID, "owned": True}]),
                  (("vehicles", 0, "stored_reason"), SID),
                  (("bases", 0, "generatorFuelCapacity"), SID_NUMBER),
                  (("landsraad", "terms"), [{"number": 1, "reigningFaction": SID}]),
                  (("landsraad", "terms"), [{"number": 1, "houseCount": SID_NUMBER}]),
                  (("landsraad", "terms"), [{"number": 1, "factions": [{"name": "A", "progress": SID_NUMBER}]}]),
                  (("landsraad", "terms"), [{"number": 1, "houses": [{"name": SID}]}]),
                  (("landsraad", "decreePool"), [{"name": SID}]), (("landsraad", "decreePool"), [{"name": "A", "weight": SID_NUMBER}]),
                  (("landsraad", "rotation"), [SID])]
        for path, value in plants:
            f = copy.deepcopy(base)
            node = f["player"]
            for step in path[:-1]:
                node = node[step]
            node[path[-1]] = value
            with self.assertRaises(ValueError, msg=path) as stop:
                build_hosted.hosted_dataset(f, {}, 1, "S")
            self.assertNotIn(SID, str(stop.exception))

    def test_a_key_that_ends_in_id_in_the_new_parts_never_survives_the_cut(self):
        f = {"player": {"overview": {"characterName": "T"}, "landsraad": {"term": {}, "tasks": [{"task_id": "1", "display_name": "A"}],
             "terms": [{"number": 1, "termId": 9, "houses": [{"name": "A", "houseId": 3}]}], "decreePool": [{"name": "A", "decreeId": 4}]}}}
        data = build_hosted.hosted_dataset(f, {}, 1, "S")
        self.assertEqual(ends_in_id(data), [])


if __name__ == "__main__":
    unittest.main()
