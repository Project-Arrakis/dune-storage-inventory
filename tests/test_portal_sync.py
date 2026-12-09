"""The update banner on the page (issue 104): what the page says while a newer snapshot is being made, how it polls, and what it never does.
The profile is the real sample profile with a `sync` added, served through page.route; time is Playwright's fake clock, so no test waits 20 seconds.

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails.
"""
import json
import os, sys, threading, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import serve_page  # noqa: E402

SNAP = "2026-11-30T14:32:00+00:00"
NEWER = "2026-12-03T09:15:00+00:00"
with open(os.path.join(ROOT, "portal", "sample", "profile.json"), encoding="utf-8") as f:
    PROFILE = json.load(f)


class SyncBanner(unittest.TestCase):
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

    def open(self, readings, width=1280):
        """Opens the sample with a profile that answers `readings` in order (the last one repeats): each is a `sync` object, None for none,
        the word "fail" for a request that cannot be answered, or a status number for a plain error answer."""
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        self.addCleanup(page.close)
        self.problems, self.profile_requests, self.methods, self.other = [], [], [], []
        page.on("console", lambda m: self.problems.append(m.text) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        page.on("request", lambda r: (self.methods.append(r.method), self.profile_requests.append(r.url) if r.url.endswith("/profile.json") else None,
                                      self.other.append(r.url) if not r.url.startswith(self.base) else None))
        count = {"n": 0}

        def profile(route):
            reading = readings[min(count["n"], len(readings) - 1)]
            count["n"] += 1
            if isinstance(reading, int):  # the server answered with this status (a session that ended is a 404)
                return route.fulfill(status=reading, content_type="text/plain", body="Nothing to show")
            if reading == "fail":
                return route.abort()
            body = dict(PROFILE)
            if isinstance(reading, dict) and "_files" in reading:  # the profile lists other datasets this time
                reading = dict(reading)
                body["datasets"] = [{"id": "d%d" % (n + 1), "file": f} for n, f in enumerate(reading.pop("_files"))]
            if reading is not None:
                body["sync"] = reading
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

        page.route("**/sample/profile.json", profile)
        page.clock.install()
        page.goto(self.base + "#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        return page

    def tick(self, page, ms=20000, wait=True):
        before = len(self.profile_requests)
        page.clock.run_for(ms)
        for _ in range(40 if wait else 1):  # a poll is a real request: wait until it has come back (or until it is clear none was made)
            page.wait_for_timeout(50)
            if len(self.profile_requests) > before:
                page.wait_for_timeout(100)
                break

    def banner(self, page):
        return page.inner_text("#sync-banner").strip()

    def test_no_sync_in_the_profile_means_no_banner_and_no_polling(self):
        page = self.open([None])
        self.assertEqual(self.banner(page), "")
        self.assertFalse(page.is_visible("#sync-banner"))
        self.tick(page, 120000)
        self.assertEqual(len(self.profile_requests), 1)  # read once, at the start
        self.assertEqual(self.problems, [])

    def test_current_and_an_unknown_state_are_never_a_banner(self):
        for sync in ({"state": "current", "snapshotAt": SNAP}, {"state": "mystery", "snapshotAt": SNAP}, "updating", ["updating"], {"snapshotAt": SNAP}):
            page = self.open([sync])
            self.assertEqual(self.banner(page), "", sync)
            self.tick(page, 60000)
            self.assertEqual(len(self.profile_requests), 1, sync)

    def test_updating_says_so_names_the_snapshot_and_polls_every_twenty_seconds(self):
        page = self.open([{"state": "updating", "snapshotAt": SNAP, "requestedAt": "2026-12-03T09:10:00+00:00"}])
        text = self.banner(page)
        self.assertIn("Updating your data. You are looking at the snapshot from ", text)
        self.assertTrue(text.rstrip().endswith("This takes a few minutes."), text)
        self.assertIn("Updating your data", page.inner_text("#live"))  # said to a screen reader, once
        self.assertEqual(len(self.profile_requests), 1)
        self.tick(page, 19000, wait=False)
        self.assertEqual(len(self.profile_requests), 1)  # not yet
        self.tick(page, 1500)
        self.assertEqual(len(self.profile_requests), 2)
        self.tick(page)
        self.assertEqual(len(self.profile_requests), 3)
        self.assertTrue(page.is_visible("#snapshot-pill"))  # the pill stays
        self.assertEqual(set(self.methods), {"GET"})
        self.assertEqual(self.other, [])  # nothing but this page's own address
        self.assertEqual(self.problems, [])

    def test_a_newer_snapshot_says_updated_and_one_button_shows_it_and_the_polling_stops(self):
        page = self.open([{"state": "updating", "snapshotAt": SNAP}, {"state": "updating", "snapshotAt": SNAP}, {"state": "current", "snapshotAt": NEWER}])
        self.tick(page)
        self.assertIn("Updating your data", self.banner(page))
        self.tick(page)
        self.assertIn("Updated", self.banner(page))
        self.assertEqual(page.locator("#sync-banner button").count(), 1)
        self.assertIn("Updated", page.inner_text("#live"))
        n = len(self.profile_requests)
        self.tick(page, 120000)
        self.assertEqual(len(self.profile_requests), n)  # an answer ends the polling
        page.click("#sync-show")
        page.wait_for_selector("#sync-banner:empty", state="attached")
        self.assertEqual(self.banner(page), "")
        self.assertTrue(page.is_visible("#character-name"))
        self.assertEqual(self.problems, [])

    def test_late_is_said_plainly_and_a_current_answer_with_the_same_snapshot_just_clears_it(self):
        page = self.open([{"state": "updating", "snapshotAt": SNAP}, {"state": "delayed", "snapshotAt": SNAP, "requestedAt": "2026-12-03T09:00:00+00:00"}, {"state": "current", "snapshotAt": SNAP}])
        self.tick(page)
        text = self.banner(page)
        self.assertIn("Your update is taking longer than expected. You are looking at the snapshot from ", text)
        self.assertNotIn("a few minutes", text)
        n = len(self.profile_requests)
        self.tick(page, 55000, wait=False)  # a late update is looked for more slowly: not at 20 or 40 seconds
        self.assertEqual(len(self.profile_requests), n)
        self.assertIn("taking longer than expected", self.banner(page))
        self.tick(page, 6000)
        self.assertEqual(self.banner(page), "")  # nothing newer came: no "Updated", no button
        self.assertEqual(page.locator("#sync-banner button").count(), 0)

    def test_a_poll_that_fails_keeps_the_banner_waits_twice_as_long_and_the_next_one_tries_again(self):
        page = self.open([{"state": "updating", "snapshotAt": SNAP}, "fail", {"state": "current", "snapshotAt": NEWER}])
        self.tick(page)
        self.assertIn("Updating your data", self.banner(page))  # still there after the failed read
        self.assertEqual(len(self.profile_requests), 2)
        self.tick(page, 25000, wait=False)  # the wait after a failure is twice as long: 40 seconds, not 20
        self.assertEqual(len(self.profile_requests), 2)
        self.tick(page, 20000)
        self.assertIn("Updated", self.banner(page))

    def test_a_session_that_ended_stops_the_polling_and_says_signed_out(self):
        """Issue 338: three failed polls in a row, the answer being 404 (what a request with no session gets), say so; eight stop; the waits double up to five minutes."""
        page = self.open([{"state": "updating", "snapshotAt": SNAP}, 404])
        for wait in (20000, 40000, 80000):
            self.tick(page, wait)
        self.assertIn("signed out", self.banner(page).lower())  # the chip is drawn in capitals by the style sheet
        self.assertIn("You were signed out", page.inner_text("#live"))
        self.assertEqual(page.locator("#sync-banner button").count(), 0)
        for wait in (160000, 300000, 300000, 300000, 300000):
            self.tick(page, wait)
        self.assertEqual(len(self.profile_requests), 9)  # the page's own read, then eight polls
        self.tick(page, 900000, wait=False)
        self.assertEqual(len(self.profile_requests), 9)  # no ninth
        self.assertIn("signed out", self.banner(page).lower())  # the chip is drawn in capitals by the style sheet
        self.assertEqual([m for m in self.methods if m != "GET"], [])

    def test_a_time_that_is_not_a_date_is_not_made_up(self):
        page = self.open([{"state": "updating", "snapshotAt": "not a time"}])
        self.assertIn("the snapshot from a time that is not reported.", self.banner(page))

    def test_nothing_is_stored_in_the_browser_for_the_banner(self):
        page = self.open([{"state": "updating", "snapshotAt": SNAP}])
        before = page.evaluate("JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage), document.cookie])")
        self.tick(page, 60000)
        self.assertEqual(page.evaluate("JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage), document.cookie])"), before)


    def test_showing_the_new_data_keeps_names_hidden_and_the_tab_and_redraws_from_the_new_files(self):
        page = self.open([{"state": "updating", "snapshotAt": SNAP}, {"state": "current", "snapshotAt": NEWER}])
        page.click("#switch button[data-pick=d1]")
        page.click("[role=tab][data-tab=bases]")
        page.click("#hide-names")
        with open(os.path.join(ROOT, "portal", "sample", "d1.json"), encoding="utf-8") as f:
            d1 = json.load(f)
        d1["player"]["bases"].append({"name": "Brand New Hold", "type": "Outpost", "map": "Hagga Basin"})
        page.route("**/sample/d1.json", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(d1)))
        self.tick(page)
        page.click("#sync-show")
        page.wait_for_selector("#sync-banner:empty", state="attached")
        self.assertEqual(page.get_attribute("[role=tab][data-tab=bases]", "aria-selected"), "true")  # the same tab, redrawn
        self.assertNotIn("Brand New Hold", page.inner_text("body"))  # a name only the new snapshot has is hidden too
        self.assertEqual(page.evaluate("document.activeElement.getAttribute('data-tab')"), "bases")  # focus did not fall to the page
        page.click("#hide-names")  # names shown again: the page is drawn from the new data
        page.click("[role=tab][data-tab=bases]")
        self.assertIn("Brand New Hold", page.inner_text("#panel-bases"))
        self.assertEqual(self.problems, [])

    def test_a_character_who_is_gone_from_the_new_profile_falls_back_to_all_characters_with_no_blank_panel(self):
        page = self.open([{"state": "updating", "snapshotAt": SNAP}, {"state": "current", "snapshotAt": NEWER, "_files": ["d2.json", "d3.json"]},
                          {"state": "current", "snapshotAt": NEWER, "_files": ["d2.json", "d3.json"]}])
        page.click("#switch button[data-pick=d1]")
        page.click("[role=tab][data-tab=landsraad]")
        self.tick(page)
        page.click("#sync-show")
        page.wait_for_selector("#sync-banner:empty", state="attached")
        self.assertEqual(page.inner_text("#character-name"), "All characters")  # not someone else under the old id
        self.assertIn("no longer listed", page.inner_text("#live"))
        self.assertGreaterEqual(page.locator("[role=tab][aria-selected=true]").count(), 1)  # a tab is open
        self.assertGreaterEqual(page.locator(".tab-panel:not([hidden])").count(), 1)  # and a panel is showing
        self.assertEqual(self.problems, [])


if __name__ == "__main__":
    unittest.main()
