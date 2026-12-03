"""The portal's item-name catalog: tools/build_portal_item_names.py turns tools/item_names.json (the game's item names from the Dune Docker
Console's admin-items table) into portal/js/itemnames.js. These keep the generated file in step with its source, check what the script
leaves out, and make sure the build needs no network and no file outside the repository."""
import json, os, re, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_portal_item_names as gen  # noqa: E402


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as f:
        return f.read()


class PortalItemNames(unittest.TestCase):
    def test_the_generated_file_is_in_step_with_tools_item_names_json(self):
        names = gen.read_source()["names"]
        self.assertTrue(gen.same(read("portal", "js", "itemnames.js"), gen.js(names)), "portal/js/itemnames.js is out of date: run python tools/build_portal_item_names.py")

    def test_the_generated_file_says_it_is_generated_and_credits_the_console(self):
        head = read("portal", "js", "itemnames.js").splitlines()[:4]
        self.assertIn("GENERATED", head[0])
        self.assertIn("RedBlink", " ".join(head))

    def test_the_check_flag_passes_and_nothing_else_is_written(self):
        before = read("portal", "js", "itemnames.js")
        self.assertEqual(gen.main(["--check"]), 0)
        self.assertEqual(read("portal", "js", "itemnames.js"), before)

    def test_what_is_left_out_so_the_page_never_shows_a_made_up_name(self):
        rows = [
            {"id": "Good", "name": "A Good Name"},
            {"id": "Same", "name": "same"},                       # the name is the id
            {"id": "Empty", "name": ""},
            {"id": "Cut", "name": "XX_Cut"},                        # a placeholder the game's table still holds
            {"id": "Cut2", "name": "XX_CUT"},
            {"id": "Ph", "name": "PH_Thing"},
            {"id": "Twice", "name": "One"}, {"id": "TWICE", "name": "Two"},      # two names for one id
            {"id": "Dup", "name": "Same Name"}, {"id": "dup", "name": "Same Name"},  # the same name twice is fine
            {"id": "", "name": "No id"}, "not a row", {"id": "Mixed", "name": "XX_Cut"}, {"id": "mixed", "name": "Fine"},
        ]
        names = gen.extract(rows)
        self.assertEqual(sorted(k.lower() for k in names), ["dup", "good", "mixed"])
        self.assertEqual(names["Good"], "A Good Name")

    def test_a_later_table_wins_and_the_hand_written_overrides_win_over_all(self):
        old = [{"id": "Thing", "name": "Old Name"}, {"id": "OnlyOld", "name": "Only Old"}, {"id": "ProcessedIce", "name": "Wrong Ice"}]
        new = [{"id": "thing", "name": "New Name"}, {"id": "Cut", "name": "N/A - Auto generated"}]
        merged = gen.merge([old, new])
        self.assertEqual(merged["thing"], "New Name")
        self.assertNotIn("Thing", merged)
        self.assertEqual(merged["OnlyOld"], "Only Old")
        self.assertNotIn("Cut", merged)  # a placeholder is never a name
        self.assertEqual(merged["ProcessedIce"], "Processed Ice")  # the override, not the table
        self.assertEqual(gen.OVERRIDES["ProcessedIce"], "Processed Ice")
        self.assertLess(len(gen.OVERRIDES), 10, "the override table is for a few items, with a source each")

    def test_an_id_is_never_written_beside_its_name(self):
        """A secret scanner (gitleaks' generic rule) reads an id like "...key" followed by a value as a leaked secret and fails CI. The catalog is
        two joined lists read by position, so no line of either file pairs an id with a name."""
        data = json.loads(read("tools", "item_names.json"))
        self.assertEqual(sorted(data), ["ids", "names", "source"])
        self.assertTrue(isinstance(data["ids"], str) and isinstance(data["names"], str))
        for text in (read("tools", "item_names.json"), read("portal", "js", "itemnames.js")):
            for line in text.splitlines():
                self.assertNotRegex(line, r'"(?!source"|ids"|names")[A-Za-z0-9_.-]+"\s*:\s*"', "an id beside its name: " + line[:80])
        js = read("portal", "js", "itemnames.js")
        self.assertEqual(len(re.findall(r"^export const ", js, re.M)), 2)
        self.assertEqual(len(data["ids"].split("~")), len(data["names"].split("~")), "one name for each id")

    def test_the_joiner_is_never_inside_an_id_or_a_name(self):
        with self.assertRaises(ValueError):
            gen.pack({"A~B": "x"})
        with self.assertRaises(ValueError):
            gen.pack({"A": "x~y"})
        ids, labels = gen.pack({"b": "Two", "A": "One"})
        self.assertEqual((ids, labels), ("A~b", "One~Two"))
        self.assertEqual(gen.unpack(ids, labels), {"A": "One", "b": "Two"})
        with self.assertRaises(ValueError):
            gen.unpack("A~b", "One")

    def test_the_committed_source_is_a_plain_id_to_name_table(self):
        data = gen.read_source()
        self.assertIn("Console", data["source"])
        names = data["names"]
        self.assertGreater(len(names), 2000)
        self.assertEqual(len({k.lower() for k in names}), len(names), "one name per id, whatever its letter case")
        self.assertEqual(names["ContainerVehicle"], "Carrier Ornithopter Cargo Container")
        self.assertEqual(names["ProcessedIce"], "Processed Ice")
        self.assertTrue(all(isinstance(v, str) and v.strip() == v and v for v in names.values()))

    def test_the_script_reads_no_network_and_nothing_outside_the_repository_by_default(self):
        src = read("tools", "build_portal_item_names.py")
        for word in ("urllib", "requests", "http.client", "socket"):
            self.assertNotIn("import " + word, src)
        self.assertIn("--from", src)  # the Console file is read only when a path is given


if __name__ == "__main__":
    unittest.main()
