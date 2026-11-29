import contextlib, io, json, os, re, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_page, fetch_servers, servers  # noqa: E402
from fake_console import KEY, FakeConsole  # noqa: E402

CATALOG = {"source": "test", "columns": ["id", "name", "group", "volume", "maxStack", "sold"], "items": [
    ["Oil", "Fuel Cell", "Fuel", 0.5, 500, False],
    ["Blade", "Ambition", "Weapons and tools", 2, 1, True],
    ["Blade_Schematic", "Ambition", "Schematics", 0, 1, True],
    ["TwinA", "Twin", "Gear", 1, 1, False],
    ["TwinB", "Twin", "Gear", 1, 1, False],
    ["Cap", "Cap", "Gear", 1, 1, False],
    ["CapTool", "Cap", "Tools", 1, 1, False],
    ["T6SchematicFragmentQL1", "Schematic Pattern Grade 1", "Resources", 0.1, 500, True],
    ["T6SchematicFragmentQL3", "Schematic Pattern Grade 3", "Resources", 0.1, 500, True],
    ["Other", "Odd Grade 2", "Gear", 1, 1, False],
]}


def portal_feed(rows, bases=(), truncated=False, containers=None):
    ids = sorted({r[0] for r in rows})
    return {"observedAt": "2026-11-27T09:00:00Z", "player": {
        "wallet": {"secret": 12345678}, "bases": list(bases), "storage": {
            "truncated": truncated,
            "containers": containers or [{"id": i, "name": "Chest", "map": "M"} for i in ids],
            "items": [{"containerId": i, "containerName": "Chest", "map": "M", "templateId": t,
                       "qualityLevel": g, "quantity": q} for i, t, g, q in rows]}}}


class Folders:
    def __init__(self):
        self.root = tempfile.mkdtemp()

    def add(self, name, config=None, feed=None, mapping=None):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        for file_name, value in (("server.json", config or {"source": "file"}), ("feed.json", feed),
                                 ("container_bases.json", mapping)):
            if value is not None:
                with open(os.path.join(folder, file_name), "w", encoding="utf-8") as f:
                    json.dump(value, f)
        return folder


def data_of(page):
    return json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', page, re.S).group(1))


class Page(unittest.TestCase):
    def setUp(self):
        self.folders = Folders()

    def collect(self, **kwargs):
        return build_page.collect(self.folders.root, CATALOG, **kwargs)

    def test_rows_point_at_server_item_grade_and_place(self):
        self.folders.add("host.example", feed=portal_feed(
            [(987601, "Blade", 3, 1), (987601, "Blade", 5, 2), (987602, "Oil", 0, 40)],
            bases=[{"id": 1, "name": "Example Base A", "ownership": "Owned", "partitionId": 3, "sietch": "Sietch X"}]),
            mapping={"containers": {"987601": "Example Base A"}})
        data = self.collect()
        labels = [i["label"] for i in data["items"]]
        found = {(r[2], r[1], labels[r[4]], r[5], r[6]) for r in data["rows"]}
        self.assertEqual(found, {("Example Base A", "Sietch X", "Ambition", 3, 1),
                                 ("Example Base A", "Sietch X", "Ambition", 5, 2),
                                 ("Base not known", "", "Fuel Cell", 0, 40)})
        self.assertEqual(len({r[7] for r in data["rows"]}), 2)  # two boxes stay two boxes

    def test_one_item_per_grade_is_rolled_up(self):
        folder = self.folders.add("a", feed=portal_feed(
            [(1, "T6SchematicFragmentQL1", 0, 40), (1, "T6SchematicFragmentQL3", 0, 7), (1, "Other", 0, 2)]))
        data = self.collect()
        labels = [i["label"] for i in data["items"]]
        self.assertEqual(sorted((labels[r[4]], r[5], r[6]) for r in data["rows"]),
                         [("Odd Grade 2", 0, 2), ("Schematic Pattern", 1, 40), ("Schematic Pattern", 3, 7)])
        self.assertEqual(len(labels), 2)
        with open(os.path.join(folder, "storage_inventory.csv"), encoding="utf-8") as f:
            self.assertIn("Schematic Pattern Grade 3", f.read())  # the table files keep the game's items

    def test_items_that_share_a_name_get_different_labels(self):
        self.folders.add("a", feed=portal_feed([(1, t, 0, 1) for t in
                                                ("Blade", "Blade_Schematic", "TwinA", "TwinB", "Cap")]))
        labels = sorted(i["label"] for i in self.collect()["items"])
        self.assertEqual(labels, ["Ambition", "Ambition (Schematic)", "Cap (Gear)", "Twin (Gear)", "Twin (Gear) 2"])

    def test_page_leaves_out_ids_folder_names_and_everything_else(self):
        self.folders.add("console.example.org", feed=portal_feed(
            [(987601, "Oil", 0, 4)], bases=[{"id": 555444, "name": "B", "x": 31337, "ownership": "Owned"}]))
        page = build_page.render(self.collect())
        for hidden in ("console.example.org", "987601", "555444", "31337", "12345678"):
            self.assertNotIn(hidden, page)
        self.assertEqual(data_of(page)["servers"][0]["label"], "Server 1")
        self.assertNotIn("__DATA__", page)
        self.assertNotIn("__THEMES__", page)

    def test_unnamed_box_type_is_readable(self):
        self.folders.add("a", feed=portal_feed(
            [(1, "Oil", 0, 1)], containers=[{"id": 1, "name": "MediumStorageContainer_Placeable", "map": "M"}]))
        self.assertEqual(self.collect()["rows"][0][3], "Medium Storage Container")

    def test_label_from_config(self):
        self.folders.add("a", config={"source": "file", "label": "Home"}, feed=portal_feed([(1, "Oil", 0, 1)]))
        self.assertEqual(self.collect()["servers"][0]["label"], "Home")

    def test_names_from_a_feed_cannot_become_markup(self):
        bad = "</script><img src=x onerror=alert(1)>"
        self.folders.add("a", feed=portal_feed([(1, "Oil", 0, 1)], containers=[{"id": 1, "name": bad, "map": "M"}]))
        page = build_page.render(self.collect())
        self.assertNotIn("<img", page)
        self.assertEqual(data_of(page)["rows"][0][3], bad)

    def test_hidden_names(self):
        self.folders.add("a", feed=portal_feed(
            [(1, "Oil", 0, 1)], bases=[{"id": 1, "name": "Secret Base", "sietch": "Secret Sietch"}],
            containers=[{"id": 1, "name": "Secret Box", "map": "M"}]), mapping={"containers": {"1": "Secret Base"}})
        data = self.collect(hide=True)
        self.assertNotIn("Secret", json.dumps(data))
        self.assertEqual(data["rows"][0][1:4], ["", "Base 1", "Box"])

    def test_how_far_to_trust_each_server(self):
        self.folders.add("a", feed=portal_feed([(1, "Oil", 0, 1)], truncated=True,
                                               bases=[{"id": 1, "name": "Old", "ownership": "Owned", "partitionId": 0}]))
        self.folders.add("b", feed=portal_feed([(1, "Oil", 0, 1)]))
        self.folders.add("c")
        self.folders.add("d", feed={"nonsense": True})
        self.folders.add("e", feed=portal_feed([(1, "Oil", 0, 1)]))
        problems = []
        entries = self.collect(failures={"b": "no route"}, problems=problems)["servers"]
        self.assertEqual([e["warning"] for e in entries], ["Incomplete", "Out of date", "No count", "No count", None])
        self.assertEqual(len(entries[0]["notes"]), 2)
        self.assertIn("Nov 27", entries[1]["notes"][0])
        self.assertNotIn("no route", json.dumps(entries))
        self.assertTrue(any(p.startswith("d: feed or mapping not usable") for p in problems))

    def test_each_server_folder_gets_the_table_files(self):
        folder = self.folders.add("a", feed=portal_feed([(1, "Oil", 0, 1)]))
        self.collect()
        self.assertTrue(os.path.isfile(os.path.join(folder, "storage_inventory.csv")))
        self.assertTrue(os.path.isfile(os.path.join(folder, "storage_holdings.json")))


class Config(unittest.TestCase):
    def test_good_and_bad(self):
        servers.check({"source": "api", "url": "https://x", "character": "c", "label": "L", "_note": "n"})
        servers.check({"source": "portal", "serverId": "abc-123"})
        servers.check({"source": "file", "enabled": False})
        for bad in ({}, {"source": "ftp"}, {"source": "api", "url": "https://x"},
                    {"source": "api", "url": "https://x", "character": "c", "key": "dak_x"},
                    {"source": "portal", "serverId": "../x"}, {"source": "file", "label": 3},
                    {"source": "api", "url": "https://x", "character": "c", "grades": "yes"}):
            with self.assertRaises(ValueError, msg=bad):
                servers.check(bad)

    def test_folders(self):
        folders = Folders()
        folders.add("on")
        folders.add("off", config={"source": "file", "enabled": False})
        os.mkdir(os.path.join(folders.root, "empty"))
        found, problems = servers.load(folders.root)
        self.assertEqual([s["name"] for s in found], ["on"])
        self.assertEqual(problems, ["empty: no server.json, skipped"])
        self.assertIn("no such", servers.load(folders.root, only=["missing"])[1][0])


class FetchAll(unittest.TestCase):
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.folders = Folders()
        os.environ["TEST_DUNE_KEY"] = KEY
        self.addCleanup(os.environ.pop, "TEST_DUNE_KEY")
        work = tempfile.mkdtemp()
        self.items, self.out = os.path.join(work, "items.json"), os.path.join(work, "page.html")
        with open(self.items, "w") as f:
            json.dump(CATALOG, f)

    def api(self, **extra):
        return dict({"source": "api", "url": self.fake.url, "character": "Tester", "keyEnv": "TEST_DUNE_KEY"}, **extra)

    def run_all(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as done:
            fetch_servers.main(["--root", self.folders.root, "--items", self.items, "--out", self.out])
        with open(self.out, encoding="utf-8") as f:
            page = f.read()
        return done.exception.code, out.getvalue() + err.getvalue(), page

    def test_one_failure_keeps_the_old_feed_and_the_rest_carry_on(self):
        good = self.folders.add("good", config=self.api())
        old = portal_feed([(1, "Oil", 0, 77)])
        broken = self.folders.add("broken", config=self.api(url="http://127.0.0.1:1"), feed=old)
        code, text, page = self.run_all()
        self.assertEqual(code, 1)
        self.assertIn("broken: FAILED", text)
        with open(os.path.join(broken, "feed.json")) as f:
            self.assertEqual(json.load(f), old)
        self.assertTrue(os.path.isfile(os.path.join(good, "feed.json")))
        entries = data_of(page)["servers"]  # folder order: broken, good
        self.assertEqual([e["warning"] for e in entries], ["Out of date", None])
        self.assertNotIn(KEY, text + page)
        for name in os.listdir(good):
            with open(os.path.join(good, name), encoding="utf-8") as f:
                self.assertNotIn(KEY, f.read(), name)

    def test_all_good_exits_zero(self):
        self.folders.add("good", config=self.api(label="Home"))
        code, _, page = self.run_all()
        self.assertEqual(code, 0)
        self.assertEqual({r[2] for r in data_of(page)["rows"]}, {"Example Base A", "Unnamed base 6"})


if __name__ == "__main__":
    unittest.main()
