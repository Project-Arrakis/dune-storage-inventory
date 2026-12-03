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
    player["carePackages"]["history"] = [{"timestamp": "2026-11-%02dT10:00:00+00:00" % (1 + i % 28), "status": "delivered", "kitName": "Invented kit %d" % i, "summary": "Delivered"} for i in range(count)]
    return data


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
        for tab in ("bases", "vehicles", "skills", "map", "market", "activity", "server", "landsraad", "specializations"):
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
