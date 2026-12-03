"""Cold, Sunstroke and Ice in backpack on the Player summary, in the page (headless Chromium, the invented sample). The wording is Tau's.

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails.
"""
import json
import os, sys, threading, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import serve_page  # noqa: E402

FIELDS = ["iceBackpack", "coldLevel", "maxColdLevel", "maxColdLevelEstimated", "frostbiteStage", "frostbiteStageName", "frostbiteStacks",
          "frostbiteThresholds", "heatExhaustion", "maxHeatExhaustion", "sunstroke"]


class SummaryVitals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
            playwright = sync_playwright().start()
            cls.addClassCleanup(playwright.stop)
            cls.browser = playwright.chromium.launch(timeout=60000)
        except Exception as e:
            if os.environ.get("REQUIRE_PAGE_TESTS"):
                raise
            raise unittest.SkipTest("no headless browser: %s" % str(e).strip().split("\n")[0])
        cls.addClassCleanup(cls.browser.close)
        server = serve_page.make_server(os.path.join(ROOT, "no-such-page.html"), port=0, portal_data=os.path.join(ROOT, "no-such-folder"))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.base = "http://localhost:%d/portal/" % server.server_port

    def open(self, change=None, width=1280):
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        self.addCleanup(page.close)
        self.problems = []
        page.on("console", lambda m: self.problems.append(m.text) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        if change:
            with open(os.path.join(ROOT, "portal", "sample", "d1.json"), encoding="utf-8") as f:
                d1 = json.load(f)
            change(d1["player"]["console"])
            page.route("**/sample/d1.json", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(d1)))
        page.goto(self.base + "#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        return page

    def tiles(self, page):
        return page.eval_on_selector_all("#summary .tile", "els => els.map(e => [e.querySelector('.tile-label').textContent, e.querySelector('.tile-value').childNodes[0].textContent])")

    def test_the_tiles_are_worded_as_tau_words_them_and_sit_where_tau_puts_them(self):
        page = self.open()
        tiles = self.tiles(page)
        labels = [t[0] for t in tiles]
        by = dict(tiles)
        self.assertEqual(by["Cold"], "41.5 (Cold), 2 frostbite stacks")
        self.assertEqual(by["Sunstroke"], "12.0 of 100, not active")
        self.assertEqual(by["Ice in backpack"], "4,210")
        self.assertEqual(labels[labels.index("Hydration") + 1:labels.index("Hydration") + 3], ["Cold", "Sunstroke"])
        self.assertEqual(labels[labels.index("Solaris in backpack") + 1], "Ice in backpack")
        self.assertEqual(self.problems, [])

    def test_the_estimate_note_is_in_the_page_as_text_not_only_as_a_hover(self):
        for width in (1280, 390):
            page = self.open(width=width)
            cold = page.locator("#summary .tile", has_text="Cold").first
            # the note is printed under the tiles (visible, so a phone reads it) and is also the hover title, as in Tau
            notes = page.locator("#summary .tile-notes li")
            self.assertEqual(notes.count(), 2)
            cold_note = notes.nth(0).inner_text()
            self.assertIn("Estimate: the stage is guessed from the saved level", cold_note)
            self.assertIn("Cold from 33, Deep Cold from 70, Frostbite from 100", cold_note)
            self.assertTrue(notes.nth(0).is_visible())
            self.assertTrue(cold_note.lower().startswith("cold: estimate"))
            self.assertIn("Estimate: the stage is guessed", cold.locator(".tile-value").get_attribute("title"))
            self.assertIn("the 100 is the value in the game", notes.nth(1).inner_text())
            self.assertEqual(page.locator("#summary .tile .sr").count(), 0)
            self.assertIsNone(page.locator("#summary .tile", has_text="Ice in backpack").first.locator(".tile-value").get_attribute("title"))

    def test_a_copy_without_the_new_fields_names_them_as_not_reported_and_shows_no_zero(self):
        def strip(c):
            for k in FIELDS:
                c.pop(k, None)
        page = self.open(strip)
        labels = [t[0] for t in self.tiles(page)]
        for label in ("Cold", "Sunstroke", "Ice in backpack"):
            self.assertNotIn(label, labels)
        self.assertRegex(page.inner_text("#summary"), r"Not reported in this copy: .*Cold.*Sunstroke.*Ice in backpack")
        self.assertEqual(self.problems, [])

    def test_a_cold_level_alone_shows_no_stage_word_and_no_note_and_a_missing_flag_adds_no_text(self):
        def partial(c):
            for k in FIELDS:
                c.pop(k, None)
            c.update({"coldLevel": 0, "iceBackpack": 0, "heatExhaustion": 0})
        page = self.open(partial)
        by = dict(self.tiles(page))
        self.assertEqual(by["Cold"], "0.0")
        self.assertEqual(by["Sunstroke"], "0.0 of 100")  # no flag in the data: no "not active"
        self.assertEqual(by["Ice in backpack"], "0")
        self.assertIsNone(page.locator("#summary .tile", has_text="Cold").first.locator(".tile-value").get_attribute("title"))  # no stage word, no note
        self.assertEqual(page.locator("#summary .tile-notes li").count(), 1)  # only Sunstroke's, whose data has a bar value


if __name__ == "__main__":
    unittest.main()
