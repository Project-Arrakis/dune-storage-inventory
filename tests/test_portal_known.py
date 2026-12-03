"""Crafting and Building sets tabs (issue 63, Tau's progress pages), in the page (headless Chromium, the invented sample).

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails.
"""
import json
import os, re, sys, threading, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import serve_page  # noqa: E402


class KnownTabs(unittest.TestCase):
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

    def test_crafting_lists_the_known_recipes_by_category_with_n_of_m(self):
        page = self.open()
        panel = self.go(page, "crafting")
        text = panel.inner_text()
        self.assertRegex(text, r"(?i)recipes known\s*4 of 412")
        self.assertEqual(panel.locator("tbody tr").count(), 4)
        self.assertIn("Stillsuit Body", text)
        self.assertIn("Foundation Basic (name from the game's key)", text)  # the recipe the console gave no name
        self.assertEqual(panel.locator(".seg button").count(), 5)  # All and four categories
        panel.locator(".seg button", has_text="Vehicles").click()
        self.assertEqual(panel.locator("tbody tr").count(), 1)
        self.assertEqual(panel.locator("[role=status]").inner_text(), "1 recipe in Vehicles")  # the count, the group
        self.assertEqual(panel.locator(".seg button", has_text="Vehicles").get_attribute("aria-pressed"), "true")
        panel.locator(".seg button", has_text="All").first.click()
        panel.locator("#craft-q").fill("maula")
        self.assertEqual(panel.locator("tbody tr").count(), 1)
        panel.wait_for_function("document.querySelector('#panel-crafting [role=status]').textContent === '1 recipe, matching \"maula\"'")
        panel.locator("#craft-q").fill("zzz")
        self.assertIn("Nothing matches this filter", panel.inner_text())
        panel.get_by_role("button", name="Clear filter").click()
        self.assertEqual(panel.locator("tbody tr").count(), 4)
        self.assertNotIn("null", panel.inner_text().lower())
        self.assertEqual(self.problems, [])

    def test_building_sets_say_learned_and_pending_with_n_of_m(self):
        page = self.open()
        panel = self.go(page, "sets")
        text = panel.inner_text()
        self.assertRegex(text, r"(?i)sets learned\s*2 of 38")
        self.assertRegex(text, r"(?i)sets pending\s*1")
        rows = panel.locator("tbody tr")
        self.assertEqual(rows.count(), 3)
        by = {rows.nth(i).locator("th").inner_text(): rows.nth(i).inner_text() for i in range(3)}
        self.assertIn("Learned", by["Basic Building Set"])
        self.assertIn("Pending", by["Atreides Building Set"])
        self.assertEqual(self.problems, [])

    def test_a_long_list_is_paged_and_a_cut_one_says_so(self):
        def many(p):
            p["crafting"]["rows"] = [{"recipe": "R%d" % i, "name": "Recipe %d" % i, "category": "Combat"} for i in range(250)]
            p["crafting"]["truncated"] = True
            p["crafting"]["unlocked"] = 250
        page = self.open(many)
        panel = self.go(page, "crafting")
        self.assertEqual(panel.locator("tbody tr").count(), 100)
        self.assertIn("cut at its limit", panel.inner_text())
        self.assertRegex(panel.inner_text(), r"(?i)recipes known\s*250 of 412")
        panel.get_by_role("button", name="Show more").click()
        panel.get_by_role("button", name="Show more").click()
        self.assertEqual(panel.locator("tbody tr").count(), 250)
        self.assertTrue(panel.get_by_role("button", name="Show more").is_hidden())
        self.assertNotEqual(page.evaluate("document.activeElement.tagName"), "BODY")  # focus did not drop to the top of the page

    def test_a_copy_without_the_sections_says_it_does_not_know_and_an_empty_answer_says_none(self):
        def strip(p):
            p.pop("crafting", None)
            p.pop("buildingSets", None)
        page = self.open(strip)
        self.assertIn("does not list which recipes", self.go(page, "crafting").inner_text())
        self.assertIn("does not say which building sets", self.go(page, "sets").inner_text())
        def empty(p):
            p["crafting"] = {"total": 10, "unlocked": 0, "truncated": False, "rows": []}
        page = self.open(empty)
        text = self.go(page, "crafting").inner_text()
        self.assertIn("No recipe is unlocked", text)
        self.assertRegex(text, r"(?i)recipes known\s*0 of 10")
        self.assertEqual(self.problems, [])

    def test_a_count_the_data_lacks_is_not_reported_not_recounted(self):
        def lack(p):
            for k in ("unlocked",):
                p["crafting"].pop(k, None)
            p["buildingSets"].pop("pending", None)
            p["crafting"]["rows"].append({"recipe": "Recipe_Odd", "category": "all"})
            p["crafting"]["rows"].append({"name": ""})
        page = self.open(lack)
        panel = self.go(page, "crafting")
        self.assertRegex(panel.inner_text(), r"(?i)recipes known\s*not reported")
        self.assertIn("1 entry in this copy had no name or key", panel.inner_text())
        self.assertEqual(panel.locator(".seg button").count(), 6)  # a category called "all" is its own button, not the All button
        panel.locator(".seg button").filter(has_text=re.compile(r"^all\s")).click()  # lower case: the category, not the All button
        self.assertEqual(panel.locator("tbody tr").count(), 1)
        self.assertRegex(self.go(page, "sets").inner_text(), r"(?i)sets pending\s*not reported")
        self.assertEqual(self.problems, [])

    def test_the_source_and_category_columns_are_still_there_on_a_phone(self):
        page = self.open(width=390)
        panel = self.go(page, "crafting")
        self.assertTrue(panel.locator("thead th", has_text="Source").is_visible())
        self.assertTrue(panel.locator("thead th", has_text="Category").is_visible())
        self.assertTrue(self.go(page, "sets").locator("thead th", has_text="Group").is_visible())

    def test_research_lists_what_the_character_has_with_tau_states(self):
        page = self.open()
        panel = self.go(page, "research")
        text = panel.inner_text()
        self.assertRegex(text, r"(?i)research purchased\s*3 of 150")
        self.assertRegex(text, r"(?i)purchased, unlock missing\s*1")
        rows = panel.locator("tbody tr")
        self.assertEqual(rows.count(), 3)
        by = {rows.nth(i).locator("th").inner_text(): rows.nth(i).inner_text() for i in range(3)}
        self.assertIn("Unlocked", by["Stillsuit Mk1"])
        self.assertIn("Purchased, unlock missing", by["Sandbike Engine"])
        self.assertIn("(new)", by["Sandbike Engine"])
        self.assertIn("Water Sealing (name from the game's key)", text)
        panel.locator(".seg button", has_text="Vehicles").click()
        self.assertEqual(panel.locator("tbody tr").count(), 1)
        self.assertEqual(self.problems, [])

    def test_journey_lists_progressed_nodes_by_group_indented_with_reward_pending(self):
        page = self.open()
        panel = self.go(page, "journey")
        text = panel.inner_text()
        self.assertRegex(text, r"(?i)story complete\s*2 of 40")
        self.assertRegex(text, r"(?i)codex complete\s*0 of 30")
        self.assertEqual(panel.locator(".seg button").count(), 4)  # All, Story, Contract, Tutorial (Codex has nothing progressed)
        self.assertEqual(panel.locator("tbody tr").count(), 5)
        self.assertIn("Complete, reward pending", text)
        self.assertIn("Revealed", text)
        depth = page.eval_on_selector_all("#panel-journey tbody th > span", "els => els.map(e => e.className)")
        self.assertIn("depth-1", depth)
        self.assertIn("depth-2", depth)
        panel.locator(".seg button", has_text="Story").click()
        self.assertEqual(panel.locator("tbody tr").count(), 3)
        self.assertEqual(panel.locator("[role=status]").inner_text(), "3 nodes in Story")
        self.assertEqual(self.problems, [])

    def test_journey_without_a_group_says_not_reported_and_a_deep_long_name_keeps_its_indent_on_a_phone(self):
        def odd(p):
            del p["journey"]["codex"]
            p["journey"]["story"]["rows"].append({"name": "A very long node name that wraps over several lines on a narrow phone screen", "key": "S_Long", "depth": 6, "status": "Revealed"})
        page = self.open(odd, width=390)
        panel = self.go(page, "journey")
        self.assertRegex(panel.inner_text(), r"(?i)codex complete\s*not reported")
        self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
        self.assertIn("Level 7", panel.locator("tbody th .sr", has_text="Level 7").text_content())
        self.assertEqual(page.eval_on_selector("#panel-journey tbody th .depth-6", "e => getComputedStyle(e).display"), "block")
        self.assertEqual(self.problems, [])

    def test_a_long_journey_is_paged(self):
        def many(p):
            p["journey"]["story"]["rows"] = [{"name": "Node %d" % i, "key": "N%d" % i, "depth": i % 4, "status": "Complete"} for i in range(250)]
            p["journey"]["story"]["truncated"] = True
        page = self.open(many)
        panel = self.go(page, "journey")
        self.assertEqual(panel.locator("tbody tr").count(), 100)
        self.assertIn("Story was cut at its limit", panel.inner_text())
        panel.get_by_role("button", name="Show more").click()
        panel.get_by_role("button", name="Show more").click()
        self.assertEqual(panel.locator("tbody tr").count(), 252)  # 250 story nodes, the contract and tutorial ones
        self.assertTrue(panel.get_by_role("button", name="Show more").is_hidden())

    def test_a_copy_without_research_or_journey_says_it_does_not_list_them(self):
        def strip(p):
            p.pop("research", None)
            p.pop("journey", None)
        page = self.open(strip)
        self.assertIn("does not list this character's research", self.go(page, "research").inner_text())
        self.assertIn("does not list this character's journey", self.go(page, "journey").inner_text())
        self.assertEqual(self.problems, [])

    def test_no_sideways_scroll_on_a_phone_and_no_write_control(self):
        page = self.open(width=390)
        for tab in ("crafting", "sets", "research", "journey"):
            panel = self.go(page, tab)
            self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"), tab)
            # a table that does not fit scrolls inside its own labelled region (which is then a tab stop), never the page
            region = panel.locator(".scroll-x").first
            if region.evaluate("e => e.scrollWidth > e.clientWidth"):
                for _ in range(40):  # the size watcher sets it a moment after the table is drawn
                    if region.get_attribute("tabindex") == "0":
                        break
                    page.wait_for_timeout(50)
                self.assertEqual(region.get_attribute("tabindex"), "0", tab)
            for label in ("Craft", "Unlock", "Grant", "Remove", "Delete"):
                self.assertEqual(panel.get_by_role("button", name=label).count(), 0, label)


if __name__ == "__main__":
    unittest.main()
