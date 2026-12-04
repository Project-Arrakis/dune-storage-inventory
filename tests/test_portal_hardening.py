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
        self.assertEqual(page.locator("#panel-map .pt[tabindex='-1']").count(), 6)
        first = page.locator("#panel-map .pt").first
        first.focus()
        selected = page.inner_text("#panel-map .plot-selected")
        self.assertTrue(selected.startswith("Selected: 1. "), selected)
        page.keyboard.press("ArrowRight")
        self.assertTrue(page.inner_text("#panel-map .plot-selected").startswith("Selected: 2. "))
        page.keyboard.press("End")
        self.assertTrue(page.inner_text("#panel-map .plot-selected").startswith("Selected: 7. "))
        page.keyboard.press("ArrowRight")  # no marker after the last
        self.assertTrue(page.inner_text("#panel-map .plot-selected").startswith("Selected: 7. "))
        self.assertEqual(page.locator("#panel-map .pt[tabindex='0']").count(), 1)
        label = page.locator("#panel-map .pt").nth(6).get_attribute("aria-label")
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
    # other players: a feed that carried them (top contributors, a name on a house, a row of someone else) must never show them
    player["landsraad"]["term"]["topContributors"] = [{"name": "Rival Pilot", "amount": 9}]
    player["landsraad"]["topContributors"] = [{"name": "Rival Pilot", "amount": 99}]
    player["specializations"]["players"] = [{"name": "Rival Pilot", "level": 100}]
    player["specializations"]["skills"][0]["owners"] = ["Rival Pilot"]
    player["landsraad"]["houses"] = [{"name": "A", "goal": 100, "progress": 10, "mine": 5, "tiers": tiers, "contributors": [{"name": "Rival Pilot", "amount": 5}]},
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

    def test_other_players_never_reach_landsraad_skills_or_specializations(self):
        page = self.one()
        for tab in ("landsraad", "skills", "specializations"):
            page.click("#tab-" + tab)
            self.assertNotIn("Rival Pilot", page.inner_text("#panel-" + tab))
            self.assertNotIn("Rival Pilot", page.eval_on_selector("#panel-" + tab, "e => e.innerHTML"))
        self.assertEqual(self.problems, [])

    def test_a_negative_or_huge_rank_does_not_stop_the_page(self):
        page = self.one()  # the Skills tab is built when the page opens: a throw there would leave no tab at all
        page.click("#tab-skills")
        page.click("#panel-skills .sk-tab >> nth=0")  # Trooper
        text = page.inner_text("#panel-skills")
        self.assertIn("Negative rank", text)
        row = page.locator("#panel-skills .sk-row:has-text('Negative rank')").inner_text()
        self.assertIn("Rank not reported", row)  # a negative rank is a bad number, not a value
        dots = page.locator("#panel-skills .sk-row:has-text('Huge rank') .rankbar").inner_text()
        self.assertLessEqual(len(dots), 50)
        self.assertEqual(self.problems, [])

    def test_the_skills_status_line_does_not_say_zero_learned_for_unknown_ranks(self):
        page = self.one()
        page.click("#tab-skills")
        page.click("#panel-skills .sk-tab >> nth=0")
        self.assertNotIn("0 learned", page.inner_text("#panel-skills p.sr[role=status]"))
        self.assertIn("with a rank", page.inner_text("#panel-skills p.sr[role=status]"))  # 5 of the 7 skills in the group have a rank
        # the heading and the card count only the skills that have a rank, so an unranked one is not read as not learned
        import re
        known = re.search(r"learned of (\d+) with a rank", page.inner_text("#panel-skills p.sr[role=status]"))
        total = page.locator("#panel-skills .sk-row").count()
        self.assertTrue(known and int(known.group(1)) < total, (known, total))
        self.assertIn("/ %s" % known.group(1), page.inner_text("#panel-skills .sk-shead"))
        self.assertIn("with a rank", page.inner_text("#panel-skills .sk-sub"))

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
        self.assertIn("item row", hold)  # given by its lines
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
        self.assertEqual(page.locator("#panel-skills .sk-tab").count(), 6)  # one button per group; only the chosen group's skills are drawn
        self.assertEqual(page.locator("#panel-skills .sk-list").count(), 1)
        self.assertLess(page.locator("#panel-skills .sk-row").count(), self.COUNT * 2)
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


ITEM_POOL = ["IronIngot", "CopperOre", "SpiceMelange", "PlasteelPlate", "AluminumIngot", "SilverFrame", "WaterCan", "RepairKit", "BuggyChassis", "SandbikeEngine1", "SteelBar",
             "Silicone", "Cloth", "Gypsum", "FlourSand", "Granite", "PlantFiber", "Carbon", "Calcium", "Bandage", "StilsuitFabric", "DartAmmo", "Gunpowder", "Rope", "OrniFuel",
             "WeaponParts", "ArmorPlating", "Lubricant", "Solari", "Obsidian", "Baridium", "Plastanium", "Thorium", "Cobalt", "Basalt", "Salt", "Sand", "Paste", "Pigment", "Wire",
             "Fuse", "Gear", "Hose", "Valve", "Pump", "Filter", "Battery", "Magnet", "Lens", "Nozzle", "Panel", "Plate", "Rivet", "Spring", "Tank", "Tube", "Weld", "Yarn", "Zinc", "Ash"]


def big_storage():
    """The shape of a real viewer's storage: three bases with 96, 67 and 6 containers and 415, 529 and 37 item lines, and six vehicles with a cargo hold."""
    import random
    rng = random.Random(7)
    with open(os.path.join(SAMPLE, "d1.json"), encoding="utf8") as f:
        data = json.load(f)
    player = data["player"]

    def line(i, c):
        """A row is one item at one grade: most are small, about one in twenty is a bulk resource with a quantity of ten thousand and more."""
        if rng.randrange(19) == 0:
            quantity = 10000 + rng.randrange(700000)
            return {"item": i, "quality": c % 3, "quantity": quantity, "stacks": max(1, quantity // 100)}
        return {"item": i, "quality": c % 3, "quantity": 1 + rng.randrange(900), "stacks": 1 + rng.randrange(4)}

    def base(name, boxes, total):
        out = []
        for c in range(boxes):
            n = total // boxes + (1 if c < total % boxes else 0)
            kind = "Medium Ore Refinery" if c % 8 == 1 else "Fabricator" if c % 8 == 3 else "Storage Container"
            out.append({"name": "%s %02d" % ("Silo" if c % 5 == 0 else "Store", c), "type": kind,
                        "items": [line(i, c) for i in rng.sample(ITEM_POOL, min(n, len(ITEM_POOL)))]})
        return {"name": name, "map": "Hagga Basin", "sietch": None, "containers": out}

    player["storage"] = {"bases": [base("Big base", 96, 415), base("Mid base", 67, 529), base("Small base", 6, 37)], "truncated": False}
    # the largest stack count the operator's live storage holds, and a quantity past three million, so the widest numbers are always on the page
    player["storage"]["bases"][0]["containers"][0]["items"][0].update(quantity=3458829, stacks=767872)
    player["vehicles"].append({"type": "Buggy", "name": "Sixth", "condition_percent": 80, "fuel_percent": 60, "map": "Hagga Basin", "x": -100000, "y": 30000})
    for v in player["vehicles"]:
        v["cargo"] = {"maxSlots": 120, "usedSlots": 40, "items": [{"item": i, "quality": 0, "quantity": 1 + rng.randrange(500), "stacks": 1} for i in rng.sample(ITEM_POOL, 12)]}
    player["vehicles"][0]["cargo"]["items"] = [{"item": i, "quality": 0, "quantity": 1 + rng.randrange(500), "stacks": 1} for i in ITEM_POOL] + [{"item": "Extra%d" % k, "quality": 1, "quantity": k + 1, "stacks": 1} for k in range(30)]
    return data


class BigStorage(Base):
    @classmethod
    def setUpClass(cls):
        cls.launch()
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        with open(os.path.join(cls.folder, "d1.json"), "w", encoding="utf8") as f:
            json.dump(big_storage(), f)
        with open(os.path.join(SAMPLE, "profile.json"), encoding="utf8") as f:
            profile = json.load(f)
        profile["datasets"] = profile["datasets"][:1]
        with open(os.path.join(cls.folder, "profile.json"), "w", encoding="utf8") as f:
            json.dump(profile, f)
        cls.serve(cls.folder)

    def storage(self, width=1280):
        page = self.open("", width=width)
        page.wait_for_selector("#viewer:not([hidden])", timeout=20000)
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-storage")
        return page

    def test_a_base_with_many_boxes_starts_folded_under_a_summary(self):
        page = self.storage()
        text = page.inner_text("#panel-storage .stor-summary")
        for expected in ("96 containers", "415 item rows", "stacks", "total quantity", "Most stored:"):
            self.assertIn(expected, text)
        self.assertEqual(page.locator("#stor-list table").count(), 0)  # folded: no rows at all
        self.assertEqual(page.get_attribute("#panel-storage .stor-controls button[aria-controls=stor-list]", "aria-expanded"), "false")
        self.assertLess(page.locator("#panel-storage *").count(), 600)  # the page stays light however many boxes there are
        self.assertNotIn("null", page.inner_text("#panel-storage").lower().replace("not reported", ""))  # no stray null from an empty slot

    def test_boxes_come_a_page_at_a_time_and_every_one_is_reachable(self):
        page = self.storage()
        page.click("#panel-storage .stor-controls button[aria-controls=stor-list]")
        shown = lambda: page.locator("#stor-list tbody tr").count()
        total = int(page.inner_text("#panel-storage [data-group=storage]").split("(")[1].rstrip(")"))
        self.assertEqual(shown(), 25)
        self.assertIn("Showing 25 of %d." % total, page.inner_text("#stor-list"))
        self.assertNotIn("null", page.inner_text("#stor-list"))
        while page.locator("#stor-list [data-more=boxes]").count():
            page.click("#stor-list [data-more=boxes]")
            self.assertEqual(page.evaluate("document.activeElement.tagName"), "TR")  # focus lands on the first new row, not on <body>
        self.assertEqual(shown(), total)
        self.assertEqual(self.problems, [])

    def test_a_search_finds_boxes_by_name_or_by_an_item_inside_and_opens_the_folded_list(self):
        page = self.storage()
        page.fill("#stor-q", "silo 05")
        self.assertEqual(page.locator("#stor-list tbody tr").count(), 1)  # opened by the search
        self.assertIn("Silo 05", page.inner_text("#stor-list"))
        # opening a box found by its own name must show ALL its lines, not the lines that match the search
        page.fill("#stor-q", "silo 05")
        page.click("#stor-list tbody button:has-text('Open')")
        card = page.inner_text("#stor-box-card")
        self.assertNotIn("No item in this list matches", card)
        self.assertGreater(page.locator("#stor-box-card tbody tr").count(), 0)
        page.fill("#stor-q", "spicemelange")  # an item id, searched in every box
        n = page.locator("#stor-list tbody tr").count()
        self.assertTrue(0 < n < 40, n)  # some boxes, not all of them
        self.assertIn("match", page.inner_text("#panel-storage .stor-count"))
        page.fill("#stor-q", "zzzz")
        self.assertIn("No container or item matches", page.inner_text("#stor-list"))
        page.fill("#stor-q", "")
        self.assertEqual(page.locator("#stor-list tbody tr").count(), 25)  # the list stays open once the search opened it

    def test_the_sorts_order_the_boxes_and_the_search_keeps_its_focus_while_typing(self):
        page = self.storage()
        page.click("#panel-storage .stor-controls button[aria-controls=stor-list]")
        names = lambda: page.eval_on_selector_all("#stor-list tbody th .stor-name > span", "l => l.map(e => e.textContent)")
        page.click("#panel-storage .seg[aria-label='Sort containers'] button:has-text('Name')")
        self.assertEqual(names(), sorted(names(), key=str.lower))
        page.click("#panel-storage .seg[aria-label='Sort containers'] button:has-text('Most rows')")
        counts = page.eval_on_selector_all("#stor-list tbody tr td:nth-child(3)", "l => l.map(e => Number(e.textContent.replace(/[^0-9]/g, '')))")
        self.assertEqual(counts, sorted(counts, reverse=True))
        page.focus("#stor-q")
        page.keyboard.type("sto")
        self.assertEqual(page.eval_on_selector("#stor-q", "e => e === document.activeElement"), True)  # the box is not drawn again under the typing

    def test_an_opened_box_and_a_long_cargo_hold_show_a_page_of_items_with_a_search(self):
        page = self.storage()
        page.click("#panel-storage .stor-controls button[aria-controls=stor-list]")
        page.click("#stor-list [data-box]")
        self.assertIn("INVENTORY:", page.inner_text("#stor-box-h").upper())
        page.click("#panel-storage [data-veh='0']")  # 90 lines in the first hold
        hold = page.locator("#stor-hold-card")
        self.assertEqual(hold.locator("tbody tr").count(), 50)
        hold.locator("[data-more=items]").click()
        self.assertEqual(hold.locator("tbody tr").count(), 90)
        hold.locator("input[name=find-item]").fill("extra1")
        self.assertGreater(hold.locator("tbody tr").count(), 0)
        self.assertLess(hold.locator("tbody tr").count(), 20)

    def test_the_counts_are_rows_stacks_and_total_quantity_never_items_and_big_numbers_have_separators(self):
        page = self.storage()
        text = page.inner_text("#panel-storage")
        self.assertNotIn("item lines", text)
        for expected in ("Item rows in containers", "Stacks in containers", "Total quantity", "415 item rows", "stacks", "total quantity"):
            self.assertIn(expected.upper(), text.upper())
        tiles = page.inner_text("#panel-storage .tiles").replace("\n", " ")
        self.assertRegex(tiles, r"981")  # 415 + 529 + 37 rows over the three bases
        self.assertRegex(tiles, r"\d{1,3}(,\d{3})+")  # stacks and total quantity read with thousands separators
        page.fill("#stor-q", "silo 00")
        page.click("#stor-list tbody button:has-text('Open')")
        head = page.eval_on_selector_all("#stor-list thead th", "l => l.map(e => e.textContent.trim())")
        self.assertEqual(head, ["Container", "Type", "Rows", "Stacks", "Total quantity"])
        box = page.inner_text("#stor-box-card")
        self.assertIn("767,872", box)
        self.assertIn("3,458,829", box)
        self.assertNotRegex(box, r"767872|3458829")
        self.assertEqual(self.problems, [])

    def test_the_widest_numbers_do_not_make_the_phone_scroll_sideways(self):
        page = self.storage(width=390)
        page.click("#panel-storage .stor-controls button[aria-controls=stor-list]")
        page.fill("#stor-q", "silo 00")
        page.click("#stor-list tbody button:has-text('Open')")
        self.assertIn("767,872", page.inner_text("#stor-box-card"))
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), page.evaluate("document.documentElement.clientWidth"))
        for region in page.query_selector_all("#panel-storage .scroll-x"):  # a table wider than the phone scrolls inside its own region and can be reached by keyboard
            if region.evaluate("e => e.scrollWidth > e.clientWidth"):
                page.wait_for_function("e => e.getAttribute('tabindex') === '0'", arg=region, timeout=2000)

    def test_the_big_storage_opens_and_the_tab_draws_in_time(self):
        t0 = time.perf_counter()
        page = self.storage()
        opened = time.perf_counter() - t0  # page load, the dataset, the switch to it and the Storage tab drawn
        t1 = time.perf_counter()
        page.click("#panel-storage .stor-controls button[aria-controls=stor-list]")  # unfold: 25 boxes
        page.wait_for_selector("#stor-list tbody tr")
        unfold = time.perf_counter() - t1
        t2 = time.perf_counter()
        page.fill("#stor-q", "spicemelange")  # a search over ~1,000 rows
        page.wait_for_selector("#panel-storage .stor-count:has-text('match')")
        search = time.perf_counter() - t2
        print("big storage (169 boxes, 981 rows): open %.2fs, unfold %.2fs, search %.2fs" % (opened, unfold, search))
        self.assertLess(opened, 8.0)
        self.assertLess(unfold, 1.5)
        self.assertLess(search, 1.5)
        self.assertEqual(self.problems, [])

    def test_the_other_bases_open_and_the_phone_does_not_scroll_sideways(self):
        page = self.storage(width=390)
        page.click("#panel-storage table tbody tr:has-text('Mid base') button")
        self.assertIn("67 containers", page.inner_text("#panel-storage .stor-summary"))
        page.click("#panel-storage table tbody tr:has-text('Small base') button")
        self.assertIn("6 containers", page.inner_text("#panel-storage .stor-summary"))
        self.assertGreater(page.locator("#stor-list tbody tr").count(), 0)  # a small base is not folded
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), page.evaluate("document.documentElement.clientWidth"))



def real_size():
    """The operator's own dataset in size and shape (about 1 MB): the 981 storage rows, 998 research rows, 452 of 954 recipes, 230 of 279 building sets,
    2,000 journey nodes in four groups and the carried items. Names are invented; the numbers are the live counts."""
    data = big_storage()
    player = data["player"]
    cats = ["Water Discipline", "Combat", "Construction", "Exploration", "Vehicles", "Augmentations", "Uniques", "Essentials"]
    states = ["Purchased", "ManuallyLocked", "NotPurchased"]
    player["research"] = {"total": 1400, "purchased": 310, "missingUnlock": 12, "truncated": False, "rows": [
        {"key": "Research_Item%04d" % i, "name": "Research item number %d of the tree" % i, "category": cats[i % 8], "group": "Group %d" % (i % 17), "type": "Item",
         "state": states[i % 3], "isNew": i % 29 == 0, "unlocked": i % 3 == 0} for i in range(998)]}
    player["crafting"] = {"total": 954, "unlocked": 452, "truncated": False, "rows": [
        {"recipe": "Recipe_Thing%04d" % i, "name": "Crafted thing number %d" % i, "category": [c for c in cats if c not in ("Augmentations", "Uniques")][i % 6], "source": "Schematics", "quality": i % 4} for i in range(452)]}
    player["buildingSets"] = {"total": 279, "owned": 230, "pending": 0, "truncated": False, "rows": [
        {"item": "BuildingSet_Set%03d" % i, "name": "Building set number %d" % i, "group": "Group %d" % (i % 9), "status": "Owned"} for i in range(230)]}
    player["inventory"] = {"maxSlots": 105, "maxVolume": 4000, "truncated": False, "rows": [
        {"item": ITEM_POOL[i % len(ITEM_POOL)], "name": "Carried thing %d" % i, "kind": "Backpack", "slot": i, "quantity": 1 + i, "quality": i % 3} for i in range(53)]}
    sizes = {"story": 2000, "contract": 1300, "codex": 1300, "tutorial": 200}
    player["journey"] = {g: {"total": n + 50, "complete": n // 2, "truncated": False, "rows": [
        {"key": "%s_%04d" % (g.title(), i), "name": "%s node number %d" % (g.title(), i), "depth": i % 4, "status": ["Complete", "Revealed", "Started"][i % 3], "pendingReward": i % 11 == 0}
        for i in range(n)]} for g, n in sizes.items()}
    return data


class RealSize(Base):
    """First paint and tab building on a dataset the size of the operator's (about 1 MB)."""
    @classmethod
    def setUpClass(cls):
        cls.launch()
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        data = real_size()
        with open(os.path.join(cls.folder, "d1.json"), "w", encoding="utf8") as f:
            json.dump(data, f)
        cls.size = os.path.getsize(os.path.join(cls.folder, "d1.json"))
        with open(os.path.join(SAMPLE, "profile.json"), encoding="utf8") as f:
            profile = json.load(f)
        profile["datasets"] = profile["datasets"][:1]
        with open(os.path.join(cls.folder, "profile.json"), "w", encoding="utf8") as f:
            json.dump(profile, f)
        cls.serve(cls.folder)

    def test_the_sample_is_the_operators_size(self):
        self.assertGreater(self.size, 900000)
        self.assertLess(self.size, 1600000)

    def test_first_paint_is_quick_and_only_the_open_tab_is_built(self):
        started = time.perf_counter()
        page = self.open("")
        page.wait_for_selector("#viewer:not([hidden])", timeout=20000)
        page.wait_for_selector("#panel-landsraad:not([hidden])")
        opened = time.perf_counter() - started
        built = page.eval_on_selector_all("#panels > section", "l => l.filter(e => e.childElementCount > 0).map(e => e.id)")
        self.assertEqual(built, ["panel-landsraad"])  # the other sixteen panels are empty until their tab is opened
        print("real-size dataset (%d KB): first paint %.2fs" % (self.size // 1024, opened))
        self.assertLess(opened, 6.0)
        self.assertEqual(self.problems, [])

    def test_each_big_tab_builds_when_opened_and_pages_its_list(self):
        page = self.open("")
        page.wait_for_selector("#viewer:not([hidden])")
        times = {}
        for tab, rows in (("inventory", 53), ("crafting", 100), ("research", 100), ("sets", 100), ("journey", 100), ("storage", None)):
            began = time.perf_counter()
            page.click("#tab-" + tab)
            page.wait_for_selector("#panel-%s:not([hidden]) table" % tab)
            times[tab] = time.perf_counter() - began
            if rows:
                self.assertLessEqual(page.locator("#panel-%s tbody tr" % tab).count(), rows, tab)  # a page of a list, never every row at once
            self.assertLess(times[tab], 2.0, "%s took %.2f s" % (tab, times[tab]))
        print("real-size dataset: tab opens " + ", ".join("%s %.2fs" % kv for kv in times.items()))
        self.assertEqual(self.problems, [])

    def test_a_link_to_a_tab_that_is_not_built_yet_opens_it(self):
        page = self.open("")
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertEqual(page.eval_on_selector("#panel-storage", "e => e.childElementCount"), 0)  # not built yet
        page.click("#tab-vehicles")
        page.click("#panel-vehicles .item button:has-text('Open storage') >> nth=0")
        self.assertEqual(page.get_attribute("#tab-storage", "aria-selected"), "true")
        self.assertIn("CARGO HOLD:", page.inner_text("#stor-hold-h").upper())  # the tab was built by the link and then asked to show the hold
        self.assertEqual(self.problems, [])

    def test_a_tab_that_cannot_be_drawn_says_so_and_the_row_still_switches(self):
        page = self.open("")
        page.wait_for_selector("#viewer:not([hidden])")
        result = page.evaluate("""async () => {
            const { buildTabs } = await import("./js/tabs.js");
            const row = document.createElement("div"), panels = document.createElement("div");
            document.body.append(row, panels);
            let tries = 0;
            const tabs = buildTabs(row, panels, [{ id: "a", label: "A", render: () => document.createTextNode("first") },
              { id: "b", label: "B", render: () => { tries += 1; throw new Error("bad data"); } }]);
            tabs.select("b", false);
            const out = { selected: row.querySelector("#tab-b").getAttribute("aria-selected"), shownA: !panels.querySelector("#panel-a").hidden, shownB: !panels.querySelector("#panel-b").hidden,
              text: panels.querySelector("#panel-b").textContent };
            tabs.select("a", false); tabs.select("b", false);
            out.tries = tries;
            row.remove(); panels.remove();
            return out;
        }""")
        self.assertEqual((result["selected"], result["shownA"], result["shownB"]), ("true", False, True))
        self.assertIn("could not be drawn", result["text"])
        self.assertEqual(result["tries"], 2)  # a tab that failed is tried again, not left empty for good
        self.problems = [p for p in self.problems if "bad data" not in p]  # the one error this test makes on purpose
        self.assertEqual(self.problems, [])

    def test_the_rails_of_research_and_crafting_are_in_taus_order(self):
        page = self.open("")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#tab-research")
        rail = page.eval_on_selector_all("#panel-research .seg button", "l => l.map(e => e.firstChild.textContent.trim())")
        wanted = ["All", "Water Discipline", "Combat", "Construction", "Exploration", "Vehicles", "Augmentations", "Uniques", "Essentials"]
        self.assertEqual([x for x in rail if x in wanted], wanted)
        page.click("#tab-crafting")
        rail = page.eval_on_selector_all("#panel-crafting .seg button", "l => l.map(e => e.firstChild.textContent.trim())")
        self.assertEqual([x for x in rail if x in wanted], ["All", "Water Discipline", "Combat", "Construction", "Exploration", "Vehicles", "Essentials"])

if __name__ == "__main__":
    unittest.main()
