"""Inventory and Reputation tabs (issue 63, Tau's Character pages), in the page (headless Chromium, the invented sample).

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails.
"""
import json
import os, sys, threading, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import serve_page  # noqa: E402


class CarriedTabs(unittest.TestCase):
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
            change(d1["player"])
            page.route("**/sample/d1.json", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(d1)))
        page.goto(self.base + "#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        return page

    def go(self, page, tab):
        page.click("#tab-%s" % tab)
        page.wait_for_selector("#panel-%s:not([hidden])" % tab)
        return page.locator("#panel-%s" % tab)

    def test_the_tabs_follow_landsraad_in_taus_order(self):
        page = self.open()
        labels = page.eval_on_selector_all("#tablist [role=tab]", "els => els.map(e => e.textContent)")
        self.assertEqual(labels[:7], ["Landsraad", "Inventory", "Reputation", "Crafting", "Research", "Building sets", "Skills"])

    def test_the_inventory_lists_what_is_carried_by_group_and_filters(self):
        page = self.open()
        panel = self.go(page, "inventory")
        text = panel.inner_text()
        self.assertRegex(text, r"(?i)backpack slots\s*3 of 40")
        self.assertEqual(panel.locator("tbody tr").count(), 6)
        self.assertIn("Processed Ice", text)
        self.assertIn("4,210", text)
        self.assertIn("410 of 500 (82%)", text)
        self.assertIn("(name from the game's key)", text)  # the item without a console name
        self.assertNotIn("null", text.lower())
        self.assertNotIn("undefined", text.lower())
        self.assertEqual(panel.locator(".seg button").count(), 5)  # All and the four groups
        character = panel.locator(".seg button", has_text="Character")
        character.click()
        self.assertEqual(panel.locator("tbody tr").count(), 1)  # the worn gear alone
        self.assertEqual(character.get_attribute("aria-pressed"), "true")
        self.assertEqual(panel.locator(".seg button", has_text="All").first.get_attribute("aria-pressed"), "false")
        self.assertEqual(panel.locator("[role=status]").inner_text(), "1 item")  # the result is announced
        loadout = panel.locator(".seg button", has_text="Loadout")
        loadout.click()
        self.assertEqual(panel.locator("tbody tr").count(), 1)  # the pistol, kept apart from the worn gear (issue 202)
        self.assertIn("Maula Pistol", panel.locator("tbody").inner_text())
        panel.locator(".seg button", has_text="All").first.click()
        panel.locator("#inv-q").fill("pistol")
        self.assertEqual(panel.locator("tbody tr").count(), 1)
        panel.wait_for_function("document.querySelector('#panel-inventory [role=status]').textContent === '1 item'")
        panel.locator("#inv-q").fill("zzz")
        self.assertIn("Nothing matches this filter", panel.inner_text())
        panel.get_by_role("button", name="Clear filter").click()
        self.assertEqual(panel.locator("tbody tr").count(), 6)
        self.assertEqual(panel.locator("#inv-q").input_value(), "")
        self.assertEqual(self.problems, [])

    def test_a_long_list_is_paged(self):
        def many(p):
            p["inventory"]["rows"] = [{"item": "Item%d" % i, "name": "Thing %d" % i, "stacks": 1, "slot": i, "kind": "Backpack"} for i in range(250)]
            p["inventory"]["truncated"] = True
        page = self.open(many)
        panel = self.go(page, "inventory")
        self.assertEqual(panel.locator("tbody tr").count(), 100)
        self.assertIn("100 of 250 shown", panel.inner_text())
        panel.get_by_role("button", name="Show more").click()
        self.assertEqual(panel.locator("tbody tr").count(), 200)
        panel.get_by_role("button", name="Show more").click()
        self.assertEqual(panel.locator("tbody tr").count(), 250)
        self.assertTrue(panel.get_by_role("button", name="Show more").is_hidden())
        self.assertIn("cut at its limit", panel.inner_text())

    def test_reputation_marks_the_summarys_faction_and_labels_the_rank_as_an_estimate(self):
        page = self.open()
        panel = self.go(page, "reputation")
        rows = panel.locator("tbody tr")
        self.assertEqual(rows.count(), 4)
        first = rows.nth(0).inner_text()
        self.assertIn("Atreides (your faction)", first)
        self.assertIn("8,450", first)
        self.assertIn("4 (estimated)", first)
        smugglers = [rows.nth(i).inner_text() for i in range(rows.count()) if "Smugglers" in rows.nth(i).inner_text()][0]
        self.assertIn("Not reported", smugglers)  # no reputation figure: not 0
        fremen = [rows.nth(i).inner_text() for i in range(rows.count()) if "Fremen" in rows.nth(i).inner_text()][0]
        self.assertIn("\t0\t", fremen)  # a stated 0 is a 0
        self.assertNotIn("Not reported", fremen.replace("Rank limit", ""))
        self.assertIn("Your faction is Atreides", panel.inner_text())
        self.assertEqual(self.problems, [])

    def test_reputation_says_when_no_faction_is_marked(self):
        page = self.open(lambda p: p["overview"].__setitem__("faction", "Unassigned"))
        panel = self.go(page, "reputation")
        self.assertNotIn("(your faction)", panel.inner_text())
        self.assertIn("none is marked", panel.inner_text())

    def test_a_cut_list_says_its_counts_are_lower_bounds_and_the_last_show_more_keeps_focus_on_the_page(self):
        def many(p):
            p["inventory"]["rows"] = [{"item": "I%d" % i, "name": "Thing %d" % i, "stacks": 1, "slot": i, "kind": "Backpack"} for i in range(150)]
            p["inventory"]["truncated"] = True
        page = self.open(many)
        panel = self.go(page, "inventory")
        text = panel.inner_text()
        self.assertRegex(text, r"(?i)backpack slots\s*at least 150 of 40")
        self.assertIn("lower bounds", text)
        panel.get_by_role("button", name="Show more").click()
        self.assertTrue(panel.get_by_role("button", name="Show more").is_hidden())
        self.assertNotEqual(page.evaluate("document.activeElement.tagName"), "BODY")  # focus did not drop to the top of the page

    def test_a_copy_without_the_sections_says_so(self):
        def strip(p):
            p.pop("inventory", None)
            p.pop("reputation", None)
        page = self.open(strip)
        self.assertIn("no list of what this character carries", self.go(page, "inventory").inner_text())
        self.assertIn("no faction reputation", self.go(page, "reputation").inner_text())
        self.assertEqual(self.problems, [])

    def test_no_sideways_scroll_on_a_phone_and_no_write_control(self):
        page = self.open(width=390)
        for tab in ("inventory", "reputation"):
            panel = self.go(page, tab)
            self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"), tab)
            # a table that does not fit scrolls inside its own labelled region (which is then a tab stop), never the page; fonts differ between machines
            region = panel.locator(".scroll-x").first
            if region.evaluate("e => e.scrollWidth > e.clientWidth"):
                for _ in range(40):  # the size watcher sets it a moment after the table is drawn
                    if region.get_attribute("tabindex") == "0":
                        break
                    page.wait_for_timeout(50)
                self.assertEqual(region.get_attribute("tabindex"), "0", tab)
            for label in ("Repair", "Give", "Add augment", "Set", "Delete"):
                self.assertEqual(panel.get_by_role("button", name=label).count(), 0, label)


if __name__ == "__main__":
    unittest.main()
