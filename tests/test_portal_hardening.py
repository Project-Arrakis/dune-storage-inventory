"""Slice 8 of the portal: keyboard, phone, forced colours, dates with a year, long lists, and a large dataset.

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails.
"""
import json, os, shutil, sys, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_portal  # noqa: E402
import serve_page  # noqa: E402

SAMPLE = os.path.join(ROOT, "portal", "sample")


def start(portal_data):
    server = serve_page.make_server(os.path.join(ROOT, "no-such-page.html"), port=0, portal_data=portal_data)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


class Base(unittest.TestCase):
    @classmethod
    def launch(cls):
        global expect
        try:
            from playwright.sync_api import expect, sync_playwright
            playwright = sync_playwright().start()
            cls.addClassCleanup(playwright.stop)
            cls.browser = playwright.chromium.launch(timeout=60000)
        except Exception as e:  # not installed, or no browser for it
            if os.environ.get("REQUIRE_PAGE_TESTS"):
                raise
            raise unittest.SkipTest("no headless browser: %s" % str(e).strip().split("\n")[0])
        cls.addClassCleanup(cls.browser.close)

    @classmethod
    def serve(cls, portal_data):
        server, thread = start(portal_data)
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.base = "http://localhost:%d/portal/" % server.server_port

    def open(self, suffix="", width=1280, **options):
        options.setdefault("timezone_id", "UTC")  # dates are shown in the viewer's own time zone; the tests fix it
        page = self.browser.new_page(viewport={"width": width, "height": 900}, **options)
        self.addCleanup(page.close)
        self.problems = []
        page.on("console", lambda m: self.problems.append(m.text) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        page.goto(self.base + suffix)
        return page


class Hardening(Base):
    @classmethod
    def setUpClass(cls):
        cls.launch()
        cls.serve(os.path.join(ROOT, "no-such-folder"))

    def one(self, width=1280, **options):
        page = self.open("#sample", width, **options)
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        return page

    def test_a_marker_is_reached_with_the_keyboard_and_says_which_it_is(self):
        page = self.one()
        page.click("#tab-map")
        self.assertEqual(page.locator("#panel-map .pt[tabindex='0']").count(), 1)  # one Tab stop for the whole plot
        self.assertEqual(page.locator("#panel-map .pt[tabindex='-1']").count(), 4)
        first = page.locator("#panel-map .pt").first
        first.focus()
        selected = page.inner_text("#panel-map .plot-selected")
        self.assertTrue(selected.startswith("Selected: 1. "), selected)
        page.keyboard.press("ArrowRight")
        self.assertTrue(page.inner_text("#panel-map .plot-selected").startswith("Selected: 2. "))
        page.keyboard.press("End")
        self.assertTrue(page.inner_text("#panel-map .plot-selected").startswith("Selected: 5. "))
        page.keyboard.press("ArrowRight")  # no marker after the last
        self.assertTrue(page.inner_text("#panel-map .plot-selected").startswith("Selected: 5. "))
        self.assertEqual(page.locator("#panel-map .pt[tabindex='0']").count(), 1)
        label = page.locator("#panel-map .pt").nth(4).get_attribute("aria-label")
        self.assertIn(label, page.inner_text("#panel-map .plot-selected"))  # the line says what the marker's own label says
        page.locator("#panel-map .pt").nth(3).click()
        self.assertTrue(page.inner_text("#panel-map .plot-selected").startswith("Selected: 4. "))
        self.assertEqual(self.problems, [])

    def test_plot_lines_and_text_are_drawn_in_visible_colours(self):
        page = self.one()
        page.click("#tab-map")
        frame = page.eval_on_selector("#panel-map .plot-frame", "e => getComputedStyle(e).stroke")
        ground = page.eval_on_selector("#panel-map .plot", "e => getComputedStyle(e).backgroundColor")
        self.assertNotEqual(frame, ground)
        size = page.eval_on_selector("#panel-map .plot-axis", "e => parseFloat(getComputedStyle(e).fontSize)")
        self.assertGreaterEqual(size, 12)

    def test_forced_colours_keep_the_three_markers_apart_and_the_selected_tab_marked(self):
        page = self.one(forced_colors="active")
        self.assertEqual(page.eval_on_selector("#tab-skills", "e => getComputedStyle(e).textDecorationLine"), "none")
        self.assertIn("underline", page.eval_on_selector("#tab-landsraad", "e => getComputedStyle(e).textDecorationLine"))
        page.click("#tab-map")
        fills = page.eval_on_selector_all("#panel-map .pt", "els => [...new Set(els.map(e => getComputedStyle(e).fill))]")
        self.assertEqual(len(fills), 3)  # you, base and vehicle stay three colours, as well as three shapes
        shapes = page.eval_on_selector_all("#panel-map .pt", "els => [...new Set(els.map(e => e.tagName))]")
        self.assertEqual(sorted(shapes), ["circle", "polygon", "rect"])

    def test_the_phone_tab_row_says_when_more_tabs_are_out_of_sight(self):
        page = self.one(390)
        tabs = page.locator("#tablist")
        self.assertEqual(tabs.get_attribute("data-more-left"), "false")
        self.assertEqual(tabs.get_attribute("data-more-right"), "true")
        page.eval_on_selector("#tablist", "e => { e.scrollLeft = e.scrollWidth; }")
        expect(tabs).to_have_attribute("data-more-right", "false")  # (the page's policy forbids eval, so no wait_for_function)
        self.assertEqual(tabs.get_attribute("data-more-left"), "true")
        wide = self.one(1280)
        self.assertEqual(wide.locator("#tablist").get_attribute("data-more-right"), "false")

    def test_tiles_in_a_row_are_as_tall_as_the_tallest(self):
        page = self.one()
        page.click("#tab-bases")
        boxes = page.eval_on_selector_all("#panel-bases .tiles .tile", "els => els.map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.height)]; })")
        rows = {}
        for top, height in boxes:
            rows.setdefault(top, set()).add(height)
        self.assertTrue(rows)
        for heights in rows.values():
            self.assertEqual(len(heights), 1, boxes)

    def test_activity_dates_carry_the_year(self):
        page = self.one()
        page.click("#tab-activity")
        text = page.inner_text("#panel-activity")
        for expected in ("28 Nov 2026", "20 Nov 2026", "12 Nov 2026", "30 Nov 2026"):
            self.assertIn(expected, text)


def inflate(count):
    """The invented sample for one character, with long lists: many bases, vehicles, skills, items and care packages."""
    with open(os.path.join(SAMPLE, "d1.json"), encoding="utf8") as f:
        data = json.load(f)
    player = data["player"]
    player["bases"] = [dict(player["bases"][i % 2], name="Invented base %d" % i, x=-90000 + i * 37, y=40000 - i * 41) for i in range(count)]
    player["vehicles"] = [dict(player["vehicles"][i % 3], name="Invented vehicle %d" % i, x=-100000 + i * 13, y=30000 + i * 17) for i in range(count * 4)]
    player["specializations"]["skills"] = [{"name": "Invented skill %d" % i, "type": "Group %d" % (i % 6), "rank": i % 4, "maxRank": 3} for i in range(count * 2)]
    player["market"]["items"] = [dict(player["market"]["items"][i % 3], name="Invented item %d" % i) for i in range(count)]
    player["storage"] = {"bases": [{"name": "Invented base %d" % b, "map": "Hagga Basin", "sietch": None, "containers": [
        {"name": "Box %d" % c, "type": "Storage Container", "items": [{"item": "Item%d" % i, "quality": 0, "quantity": 1 + i, "stacks": 1} for i in range(25)]} for c in range(30)]} for b in range(40)], "truncated": False}
    player["vehicles"][0]["cargo"] = {"maxSlots": 500, "usedSlots": 400, "items": [{"item": "Item%d" % i, "quality": 1, "quantity": i, "stacks": 1} for i in range(400)]}
    player["carePackages"]["history"] = [{"timestamp": "2026-11-%02dT10:00:00+00:00" % (1 + i % 28), "status": "delivered", "kitName": "Invented kit %d" % i, "summary": "Delivered"} for i in range(count)]
    return data


def bad_rows():
    """The invented sample with rows a hostile or broken feed could send: a negative and a huge rank, a path the page has no line for,
    houses whose numbers collide, a winner named like an object property, and a house spelled the way the save spells it."""
    with open(os.path.join(SAMPLE, "d1.json"), encoding="utf8") as f:
        data = json.load(f)
    player = data["player"]
    player["specializations"]["skills"] += [{"name": "Negative rank", "type": "Ability", "rank": -1, "maxRank": 3, "school": "Trooper"},
                                            {"name": "Huge rank", "type": "Ability", "rank": 5, "maxRank": 1000000000, "school": "Trooper"}]
    player["storage"] = {"bases": [{"name": "Hostile", "containers": [
        {"name": "constructor", "type": "constructor", "items": [{"item": "__proto__", "quality": -3, "quantity": -5, "stacks": "x", "lowestDurabilityPercent": 140, "augmentCount": -1}, {"item": 7, "quantity": 1e30}, "junk"]},
        {"type": "Chest", "items": "not a list"}, "junk"]}, "junk", {"name": "No list", "containers": "bad"}], "truncated": True}
    player["vehicles"][1]["cargo"] = {"maxSlots": -4, "usedSlots": 1e12, "items": [{"item": "X", "quantity": -1}]}
    player["vehicles"][2]["cargo"] = "junk"
    player["vehicles"][2]["type"] = "Sandbike"  # two vehicles with the same name: only the one with a hold links to it
    player["vehicles"][1]["cargo"]["items"].append({"item": "Z", "quantity": 2})
    player["storage"]["bases"][0]["containers"].append({"name": "My secret stash", "type": "Chest", "items": []})
    player["specializations"]["tracks"].append({"name": "Mystery", "level": 3, "xp": 10, "keystones": 1, "keystoneTotal": 2})
    tiers = [{"threshold": 100, "amount": 1, "item": "SpiceMelange"}]
    player["landsraad"]["houses"] = [{"name": "A", "goal": 100, "progress": 10, "mine": 5, "tiers": tiers},
                                     {"name": "B", "board": 0, "goal": 100, "progress": 10, "mine": 5, "tiers": tiers},
                                     {"name": "DA_HouseKenola", "board": 1.5, "goal": 100, "progress": 100, "completed": True, "winner": "constructor", "mine": 150, "tiers": tiers}]
    return data


class BadRows(Base):
    @classmethod
    def setUpClass(cls):
        cls.launch()
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        with open(os.path.join(cls.folder, "d1.json"), "w", encoding="utf8") as f:
            json.dump(bad_rows(), f)
        with open(os.path.join(SAMPLE, "profile.json"), encoding="utf8") as f:
            profile = json.load(f)
        profile["datasets"] = profile["datasets"][:1]
        with open(os.path.join(cls.folder, "profile.json"), "w", encoding="utf8") as f:
            json.dump(profile, f)
        cls.serve(cls.folder)

    def one(self):
        page = self.open("")
        page.wait_for_selector("#viewer:not([hidden])", timeout=20000)
        page.click("#switch button[data-pick=d1]")
        return page

    def test_a_negative_or_huge_rank_does_not_stop_the_page(self):
        page = self.one()  # the Skills tab is built when the page opens: a throw there would leave no tab at all
        page.click("#tab-skills")
        page.click("#panel-skills .rail button >> nth=0")  # Trooper
        text = page.inner_text("#panel-skills")
        self.assertIn("Negative rank", text)
        row = page.locator("#panel-skills tr:has-text('Negative rank')").inner_text()
        self.assertIn("Not reported", row)  # a negative rank is a bad number, not a value
        dots = page.locator("#panel-skills tr:has-text('Huge rank') .rankbar").inner_text()
        self.assertLessEqual(len(dots), 50)
        self.assertEqual(self.problems, [])

    def test_the_skills_status_line_does_not_say_zero_learned_for_unknown_ranks(self):
        page = self.one()
        page.click("#tab-skills")
        page.click("#panel-skills .rail button >> nth=0")
        self.assertNotIn("0 learned", page.inner_text("#panel-skills [role=status]"))
        self.assertIn("with a rank", page.inner_text("#panel-skills [role=status]"))  # 5 of the 7 skills in the group have a rank

    def test_houses_whose_numbers_collide_are_all_on_the_board(self):
        page = self.one()
        page.click("#tab-landsraad")
        self.assertEqual(page.locator("#panel-landsraad .house").count(), 3)
        self.assertEqual(page.locator("#panel-landsraad .houses > li:not([hidden])").count(), 3)
        self.assertEqual(page.locator("#panel-landsraad table tbody tr:not([hidden])").count(), 3)
        self.assertIn("3 / 3 shown", page.inner_text("#panel-landsraad"))
        page.click("#panel-landsraad .house >> nth=0")
        self.assertEqual(page.locator("#panel-landsraad .house[aria-current=true]").count(), 1)
        self.assertIn("HOUSE A", page.inner_text("#board-detail").upper())

    def test_a_winner_named_like_an_object_property_gets_no_class_from_it(self):
        page = self.one()
        page.click("#tab-landsraad")
        cls = page.get_attribute("#panel-landsraad .house >> nth=2", "class")
        self.assertNotIn("constructor", cls)
        self.assertIn("f-warn", cls)
        self.assertEqual(self.problems, [])

    def test_hostile_storage_rows_are_read_strictly_and_never_stop_the_page(self):
        page = self.one()  # the Storage tab is built when the page opens
        page.click("#tab-storage")
        text = page.inner_text("#panel-storage")
        self.assertIn("HOSTILE", text.upper())
        self.assertIn("At least", text)  # a cut list understates its totals
        self.assertIn("cut when this copy was made", text)
        self.assertNotIn("Bases (0)", text)
        self.assertEqual(page.locator("#panel-storage table tbody tr").count() >= 3, True)
        page.click("#panel-storage .seg button:has-text('Other')")  # a type named like an object property is just an unknown type
        page.click("#panel-storage [data-box='0']")  # the box named "constructor", full of bad rows
        box = page.inner_text("#panel-storage .stor-card:not([hidden]) >> nth=1").upper()
        self.assertIn("NOT REPORTED", box)  # a negative quantity, a text stack and a bad grade are not values
        self.assertNotIn("-5", box)
        self.assertNotIn("140", box)  # durability past 100 percent is not read
        self.assertEqual(page.locator("#panel-storage .stor-card:not([hidden]) img").count(), 0)
        page.click("#panel-storage .seg button:has-text('Storage')")
        page.click("#panel-storage [data-box='1']")
        self.assertIn("Not reported: this copy lists no items", page.inner_text("#panel-storage"))
        page.click("#panel-storage [data-veh='1']")  # a hold with a negative slot count is called by its lines, not by a negative room
        hold = page.inner_text("#panel-storage .stor-card:not([hidden]) >> nth=-1")
        self.assertIn("CARGO HOLD: SANDBIKE", hold.upper())
        self.assertNotIn("-4", hold)
        self.assertIn("item line", hold)  # given by its lines
        self.assertEqual(self.problems, [])

    def test_two_vehicles_with_one_name_link_to_the_right_hold_and_a_vehicle_without_one_gets_no_link(self):
        page = self.one()
        page.click("#tab-vehicles")
        cards = page.locator("#panel-vehicles .item:has-text('Sandbike')")
        self.assertEqual(cards.count(), 2)
        self.assertEqual(page.locator("#panel-vehicles .item:has-text('Sandbike') button:has-text('Open storage')").count(), 1)
        page.click("#panel-vehicles .item:has-text('Sandbike') button:has-text('Open storage')")
        self.assertEqual(page.get_attribute("#tab-storage", "aria-selected"), "true")
        self.assertIn("CARGO HOLD: SANDBIKE", page.inner_text("#stor-hold-h").upper())
        self.assertEqual(page.get_attribute("#panel-storage [data-veh='1']", "aria-expanded"), "true")

    def test_hide_names_hides_a_containers_own_name_but_not_its_type(self):
        page = self.one()
        page.click("#tab-storage")
        self.assertIn("My secret stash", page.inner_text("#panel-storage"))
        page.click("#hide-names")
        page.click("#tab-storage")
        text = page.inner_text("#panel-storage")
        self.assertNotIn("My secret stash", text)
        self.assertIn("Container #", text)
        self.assertIn("Chest", text)  # the type is the game's word, not a name

    def test_a_path_with_no_line_has_no_associated_houses(self):
        page = self.one()
        page.click("#tab-specializations")
        page.click("#panel-specializations .lane >> nth=5")  # Mystery follows the five lines
        self.assertIn("MYSTERY", page.inner_text("#spec-dossier").upper())
        self.assertEqual(page.locator("#panel-specializations .house-link").count(), 0)
        self.assertIn("No house of this term is listed", page.inner_text("#panel-specializations"))

    def test_a_house_spelled_the_way_the_save_spells_it_opens_from_its_line(self):
        page = self.one()
        page.click("#tab-specializations")
        page.click("#panel-specializations .lane >> nth=1")  # Gathering
        page.click("#panel-specializations .house-link")
        self.assertEqual(page.get_attribute("#tab-landsraad", "aria-selected"), "true")
        self.assertEqual(page.get_attribute("#panel-landsraad .house >> nth=2", "aria-current"), "true")


class Large(Base):
    COUNT = 400  # 400 bases, 1,600 vehicles, 800 skills, and the same number of items and care packages

    @classmethod
    def setUpClass(cls):
        cls.launch()
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        with open(os.path.join(cls.folder, "d1.json"), "w", encoding="utf8") as f:
            json.dump(inflate(cls.COUNT), f)
        with open(os.path.join(SAMPLE, "profile.json"), encoding="utf8") as f:
            profile = json.load(f)
        profile["datasets"] = profile["datasets"][:1]
        with open(os.path.join(cls.folder, "profile.json"), "w", encoding="utf8") as f:
            json.dump(profile, f)
        cls.serve(cls.folder)

    def test_a_large_dataset_opens_and_every_tab_draws_in_time(self):
        started = time.time()
        page = self.open("")
        page.wait_for_selector("#viewer:not([hidden])", timeout=20000)
        opened = time.time() - started
        self.assertLess(opened, 8, "opening took %.1f s" % opened)
        page.click("#switch button[data-pick=d1]")
        for tab in ("bases", "vehicles", "storage", "skills", "map", "market", "activity", "server", "landsraad", "specializations"):
            began = time.time()
            page.click("#tab-" + tab)
            page.wait_for_selector("#panel-%s:not([hidden])" % tab)
            took = time.time() - began
            self.assertLess(took, 3, "%s took %.1f s" % (tab, took))
        page.click("#tab-skills")
        self.assertEqual(page.locator("#panel-skills .rail button").count(), 6)  # one button per group; only the chosen group's skills are drawn
        self.assertEqual(page.locator("#panel-skills table").count(), 1)
        self.assertLess(page.locator("#panel-skills table tbody tr").count(), self.COUNT * 2)
        page.click("#tab-map")
        self.assertEqual(page.locator("#panel-map .pt").count(), 1 + self.COUNT + self.COUNT * 4)
        self.assertEqual(page.locator("#panel-map .plot-num").count(), 1)  # a crowded plot has one number, for the selected marker
        page.locator("#panel-map .pt").nth(7).focus()
        self.assertEqual(page.locator("#panel-map .plot-num").text_content(), "8")
        began = time.time()
        page.click("#hide-names")
        expect(page.locator("#hide-names")).to_have_attribute("aria-pressed", "true")
        took = time.time() - began
        self.assertLess(took, 8, "hiding names took %.1f s" % took)
        self.assertEqual(self.problems, [])

    def test_the_build_keeps_at_most_the_row_limit_of_each_list(self):
        rows = [{"name": "n%d" % i} for i in range(build_portal.MAX_ROWS + 500)]
        cut = build_portal.scrub(rows, [{"name": True}])
        self.assertEqual(len(cut), build_portal.MAX_ROWS)


if __name__ == "__main__":
    unittest.main()
