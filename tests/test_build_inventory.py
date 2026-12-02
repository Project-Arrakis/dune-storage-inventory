import copy, json, os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "build_inventory.py")
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import build_inventory, console_api  # noqa: E402
from fake_console import KEY, FakeConsole  # noqa: E402

CATALOG = {"source": "test", "columns": ["id", "name", "group", "volume", "maxStack", "sold"],
           "items": [["MelangeSpice", "Spice Melange", "Resources", 0.2, 500, False],
                     ["Oil", "Fuel Cell", "Fuel", 0.2, 500, False]]}


def feed(rows, containers, bases, truncated=False):
    return {"observedAt": "t", "player": {"storage": {"items": rows, "containers": containers,
            "truncated": truncated}, "bases": bases}}


def write_json(path, value, encoding="utf-8"):
    with open(path, "w", encoding=encoding) as out:
        json.dump(value, out)
    return path


class TempFolders(unittest.TestCase):
    def temp_dir(self):
        """A folder that is removed when the test ends."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        return d


class BuildInventory(TempFolders):
    def run_script(self, f, bases=None, default_bases=None):
        d = self.temp_dir()
        if default_bases is not None:
            os.mkdir(os.path.join(d, "data"))
            write_json(os.path.join(d, "data", "container_bases.json"), default_bases)
        paths = {n: write_json(os.path.join(d, n + ".json"), o) for n, o in (("feed", f), ("cat", CATALOG))}
        cmd = [sys.executable, "-I", "-B", SCRIPT, paths["feed"], paths["cat"], "--out", d]
        if bases is not None:
            cmd += ["--bases", write_json(os.path.join(d, "b.json"), bases)]
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=d, timeout=60)  # never the user's own data/
        self.assertEqual(p.returncode, 0, p.stderr)
        return build_inventory.load(os.path.join(d, "storage_holdings.json")), p

    def test_a_feed_with_a_wrong_value_is_refused_by_the_command(self):
        d = self.temp_dir()
        bad = feed([{"templateId": "Oil", "containerId": 1, "quantity": -5}], [{"id": 1}], [])
        paths = [write_json(os.path.join(d, n + ".json"), o) for n, o in (("feed", bad), ("cat", CATALOG))]
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT] + paths + ["--out", d],
                           capture_output=True, text=True, cwd=d, timeout=60)
        self.assertEqual(p.returncode, 1)
        self.assertIn("the feed is not usable", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotIn("storage_holdings.json", os.listdir(d))

    def test_stacks_use_catalog_max_stack_not_portal_rows(self):
        f = feed([{"templateId": "MelangeSpice", "containerId": 1, "quantity": 250000, "qualityLevel": 0}],
                 [{"id": 1, "map": "HaggaBasin", "name": "Chest"}], [])
        j, _ = self.run_script(f)
        self.assertEqual(j["holdings"][0]["stacks"], 500)
        self.assertEqual(j["totalVolume"], 50000.0)

    def test_new_map_and_base_need_no_code_change(self):
        f = feed([{"templateId": "Oil", "containerId": 7, "quantity": 5, "qualityLevel": 0}],
                 [{"id": 7, "map": "NewMap", "name": "Chest"}],
                 [{"id": 9, "name": "Example Base A", "map": "NewMap"}])
        j, _ = self.run_script(f, bases={"containers": {"7": "Example Base A"}})
        self.assertEqual(j["containers"][0]["base"], "Example Base A")
        self.assertEqual(j["containers"][0]["map"], "NewMap")

    def test_ambiguous_base_name_stays_unassigned_without_override(self):
        bases = [{"id": 1, "name": "Dup", "map": "M"}, {"id": 2, "name": "Dup", "map": "M"}]
        f = feed([{"templateId": "Oil", "containerId": 7, "quantity": 1, "qualityLevel": 0}],
                 [{"id": 7, "map": "M", "name": "Dup"}], bases)
        j, _ = self.run_script(f)
        self.assertEqual(j["containers"][0]["base"], "unassigned")
        j, _ = self.run_script(f, bases={"names": {"Dup": "Dup"}})
        self.assertEqual(j["containers"][0]["base"], "Dup")

    def test_truncated_feed_and_unknown_item_warn(self):
        f = feed([{"templateId": "Mystery", "containerId": 1, "quantity": 3, "qualityLevel": 0}],
                 [{"id": 1, "map": "M", "name": "C"}], [], truncated=True)
        j, p = self.run_script(f)
        self.assertEqual(len(j["warnings"]), 2)
        self.assertIn("TRUNCATED", p.stderr)

    def test_grades_kept_separate_and_ids_case_insensitive(self):
        f = feed([{"templateId": "oil", "containerId": 1, "quantity": 2, "qualityLevel": 5},
                  {"templateId": "Oil", "containerId": 1, "quantity": 3, "qualityLevel": 0}],
                 [{"id": 1, "map": "M", "name": "C"}], [])
        j, _ = self.run_script(f)
        h = j["holdings"][0]
        self.assertEqual(h["quantity"], 5)
        self.assertEqual(sorted(l.get("grade", "") for l in h["locations"]), ["", "Grade 5"])

    def test_stacks_counted_per_container_and_grade(self):
        rows = [{"templateId": "Oil", "containerId": i, "quantity": 1, "qualityLevel": 0} for i in (1, 2, 3)]
        rows.append({"templateId": "Oil", "containerId": 1, "quantity": 501, "qualityLevel": 5})
        f = feed(rows, [{"id": i, "map": "M", "name": "C"} for i in (1, 2, 3)], [])
        j, _ = self.run_script(f)
        self.assertEqual(j["holdings"][0]["stacks"], 5)  # 1 + 1 + 1 + ceil(501 / 500)
        self.assertEqual(j["totalStacks"], 5)

    def test_unlisted_container_is_rolled_up_and_reported(self):
        f = feed([{"templateId": "Oil", "containerId": 99, "containerName": "Chest", "map": "M",
                   "quantity": 7, "qualityLevel": 0}],
                 [{"id": 1, "map": "M", "name": "C"}], [])
        j, _ = self.run_script(f)
        self.assertEqual(sum(b["quantity"] for b in j["byBase"]), j["totalQuantity"])
        found = [c for c in j["containers"] if c["containerId"] == 99]
        self.assertEqual((found[0]["container"], found[0]["map"], found[0]["baseSource"]),
                         ("Chest", "M", "missing-container"))
        self.assertEqual(len(j["warnings"]), 1)
        self.assertIn("99", j["warnings"][0])
        j, _ = self.run_script(f, bases={"containers": {"99": "Example Base A"}})
        self.assertEqual(j["holdings"][0]["locations"][0]["base"], "Example Base A")

    def test_unknown_item_has_no_volume_or_stacks(self):
        f = feed([{"templateId": "Mystery", "containerId": 1, "quantity": 250000, "qualityLevel": 0},
                  {"templateId": "Oil", "containerId": 1, "quantity": 500, "qualityLevel": 0}],
                 [{"id": 1, "map": "M", "name": "C"}], [])
        j, _ = self.run_script(f)
        h = {x["id"]: x for x in j["holdings"]}["Mystery"]
        self.assertIsNone(h["stacks"])
        self.assertIsNone(h["totalVolume"])
        self.assertEqual((j["totalQuantity"], j["totalStacks"], j["totalVolume"]), (250500, 1, 100.0))
        self.assertIn("left out of the stack and volume totals", j["warnings"][0])

    def test_input_files_with_byte_order_mark_load(self):
        d = self.temp_dir()
        f = feed([{"templateId": "Oil", "containerId": 7, "quantity": 1, "qualityLevel": 0}],
                 [{"id": 7, "map": "M", "name": "C"}], [])
        paths = [write_json(os.path.join(d, name + ".json"), obj, "utf-8-sig") for name, obj in
                 (("feed", f), ("cat", CATALOG), ("bases", {"containers": {"7": "Example Base A"}}))]
        p = subprocess.run(
            [sys.executable, "-I", "-B", SCRIPT, paths[0], paths[1], "--bases", paths[2], "--out", d],
            capture_output=True, text=True, cwd=d, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)

    def run_badly(self, d, catalog):
        write_json(os.path.join(d, "feed.json"), self.one_container_feed())
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "feed.json", catalog, "--out", "out"],
                           capture_output=True, text=True, cwd=d, timeout=60)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return p.stderr

    def test_a_missing_or_bad_catalog_is_a_plain_message(self):
        d = self.temp_dir()
        self.assertIn("does not exist", self.run_badly(d, "items.json"))
        write_json(os.path.join(d, "items.json"), {"items": []})
        self.assertIn("not an item catalog", self.run_badly(d, "items.json"))
        self.assertFalse(os.path.exists(os.path.join(d, "out")))

    def test_a_table_that_cannot_be_written_is_a_plain_message(self):
        d = self.temp_dir()
        write_json(os.path.join(d, "cat.json"), CATALOG)
        os.makedirs(os.path.join(d, "out", "storage_inventory.csv"))  # nothing can be written over a folder
        self.assertIn("not updated: storage_inventory.csv", self.run_badly(d, "cat.json"))
        self.assertEqual(sorted(os.listdir(os.path.join(d, "out"))),
                         ["storage_holdings.json", "storage_inventory.csv"])

    def ownership_feed(self):
        bases = [{"id": 1, "name": "Mine", "map": "M", "ownership": "Owned"},
                 {"id": 2, "name": "Friend", "map": "M", "ownership": "Shared"},
                 {"id": 3, "name": "Spare", "map": "M", "ownership": "Owned"},
                 {"id": 4, "name": "Visited", "map": "M", "ownership": "Shared"}]
        containers = [{"id": 1, "map": "M", "name": "Mine"}, {"id": 2, "map": "M", "name": "Friend"},
                      {"id": 3, "map": "M", "name": "Chest"}]
        rows = [{"templateId": "Oil", "containerId": i, "quantity": q, "qualityLevel": 0}
                for i, q in ((1, 5), (2, 3), (3, 2))]
        return feed(rows, containers, bases)

    def base_table(self, result):
        return {b["base"]: b["quantity"] for b in result["byBase"]}

    def test_base_table_lists_empty_bases_only_when_owned(self):
        j, _ = self.run_script(self.ownership_feed())
        self.assertEqual(self.base_table(j), {"Mine": 5, "Friend": 3, "Spare": 0, "unassigned": 2})

    def test_focus_bases_limit_the_base_table_but_not_item_totals(self):
        j, _ = self.run_script(self.ownership_feed(), bases={"focusBases": ["Friend", "Visited"]})
        self.assertEqual(self.base_table(j), {"Friend": 3, "Visited": 0, "unassigned": 2})
        self.assertEqual(j["totalQuantity"], 10)
        self.assertEqual(len(j["containers"]), 3)

    def one_container_feed(self):
        return feed([{"templateId": "Oil", "containerId": 7, "quantity": 1, "qualityLevel": 0}],
                    [{"id": 7, "map": "M", "name": "C"}], [])

    def test_default_mapping_file_is_loaded_when_present(self):
        j, p = self.run_script(self.one_container_feed(),
                               default_bases={"containers": {"7": "Example Base A"}})
        self.assertEqual(j["containers"][0]["base"], "Example Base A")
        self.assertIn("container_bases.json", p.stdout)

    def test_bases_option_replaces_the_default_mapping_file(self):
        j, p = self.run_script(self.one_container_feed(), bases={},
                               default_bases={"containers": {"7": "Example Base A"}})
        self.assertEqual(j["containers"][0]["base"], "unassigned")
        self.assertNotIn("container_bases.json", p.stdout)

    def test_runs_without_a_mapping_file(self):
        j, p = self.run_script(self.one_container_feed())
        self.assertEqual(j["containers"][0]["base"], "unassigned")
        self.assertIn("mapping: none", p.stdout)


def portal_shape():
    """A feed as the Player Portal sends it: text ids, and much that this tool never reads."""
    return {"observedAt": "2026-11-27T09:00:00.000Z", "player": {
        "overview": {"characterName": "Tester", "online": False, "homeSietch": None},
        "wallet": {"solaris": 1}, "vehicles": [], "guild": None,
        "bases": [{"id": "5", "name": "Example Base A", "type": "Totem", "ownership": "Owned", "pieceCount": 3,
                   "generatorUptimeMultiplier": 1.5, "waterContainers": [], "map": "", "partitionId": 0,
                   "x": 1.25, "y": -2, "z": 0}],
        "storage": {"truncated": False,
                    "containers": [{"id": "987601", "name": "Storage", "map": "M", "itemTypes": 1,
                                    "totalQuantity": 4}],
                    "items": [{"containerId": "987601", "containerName": "Storage", "map": "M", "templateId": "Oil",
                               "qualityLevel": 0, "stackCount": 1, "quantity": 4}]}}}


class SameBoxAndGrade(unittest.TestCase):
    def test_ids_as_numbers_or_text_are_one_box(self):
        made = build_inventory.build(feed(
            [{"containerId": "1", "templateId": "Oil", "quantity": 5, "qualityLevel": None},
             {"containerId": 1, "templateId": "Oil", "quantity": 5, "qualityLevel": 0}],
            [{"id": 1, "name": "Chest", "map": "M", "baseId": "5"}], [{"id": "5", "name": "Home"}]), CATALOG)
        oil = made["holdings"][0]
        self.assertEqual((oil["stacks"], len(oil["locations"]), made["totalQuantity"]), (1, 1, 10))
        self.assertEqual([(c["base"], c["totalQuantity"]) for c in made["containers"]], [("Home", 10)])
        self.assertEqual(made["warnings"], [])

    def test_a_known_item_without_a_group(self):
        catalog = dict(CATALOG, items=[["Oil", "Fuel Cell", None, 0.2, 500, False]])
        made = build_inventory.build(feed([{"containerId": "1", "templateId": "Oil", "quantity": 1}],
                                          [{"id": "1"}], []), catalog)
        self.assertEqual(made["holdings"][0]["group"], "Other")


class CheckFeed(unittest.TestCase):
    def test_the_portal_shape_passes(self):
        self.assertIsNone(build_inventory.check_feed(portal_shape()))

    def test_what_the_console_fetch_returns_passes(self):
        fake = FakeConsole()
        self.addCleanup(fake.close)
        for grades in (True, False):
            fetched = console_api.fetch(console_api.Console(fake.url, KEY), "Tester", grades=grades)
            self.assertIsNone(build_inventory.check_feed(json.loads(json.dumps(fetched))))

    def test_left_out_and_null_optional_fields_pass(self):
        bare = {"storage": {"items": [{"containerId": 1, "templateId": "Oil", "quantity": 0}],
                            "containers": [{"id": 1, "name": None, "map": None}]}}
        for good in (bare, {"player": dict(bare, bases=[{}], skippedBases=None), "warnings": None,
                            "observedAt": None}):
            self.assertIsNone(build_inventory.check_feed(good))
            build_inventory.build(good, CATALOG)

    def test_wrong_shapes_and_types_are_named(self):
        def at(*path):
            return lambda f, value: _put(f, path, value)

        def _put(f, path, value):
            for key in path[:-1]:
                f = f[key]
            f[path[-1]] = value

        item = ("player", "storage", "items", 0)
        box = ("player", "storage", "containers", 0)
        cases = [(("player",), [1, None, "x"]), (("player", "storage"), [None, []]),
                 (("player", "storage", "items"), [None, {}]), (item, [None, [], "row"]),
                 (("player", "storage", "containers"), [None, {}]), (box, [7]),
                 (("player", "storage", "truncated"), ["false"]),
                 (item + ("containerId",), [None, 1.5, True, {}]), (item + ("templateId",), [None, 3, "\ud800"]),
                 (item + ("quantity",), [None, "4", 1.5, True, -1, 10 ** 400]),
                 (item + ("qualityLevel",), ["3", [1]]), (item + ("containerName",), [{}]),
                 (item + ("map",), [[]]), (box + ("id",), [None, []]), (box + ("name",), [{"x": 1}, 4]),
                 (box + ("baseId",), [{}]), (("player", "bases"), [None, {}, "x"]),
                 (("player", "bases", 0), [None]), (("player", "bases", 0, "name"), [{"x": 1}, 5]),
                 (("player", "bases", 0, "id"), [[]]), (("player", "bases", 0, "partitionId"), [{}]),
                 (("player", "bases", 0, "sietch"), [1]), (("player", "skippedBases"), [{}, [1]]),
                 (("warnings",), ["x", [1]]), (("observedAt",), [5]), (("grades",), ["no"])]
        for path, values in cases:
            for value in values:
                bad = copy.deepcopy(portal_shape())
                at(*path)(bad, value)
                with self.assertRaisesRegex(ValueError, "^the feed is not usable: .+ must be ",
                                            msg=(path, value)):
                    build_inventory.check_feed(bad)
        for bad in (None, [], "feed", 3, {}):
            with self.assertRaises(ValueError, msg=bad):
                build_inventory.check_feed(bad)


def scoped_feed(**storage):
    """A feed as a portal that scopes storage to active owned bases sends it (invented names and ids)."""
    boxes = [{"id": "11", "name": "Pantry", "typeName": "Medium Storage Container", "map": "M", "partitionId": 7,
              "baseId": "5", "baseName": "Camp", "ownerId": "1", "ownerName": "Tester", "itemTypes": 1,
              "totalQuantity": 4},
             {"id": "12", "name": "Camp", "typeName": "Generator", "map": "M", "partitionId": 7,
              "baseId": "6", "baseName": "Camp", "ownerId": "1", "ownerName": "Tester", "itemTypes": 1,
              "totalQuantity": 2}]
    rows = [{"containerId": "11", "containerName": "Pantry", "map": "M", "templateId": "oil", "displayName": "Oil",
             "qualityLevel": 0, "stackCount": 1, "quantity": 4},
            {"containerId": "12", "containerName": "Camp", "map": "M", "templateId": "oil", "displayName": "Oil",
             "qualityLevel": 0, "stackCount": 1, "quantity": 2}]
    bases = [{"id": "5", "name": "Camp", "ownership": "Owned", "partitionId": 7, "map": "M"},
             {"id": "6", "name": "Camp", "ownership": "Owned", "partitionId": 7, "map": "M"},
             {"id": "9", "name": "Gone", "ownership": "Owned", "partitionId": 0, "map": "M"}]
    return {"observedAt": "t", "player": {"storage": dict({"items": rows, "containers": boxes,
                                                           "truncated": False}, **storage), "bases": bases}}


class ScopedPortalStorage(unittest.TestCase):
    def test_the_new_fields_pass_the_check_and_name_each_box_base(self):
        f = scoped_feed()
        self.assertIsNone(build_inventory.check_feed(f))
        made = build_inventory.build(f, CATALOG)
        self.assertEqual({c["containerId"]: (c["base"], c["baseId"], c["baseSource"]) for c in made["containers"]},
                         {"11": ("Camp", "5", "feed"), "12": ("Camp", "6", "feed")})  # same name, told apart by id
        self.assertEqual((made["flags"]["staleBases"], made["warnings"]), (0, []))  # a base in no Sietch, no box in it
        self.assertEqual(made["holdings"][0]["id"], "oil")  # ids arrive lower case; the catalog match ignores case
        self.assertEqual(made["holdings"][0]["name"], "Fuel Cell")

    def test_a_box_in_a_base_with_no_sietch_still_warns(self):
        f = scoped_feed()
        f["player"]["storage"]["containers"][1]["baseId"] = "9"
        made = build_inventory.build(f, CATALOG)
        self.assertEqual(made["flags"]["staleBases"], 1)
        self.assertIn("no Sietch", made["warnings"][0])

    def test_a_box_without_a_base_link_still_warns(self):
        f = scoped_feed()
        for key in ("baseId", "baseName"):
            del f["player"]["storage"]["containers"][1][key]
        made = build_inventory.build(f, CATALOG)
        self.assertEqual(made["flags"]["staleBases"], 1)

    def test_the_base_name_stands_in_for_a_base_the_list_lacks(self):
        f = scoped_feed()
        f["player"]["bases"] = []
        made = build_inventory.build(f, CATALOG)
        self.assertEqual({c["base"] for c in made["containers"]}, {"Camp"})

    def test_a_cut_off_feed_says_how_much_was_left_out(self):
        f = scoped_feed(truncated=True, totalItemRows=40, totalContainers=9, omittedItemRows=38, omittedContainers=7)
        self.assertIsNone(build_inventory.check_feed(f))
        made = build_inventory.build(f, CATALOG)
        self.assertIn("TRUNCATED", made["warnings"][0])
        self.assertIn("38 more item rows and 7 more containers", made["warnings"][0])
        self.assertEqual((made["flags"]["omittedItemRows"], made["flags"]["omittedContainers"]), (38, 7))
        older = build_inventory.build(scoped_feed(truncated=True), CATALOG)  # no counts: the old wording
        self.assertNotIn("left out:", older["warnings"][0])
        self.assertEqual(older["flags"]["omittedItemRows"], None)

    def test_wrong_types_in_the_new_fields_are_named(self):
        for key, value in (("omittedItemRows", -1), ("omittedContainers", "9"), ("omittedContainers", 1.5)):
            bad = scoped_feed()
            bad["player"]["storage"][key] = value
            with self.assertRaisesRegex(ValueError, "^the feed is not usable: .*%s must be " % key):
                build_inventory.check_feed(bad)

    def test_fields_the_tool_never_reads_are_not_checked(self):
        f = scoped_feed(totalContainers="9")
        f["player"]["storage"]["containers"][0].update(typeName=5, ownerId={}, partitionId=[], ownerName=1)
        f["player"]["storage"]["items"][0]["displayName"] = 3
        self.assertIsNone(build_inventory.check_feed(f))

    def test_a_box_that_only_its_rows_name_still_raises_the_stale_base_warning(self):
        gone = [{"id": "9", "name": "Gone", "ownership": "Owned", "partitionId": 0, "map": "M"}]
        row = {"containerId": "99", "containerName": "Gone", "map": "M", "templateId": "Oil", "quantity": 3}
        for f in (feed([row], [], gone), feed([row], scoped_feed()["player"]["storage"]["containers"], gone)):
            f["player"]["storage"]["items"] += scoped_feed()["player"]["storage"]["items"] if f["player"]["storage"]["containers"] else []
            made = build_inventory.build(f, CATALOG)
            self.assertEqual(made["flags"]["staleBases"], 1)
            self.assertTrue(any("no Sietch" in w for w in made["warnings"]))

    def test_a_base_id_the_list_lacks_never_borrows_a_same_named_base(self):
        f = scoped_feed()
        f["player"]["bases"] = [{"id": "9", "name": "Camp", "ownership": "Shared", "partitionId": 0, "sietch": "S-old", "map": "M"}]
        made = build_inventory.build(f, CATALOG)
        for c in made["containers"]:
            self.assertEqual((c["base"], c["baseId"], c["sietch"]), ("Camp", None, ""))

    def test_a_name_only_link_to_a_name_a_base_in_no_sietch_shares_still_warns(self):
        f = scoped_feed()
        for c in f["player"]["storage"]["containers"]:
            del c["baseId"]
        f["player"]["bases"] = [{"id": "9", "name": "Camp", "ownership": "Owned", "partitionId": 0, "map": "M"},
                                {"id": "5", "name": "Camp", "ownership": "Owned", "partitionId": 7, "map": "M"}]
        made = build_inventory.build(f, CATALOG)
        self.assertEqual(made["flags"]["staleBases"], 1)

    def test_the_warning_says_boxes_are_linked_when_they_are(self):
        f = scoped_feed()
        f["player"]["storage"]["containers"][1]["baseId"] = "9"
        warning = build_inventory.build(f, CATALOG)["warnings"][0]
        self.assertIn("boxes are linked to them", warning)
        self.assertNotIn("does not say which boxes", warning)

    def test_omitted_counts_with_no_truncated_flag_still_warn(self):
        made = build_inventory.build(scoped_feed(omittedItemRows=5, omittedContainers=0), CATALOG)
        self.assertIn("not truncated, yet it names 5 item rows and 0 containers", made["warnings"][0])
        self.assertEqual(build_inventory.build(scoped_feed(omittedItemRows=0, omittedContainers=0), CATALOG)["warnings"], [])


if __name__ == "__main__":
    unittest.main()
