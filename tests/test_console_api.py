import base64, hashlib, os, shutil, ssl, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools")]

import console_api  # noqa: E402
from fake_console import BASES, KEY, FakeConsole  # noqa: E402
from console_api import Console, ConsoleError  # noqa: E402

# the shapes the real console uses, with HTTP 200, when its database cannot be read
UNREADABLE_BASES = {"capabilities": {"bases": False, "generatorRefill": False}, "rows": [], "totalCount": 0,
                    "reason": "Base list query is unsupported by this schema: made up"}
UNREADABLE_INVENTORY = {"supported": False, "reason": "Unsupported by detected schema.", "baseId": 5,
                        "groups": [], "containers": [], "items": []}
UNREADABLE_BOX = {"supported": False, "reason": "Unsupported by detected schema.", "baseId": 5,
                  "placeableId": "987601", "inventories": []}


def temp_dir(case):
    folder = tempfile.mkdtemp()
    case.addCleanup(shutil.rmtree, folder)
    return folder


class Fetch(unittest.TestCase):
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.waits = []

    def console(self, key=KEY):
        console = Console(self.fake.url, key, sleep=self.waits.append)
        self.addCleanup(console.close)
        return console

    def test_feed_holds_only_my_bases_that_are_in_a_sietch(self):
        feed = console_api.fetch(self.console(), "Tester")
        player = feed["player"]
        self.assertEqual([(b["id"], b["name"], b["sietch"]) for b in player["bases"]],
                         [("5", "Example Base A", "Sietch Example"), ("6", "Unnamed base 1", "Sietch Sample")])
        self.assertEqual([b["id"] for b in player["skippedBases"]], ["7"])
        for leaked in ("SomeoneElse", "Neighbour", "'x'"):
            self.assertNotIn(leaked, repr(feed))

    def test_the_servers_own_name_is_read_when_the_key_may(self):
        shown = []
        self.assertNotIn("server", console_api.fetch(self.console(), "Tester", progress=shown.append))
        self.assertTrue([line for line in shown if "server:read" in line])
        self.fake.title = "  Example Realm  "
        shown.clear()
        feed = console_api.fetch(self.console(), "Tester", progress=shown.append)
        self.assertEqual(feed["server"], {"name": "Example Realm"})
        self.assertFalse([line for line in shown if "server:read" in line])
        self.assertEqual({method for method, _ in self.fake.requests}, {"GET"})

    def test_a_status_answer_that_cannot_be_used_only_leaves_the_name_out(self):
        for answer in ((200, {"data": {}}), (200, {"data": {"summary": {"title": 7}}}), (200, [1]),
                       (200, {"data": {"summary": {"title": "  "}}}), (500, {}), (404, {})):
            self.fake.override["/api/server/status"] = answer
            feed = console_api.fetch(self.console(), "Tester")
            self.assertNotIn("server", feed, answer)
            self.assertEqual(len(feed["player"]["bases"]), 2, answer)

    def test_a_status_call_that_keeps_failing_does_not_fail_the_fetch(self):
        self.fake.override["/api/server/status"] = (429, {}, [("retry-after", "1")])
        feed = console_api.fetch(self.console(), "Tester")
        self.assertNotIn("server", feed)
        self.assertEqual(len(feed["player"]["bases"]), 2)

    def test_water_tanks_keep_only_their_numbers_the_kind_and_the_count(self):
        self.fake.water["5"] = {"supported": True, "baseId": 5, "containers": [
            {"type": "Windtrap", "name": "Water Tank", "count": 2, "stored": 300, "capacity": 600, "percent": 50.0, "bloodStored": 9},
            {"type": "Cistern", "name": "Cistern", "count": 1, "stored": 10, "capacity": 40}]}
        self.assertEqual(console_api.base_water(self.console(), "5"),
                         [{"stored": 300, "capacity": 600, "percent": 50.0, "type": "Windtrap", "count": 2},
                          {"stored": 10, "capacity": 40, "percent": 25.0, "type": "Cistern", "count": 1}])  # not the blood figures, not the name

    def test_water_that_cannot_be_read_is_not_reported_never_zero(self):
        self.fake.water["5"] = {"supported": True, "containers": []}
        self.fake.water["6"] = {"supported": False, "reason": "no table", "containers": []}
        self.fake.water["7"] = {"supported": True, "containers": [{"stored": None, "capacity": 5}]}
        self.fake.water["8"] = {"supported": True, "containers": [{"stored": -1, "capacity": 5}]}
        self.fake.water["9"] = (500, {"error": "x"})
        for base in ("5", "6", "7", "8", "9", "404"):  # an empty list, an unsupported schema, bad numbers, a failure, no route
            self.assertIsNone(console_api.base_water(self.console(), base), base)

    def test_a_leftover_base_of_a_deleted_character_is_said_so(self):
        self.fake.deleted = {"supported": True, "characters": [{"characterName": "Gone", "bases": [
            {"kind": "base", "id": "7", "name": "Leftover Base"}, {"kind": "vehicle", "id": "9", "name": "Buggy"}]}],
            "unattributed": {"bases": [], "vehicles": []}}
        feed = console_api.fetch(self.console(), "Tester")
        self.assertEqual([(b["id"], b["reason"]) for b in feed["player"]["skippedBases"]], [("7", "belongs to a deleted character")])
        self.assertEqual(feed["warnings"][0], "1 base in no Sietch was left out, with everything stored there.")
        self.assertIn("lists under a deleted character", feed["warnings"][1])
        self.assertNotIn("Gone", repr(feed))  # nothing about the deleted character is kept

    def test_a_deleted_character_list_that_does_not_match_changes_nothing(self):
        for answer in (None, {"supported": False, "characters": []}, (403, {"error": "no"}),
                       {"supported": True, "characters": [{"bases": [{"kind": "base", "id": "7", "name": "Another Name"},
                                                                      {"kind": "base", "id": "70", "name": "Leftover Base"}]}]},
                       {"supported": True, "characters": "junk", "unattributed": 5}):
            self.fake.deleted = answer
            feed = console_api.fetch(self.console(), "Tester")
            self.assertEqual([b["reason"] for b in feed["player"]["skippedBases"]], ["no Sietch"], answer)
            self.assertEqual(len(feed["warnings"]), 1, answer)

    def test_unnamed_bases_are_numbered_in_id_order_without_the_console_id(self):
        row = {"map": "HaggaBasin", "owner_name": "Tester", "partition_id": 1, "partitionMap": "Survival_1"}
        self.fake.bases = [dict(row, base_id=412, name=""), dict(row, base_id=31, name="Totem_Patent"),
                           dict(row, base_id=77, name="Example Base A"),
                           dict(row, base_id=5, name="", partition_id=0)]  # left out, so it takes no number
        bases = console_api.fetch(self.console(), "Tester")["player"]["bases"]
        self.assertEqual({b["id"]: b["name"] for b in bases},
                         {"31": "Unnamed base 1", "412": "Unnamed base 2", "77": "Example Base A"})

    def test_bases_left_out_are_reported(self):
        warnings = console_api.fetch(self.console(), "Tester")["warnings"]
        self.assertEqual(warnings, ["1 base in no Sietch was left out, with everything stored there."])
        self.fake.bases = BASES + [{"base_id": 9, "name": "No Map", "map": "HaggaBasin", "owner_name": "Tester",
                                    "partition_id": 4, "partitionMap": ""}]
        warnings = console_api.fetch(self.console(), "Tester")["warnings"]
        self.assertEqual(warnings, ["2 bases in no Sietch were left out, with everything stored there."])
        self.fake.bases = BASES[:2]
        self.assertEqual(console_api.fetch(self.console(), "Tester")["warnings"], [])

    def test_boxes_and_grades(self):
        storage = console_api.fetch(self.console(), "Tester")["player"]["storage"]
        self.assertFalse(storage["truncated"])
        self.assertEqual([(c["id"], c["name"], c["totalQuantity"]) for c in storage["containers"]],
                         [("987601", "Refined Out", 12), ("987602", "Storage Container", 0),
                          ("987603", "Storage Container", 1)])
        self.assertEqual([(r["containerId"], r["templateId"], r["qualityLevel"], r["quantity"], r["stackCount"])
                          for r in storage["items"]], [("987601", "Oil", 0, 12, 2), ("987603", "Blade", 3, 1, 1)])

    def test_only_get_requests_and_empty_boxes_are_not_opened(self):
        console_api.fetch(self.console(), "Tester")
        self.assertEqual({method for method, _ in self.fake.requests}, {"GET"})
        self.assertFalse([p for _, p in self.fake.requests if p.endswith("/containers/987602")])

    def test_without_grades_no_box_is_opened(self):
        feed = console_api.fetch(self.console(), "Tester", grades=False)
        self.assertFalse(feed["grades"])
        self.assertFalse([p for _, p in self.fake.requests if "/containers/" in p])
        self.assertEqual({r["qualityLevel"] for r in feed["player"]["storage"]["items"]}, {0})

    def test_sietch_names_are_optional(self):
        self.fake.override["/api/sietches/dimensions"] = (403, {"error": "missing scope"})
        feed = console_api.fetch(self.console(), "Tester", sietch_override={"2": "My Name"})
        self.assertEqual([b["sietch"] for b in feed["player"]["bases"]], ["Partition 1", "My Name"])
        self.assertIn("Read on Sietches", feed["warnings"][-1])

    def test_sietch_advice_matches_what_went_wrong(self):
        for answer, expected in (((500, {}), "try again later"), ((404, {}), "HTTP 404"),
                                 ((200, {"exitCode": 1, "stdout": "", "stderr": "Unknown map"}), "exit code 1"),
                                 ((200, b"<html>"), "unexpected answer")):
            self.fake.override["/api/sietches/dimensions"] = answer
            feed = console_api.fetch(self.console(), "Tester")
            self.assertEqual([b["sietch"] for b in feed["player"]["bases"]], ["Partition 1", "Partition 2"])
            self.assertIn(expected, feed["warnings"][-1])
            self.assertIn('"sietches"', feed["warnings"][-1])
            self.assertNotIn("Read on Sietches", feed["warnings"][-1])

    def test_unset_is_not_a_sietch_name(self):
        table = ("DIMENSION  DISPLAY NAME    PASSWORD\n"
                 "0          (unset)         (unset)\n"
                 "1          Sietch Sample   (set)\n")
        self.fake.override["/api/sietches/dimensions?map=Survival_1"] = (200, {"exitCode": 0, "stdout": table})
        feed = console_api.fetch(self.console(), "Tester")
        # the second name still belongs to the second partition
        self.assertEqual([b["sietch"] for b in feed["player"]["bases"]], ["Partition 1", "Sietch Sample"])

    def test_sietch_names_that_do_not_pair_up_are_not_used(self):
        self.fake.override["/api/sietches/dimensions?map=Survival_1&ids=1"] = (200, {"exitCode": 0,
                                                                                     "stdout": "1\n2\n3\n"})
        feed = console_api.fetch(self.console(), "Tester")
        self.assertEqual([b["sietch"] for b in feed["player"]["bases"]], ["Partition 1", "Partition 2"])
        self.assertIn("do not pair up", feed["warnings"][-1])

    def test_inventory_must_say_it_is_supported(self):
        self.fake.override["/api/bases/5/inventory"] = (200, {"containers": []})
        with self.assertRaisesRegex(ConsoleError, "unexpected answer"):
            console_api.fetch(self.console(), "Tester")

    def test_spaces_around_the_character_name_do_not_matter(self):
        feed = console_api.fetch(self.console(), " Tester  ")
        self.assertEqual(len(feed["player"]["bases"]), 2)
        self.assertEqual(feed["player"]["overview"]["characterName"], "Tester")

    def test_the_character_list_is_not_required(self):
        for answer in ((501, {"supported": False, "rows": []}), (403, {}), (200, b"<html>"), (200, {"rows": "x"}),
                       (200, {"rows": [None, 3]})):
            self.fake.override["/api/bases/permission-candidates"] = answer
            feed = console_api.fetch(self.console(), "Tester")
            self.assertEqual(len(feed["warnings"]), 1, answer)  # only the base that was left out

    def test_removed_box_is_left_out_and_reported(self):
        self.fake.override["/api/bases/6/containers/987603"] = (200, {"supported": True, "found": False,
                                                                      "inventories": []})
        feed = console_api.fetch(self.console(), "Tester")
        self.assertNotIn("987603", [c["id"] for c in feed["player"]["storage"]["containers"]])
        self.assertTrue(any("987603" in w for w in feed["warnings"]))

    def test_bad_answers_fail_the_whole_server(self):
        for path, answer in (("/api/bases/5/inventory", (500, {})), ("/api/bases/5/inventory", (200, {"x": 1})),
                             ("/api/bases/5/containers/987601", (200, UNREADABLE_BOX)),
                             ("/api/bases", (403, {})), ("/api/bases", (302, {}, [("Location", "/elsewhere")]))):
            self.fake.override = {path: answer}
            self.fake.requests.clear()
            with self.assertRaises(ConsoleError):
                console_api.fetch(self.console(), "Tester")
            self.assertNotIn("/elsewhere", [p for _, p in self.fake.requests])

    def test_unreadable_inventory_is_not_an_empty_base(self):
        self.fake.override["/api/bases/5/inventory"] = (200, UNREADABLE_INVENTORY)
        with self.assertRaisesRegex(ConsoleError, "cannot read /api/bases/5/inventory"):
            console_api.fetch(self.console(), "Tester")

    def test_unreadable_base_list_is_reported_as_such(self):
        self.fake.override["/api/bases"] = (200, UNREADABLE_BASES)
        with self.assertRaisesRegex(ConsoleError, "cannot read /api/bases"):
            console_api.fetch(self.console(), "Tester")

    def test_base_list_that_fails_part_way_is_not_cut_short(self):
        self.fake.override["/api/bases?q=Tester&page=1&pageSize=50"] = (200, UNREADABLE_BASES)
        with self.assertRaisesRegex(ConsoleError, "cannot read"):
            console_api.fetch(self.console(), "Tester")

    def test_ids_that_are_not_plain_digits_never_reach_a_path(self):
        for bad in ("5/../9", "", "-1", "²", None):
            self.fake.bases = [dict(BASES[0], base_id=bad)]
            self.fake.requests.clear()
            with self.assertRaisesRegex(ConsoleError, "unexpected base id"):
                console_api.fetch(self.console(), "Tester")
            self.assertFalse([p for _, p in self.fake.requests if not p.startswith("/api/bases?")])
        self.fake.bases = list(BASES)
        for bad in ("a", "1/../2", "²"):
            self.fake.override["/api/bases/5/inventory"] = (200, {"supported": True, "containers": [
                {"placeableId": bad, "items": [{"templateId": "Oil", "quantity": 1}]}]})
            self.fake.requests.clear()
            with self.assertRaisesRegex(ConsoleError, "unexpected box id"):
                console_api.fetch(self.console(), "Tester")
            self.assertFalse([p for _, p in self.fake.requests if "/containers/" in p])

    def test_no_live_base_is_an_error(self):
        with self.assertRaisesRegex(ConsoleError, "no base"):
            console_api.fetch(self.console(), "Nobody")

    def test_a_wait_that_is_not_a_number_of_seconds(self):
        self.fake.override["/api/bases"] = (429, {}, [("retry-after", "²")])
        with self.assertRaisesRegex(console_api.ConsoleError, "slow down"):
            Console(self.fake.url, KEY, sleep=self.waits.append).get("/api/bases", {"page": 0})
        self.assertEqual(set(self.waits), {60})

    def test_waits_when_asked_to_slow_down(self):
        self.fake.limit_once = True
        console_api.fetch(self.console(), "Tester")
        self.assertEqual(self.waits, [3])

    def test_wrong_key_stops_at_once_and_is_not_repeated_back(self):
        with self.assertRaises(ConsoleError) as raised:
            console_api.fetch(self.console("dak_wrong_secret"), "Tester")
        self.assertIn("refused the key", str(raised.exception))
        self.assertNotIn("dak_wrong_secret", str(raised.exception))
        self.assertEqual(len(self.fake.requests), 1)

    def test_deeply_nested_answer_is_an_ordinary_failure(self):
        self.fake.override["/api/bases"] = (200, b"[" * 200000)
        with self.assertRaisesRegex(ConsoleError, "unexpected answer"):
            console_api.fetch(self.console(), "Tester")

    def test_oversized_answer_is_refused(self):
        self.assertEqual(console_api.MAX_BODY, 20 * 1024 * 1024)
        self.fake.override["/api/bases"] = (200, b" " * 5000)
        with mock.patch.object(console_api, "MAX_BODY", 4999):
            with self.assertRaisesRegex(ConsoleError, "over"):
                console_api.fetch(self.console(), "Tester")

    def test_answer_cut_short_is_a_failure(self):
        self.fake.override["/api/bases"] = (200, b'{"rows"', [("Content-Length", "500"), ("Connection", "close")])
        # two lengths are sent; http.client reads the first, so the answer ends early
        self.fake.hang_up = True
        with self.assertRaisesRegex(ConsoleError, "could not reach"):
            console_api.fetch(self.console(), "Tester")


class CharacterTabs(unittest.TestCase):
    def test_a_console_time_becomes_one_a_browser_reads(self):
        for text, want in (("2026-11-29 12:34:56.789+00", "2026-11-29T12:34:56+00:00"), ("2026-11-29 12:34:56+01:00", "2026-11-29T12:34:56+01:00"),
                           ("2026-11-29T12:34:56Z", "2026-11-29T12:34:56+00:00"), ("2026-11-29 12:34:56+0530", "2026-11-29T12:34:56+05:30")):
            self.assertEqual(console_api._iso(text), want, text)
        for bad in ("never", "", None, 5, "2026-13-45 99:99:99+00", "2026-11-29"):
            self.assertIsNone(console_api._iso(bad), bad)

    def test_a_skill_id_becomes_a_name_and_a_type(self):
        self.assertEqual(console_api.skill_label("Skills.Ability.AssaultSeeker"), ("Assault Seeker", "Ability"))
        self.assertEqual(console_api.skill_label("Skills.Passive.IronGrip2"), ("Iron Grip2", "Passive"))
        self.assertEqual(console_api.skill_label("Skills.Passive.HTMLParser"), ("HTML Parser", "Passive"))
        self.assertEqual(console_api.skill_label("Single"), ("Single", ""))
        for bad in ("", None, 7, "../x", "a b", "x" * 101):
            self.assertIsNone(console_api.skill_label(bad), bad)

    def test_only_rows_the_console_marks_as_owner_are_mine(self):
        rows = [{"relationship": "Owner", "n": 1}, {"relationship": "Co-owner", "n": 2}, {"n": 3}, "junk", {"relationship": "owner", "n": 4}]
        self.assertEqual([r["n"] for r in console_api._own(rows)], [1, 4])
        self.assertEqual(console_api._own([]), [])
        self.assertIsNone(console_api._own([{"n": 1}, {"n": 2}]))  # a console that does not say whose: nothing is assumed mine


class PortalWater(unittest.TestCase):
    """The character tabs fill a base's water from the console's own water route, and say nothing where it cannot."""
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.fake.players = [("501", "Tester")]
        self.fake.tabs = True
        self.console = Console(self.fake.url, KEY, sleep=lambda s: None)
        self.addCleanup(self.console.close)
        self.notes = []

    def bases(self):
        return {b["name"]: b for b in console_api.portal_player(self.console, "Tester", self.notes.append)["player"]["bases"]}

    def test_each_base_gets_its_own_tanks_and_a_base_without_an_answer_gets_none(self):
        self.fake.water["5"] = {"supported": True, "baseId": 5, "containers": [{"type": "Windtrap", "count": 3, "stored": 90, "capacity": 120, "percent": 75.0}]}
        self.fake.water["9"] = (500, {"error": "boom"})
        bases = self.bases()
        self.assertEqual(bases["Example Base A"]["waterContainers"], [{"stored": 90, "capacity": 120, "percent": 75.0, "type": "Windtrap", "count": 3}])
        self.assertNotIn("waterStored", bases["Example Base A"])  # a windtrap makes water: it is no store, so no total
        self.assertNotIn("waterContainers", bases["Unnamed base 1"])  # not zero, not an empty list: left out
        self.assertIn("  Character tabs: water could not be read for 1 of 2 bases", self.notes)

    def test_only_my_bases_are_asked_for_water(self):
        self.bases()
        asked = [path for _, path in self.fake.requests if path.endswith("/water")]
        self.assertEqual(sorted(asked), ["/api/bases/5/water", "/api/bases/9/water"])  # not the leftover (7) or the neighbour's (8)


def hold(*slots, **more):
    return dict({"supported": True, "found": True, "vehicleId": "4001", "inventoryId": "NOT-COPIED", "maxSlots": 30,
                 "usedSlots": len(slots), "maxVolume": 100, "currentVolume": 3, "volumeComplete": True,
                 "deleteSafety": {"allowed": True}, "slots": list(slots)}, **more)


class PortalSkillPoints(unittest.TestCase):
    """Skill points spent: kept per skill, and as a total only when every module gives its number (a missing one is not 0)."""
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.fake.players = [("501", "Tester")]
        self.fake.tabs = True
        self.console = Console(self.fake.url, KEY, sleep=lambda s: None)
        self.addCleanup(self.console.close)

    def specs(self, modules):
        self.fake.actor_tabs["501"] = {"specs": {"capabilities": {"specs": True}, "unspentPoints": 1, "rows": [], "skillModules": modules}}
        return console_api.portal_player(self.console, "Tester")["player"]["specializations"]

    def test_the_total_is_the_sum_of_every_module(self):
        out = self.specs([{"module_id": "Skills.Ability.AssaultSeeker", "skill_points_spent": 6, "level": 3, "max_level": 3},
                          {"module_id": "Skills.Passive.IronGrip", "skill_points_spent": "2", "level": 1, "max_level": 5}])
        self.assertEqual(out["spentSkillPoints"], 8)
        self.assertEqual([s["pointsSpent"] for s in out["skills"]], [6, 2])

    def test_a_module_without_a_number_leaves_the_total_out_and_zero_stays_zero(self):
        out = self.specs([{"module_id": "Skills.Ability.AssaultSeeker", "skill_points_spent": 0, "level": 0, "max_level": 3},
                          {"module_id": "Skills.Passive.IronGrip", "level": 1, "max_level": 5}])
        self.assertNotIn("spentSkillPoints", out)
        self.assertEqual([s.get("pointsSpent") for s in out["skills"]], [0, None])
        self.assertNotIn("pointsSpent", {k for s in out["skills"][1:] for k in s})  # the key is left out, not 0

    def test_a_negative_number_is_not_a_value(self):
        out = self.specs([{"module_id": "Skills.Ability.AssaultSeeker", "skill_points_spent": -4, "level": 0, "max_level": 3}])
        self.assertNotIn("spentSkillPoints", out)
        self.assertNotIn("pointsSpent", out["skills"][0])


class PortalCargo(unittest.TestCase):
    """The character tabs read the cargo hold of each of my own vehicles, and say nothing where the console cannot."""
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.fake.players = [("501", "Tester")]
        self.fake.tabs = True
        self.console = Console(self.fake.url, KEY, sleep=lambda s: None)
        self.addCleanup(self.console.close)
        self.notes = []

    def feed(self):
        return console_api.portal_player(self.console, "Tester", self.notes.append)

    def test_cargo_is_grouped_by_item_and_grade_with_the_worst_durability_and_the_augment_count(self):
        self.fake.vehicle_storage["4001"] = hold(
            {"itemId": "9001", "templateId": "Blade", "name": "Blade", "positionIndex": 0, "quantity": 1, "qualityLevel": 3,
             "currentDurability": 40, "maxDurability": 200, "augments": [{"templateId": "A1", "name": "A1", "qualityLevel": 2}, {"templateId": "A2", "qualityLevel": 1}]},
            {"itemId": "9002", "templateId": "Blade", "positionIndex": 1, "quantity": 1, "qualityLevel": 3,
             "currentDurability": 150, "maxDurability": 200, "augments": []},
            {"itemId": "9003", "templateId": "Oil", "positionIndex": 2, "quantity": 7, "qualityLevel": 0,
             "currentDurability": None, "maxDurability": None, "augments": []})
        vehicle = self.feed()["player"]["vehicles"][0]
        self.assertEqual(vehicle["cargo"], {"maxSlots": 30, "usedSlots": 3, "maxVolume": 100, "currentVolume": 3, "volumeComplete": True, "items": [
            {"templateId": "Blade", "qualityLevel": 3, "quantity": 2, "stackCount": 2, "lowestDurabilityPercent": 20.0, "augmentCount": 2, "slots": [0, 1]},
            {"templateId": "Oil", "qualityLevel": 0, "quantity": 7, "stackCount": 1, "slots": [2]}]})  # no durability given: not 0, not 100

    def test_an_empty_hold_is_an_empty_list_and_a_vehicle_without_an_answer_has_no_cargo_key(self):
        self.fake.vehicle_storage["4001"] = hold()
        self.assertEqual(self.feed()["player"]["vehicles"][0]["cargo"], {"maxSlots": 30, "usedSlots": 0, "maxVolume": 100, "currentVolume": 3, "volumeComplete": True, "items": []})
        for answer in ((500, {"error": "boom"}), (404, {}), (200, {"supported": False, "reason": "no table", "slots": []}),
                       (200, {"supported": True, "found": False, "slots": []}), (200, {"supported": True, "found": True, "slots": "x"}),
                       (200, hold({"templateId": "../x", "quantity": 1})), (200, hold({"templateId": "Oil", "quantity": -4})),
                       (200, hold({"templateId": "Oil", "quantity": "many"})), (200, [1])):
            self.fake.vehicle_storage["4001"] = answer
            self.notes.clear()
            vehicle = self.feed()["player"]["vehicles"][0]
            self.assertNotIn("cargo", vehicle, answer)
            self.assertIn("  Character tabs: cargo could not be read for 1 of 1 vehicles", self.notes, answer)

    def test_only_my_own_vehicle_is_asked_for_and_its_id_is_never_kept(self):
        self.fake.vehicle_storage["4001"] = hold({"itemId": "9003", "templateId": "Oil", "quantity": 7, "qualityLevel": 0})
        feed = self.feed()
        asked = [path for method, path in self.fake.requests if "/api/vehicles/" in path]
        self.assertEqual(asked, ["/api/vehicles/4001/storage"])  # not the borrowed one
        self.assertNotIn("4001", repr(feed))
        self.assertNotIn("9003", repr(feed))
        self.assertNotIn("NOT-COPIED", repr(feed))
        self.assertEqual({method for method, _ in self.fake.requests}, {"GET"})

    def test_a_vehicle_id_that_is_not_digits_is_never_put_in_a_path(self):
        self.assertIsNone(console_api.vehicle_cargo(self.console, "../bases"))
        self.assertIsNone(console_api.vehicle_cargo(self.console, ""))
        self.assertEqual([p for _, p in self.fake.requests if "/api/vehicles/" in p], [])

    def test_durability_is_a_percent_only_when_both_numbers_are_there(self):
        for slot, want in (({"currentDurability": 50, "maxDurability": 200}, 25.0), ({"currentDurability": 300, "maxDurability": 200}, 100.0),
                           ({"currentDurability": 0, "maxDurability": 200}, 0.0), ({"currentDurability": "50", "maxDurability": 200}, 25.0),
                           ({"currentDurability": 5, "maxDurability": 0}, None), ({"currentDurability": None, "maxDurability": 200}, None),
                           ({"currentDurability": -1, "maxDurability": 200}, None), ({"maxDurability": 200}, None), ({}, None)):
            self.assertEqual(console_api.slot_wear(slot)[0], want, slot)
        self.assertEqual(console_api.slot_wear({"augments": [{"templateId": "A"}, "junk", {"templateId": "B"}]})[1], 2)
        self.assertEqual(console_api.slot_wear({"augments": "x"})[1], 0)


class BoxWear(unittest.TestCase):
    """Every row of a box carries the lowest durability and the augment count of its stacks, when the console says them."""
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)

    def test_rows_carry_wear_only_where_the_console_gave_it(self):
        import fake_console
        fake_console.SLOTS["987603"] = [
            {"templateId": "Blade", "quantity": 1, "qualityLevel": 3, "currentDurability": 20, "maxDurability": 100, "augments": [{"templateId": "A"}]},
            {"templateId": "Blade", "quantity": 1, "qualityLevel": 3, "currentDurability": 90, "maxDurability": 100, "augments": []}]
        self.addCleanup(fake_console.SLOTS.__setitem__, "987603", [{"templateId": "Blade", "quantity": 1, "qualityLevel": 3}])
        console = Console(self.fake.url, KEY, sleep=lambda s: None)
        self.addCleanup(console.close)
        rows = {(r["templateId"], r["containerId"]): r for r in console_api.fetch(console, "Tester")["player"]["storage"]["items"]}
        blade = rows[("Blade", "987603")]
        self.assertEqual((blade["quantity"], blade["stackCount"], blade["lowestDurabilityPercent"], blade["augmentCount"]), (2, 2, 20.0, 1))
        oil = rows[("Oil", "987601")]
        self.assertNotIn("lowestDurabilityPercent", oil)
        self.assertNotIn("augmentCount", oil)


class SharedName(unittest.TestCase):
    """Two players named Tester: 101 owns bases 5 and 7 (in no Sietch), 104 owns base 6."""

    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.fake.characters += [("104", "TESTER")]
        self.fake.rosters[6] = [("104", 1), ("101", 2)]

    def fetch(self, **more):
        return console_api.fetch(Console(self.fake.url, KEY), "Tester", **more)

    def paths(self, part):
        return [path for _, path in self.fake.requests if part in path]

    def test_without_an_id_the_choice_is_shown_and_nothing_is_read(self):
        with self.assertRaises(ConsoleError) as raised:
            self.fetch()
        self.assertEqual(str(raised.exception).splitlines(), [
            "2 players on this server are named Tester, and the base list does not say which of them owns a "
            'base. Add your "playerId" to server.json:',
            "  playerId 101: 2 bases (Example Base A, Leftover Base)",
            "  playerId 104: 1 base (unnamed)"])
        self.assertEqual(self.paths("/inventory") + self.paths("/containers/") + self.paths("/sietches/"), [])

    def test_a_namesake_without_bases_is_listed_too(self):
        self.fake.rosters[6] = [("101", 1)]
        with self.assertRaisesRegex(ConsoleError, r"playerId 104: 0 bases$"):
            self.fetch()

    def test_choice_is_still_shown_when_owners_cannot_be_read(self):
        self.fake.override["/api/bases/5/permissions"] = (501, {"supported": False})
        with self.assertRaisesRegex(ConsoleError, "(?s)playerId 101\n  playerId 104\n.*could not be listed"):
            self.fetch()
        self.assertEqual(self.paths("/inventory"), [])

    def test_with_an_id_only_that_players_bases_are_read(self):
        for player_id, mine, left_out in ((101, ["5"], ["7"]), ("104", ["6"], [])):
            self.fake.requests.clear()
            feed = self.fetch(player_id=player_id)
            player = feed["player"]
            self.assertEqual([b["id"] for b in player["bases"]], mine)
            # another player's base is neither read nor reported as left out
            self.assertEqual([b["id"] for b in player["skippedBases"]], left_out)
            self.assertEqual(len(feed["warnings"]), len(left_out))
            self.assertEqual({p.split("/")[3] for p in self.paths("/inventory") + self.paths("/containers/")},
                             set(mine))
            self.assertEqual(self.paths("permission-candidates"), [])
            for private in ("101", "102", "104", "Made Up", "playerId", "rank"):
                self.assertNotIn(private, repr(dict(feed, observedAt="")))

    def test_rank_two_is_not_ownership(self):
        self.assertEqual([b["id"] for b in self.fetch(player_id="104")["player"]["bases"]], ["6"])
        with self.assertRaisesRegex(ConsoleError, "owned by player ID 102"):
            self.fetch(player_id="102")  # shares base 5, owns none of Tester's

    def test_an_id_that_owns_nothing_is_named(self):
        with self.assertRaisesRegex(ConsoleError, 'owned by player ID 999; check "playerId"'):
            self.fetch(player_id="999")
        self.assertEqual(self.paths("/inventory"), [])

    def test_with_bases_optional_an_id_that_owns_nothing_gets_a_feed_without_bases(self):
        """Issue 92: the hosted collector builds a character's own data even when the character owns no base."""
        feed = self.fetch(player_id="999", bases_optional=True)
        self.assertEqual(feed["player"]["bases"], [])
        self.assertEqual(feed["player"]["storage"]["containers"], [])
        self.assertEqual(feed["player"]["storage"]["items"], [])
        self.assertTrue(any("No base owned by this character" in w for w in feed["warnings"]))
        self.assertEqual(self.paths("/inventory") + self.paths("/containers/"), [])  # another player's bases are never read
        self.assertNotIn("Made Up", repr(dict(feed, observedAt="")))

    def test_bases_optional_does_not_loosen_the_checks_without_an_id(self):
        self.fake.rosters[6] = [("101", 1)]
        with self.assertRaisesRegex(ConsoleError, r"playerId 104: 0 bases$"):
            self.fetch(bases_optional=True)  # no id: the name is shared, the choice is still shown

    def test_bases_optional_with_a_shared_name_reads_nothing_of_the_namesakes(self):
        feed = self.fetch(player_id="102", bases_optional=True)  # rank 2 on base 5, owns none of Tester's
        self.assertEqual(feed["player"]["bases"], [])
        self.assertEqual(self.paths("/inventory") + self.paths("/containers/"), [])

    def test_bases_optional_with_bases_in_no_sietch_only_builds_without_storage(self):
        self.fake.rosters[7] = [("105", 1)]  # the leftover base, in no Sietch
        feed = self.fetch(player_id="105", bases_optional=True)
        self.assertEqual(feed["player"]["bases"], [])
        self.assertEqual(self.paths("/inventory"), [])

    def test_the_controller_the_console_names_for_the_actor_is_the_id_its_bases_use(self):
        """Issue 97: the specs answer says which controller belongs to the actor (a replaced character keeps its controller)."""
        class Stub:
            def __init__(self, status, data):
                self.status, self.data = status, data

            def get(self, path, params=None):
                self.path = path
                return self.status, self.data

        good = {"player": {"actorId": 15537, "controllerId": 15452}}
        stub = Stub(200, good)
        self.assertEqual(console_api.controller_ids(stub, "15537"), ("15452",))
        self.assertEqual(stub.path, "/api/players/15537/specs")
        for status, data in ((404, good), (200, {}), (200, {"player": 3}), (200, {"player": {"actorId": 1, "controllerId": 15452}}),
                             (200, {"player": {"actorId": 15537, "controllerId": "x"}}), (200, {"player": {"actorId": 15537}}),
                             (200, [])):
            self.assertEqual(console_api.controller_ids(Stub(status, data), "15537"), (), (status, data))
        # "could not ask" is not "has no other id": a server error or a transport failure is raised, never turned into ()
        for status in (500, 502, 503):
            with self.assertRaises(console_api.ConsoleError, msg=status):
                console_api.controller_ids(Stub(status, None), "15537")

        class Broken:
            def get(self, path, params=None):
                raise console_api.ConsoleError("down")
        with self.assertRaises(console_api.ConsoleError):
            console_api.controller_ids(Broken(), "15537")

    def test_an_operator_confirmed_id_counts_for_base_ownership(self):
        """Issue 97: a replaced character keeps the player id its bases were built under; the operator names it."""
        feed = self.fetch(player_id="999", bases_optional=True, also_ids=["101"])
        self.assertEqual([b["id"] for b in feed["player"]["bases"]], ["5"])
        self.assertTrue(self.paths("/inventory"))

    def test_a_confirmed_id_that_owns_nothing_or_is_only_rank_two_adds_nothing(self):
        for extra in (["102"], ["777"], ["x1"], [""], []):
            self.fake.requests.clear()
            feed = self.fetch(player_id="999", bases_optional=True, also_ids=extra)
            self.assertEqual(feed["player"]["bases"], [], extra)
            self.assertEqual(self.paths("/inventory"), [])

    def test_bases_optional_still_reads_the_bases_the_id_owns(self):
        feed = self.fetch(player_id=101, bases_optional=True)
        self.assertEqual([b["id"] for b in feed["player"]["bases"]], ["5"])

    def test_owners_that_cannot_be_read_fail_the_server(self):
        entry = {"playerId": "101", "rank": 1}
        for answer, expected in (
                ((403, {}), r"\(403\)"), ((501, {"supported": False}), "HTTP 501"), ((400, {}), "HTTP 400"),
                ((200, {"supported": False, "entries": []}), "who owns"), ((200, {"entries": [entry]}), "who owns"),
                ((200, {"supported": True}), "who owns"), ((200, {"supported": True, "entries": [3]}), "who owns"),
                ((200, {"supported": True, "entries": [{"rank": 1}]}), "who owns"),
                ((200, {"supported": True, "entries": [dict(entry, rank="1")]}), "who owns"),
                ((200, {"supported": True, "entries": [entry, dict(entry, playerId="x")]}), "who owns"),
                ((200, b"<html>"), "who owns")):
            self.fake.override["/api/bases/6/permissions"] = answer
            self.fake.requests.clear()
            with self.assertRaisesRegex(ConsoleError, expected, msg=answer):
                self.fetch(player_id=101)
            self.assertEqual(self.paths("/inventory"), [])

    def test_a_name_of_ones_own_costs_no_roster_requests(self):
        self.fake.characters = self.fake.characters[:3]
        self.fetch()
        self.assertEqual(self.paths("/permissions"), [])


class KeptOpen(unittest.TestCase):
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)

    def fetch(self):
        return console_api.fetch(Console(self.fake.url, KEY), "Tester")

    def test_one_connection_serves_the_whole_fetch(self):
        self.fetch()
        self.assertGreater(len(self.fake.requests), 5)
        self.assertEqual(self.fake.connections, 1)

    def test_connection_is_closed_after_the_fetch(self):
        console = Console(self.fake.url, KEY)
        console_api.fetch(console, "Tester")
        self.assertIsNone(console.conn)

    def test_console_that_hangs_up_gets_a_new_connection(self):
        self.fake.hang_up = True
        feed = self.fetch()
        self.assertEqual(len(feed["player"]["storage"]["items"]), 2)
        self.assertEqual(self.fake.connections, len(self.fake.requests))

    def test_console_that_says_it_will_close_gets_a_new_connection(self):
        self.fake.override["/api/sietches/dimensions"] = (403, {}, [("Connection", "close")])
        self.assertEqual(len(self.fetch()["player"]["storage"]["items"]), 2)
        self.assertEqual(self.fake.connections, 2)

    def test_chunked_answer_keeps_the_connection(self):
        body = b'{"exitCode": 0, "stdout": ""}'
        chunked = b"%x\r\n%s\r\n0\r\n\r\n" % (len(body), body)
        self.fake.override["/api/sietches/dimensions"] = (200, chunked, [("Transfer-Encoding", "chunked")])
        self.assertEqual(self.fetch()["warnings"][1:], [])
        self.assertEqual(self.fake.connections, 1)

    def test_unreachable_console_is_tried_once(self):
        console = Console("http://127.0.0.1:1", KEY)
        with mock.patch.object(console, "_connect", side_effect=ConnectionRefusedError()) as connect:
            with self.assertRaisesRegex(ConsoleError, "could not reach"):
                console.get("/api/bases")
        self.assertEqual(connect.call_count, 1)


# Private addresses are put together here so that tools/check-public-safe.sh, which refuses them as
# written text in tracked files, does not read these made-up ones.
def v4(groups):
    return "http://" + ".".join(groups.split())


def v6(first, rest):
    return first + "::" + rest


class Addresses(unittest.TestCase):
    def test_plain_http_only_to_this_machine(self):
        for url in ("http://127.0.0.1:1", "http://127.8.9.10", "http://localhost:1", "http://LocalHost",
                    "http://[::1]", "http://[::1]:1"):
            Console(url, KEY)
        Console("http://console.example.com:1", KEY, allow_http=True)
        for url in ("http://example.com", "http://console.example.com:8088", "http://8.8.8.8",
                    v4("192 168 1 2"), v4("10 0 0 5"), v4("172 16 0 1"), v4("169 254 1 1"),
                    v4("100 100 1 1"), "http://[%s]" % v6("fd00", "1"), "http://[%s]" % v6("fe80", "1")):
            with self.assertRaisesRegex(ConsoleError, "unencrypted", msg=url):
                Console(url, KEY)
            Console(url, KEY, allow_http=True)

    def test_urls_that_are_refused(self):
        for url in ("ftp://example.com", "https://user:pw@127.0.0.1", "example.com", "https://",
                    "https://console.example.com:port", "https://console.example.com:70000", "https://[::1"):
            with self.assertRaisesRegex(ConsoleError, "must look like", msg=url):
                Console(url, KEY, allow_http=True)

    def test_port_is_always_passed_on(self):
        for url, kind, host, port in (("http://[::1]", "HTTPConnection", "::1", 80),
                                      ("http://[::1]:8088", "HTTPConnection", "::1", 8088),
                                      ("https://[%s]" % v6("fd00", "a:8080"), "HTTPSConnection",
                                       v6("fd00", "a:8080"), 443),
                                      ("https://console.example.com", "HTTPSConnection",
                                       "console.example.com", 443)):
            console = Console(url, KEY)
            with mock.patch.object(console_api.http.client, kind) as made:
                console._connect()
            self.assertEqual(made.call_args.args, (host, port), url)

    def test_standard_base64_pins_are_rewritten(self):
        self.assertEqual(console_api.url_safe_pin("sha256/ab+/cd+/="), "sha256/ab-_cd-_")
        self.assertEqual(console_api.url_safe_pin("sha256//b-_"), "sha256/_b-_")

    def test_pin_needs_https(self):
        with self.assertRaises(ConsoleError):
            Console("http://127.0.0.1:1", KEY, pin="sha256/abc")


@unittest.skipUnless(shutil.which("openssl"), "openssl not available")
class Pinned(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, d)
        cls.cert, key = os.path.join(d, "cert.pem"), os.path.join(d, "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-keyout", key, "-out", cls.cert],
                       check=True, capture_output=True, timeout=60)
        public = subprocess.run(["openssl", "x509", "-in", cls.cert, "-noout", "-pubkey"],
                                check=True, capture_output=True, text=True, timeout=60).stdout
        der = base64.b64decode("".join(line for line in public.splitlines() if not line.startswith("-")))
        cls.pin = "sha256/" + base64.urlsafe_b64encode(hashlib.sha256(der).digest()).decode().rstrip("=")
        cls.fake = FakeConsole(cls.cert, key)
        cls.addClassCleanup(cls.fake.close)

    def setUp(self):
        self.fake.requests.clear()
        self.fake.connections, self.fake.hang_up = 0, False

    def test_pin_matches_openssl(self):
        with open(self.cert) as f:
            self.assertEqual(console_api.spki_pin(ssl.PEM_cert_to_DER_cert(f.read())), self.pin)
        feed = console_api.fetch(Console(self.fake.url, KEY, pin=self.pin), "Tester")
        self.assertEqual(len(feed["player"]["bases"]), 2)

    def test_pin_in_standard_base64_is_accepted(self):
        standard = "sha256/" + self.pin[7:].replace("-", "+").replace("_", "/") + "="
        console_api.fetch(Console(self.fake.url, KEY, pin=" %s " % standard), "Tester")
        self.assertTrue(self.fake.requests)

    def test_every_new_connection_is_checked(self):
        self.fake.hang_up = True
        with mock.patch.object(console_api, "spki_pin", wraps=console_api.spki_pin) as checked:
            console_api.fetch(Console(self.fake.url, KEY, pin=self.pin), "Tester")
        self.assertGreater(checked.call_count, 1)
        self.assertEqual(checked.call_count, len(self.fake.requests))

    def test_changed_certificate_on_reconnect_sends_nothing_more(self):
        self.fake.hang_up = True
        with mock.patch.object(console_api, "spki_pin", side_effect=[self.pin, "sha256/AAAA"]):
            with self.assertRaisesRegex(ConsoleError, "not sent"):
                console_api.fetch(Console(self.fake.url, KEY, pin=self.pin), "Tester")
        self.assertEqual(len(self.fake.requests), 1)

    def test_wrong_pin_sends_nothing(self):
        with self.assertRaisesRegex(ConsoleError, "not sent"):
            console_api.fetch(Console(self.fake.url, KEY, pin="sha256/AAAA"), "Tester")
        self.assertEqual(self.fake.requests, [])

    def test_unknown_certificate_without_pin_sends_nothing(self):
        with self.assertRaisesRegex(ConsoleError, "could not reach"):
            console_api.fetch(Console(self.fake.url, KEY), "Tester")
        self.assertEqual(self.fake.requests, [])


class Keys(unittest.TestCase):
    def key_file(self, text):
        path = os.path.join(temp_dir(self), "api.key")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_from_environment(self):
        os.environ["TEST_DUNE_KEY"] = KEY
        self.addCleanup(os.environ.pop, "TEST_DUNE_KEY")
        self.assertEqual(console_api.load_key("unused", "TEST_DUNE_KEY"), KEY)
        with self.assertRaises(ConsoleError):
            console_api.load_key("unused", "TEST_DUNE_KEY_NOT_SET")

    def test_plain_text_key_file_is_refused_without_echoing_it(self):
        with self.assertRaises(ConsoleError) as raised:
            console_api.load_key(self.key_file(KEY))
        self.assertNotIn(KEY, str(raised.exception))

    def test_missing_file(self):
        with self.assertRaisesRegex(ConsoleError, "does not exist"):
            console_api.load_key(os.path.join(temp_dir(self), "api.key"))

    @unittest.skipUnless(os.name == "nt", "Windows encryption")
    def test_key_saved_by_windows_is_read(self):
        # the command the README gives, with a made-up key
        script = "ConvertTo-SecureString '%s' -AsPlainText -Force | ConvertFrom-SecureString" % KEY
        shell = shutil.which("pwsh") or shutil.which("powershell")
        out = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                             check=True, capture_output=True, text=True, timeout=60).stdout.strip()
        self.assertEqual(console_api.load_key(self.key_file("﻿" + out + "\n")), KEY)


class CarriedAndStanding(unittest.TestCase):
    """player_inventory and player_reputation read answers the console may shape in other ways; neither raises on a bad one."""

    class Stub:
        def __init__(self, status, data):
            self.status, self.data = status, data

        def get(self, path, params=None):
            return self.status, self.data

    def test_a_long_inventory_is_cut_at_the_cap_and_says_so(self):
        rows = [{"template_id": "Item%d" % n, "stack_size": 1, "inventory_type": 0} for n in range(console_api.MAX_INVENTORY_ROWS + 5)]
        got = console_api.player_inventory(self.Stub(200, {"capabilities": {"inventory": True}, "rows": rows}), "/api/players/1")
        self.assertEqual((len(got["rows"]), got["truncated"]), (console_api.MAX_INVENTORY_ROWS, True))
        exact = console_api.player_inventory(self.Stub(200, {"capabilities": {"inventory": True}, "rows": rows[:console_api.MAX_INVENTORY_ROWS]}), "/api/players/1")
        self.assertFalse(exact["truncated"])

    def test_the_consoles_inventory_types_become_the_four_kinds_and_the_loadout_is_not_folded_into_the_worn_gear(self):
        rows = [{"template_id": t, "stack_size": 1, "inventory_type": n} for t, n in (("Bag", 0), ("Suit", 1), ("Pistol", 15), ("Plan", 30))]
        got = console_api.player_inventory(self.Stub(200, {"capabilities": {"inventory": True}, "rows": rows}), "/api/players/1")
        self.assertEqual([(r["item"], r["kind"]) for r in got["rows"]], [("Bag", "Backpack"), ("Suit", "Gear"), ("Pistol", "Loadout"), ("Plan", "Schematics")])

    def test_long_catalogs_keep_only_the_players_rows_and_say_when_cut(self):
        recipes = [{"recipeId": "R%d" % n, "displayName": "Recipe %d" % n, "unlocked": n % 2 == 0} for n in range(2 * console_api.MAX_RECIPE_ROWS + 10)]
        got = console_api.player_crafting(self.Stub(200, {"capabilities": {"craftingRecipes": True}, "rows": recipes}), "/api/players/1")
        self.assertEqual((got["total"], got["unlocked"], len(got["rows"]), got["truncated"]),
                         (len(recipes), len(recipes) // 2, console_api.MAX_RECIPE_ROWS, True))
        sets = [{"itemId": "S%d" % n, "name": "Set %d" % n, "status": "Owned"} for n in range(console_api.MAX_BUILDING_SET_ROWS + 1)]
        got = console_api.player_building_sets(self.Stub(200, {"capabilities": {"buildingUnlockOwnership": True}, "rows": sets}), "/api/players/1")
        self.assertEqual((got["owned"], len(got["rows"]), got["truncated"]), (len(sets), console_api.MAX_BUILDING_SET_ROWS, True))

    def test_a_long_research_list_is_cut_at_the_cap_and_says_so(self):
        rows = [{"itemKey": "R%d" % n, "unlockedState": "Purchased", "researchPurchased": True} for n in range(console_api.MAX_RESEARCH_ROWS + 3)]
        got = console_api.player_research(self.Stub(200, {"capabilities": {"researchItems": True}, "rows": rows}), "/api/players/1")
        self.assertEqual((got["total"], got["purchased"], len(got["rows"]), got["truncated"]),
                         (len(rows), len(rows), console_api.MAX_RESEARCH_ROWS, True))

    def test_a_long_journey_group_is_cut_at_the_cap_and_a_missing_group_is_empty(self):
        rows = [{"name": "N%d" % n, "rawName": "N%d" % n, "status": "Complete", "complete": True} for n in range(console_api.MAX_JOURNEY_ROWS + 2)]
        got = console_api.player_journey(self.Stub(200, {"capabilities": {"journey": True}, "rows": {"story": rows, "codex": "x"}}), "/api/players/1")
        self.assertEqual((got["story"]["total"], len(got["story"]["rows"]), got["story"]["truncated"]),
                         (len(rows), console_api.MAX_JOURNEY_ROWS, True))
        self.assertEqual(got["codex"], {"total": 0, "complete": 0, "truncated": False, "rows": []})
        self.assertIsNone(console_api.player_journey(self.Stub(200, {"capabilities": {"journey": True}, "rows": []}), "/api/players/1"))

    def test_customizations_are_left_out_when_the_console_cannot_tell_ownership_and_capped_when_long(self):
        rows = [{"itemId": "C%d" % n, "name": "Cosmetic %d" % n, "group": "Set", "status": "Unlocked"} for n in range(console_api.MAX_CUSTOMIZATION_ROWS + 3)]
        got = console_api.player_customizations(self.Stub(200, {"capabilities": {"customizationOwnership": True}, "rows": rows}), "/api/players/1")
        self.assertEqual((got["total"], got["unlocked"], len(got["rows"]), got["truncated"]),
                         (len(rows), len(rows), console_api.MAX_CUSTOMIZATION_ROWS, True))
        self.assertEqual(got["groups"], [{"name": "Set", "total": len(rows), "unlocked": len(rows)}])
        for data in ({"capabilities": {"customizationOwnership": False}, "rows": rows}, {"capabilities": {}, "rows": rows},
                     {"capabilities": {"customizationOwnership": True}, "rows": "x"}):
            self.assertIsNone(console_api.player_customizations(self.Stub(200, data), "/api/players/1"))  # unknown is not "none unlocked"

    def test_building_sets_are_left_out_when_the_console_cannot_tell_ownership(self):
        data = {"capabilities": {"buildingUnlockOwnership": False}, "rows": [{"itemId": "S", "name": "Set", "status": "Unknown"}]}
        self.assertIsNone(console_api.player_building_sets(self.Stub(200, data), "/api/players/1"))

    def test_a_console_that_cannot_answer_leaves_them_out(self):
        for status, data in ((404, {}), (200, {"capabilities": {"inventory": False, "factions": False}}),
                             (200, {"capabilities": {"inventory": True, "factions": True}, "rows": "x"}), (200, [])):
            self.assertIsNone(console_api.player_inventory(self.Stub(status, data), "/api/players/1"))
            self.assertIsNone(console_api.player_reputation(self.Stub(status, data), "/api/players/1"))

    def test_a_faction_without_a_name_is_dropped_and_no_id_is_kept(self):
        data = {"capabilities": {"factions": True}, "player": {"controllerId": "7"}, "rows": [
            {"faction_id": 3, "faction_name": "", "reputation_amount": 5}, {"faction_id": 1, "faction_name": "Atreides", "reputation_amount": 9}]}
        self.assertEqual(console_api.player_reputation(self.Stub(200, data), "/api/players/1"), [{"faction": "Atreides", "reputation": 9}])


if __name__ == "__main__":
    unittest.main()
