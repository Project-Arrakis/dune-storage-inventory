"""The portal page, run in headless Chromium against the real serve_page routes and the invented sample data.

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails.
"""
import os, sys, threading, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import serve_page  # noqa: E402


class PortalPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
            playwright = sync_playwright().start()
            cls.addClassCleanup(playwright.stop)
            cls.browser = playwright.chromium.launch(timeout=60000)
        except Exception as e:  # not installed, or no browser for it
            if os.environ.get("REQUIRE_PAGE_TESTS"):
                raise
            raise unittest.SkipTest("no headless browser: %s" % str(e).strip().split("\n")[0])
        cls.addClassCleanup(cls.browser.close)
        server = serve_page.make_server(os.path.join(ROOT, "no-such-page.html"), port=0,
                                        portal_data=os.path.join(ROOT, "no-such-folder"))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.base = "http://localhost:%d/portal/" % server.server_port

    def open(self, suffix="", width=1280):
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        self.addCleanup(page.close)
        self.problems, self.requests = [], []
        page.on("console", lambda m: self.problems.append(m.text) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        page.on("request", lambda r: self.requests.append(r.url))
        page.goto(self.base + suffix)
        return page

    def test_the_sample_shows_all_characters_and_switches_to_one(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertEqual(page.inner_text("#character-name"), "All characters")
        self.assertEqual(page.eval_on_selector_all("[role=tab]", "els => els.map(e => e.textContent)"), ["Currency", "Guilds"])
        pressed = "els => els.filter(e => e.getAttribute('aria-pressed') === 'true').map(e => e.dataset.pick)"
        self.assertEqual(page.eval_on_selector_all("#switch button", pressed), ["all"])
        page.click("#switch button[data-pick=d1]")
        self.assertEqual(page.inner_text("#character-name"), "Test Wanderer")
        self.assertEqual(page.locator("[role=tab]").count(), 9)
        self.assertEqual(page.eval_on_selector_all("#switch button", pressed), ["d1"])
        self.assertIn("Showing Test Wanderer", page.inner_text("#live"))
        self.assertEqual(self.problems, [])  # a policy violation or a script error would show here

    def test_currency_and_guilds_show_what_the_sample_holds(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        text = page.inner_text("#panel-currency")
        for expected in ("1,284,300", "96,500", "18,250", "1,399,050", "never added together", "Items are not valued", "Wanderer family"):
            self.assertIn(expected, text)
        page.click("#tab-guilds")
        self.assertEqual(page.locator("#panel-guilds article.guild").count(), 2)  # Dust Walkers (two characters) and Harko Raiders
        guild_text = page.inner_text("#panel-guilds")
        self.assertIn("Test Wanderer (Leader)", guild_text)
        self.assertIn("Test Alt", guild_text)
        self.assertNotIn("Test Alt (", guild_text)  # this character's console gives no role, so none is shown for it
        self.assertTrue(page.eval_on_selector("#panel-guilds details", "d => !d.open"))  # other players' names stay folded
        self.assertNotIn("Sample Smith", page.locator("#panel-guilds").first.inner_text().split("Member list")[0].replace("Sample Smith (you)", ""))
        self.assertEqual(self.problems, [])

    def test_the_character_tabs_show_bases_vehicles_skills_and_specializations(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-bases")
        text = page.inner_text("#panel-bases")
        for expected in ("Windtrap Ridge", "Sietch Annex", "0 d 5 h 40 m", "2,400 of 6,000 (40%)", "GENERATOR RUNTIME"):
            self.assertIn(expected, text)
        page.click("#tab-vehicles")
        self.assertIn("20%", page.inner_text("#panel-vehicles"))
        page.click("#tab-skills")
        text = page.inner_text("#panel-skills")
        for expected in ("SKILLS WITH A RANK", "3 of 5", "Assault Seeker", "3 of 3", "ABILITY SKILLS", "PASSIVE SKILLS"):
            self.assertIn(expected, text)
        page.click("#tab-specializations")
        text = page.inner_text("#panel-specializations")
        for expected in ("Combat", "4 of 41", "5,400", "UNSPENT SKILL POINTS"):
            self.assertIn(expected, text)
        self.assertEqual(page.locator("#panel-server").inner_text().count("Coming soon"), 1)  # the rest is still to come
        self.assertEqual(self.problems, [])

    def test_the_landsraad_tab_shows_the_board_and_says_when_it_cannot_know_your_part(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-landsraad")
        text = page.inner_text("#panel-landsraad")
        for expected in ("TERM 52, AT A GLANCE", "TOP TIER", "TIERS REACHED", "Example Atrea", "Taken: Atreides", "2,600", "3 of 5", "ENDS", "(300 to go)"):
            self.assertIn(expected, text)
        page.click("#switch button[data-pick=d3]")
        page.click("#tab-landsraad")
        text = page.inner_text("#panel-landsraad")
        self.assertIn("Not available from this server", text)
        self.assertIn("has no way to say what your character contributed", text)
        self.assertNotIn("TOP TIER", text)
        self.assertIn("5 tiers, top 2,000", text)
        self.assertNotIn("NEXT REWARD", text)  # nothing to count a reward against
        self.assertEqual(self.problems, [])

    def test_the_market_tab_shows_the_exchange_and_says_when_it_cannot_know_your_listings(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-market")
        text = page.inner_text("#panel-market")
        for expected in ("EXCHANGE, AT A GLANCE", "BUYBACK BOT", "60% of lowest price", "YOUR LISTINGS", "Example Plasteel Plate", "Items on the exchange: 6", "Sold"):
            self.assertIn(expected, text)
        page.click("#switch button[data-pick=d3]")
        page.click("#tab-market")
        text = page.inner_text("#panel-market")
        self.assertIn("does not say which listings are yours", text)
        self.assertNotIn("You have nothing for sale", text)
        self.assertIn("Not available from this server", text)
        self.assertIn("NOT REPORTED", text.upper())  # the bot's settings are not reported on this sample
        self.assertIn("Items on the exchange: showing 6 of 300", text)
        self.assertEqual(self.problems, [])

    def test_a_console_only_character_says_what_its_source_does_not_report(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d3]")
        page.click("#tab-bases")
        text = page.inner_text("#panel-bases")
        self.assertIn("Alt's Outpost", text)
        self.assertIn("Water is not in this copy for any base", text)
        page.click("#tab-vehicles")
        text = page.inner_text("#panel-vehicles")
        self.assertIn("88% est.", text)
        self.assertIn("Not reported", text)  # a container has no fuel figure, and that is not 0%
        self.assertNotIn("0%", text.replace("100%", "").replace("50%", "").replace("88%", "").replace("35%", ""))
        self.assertEqual(self.problems, [])

    def test_an_alert_in_the_all_view_opens_that_characters_tab(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("button[data-go=vehicles] >> nth=0")
        self.assertEqual(page.inner_text("#character-name"), "Test Wanderer")
        self.assertEqual(page.evaluate("document.activeElement.id"), "tab-vehicles")

    def test_the_page_asks_only_its_own_server_for_files_it_ships_or_the_profile(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        own = self.base[:self.base.index("/portal/")]
        self.assertTrue(all(u.startswith(own + "/portal/") for u in self.requests), self.requests)
        self.assertEqual({u.rsplit("/", 1)[1] for u in self.requests if "/sample/" in u}, {"profile.json", "d1.json", "d2.json", "d3.json"})

    def test_with_no_data_yet_it_says_what_to_run_and_is_not_an_error(self):
        page = self.open()
        page.wait_for_selector("#empty:not([hidden])")
        self.assertIn("fetch_servers.py", page.inner_text("#empty"))
        self.assertEqual(page.inner_text("#load-error"), "")
        self.assertTrue(page.is_hidden("#viewer"))


if __name__ == "__main__":
    unittest.main()
