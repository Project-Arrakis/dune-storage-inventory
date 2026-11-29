import json, os, subprocess, sys, tempfile, unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "build_inventory.py")

CATALOG = {"source": "test", "columns": ["id", "name", "group", "volume", "maxStack", "sold"],
           "items": [["MelangeSpice", "Spice Melange", "Resources", 0.2, 500, False],
                     ["Oil", "Fuel Cell", "Fuel", 0.2, 500, False]]}


def feed(rows, containers, bases, truncated=False):
    return {"observedAt": "t", "player": {"storage": {"items": rows, "containers": containers,
            "truncated": truncated}, "bases": bases}}


class BuildInventory(unittest.TestCase):
    def run_script(self, f, extra=None, bases=None):
        d = tempfile.mkdtemp()
        paths = {}
        for n, o in (("feed", f), ("cat", CATALOG)):
            paths[n] = os.path.join(d, n + ".json")
            json.dump(o, open(paths[n], "w"))
        cmd = [sys.executable, "-I", SCRIPT, paths["feed"], paths["cat"], "--out", d]
        if bases:
            b = os.path.join(d, "b.json"); json.dump(bases, open(b, "w")); cmd += ["--bases", b]
        p = subprocess.run(cmd, capture_output=True, text=True)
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


if __name__ == "__main__":
    unittest.main()
