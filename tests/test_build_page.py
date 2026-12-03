import contextlib, csv, datetime, io, json, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_inventory, build_page, fetch_servers, servers  # noqa: E402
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
COUNTED = "2026-11-27T09:00:00Z"
NOW = datetime.datetime(2026, 11, 28, 12, tzinfo=datetime.timezone.utc)  # a day after COUNTED
OLD_NOTE = "Out of date. Showing the count from "


def portal_feed(rows, bases=(), truncated=False, containers=None, observed=COUNTED):
    ids = sorted({r[0] for r in rows})
    return {"observedAt": observed, "player": {
        "wallet": {"secret": 12345678}, "bases": list(bases), "storage": {
            "truncated": truncated,
            "containers": containers or [{"id": i, "name": "Chest", "map": "M"} for i in ids],
            "items": [{"containerId": i, "containerName": "Chest", "map": "M", "templateId": t,
                       "qualityLevel": g, "quantity": q} for i, t, g, q in rows]}}}


def temp_dir(case):
    """A folder that is removed when the test ends."""
    path = tempfile.mkdtemp()
    case.addCleanup(shutil.rmtree, path)
    return path


class Folders:
    def __init__(self, case):
        self.root = temp_dir(case)

    def add(self, name, config=None, feed=None, mapping=None, status=None):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        for file_name, value in (("server.json", config or {"source": "file"}), ("feed.json", feed),
                                 ("container_bases.json", mapping), ("fetch_status.json", status)):
            if value is not None:
                with open(os.path.join(folder, file_name), "w", encoding="utf-8") as f:
                    if isinstance(value, str):
                        f.write(value)
                    else:
                        json.dump(value, f)
        return folder


def data_of(page):
    return json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', page, re.S).group(1))


def read_text(path, encoding="utf-8"):
    with open(path, encoding=encoding) as f:
        return f.read()


class Case(unittest.TestCase):
    def setUp(self):
        self.folders = Folders(self)

    def collect(self, **kwargs):
        kwargs.setdefault("now", NOW)
        return build_page.collect(self.folders.root, CATALOG, **kwargs)


class Page(Case):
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

    def test_an_item_with_a_picture_gets_it_inside_the_page_and_the_others_are_named_in_a_warning(self):
        self.folders.add("host.example", feed=portal_feed([(987601, "Blade", 0, 1), (987602, "Oil", 0, 40)]))
        sample = os.path.join(ROOT, "art", "items", "advancedsurvivalfabricator_patent.webp")
        problems = []
        data = self.collect(pictures={"blade": sample}, problems=problems)
        by_label = {i["label"]: i for i in data["items"]}
        self.assertEqual(by_label["Ambition"]["pic"], 0)
        self.assertNotIn("pic", by_label["Fuel Cell"])
        self.assertEqual(len(data["pics"]), 1)
        self.assertTrue(data["pics"][0].startswith("data:image/webp;base64,"))
        self.assertTrue(any("1 of 2 items have no picture" in p and "oil" in p for p in problems))
        self.assertNotIn("blade", json.dumps({k: v for k, v in data.items() if k != "rows"}).lower().replace("ambition", ""))  # the id stays out of the page
        self.assertEqual(self.collect(now=NOW)["pics"], [])  # no picture set given: no pictures, no warning

    def test_one_item_per_grade_is_rolled_up(self):
        folder = self.folders.add("a", feed=portal_feed(
            [(1, "T6SchematicFragmentQL1", 0, 40), (1, "T6SchematicFragmentQL3", 0, 7), (1, "Other", 0, 2)]))
        data = self.collect()
        labels = [i["label"] for i in data["items"]]
        self.assertEqual(sorted((labels[r[4]], r[5], r[6]) for r in data["rows"]),
                         [("Odd Grade 2", 0, 2), ("Schematic Pattern", 1, 40), ("Schematic Pattern", 3, 7)])
        self.assertEqual(len(labels), 2)
        # the table files keep the game's items
        self.assertIn("Schematic Pattern Grade 3", read_text(os.path.join(folder, "storage_inventory.csv")))

    def test_items_that_share_a_name_get_different_labels(self):
        self.folders.add("a", feed=portal_feed([(1, t, 0, 1) for t in
                                                ("Blade", "Blade_Schematic", "TwinA", "TwinB", "Cap")]))
        labels = sorted(i["label"] for i in self.collect()["items"])
        self.assertEqual(labels, ["Ambition", "Ambition (Schematic)", "Cap (Gear)", "Twin (Gear)", "Twin (Gear) 2"])

    def test_page_leaves_out_ids_folder_names_and_everything_else(self):
        self.folders.add("console.example.org", feed=portal_feed(
            [(987601, "Oil", 0, 4)], bases=[{"id": 555444, "name": "B", "x": 31337, "ownership": "Owned"}],
            containers=[{"id": 987601, "name": "Chest", "map": "M", "baseId": 555444}]))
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

    def named(self, name, **more):
        return dict(portal_feed([(1, "Oil", 0, 1)]), server={"id": "x", "name": name}, **more)

    def test_label_from_the_servers_own_name(self):
        self.folders.add("a", feed=self.named("  Example" + chr(10) + " Realm" + chr(7) + "  "))
        self.folders.add("b", config={"source": "file", "label": "Mine"}, feed=self.named("Example Two"))
        self.folders.add("c", feed=portal_feed([(1, "Oil", 0, 1)]))
        self.folders.add("d", feed=self.named(["not text"]))
        self.folders.add("e", feed=self.named("   "))
        self.assertEqual([s["label"] for s in self.collect()["servers"]],
                         ["Example Realm", "Mine", "Server 3", "Server 4", "Server 5"])

    def test_the_servers_own_name_is_cut_and_stays_text(self):
        self.folders.add("a", feed=self.named("<b>" + "x" * 100))
        data = self.collect()
        self.assertEqual(data["servers"][0]["label"], ("<b>" + "x" * 100)[:60])
        self.assertNotIn("<b>x", build_page.render(data))  # the page escapes "<" in what it embeds

    def test_hidden_names_do_not_use_the_servers_own_name(self):
        self.folders.add("a", feed=self.named("Example Realm"))
        self.folders.add("b", config={"source": "file", "label": "Mine"}, feed=self.named("Example Two"))
        page = build_page.render(self.collect(hide=True))
        self.assertNotIn("Example Realm", page)
        self.assertEqual([s["label"] for s in data_of(page)["servers"]], ["Server 1", "Mine"])

    def test_servers_with_the_same_label_stay_apart(self):
        for name in ("a", "b", "c"):
            self.folders.add(name, feed=self.named("Example Realm"))
        self.folders.add("d", feed=self.named("Example Realm #2"))
        self.assertEqual([s["label"] for s in self.collect()["servers"]],
                         ["Example Realm", "Example Realm #2", "Example Realm #3", "Example Realm #2 #2"])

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

    def test_hidden_names_keep_base_not_known(self):
        self.folders.add("a", feed=portal_feed(
            [(1, "Oil", 0, 1), (2, "Oil", 0, 2)], bases=[{"id": 1, "name": "Secret Base"}]),
            mapping={"containers": {"2": "Secret Base"}})
        data = self.collect(hide=True)
        self.assertEqual({(r[2], r[6]) for r in data["rows"]}, {("Base not known", 1), ("Base 1", 2)})

    def test_each_server_folder_gets_the_table_files(self):
        folder = self.folders.add("a", feed=portal_feed([(1, "Oil", 0, 1)]))
        self.collect()
        self.assertTrue(os.path.isfile(os.path.join(folder, "storage_inventory.csv")))
        self.assertTrue(os.path.isfile(os.path.join(folder, "storage_holdings.json")))


class SameName(Case):
    """Two bases with one name, told apart by the base id on each box."""

    def feed(self, names=("Home", "Home"), sietches=("S", "S"), linked=True):
        bases = [{"id": i, "name": n, "ownership": "Owned", "partitionId": 1, "sietch": s}
                 for i, n, s in zip((10, 9, 11), names, sietches)]
        boxes = [dict({"id": b["id"] * 100, "name": "Chest", "map": "M"}, **({"baseId": b["id"]} if linked else {}))
                 for b in bases]
        return portal_feed([(b["id"] * 100, "Oil", 0, b["id"]) for b in bases], bases=bases, containers=boxes)

    def bases(self, **kwargs):
        return sorted((r[1], r[2], r[6]) for r in self.collect(**kwargs)["rows"])

    def test_they_stay_apart_lowest_id_first(self):
        self.folders.add("a", feed=self.feed())
        self.assertEqual(self.bases(), [("S", "Home", 9), ("S", "Home #2", 10)])

    def test_hidden_names_keep_them_apart(self):
        self.folders.add("a", feed=self.feed())
        self.assertEqual(sorted(b[1] for b in self.bases(hide=True)), ["Base 1", "Base 2"])

    def test_a_number_already_in_use_is_skipped(self):
        self.folders.add("a", feed=self.feed(names=("Home", "Home", "Home #2"), sietches=("S", "S", "S")))
        self.assertEqual(self.bases(), [("S", "Home", 9), ("S", "Home #2", 11), ("S", "Home #3", 10)])

    def test_different_sietches_need_no_number(self):
        self.folders.add("a", feed=self.feed(sietches=("S", "T")))
        self.assertEqual(self.bases(), [("S", "Home", 10), ("T", "Home", 9)])

    def test_a_feed_that_cannot_tell_them_apart_is_not_numbered(self):
        self.folders.add("a", feed=self.feed(linked=False),
                         mapping={"containers": {"900": "Home", "1000": "Home"}})
        self.assertEqual({b[1] for b in self.bases()}, {"Home"})

    def test_each_server_is_numbered_on_its_own(self):
        for name in ("a", "b"):
            self.folders.add(name, feed=self.feed())
        self.assertEqual(sorted((r[0], r[2]) for r in self.collect()["rows"]),
                         [(0, "Home"), (0, "Home #2"), (1, "Home"), (1, "Home #2")])

    def moved(self, mapped_to):
        """A box the feed puts in "Here" and the mapping file puts somewhere else."""
        bases = [{"id": 1, "name": "Here", "sietch": "S"}, {"id": 2, "name": "There", "sietch": "T"},
                 {"id": 3, "name": "Twice", "sietch": "U"}, {"id": 4, "name": "Twice", "sietch": "V"}]
        result = build_inventory.build(portal_feed(
            [(5, "Oil", 0, 1)], bases=bases, containers=[{"id": 5, "name": "C", "baseId": 1}]),
            CATALOG, {"containers": {"5": mapped_to}})
        box = result["containers"][0]
        return box["base"], box["sietch"], box["baseId"]

    def test_a_mapping_that_moves_a_box_takes_the_sietch_with_it(self):
        self.assertEqual(self.moved("There"), ("There", "T", "2"))
        self.assertEqual(self.moved("Elsewhere"), ("Elsewhere", "", None))
        self.assertEqual(self.moved("Twice"), ("Twice", "", None))  # which one is not known
        self.assertEqual(self.moved("Here"), ("Here", "S", "1"))


class Trust(Case):
    def one(self, name="a", **kwargs):
        self.folders.add(name, **kwargs)
        return self.collect()["servers"][-1]

    def feed(self, **kwargs):
        return portal_feed([(1, "Oil", 0, 1)], **kwargs)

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

    def test_skipped_bases_are_noted(self):
        for name, count in (("a", 1), ("b", 2), ("c", 0)):
            feed = self.feed()
            feed["player"]["skippedBases"] = [{"id": str(n), "name": "Left", "reason": "no Sietch"}
                                              for n in range(count)]
            self.folders.add(name, feed=feed)
        entries = self.collect()["servers"]
        self.assertEqual([e["notes"] for e in entries], [
            ["1 base in no Sietch was left out."], ["2 bases in no Sietch were left out."], []])
        self.assertEqual([e["warning"] for e in entries], [None, None, None])
        self.assertNotIn("Left\"", json.dumps(entries))

    def test_a_count_more_than_three_days_old_is_out_of_date(self):
        limit = NOW - datetime.timedelta(days=3)
        young = self.one("a", feed=self.feed(observed=limit.isoformat()))
        old = self.one("b", feed=self.feed(observed=(limit - datetime.timedelta(minutes=1)).isoformat()))
        self.assertEqual((young["warning"], young["notes"]), (None, []))
        self.assertEqual(old["warning"], "Out of date")
        self.assertEqual(len(old["notes"]), 1)
        self.assertRegex(old["notes"][0], "^" + OLD_NOTE + r"Nov 2[456]\.$")  # local time

    def test_the_note_gives_the_year_of_an_old_count(self):
        entry = self.one(feed=self.feed(observed="2025-06-15T12:00:00Z"))
        self.assertEqual(entry["notes"], [OLD_NOTE + "Jun 15, 2025."])

    def test_a_count_without_a_readable_date_is_not_shown_as_current(self):
        for name, observed in (("a", None), ("b", "yesterday"), ("c", "")):
            entry = self.one(name, feed=self.feed(observed=observed))
            self.assertEqual((entry["warning"], entry["notes"]),
                             ("Out of date", [OLD_NOTE + "an earlier day."]), observed)
            self.assertEqual(entry["observedAt"], observed or "unknown")  # not "never": there is a count

    def test_a_failed_fetch_is_remembered(self):
        status = {"ok": False, "at": "2026-11-28T09:00:00+00:00"}
        api = {"source": "api", "url": "https://console.example.com", "character": "Tester"}
        self.folders.add("a", config=api, feed=self.feed(), status=status)
        self.folders.add("b", config={"source": "portal", "serverId": "abc"}, feed=self.feed(), status=status)
        self.folders.add("c", config=api, feed=self.feed(), status=dict(status, ok=True))
        self.folders.add("d", feed=self.feed(), status=status)  # a file source is never fetched
        for name, unreadable in (("e", "{"), ("f", "[]"), ("g", "{}"), ("h", '{"ok": "false"}'),
                                 ("i", "[" * 100000)):
            self.folders.add(name, config=api, feed=self.feed(), status=unreadable)
        warnings = [e["warning"] for e in self.collect()["servers"]]
        self.assertEqual(warnings, ["Out of date", "Out of date"] + [None] * 7)

    def test_null_warnings_in_a_hand_saved_feed_are_allowed(self):
        feed = self.feed()
        feed["warnings"] = None
        problems = []
        self.folders.add("a", feed=feed)
        self.assertEqual(self.collect(problems=problems)["servers"][0]["warning"], None)
        self.assertEqual(problems, [])

    def test_a_feed_of_the_wrong_shape_costs_only_its_own_server(self):
        wrong = self.feed()
        wrong["player"]["storage"]["items"][0]["quantity"] = "many"
        self.folders.add("a", feed=wrong)
        self.folders.add("b", feed="[" * 200000)
        self.folders.add("c", feed=self.feed())
        self.folders.add("d", feed=self.feed(), mapping="[" * 200000)
        problems = []
        data = self.collect(problems=problems)
        self.assertEqual([e["warning"] for e in data["servers"]], ["No count", "No count", None, "No count"])
        self.assertEqual([r[0] for r in data["rows"]], [2])
        self.assertTrue(any(p.startswith("a: ") and "quantity" in p for p in problems), problems)


class Tables(Case):
    def csv_rows(self, folder):
        with open(os.path.join(folder, "storage_inventory.csv"), encoding="utf-8-sig", newline="") as f:
            return list(csv.reader(f))

    def test_a_table_that_cannot_be_written_does_not_stop_the_page(self):
        first = self.folders.add("a", feed=portal_feed([(1, "Oil", 0, 1)]))
        self.folders.add("b", feed=portal_feed([(1, "Oil", 0, 2)]))
        os.mkdir(os.path.join(first, "storage_inventory.csv"))  # nothing can be written over a folder
        problems = []
        data = self.collect(problems=problems)
        self.assertEqual([r[6] for r in data["rows"]], [1, 2])
        self.assertEqual([e["warning"] for e in data["servers"]], [None, None])
        self.assertEqual(len(problems), 1)
        self.assertRegex(problems[0], r"^a: not updated: storage_inventory.csv .*run again\.$")
        self.assertTrue(os.path.isfile(os.path.join(first, "storage_holdings.json")))
        self.assertEqual([n for n in os.listdir(first) if n.endswith(".tmp")], [])

    def test_a_table_is_replaced_whole_or_not_at_all(self):
        folder = self.folders.add("a", feed=portal_feed([(1, "Oil", 0, 1)]))
        self.collect()
        before = self.csv_rows(folder)
        broken = mock.Mock()
        broken.writerow.side_effect = [None, OSError(28, "No space left on device")]
        problems = []
        with mock.patch.object(build_inventory.csv, "writer", lambda f: (f.write("half"), broken)[1]):
            self.collect(problems=problems)
        self.assertEqual(self.csv_rows(folder), before)
        self.assertIn("No space left", problems[0])
        self.assertEqual([n for n in os.listdir(folder) if n.endswith(".tmp")], [])

    def test_cells_cannot_start_a_formula(self):
        starts = ["=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx", "\nx", "\uff1d1"]
        feed = portal_feed([(1, t, 0, n + 1) for n, t in enumerate(starts)])
        # the locations column starts with the box id
        feed["player"]["storage"]["containers"].append({"id": "=2+2", "name": "C", "map": "M"})
        feed["player"]["storage"]["items"].append({"containerId": "=2+2", "templateId": "Oil", "quantity": 9})
        folder = self.folders.add("a", feed=feed)
        self.collect()
        rows = self.csv_rows(folder)[1:]
        self.assertEqual({r[0] for r in rows}, {"'" + t for t in starts} | {"Fuel Cell"})
        self.assertEqual([r[8] for r in rows if r[0] == "Fuel Cell"], ["'=2+2 [unassigned | C | M]: 9"])
        self.assertEqual(sorted(int(r[2]) for r in rows), list(range(1, 10)))  # numbers are left alone

    def test_csv_starts_with_a_byte_order_mark(self):
        folder = self.folders.add("a", feed=portal_feed(
            [(1, "Oil", 0, 1)], containers=[{"id": 1, "name": "Café", "map": "M"}]))
        self.collect()
        with open(os.path.join(folder, "storage_inventory.csv"), "rb") as f:
            raw = f.read()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbfItem,"))
        self.assertEqual(raw.count(b"\xef\xbb\xbf"), 1)
        self.assertIn("Café".encode("utf-8"), raw)


class Catalog(unittest.TestCase):
    def setUp(self):
        self.work = temp_dir(self)

    def path(self, content=None):
        path = os.path.join(self.work, "items.json")
        if content is not None:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content if isinstance(content, str) else json.dumps(content))
        return path

    def message(self, path):
        with self.assertRaises(build_page.CatalogError) as caught:
            build_page.load_catalog(path)
        return str(caught.exception)

    def test_a_good_catalog_loads(self):
        self.assertEqual(build_page.load_catalog(self.path(CATALOG)), CATALOG)
        sparse = {"columns": CATALOG["columns"], "items": [["Oil", None, None, None, None, None]]}
        self.assertEqual(build_page.load_catalog(self.path(sparse)), sparse)

    def test_missing_unreadable_and_broken_files(self):
        missing = self.message(self.path())
        self.assertIn("does not exist", missing)
        self.assertIn("items.json", missing)
        self.assertIn("cannot be read", self.message(self.work))  # a folder
        for text in ("{", "[" * 200000, ""):
            self.assertIn("not valid JSON", self.message(self.path(text)))

    def test_files_that_are_not_a_catalog(self):
        columns = CATALOG["columns"]
        bad_rows = (["Oil"], [1, "n", "g", 1, 1, False], ["Oil", 2, "g", 1, 1, False],
                    ["Oil", "n", "g", "1", 1, False], ["Oil", "n", "g", 1, True, False], "Oil")
        for content in ([], {}, {"columns": columns}, {"columns": ["id"], "items": []},
                        {"columns": 3, "items": []}, '{"columns": %s, "items": [["a","b","c",NaN,1,0]]}'
                        % json.dumps(columns), *({"columns": columns, "items": [row]} for row in bad_rows)):
            self.assertIn("not an item catalog", self.message(self.path(content)), content)

    def test_the_page_tool_says_what_is_wrong_without_a_traceback(self):
        folders = Folders(self)
        folders.add("a", feed=portal_feed([(1, "Oil", 0, 1)]))
        out = os.path.join(self.work, "page.html")
        for content in (None, "{}"):
            done = subprocess.run(
                [sys.executable, "-I", "-B", os.path.join(ROOT, "tools", "build_page.py"), "--root", folders.root,
                 "--items", self.path(content), "--out", out], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 1)
            self.assertIn("The page was not written.", done.stderr)
            self.assertNotIn("Traceback", done.stderr)
            self.assertFalse(os.path.exists(out))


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
        folders = Folders(self)
        folders.add("on")
        folders.add("off", config={"source": "file", "enabled": False})
        os.mkdir(os.path.join(folders.root, "empty"))
        found, problems = servers.load(folders.root)
        self.assertEqual([s["name"] for s in found], ["on"])
        self.assertEqual(problems, ["empty: no server.json, skipped"])
        self.assertIn("no such", servers.load(folders.root, only=["missing"])[1][0])


class FetchAll(unittest.TestCase):
    """The fetch and the page together. An api folder is named after the host in its url."""

    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.folders = Folders(self)
        for name in ("TEST_DUNE_KEY", "TEST_DUNE_KEY_2"):
            os.environ[name] = KEY
            self.addCleanup(os.environ.pop, name)
        work = temp_dir(self)
        self.items, self.out = os.path.join(work, "items.json"), os.path.join(work, "page.html")
        with open(self.items, "w") as f:
            json.dump(CATALOG, f)

    def api(self, **extra):
        return dict({"source": "api", "url": self.fake.url, "character": "Tester", "keyEnv": "TEST_DUNE_KEY"}, **extra)

    def run_all(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as done:
            fetch_servers.main(["--root", self.folders.root, "--items", self.items, "--out", self.out,
                                "--portal-out", temp_dir(self)])
        return done.exception.code, out.getvalue() + err.getvalue(), read_text(self.out)

    def test_one_failure_keeps_the_old_feed_and_the_rest_carry_on(self):
        good = self.folders.add("127.0.0.1", config=self.api())
        old = portal_feed([(1, "Oil", 0, 77)])
        broken = self.folders.add("localhost", config=self.api(url="http://localhost:1", keyEnv="TEST_DUNE_KEY_2"),
                                  feed=old)
        code, text, page = self.run_all()
        self.assertEqual(code, 1)
        self.assertIn("localhost: FAILED", text)
        self.assertEqual(json.loads(read_text(os.path.join(broken, "feed.json"))), old)
        self.assertTrue(os.path.isfile(os.path.join(good, "feed.json")))
        entries = data_of(page)["servers"]  # folder order: 127.0.0.1, localhost
        self.assertEqual([e["warning"] for e in entries], [None, "Out of date"])
        self.assertNotIn(KEY, text + page)
        for name in os.listdir(good):
            self.assertNotIn(KEY, read_text(os.path.join(good, name)), name)

        # a plain rebuild of the page still says so, even once the old count is fresh enough
        old["observedAt"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with open(os.path.join(broken, "feed.json"), "w") as f:
            json.dump(old, f)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            build_page.main(["--root", self.folders.root, "--items", self.items, "--out", self.out])
        self.assertEqual([e["warning"] for e in data_of(read_text(self.out))["servers"]], [None, "Out of date"])

    def test_all_good_exits_zero(self):
        self.folders.add("127.0.0.1", config=self.api(label="Home"))
        code, _, page = self.run_all()
        self.assertEqual(code, 0)
        data = data_of(page)
        self.assertEqual({r[2] for r in data["rows"]}, {"Example Base A", "Unnamed base 1"})
        self.assertEqual({r[1] for r in data["rows"]}, {"Sietch Example", "Sietch Sample"})
        self.assertEqual(data["servers"][0]["notes"], ["1 base in no Sietch was left out."])


if __name__ == "__main__":
    unittest.main()
