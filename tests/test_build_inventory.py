import json, os, subprocess, sys, tempfile, unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "build_inventory.py")

CATALOG = {"source": "test", "columns": ["id", "name", "group", "volume", "maxStack", "sold"],
           "items": [["MelangeSpice", "Spice Melange", "Resources", 0.2, 500, False],
                     ["Oil", "Fuel Cell", "Fuel", 0.2, 500, False]]}


def feed(rows, containers, bases, truncated=False):
    return {"observedAt": "t", "player": {"storage": {"items": rows, "containers": containers,
            "truncated": truncated}, "bases": bases}}


class BuildInventory(unittest.TestCase):
    def run_script(self, f, bases=None, default_bases=None):
        d = tempfile.mkdtemp()
        if default_bases is not None:
            os.mkdir(os.path.join(d, "data"))
            with open(os.path.join(d, "data", "container_bases.json"), "w") as out:
                json.dump(default_bases, out)
        paths = {}
        for n, o in (("feed", f), ("cat", CATALOG)):
            paths[n] = os.path.join(d, n + ".json")
            json.dump(o, open(paths[n], "w"))
        cmd = [sys.executable, "-I", SCRIPT, paths["feed"], paths["cat"], "--out", d]
        if bases is not None:
            b = os.path.join(d, "b.json"); json.dump(bases, open(b, "w")); cmd += ["--bases", b]
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=d)  # never the user's own data/
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.load(open(os.path.join(d, "storage_holdings.json"))), p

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
        d = tempfile.mkdtemp()
        f = feed([{"templateId": "Oil", "containerId": 7, "quantity": 1, "qualityLevel": 0}],
                 [{"id": 7, "map": "M", "name": "C"}], [])
        paths = []
        for name, obj in (("feed", f), ("cat", CATALOG), ("bases", {"containers": {"7": "Example Base A"}})):
            paths.append(os.path.join(d, name + ".json"))
            with open(paths[-1], "w", encoding="utf-8-sig") as out:
                json.dump(obj, out)
        p = subprocess.run([sys.executable, "-I", SCRIPT, paths[0], paths[1], "--bases", paths[2], "--out", d],
                           capture_output=True, text=True, cwd=d)
        self.assertEqual(p.returncode, 0, p.stderr)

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


if __name__ == "__main__":
    unittest.main()
