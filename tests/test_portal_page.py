"""The portal page, run in headless Chromium against the real serve_page routes and the invented sample data.

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails.
"""
import re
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
        self.assertEqual(page.locator("[role=tab]").count(), 18)
        self.assertEqual(page.eval_on_selector_all("#switch button", pressed), ["d1"])
        self.assertIn("Showing Test Wanderer", page.inner_text("#live"))
        self.assertEqual(self.problems, [])  # a policy violation or a script error would show here

    def test_the_theme_follows_the_system_and_the_button_switches_it_and_keeps_only_the_theme_word(self):
        for scheme, first, second in (("dark", "dark", "light"), ("light", "light", "dark")):
            page = self.browser.new_page(viewport={"width": 1280, "height": 900}, color_scheme=scheme)
            self.addCleanup(page.close)
            problems = []
            page.on("console", lambda m: problems.append(m.text) if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda e: problems.append("page error: %s" % e))
            page.goto(self.base + "#sample")
            page.wait_for_selector("#viewer:not([hidden])")
            root = "document.documentElement.getAttribute('data-theme')"
            self.assertEqual(page.evaluate(root), first)
            self.assertEqual(page.get_attribute("#theme", "aria-pressed"), str(first == "light").lower())
            ground = page.evaluate("getComputedStyle(document.body).backgroundColor")
            page.click("#theme")
            self.assertEqual(page.evaluate(root), second)
            self.assertEqual(page.get_attribute("#theme", "aria-pressed"), str(second == "light").lower())
            self.assertNotEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), ground)
            # once chosen, a change of the system does not override the choice; the only thing written is the theme word
            page.emulate_media(color_scheme="light" if scheme == "dark" else "dark")
            self.assertEqual(page.evaluate(root), second)
            self.assertEqual(page.evaluate("Object.keys(localStorage)"), ["imperium-theme"])
            self.assertEqual(page.evaluate("localStorage.getItem('imperium-theme')"), second)
            self.assertEqual(page.evaluate("sessionStorage.length + document.cookie.length"), 0)
            self.assertEqual(problems, [])

    def test_the_chosen_theme_is_kept_across_a_reload_and_a_bad_value_is_ignored(self):
        page = self.browser.new_page(color_scheme="dark")
        self.addCleanup(page.close)
        page.goto(self.base + "#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        root = "document.documentElement.getAttribute('data-theme')"
        page.click("#theme")
        self.assertEqual(page.evaluate(root), "light")
        page.reload()
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertEqual(page.evaluate(root), "light")  # the system is dark, the saved choice wins
        self.assertEqual(page.get_attribute("#theme", "aria-pressed"), "true")
        page.evaluate("localStorage.setItem('imperium-theme', 'purple')")
        page.reload()
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertEqual(page.evaluate(root), "dark")  # a value that is neither word is ignored: the system decides

    def test_the_theme_follows_a_system_change_until_the_button_is_pressed(self):
        page = self.browser.new_page(color_scheme="dark")
        self.addCleanup(page.close)
        page.goto(self.base + "#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.emulate_media(color_scheme="light")
        for _ in range(50):  # the page's policy forbids eval, so wait_for_function cannot be used; the change event arrives a moment later
            if page.evaluate("document.documentElement.getAttribute('data-theme')") == "light":
                break
            page.wait_for_timeout(100)
        self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "light")

    def test_the_theme_picker_lists_every_theme_marks_the_one_in_use_and_applies_a_choice_with_the_page_policy_intact(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        root = "document.documentElement.getAttribute('data-theme')"
        ground = "getComputedStyle(document.body).backgroundColor"
        page.click("#theme-open")
        self.assertTrue(page.is_visible("dialog.theme-dialog"))
        cards = page.locator(".theme-card")
        # the built-in pair, Follow the system, and every Console theme in tools/themes.json
        import json
        with open(os.path.join(ROOT, "tools", "themes.json"), encoding="utf-8") as f:
            console = json.load(f)
        self.assertEqual(cards.count(), len(console) + 3)
        self.assertEqual(page.eval_on_selector_all(".theme-card[aria-pressed=true]", "els => els.map(e => e.dataset.id)"), ["system"])
        before = page.evaluate(ground)
        page.click('.theme-card[data-id="house-atreides"]')
        self.assertEqual(page.evaluate(root), "house-atreides")
        self.assertNotEqual(page.evaluate(ground), before)
        self.assertEqual(page.evaluate(ground), "rgb(20, 25, 16)")  # House Atreides' ground, #141910
        self.assertEqual(page.eval_on_selector_all(".theme-card[aria-pressed=true]", "els => els.map(e => e.dataset.id)"), ["house-atreides"])
        self.assertIn("In use: House Atreides (your choice)", page.inner_text(".theme-inuse"))
        self.assertEqual(page.evaluate("Object.keys(localStorage)"), ["imperium-theme"])
        self.assertEqual(page.evaluate("localStorage.getItem('imperium-theme')"), "house-atreides")
        self.assertEqual(page.evaluate("sessionStorage.length + document.cookie.length"), 0)
        # the strict policy (no inline style or script) saw nothing to object to, and nothing was requested beyond the page's own files
        self.assertEqual(self.problems, [])
        page.click("dialog.theme-dialog .dialog-bar .btn")
        page.reload()
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertEqual(page.evaluate(root), "house-atreides")  # kept across a reload
        # Follow the system removes the key and goes back to the system's own theme
        page.click("#theme-open")
        page.click('.theme-card[data-id="system"]')
        self.assertEqual(page.evaluate("Object.keys(localStorage)"), [])
        self.assertIn(page.evaluate(root), ("dark", "light"))
        self.assertEqual(self.problems, [])

    def test_the_theme_picker_filter_and_keyboard_work_and_nothing_is_below_twelve_pixels(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#theme-open")
        page.fill("#theme-filter", "atreides")
        shown = page.eval_on_selector_all(".theme-card:not([hidden])", "els => els.map(e => e.dataset.id)")
        self.assertEqual(sorted(shown), ["dune-house-atreides", "house-atreides"])
        self.assertIn("2 choices shown", page.inner_text(".theme-status"))
        page.fill("#theme-filter", "follow")
        self.assertIn("1 choice shown", page.inner_text(".theme-status"))  # the card of Follow the system counts: it is on show
        page.fill("#theme-filter", "atreides")
        page.fill("#theme-filter", "zzzz")
        self.assertIn("No theme by that name", page.inner_text(".theme-status"))
        page.fill("#theme-filter", "")
        page.press("#theme-filter", "Escape")  # Escape closes at once from the filter too, not only after clearing the text
        self.assertFalse(page.is_visible("dialog.theme-dialog"))
        self.assertEqual(page.evaluate("document.activeElement.id"), "theme-open")
        page.click("#theme-open")
        # while following the system the card of the theme showing is marked too
        self.assertEqual(page.eval_on_selector_all(".theme-use:not([hidden])", "els => els.map(e => e.closest('.theme-card').dataset.id)"), [page.evaluate("document.documentElement.getAttribute('data-theme')")])
        # one tab stop in the grid; arrows and Home/End move focus without choosing; Enter chooses; Escape closes and returns to the button
        self.assertEqual(page.locator('.theme-card[tabindex="0"]').count(), 1)
        page.focus('.theme-card[tabindex="0"]')
        focused = "document.activeElement.dataset.id"
        first = page.evaluate(focused)
        page.keyboard.press("ArrowRight")
        second = page.evaluate(focused)
        self.assertNotEqual(first, second)
        page.keyboard.press("End")
        self.assertEqual(page.evaluate(focused), "swatch-water-shipper-utility")
        page.keyboard.press("Home")
        self.assertEqual(page.evaluate(focused), "system")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Enter")
        self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "light")  # Dayside is the third card
        self.assertEqual(page.get_attribute('.theme-card[data-id="light"]', "aria-pressed"), "true")
        small = page.evaluate("""() => [...document.querySelectorAll('dialog.theme-dialog *')]
            .filter(e => [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 12).map(e => e.tagName)""")
        self.assertEqual(small, [])
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible("dialog.theme-dialog"))
        self.assertEqual(page.evaluate("document.activeElement.id"), "theme-open")
        self.assertEqual(self.problems, [])

    def test_the_picker_leaves_browser_key_combinations_alone_and_announces_only_a_change_of_the_count(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#theme-open")
        page.focus('.theme-card[tabindex="0"]')
        # a key the page handles is cancelled; Alt+Left (Back), Ctrl+Home and Ctrl+Arrow are not, so the browser keeps them
        page.evaluate("""() => { window.__cancelled = []; document.addEventListener('keydown', (e) => setTimeout(() => window.__cancelled.push([e.key, e.altKey, e.ctrlKey, e.defaultPrevented]), 0), true); }""")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Alt+ArrowLeft")
        page.keyboard.press("Control+Home")
        page.keyboard.press("Control+ArrowRight")
        page.wait_for_timeout(50)
        seen = [c for c in page.evaluate("window.__cancelled") if c[0] not in ("Alt", "Control")]
        self.assertEqual([c[3] for c in seen], [True, False, False, False], seen)
        # the live region is rewritten only when the count changes: choosing a theme alone does not touch it
        page.evaluate("""() => { window.__writes = 0; new MutationObserver((m) => { window.__writes += m.length; }).observe(document.querySelector('.theme-status'), { childList: true, characterData: true, subtree: true }); }""")
        page.click('.theme-card[data-id="dd-jade"]')
        page.click('.theme-card[data-id="light"]')
        self.assertEqual(page.evaluate("window.__writes"), 0)
        page.fill("#theme-filter", "ja")
        self.assertGreater(page.evaluate("window.__writes"), 0)
        self.assertEqual(self.problems, [])

    def test_the_header_light_theme_button_is_for_the_dark_and_light_pair_and_hides_for_a_console_theme(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertTrue(page.is_visible("#theme"))
        page.click("#theme-open")
        page.click('.theme-card[data-id="house-atreides"]')
        self.assertFalse(page.is_visible("#theme"))
        page.click('.theme-card[data-id="dark"]')
        self.assertTrue(page.is_visible("#theme"))
        page.click("dialog.theme-dialog .dialog-bar .btn")
        page.click("#theme")
        self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "light")
        page.reload()
        page.wait_for_selector("#viewer:not([hidden])")
        page.evaluate("localStorage.setItem('imperium-theme', 'dd-oasis')")
        page.reload()
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertFalse(page.is_visible("#theme"))  # hidden on load too, not only after a click

    def test_the_picker_says_the_choice_stays_if_the_browser_allows_storage_and_needs_a_modal_dialog(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#theme-open")
        self.assertIn("stays in this browser if it allows storage", page.inner_text("dialog.theme-dialog"))
        page.close()
        # a browser without a modal dialog: the Themes button never appears, and the dark and light button still works
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.add_init_script("delete HTMLDialogElement.prototype.showModal")
        page.goto(self.base + "#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertFalse(page.is_visible("#theme-open"))
        page.click("#theme")
        self.assertIn(page.evaluate("document.documentElement.getAttribute('data-theme')"), ("dark", "light"))

    def test_the_credit_for_the_console_themes_is_in_the_picker(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#theme-open")
        text = page.inner_text("dialog.theme-dialog")
        self.assertIn("Dune Docker Console", text)
        self.assertIn("RedBlink", text)
        self.assertIn("MIT", text)

    def test_a_saved_console_theme_applies_before_the_first_paint_and_an_unknown_one_does_not(self):
        page = self.browser.new_page(color_scheme="dark")
        self.addCleanup(page.close)
        page.goto(self.base + "#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.evaluate("localStorage.setItem('imperium-theme', 'dd-jade')")
        page.reload()
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "dd-jade")
        page.evaluate("localStorage.setItem('imperium-theme', 'dd-not-there')")
        page.reload()
        page.wait_for_selector("#viewer:not([hidden])")
        self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "dark")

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

    def test_one_characters_guild_tab_shows_only_their_guild(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-guild")
        self.assertEqual(page.locator("#panel-guild article.guild").count(), 1)
        text = page.inner_text("#panel-guild")
        self.assertIn("THE DUST WALKERS", text.upper())
        self.assertIn("Test Wanderer (Leader)", text)
        self.assertNotIn("Harko Raiders", text)  # the other character's guild is not on this tab
        self.assertTrue(page.eval_on_selector("#panel-guild details", "d => !d.open"))  # other players' names stay folded
        page.click("#switch button[data-pick=d2]")
        page.click("#tab-guild")
        self.assertIn("HARKO RAIDERS", page.inner_text("#panel-guild").upper())
        self.assertEqual(self.problems, [])

    def pictures_loaded(self, page, panel):
        """Wait until every picture in a panel has finished loading (the page policy forbids wait_for_function's string eval)."""
        for _ in range(100):
            if page.eval_on_selector_all(panel + " img.art", "l => l.every(i => i.complete || !i.offsetParent)"):
                return
            page.wait_for_timeout(50)
        self.fail("pictures did not finish loading in " + panel)

    def test_no_tab_shows_a_blueprint_name_in_text_a_title_an_alt_or_an_aria_label(self):
        """The console names a vehicle container by its blueprint (BP_ContainerVehicle); the page shows the game's name for it."""
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        for scheme in ("d1", "d2", "d3"):
            page.click("#switch button[data-pick=%s]" % scheme)
            for tab in page.eval_on_selector_all("#viewer [role=tab]", "l => l.map(b => b.id)"):
                page.click("#" + tab)
                attrs = page.eval_on_selector_all("#viewer *", "l => l.flatMap(e => ['title', 'aria-label', 'alt'].map(a => e.getAttribute(a)).filter(Boolean))")
                bad = [s for s in attrs + [page.inner_text("#viewer")] if "BP_" in s.upper()]
                self.assertEqual(bad, [], (scheme, tab))
        # the sample's two containers read as the game names, on the card and on the map list
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-vehicles")
        text = page.inner_text("#panel-vehicles")
        self.assertIn("Carrier Ornithopter Cargo Container", text)
        self.assertIn("Carrier Ornithopter Water Container", text)
        page.click("#tab-map")
        self.assertIn("Carrier Ornithopter Cargo Container", page.inner_text("#panel-map"))

    def test_the_character_tabs_show_bases_vehicles_skills_and_specializations(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-bases")
        text = page.inner_text("#panel-bases")
        for expected in ("Windtrap Ridge", "Sietch Annex", "0 d 5 h 40 m", "2,400 of 6,000 (40%)", "Generator runtime", "LOW POWER"):
            self.assertIn(expected, text)
        page.click("#tab-vehicles")
        self.assertIn("20%", page.inner_text("#panel-vehicles"))
        # a picture where the table has one (Buggy, Sandbike), a letter in a box where it has not (the sample's plain "Ornithopter")
        self.pictures_loaded(page, "#panel-vehicles")
        self.assertEqual(page.eval_on_selector_all("#panel-vehicles img.art", "l => l.map(i => [i.getAttribute('src'), i.naturalWidth > 0, i.getAttribute('alt')])"),
                         [["img/vehicle/buggy.png", True, ""], ["img/vehicle/sandbike.png", True, ""],
                          ["img/vehicle/bpcontainervehicle.png", True, ""], ["img/vehicle/bpwatercontainervehicle.png", True, ""]])
        self.assertEqual(page.eval_on_selector_all("#panel-vehicles .art.none", "l => l.map(b => [b.textContent, b.getAttribute('aria-hidden')])"), [["O", "true"]])
        self.assertNotIn("img/", page.inner_text("#panel-vehicles"))
        page.click("#tab-skills")
        text = page.inner_text("#panel-skills")
        # Tau's Skills tab: the point figures, then the browser with a rail of schools (the sample names them) and the chosen school's skills
        # figures big with their label under them, as Tau draws them; the points spent come from the data now
        for expected in ("SKILL POINTS", "65 EARNED IN TOTAL", "24 SPENT IN SKILLS", "3 UNSPENT", "TROOPER 5 LEARNED", "5 / 5 SKILLS LEARNED", "18 POINTS SPENT", "FILTER SKILLS", "ALL 5", "LEARNED 5", "NOT LEARNED 0",
                         "EXPAND ALL", "COLLAPSE ALL", "5 SKILLS", "5 OF 5 LEARNED · 18 PTS SPENT", "ASSAULT SEEKER", "ABILITY", "3/3"):
            self.assertIn(expected, " ".join(text.upper().split()))
        self.assertNotIn("TYPE", text)  # no table any more: the type is a chip under the name
        self.pictures_loaded(page, "#panel-skills")
        self.assertEqual(page.eval_on_selector_all("#panel-skills .sk-tabs img.art", "l => l.map(i => [i.getAttribute('src'), i.naturalWidth > 0, i.getAttribute('alt')])"),
                         [["img/school/trooper.png", True, ""], ["img/school/mentat.png", True, ""], ["img/school/planetologist.png", True, ""], ["img/school/benegesserit.png", True, ""], ["img/school/swordmaster.png", True, ""]])
        self.assertEqual(page.eval_on_selector_all("#panel-skills .sk-tabs button", "l => l.map(b => b.getAttribute('aria-label'))"),
                         ["Trooper (5 learned)", "Mentat (0 learned)", "Planetologist (0 learned)", "Bene Gesserit (1 learned)", "Swordmaster (1 learned)", "Other (1 learned)"])
        self.assertNotIn("Set rank", text)  # nothing here changes a rank
        self.assertEqual(page.locator("#panel-skills table, #panel-skills input[type=number], #panel-skills [role=radio]").count(), 0)  # no table, no points box, no clickable pips
        page.click("#panel-skills .sk-tab >> nth=3")  # Bene Gesserit
        self.assertEqual(page.inner_text("#panel-skills p.sr[role=status]"), "Bene Gesserit, 2 skills, 1 learned")
        self.assertEqual(page.locator("#panel-skills .sk-tabs button[aria-pressed=true]").count(), 1)
        self.assertEqual(page.inner_text("#panel-skills .sk-sname"), "Bene Gesserit")
        self.assertEqual(page.locator("#panel-skills .sk-row").count(), 2)
        self.assertIn("1/3", page.inner_text("#panel-skills"))
        page.click("#panel-skills .sk-tab >> nth=5")  # Other: a skill with no school
        self.assertIn("Healing Capsule", page.inner_text("#panel-skills"))
        # the filter row: search, All / Learned / Not learned with counts, Expand all / Collapse all
        page.click("#panel-skills .sk-tab >> nth=0")
        page.fill("#sk-q", "iron")
        self.assertEqual(page.eval_on_selector_all("#panel-skills .sk-row .sk-nm", "l => l.map(e => e.textContent)"), ["Iron Grip"])
        self.assertIn("1 of 5 skills shown", page.inner_text("#panel-skills .sk-count"))
        page.fill("#sk-q", "passive")  # the type is searched too
        self.assertEqual(page.locator("#panel-skills .sk-row").count(), 1)
        page.fill("#sk-q", "zzz")
        self.assertIn("No skills match", page.inner_text("#panel-skills .skill-out"))
        page.click("#panel-skills .skill-out .btn")  # Clear filter
        self.assertEqual(page.locator("#panel-skills .sk-row").count(), 5)
        page.click("#panel-skills .seg[aria-label=Show] button >> nth=2")  # Not learned: none in Trooper
        self.assertIn("No skills match this view", page.inner_text("#panel-skills .skill-out"))
        page.click("#panel-skills .skill-out .btn")
        page.click("#panel-skills .sk-tab >> nth=1")  # Mentat: one skill, not learned
        page.click("#panel-skills .seg[aria-label=Show] button >> nth=2")
        self.assertEqual(page.eval_on_selector_all("#panel-skills .sk-row .sk-nm", "l => l.map(e => e.textContent)"), ["Mind Over Matter"])
        page.click("#panel-skills .seg[aria-label=Show] button >> nth=0")
        page.click("#panel-skills .seg[aria-label=Groups] button >> nth=1")  # Collapse all
        self.assertEqual(page.get_attribute("#panel-skills .sk-tog", "aria-expanded"), "false")
        self.assertEqual(page.locator("#panel-skills .sk-list").is_hidden(), True)
        page.click("#panel-skills .seg[aria-label=Groups] button >> nth=0")  # Expand all
        self.assertEqual(page.get_attribute("#panel-skills .sk-tog", "aria-expanded"), "true")
        # Collapse all still works while a filter is on (the filter opens the card once; the toggle then decides)
        page.click("#panel-skills .sk-tab >> nth=0")
        page.click("#panel-skills .seg[aria-label=Groups] button >> nth=1")
        page.fill("#sk-q", "iron")
        self.assertEqual(page.get_attribute("#panel-skills .sk-tog", "aria-expanded"), "true")
        page.click("#panel-skills .seg[aria-label=Groups] button >> nth=1")
        self.assertEqual(page.get_attribute("#panel-skills .sk-tog", "aria-expanded"), "false")
        page.click("#panel-skills .sk-tog")
        self.assertEqual(page.get_attribute("#panel-skills .sk-tog", "aria-expanded"), "true")
        page.fill("#sk-q", "")
        # a dataset that does not name the school (the d3 sample) groups by type and says so
        page.click("#switch button[data-pick=d3]")
        page.click("#tab-skills")
        text = page.inner_text("#panel-skills")
        self.assertIn("does not say which school a skill belongs to", text)
        self.assertEqual(page.locator("#panel-skills .sk-tabs img").count(), 0)
        self.assertEqual(page.eval_on_selector_all("#panel-skills .sk-tabs button b", "l => l.map(b => b.textContent)"), ["Ability", "Passive"])
        self.assertIn("SPENT IN SKILLS", page.inner_text("#panel-skills").upper())  # no points spent in d3: Not reported, never 0
        self.assertEqual(page.eval_on_selector_all("#panel-skills .sk-stats .sk-stat", "l => l.map(e => e.innerText.replace(/\\s+/g, ' ').trim()).map(t => t.toLowerCase()).filter(t => t.startsWith('not reported'))"), ["not reported earned in total", "not reported spent in skills", "not reported points spent"])
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-specializations")
        text = page.inner_text("#panel-specializations")
        # Tau's Specializations tab: command header, five lanes in Tau's order, the dossier of the first, associated houses
        for expected in ("SPECIALIZATION COMMAND", "0 / 5", "SPECIALIZATIONS COMPLETED", "7 / 205", "KEYSTONES", "CHOOSE A SPECIALIZATION", "Specialization lanes", "PROGRESSION DOSSIER", "2,100 / 44,182", "42,082 XP to cap",
                         "XP CAP NOT REACHED", "LEVEL SCALE", "LANDSRAAD INTELLIGENCE", "Associated houses · Crafting"):
            self.assertIn(expected, text)
        self.assertNotIn("Unspent skill points", text)  # Tau's command header does not carry them; they are on the Skills tab
        self.assertEqual(page.eval_on_selector_all("#panel-specializations .house-links .hn strong", "l => l.map(e => e.textContent)"), ["Alexin", "Ecaz", "Hagal", "Lindaren", "Maros"])  # by name, as Tau lists them
        self.assertEqual(page.eval_on_selector_all("#panel-specializations .lane .lane-name", "l => l.map(e => e.textContent)"), ["Crafting", "Gathering", "Exploration", "Combat", "Sabotage"])
        self.assertEqual(page.eval_on_selector_all("#panel-specializations .lane .lane-badge", "l => l.map(e => e.textContent)"), ["In progress"] * 5)
        self.pictures_loaded(page, "#panel-specializations")
        self.assertEqual(page.eval_on_selector_all("#panel-specializations .lane img.art", "l => l.every(i => i.naturalWidth > 0 && i.getAttribute('alt') === '')"), True)
        self.assertEqual(page.locator("#panel-specializations .lane img.art").count(), 5)
        self.assertTrue(page.eval_on_selector("#panel-specializations .lane[aria-current]", "b => b.textContent.includes('Crafting')"))
        page.click("#panel-specializations .lane >> nth=1")  # the Gathering lane
        dossier = page.inner_text("#spec-dossier")
        for expected in ("GATHERING", "3,300 / 44,182", "2 of 41", "/ 100"):
            self.assertIn(expected, dossier)
        self.assertEqual(page.locator("#panel-specializations .lane[aria-current]").count(), 1)  # one lane is current at a time
        self.assertEqual(page.eval_on_selector_all("#spec-dossier progress", "l => l.map(p => [p.value, p.max])"), [[3300, 44182], [2, 41]])
        # a reader gets one sentence when a lane is chosen, the button's name says the same and which lane is current, and the bars (which only repeat the words) are hidden from it
        self.assertEqual(page.inner_text("#panel-specializations [role=status]"), "Gathering, level 9 of 100, 3,300 XP, keystones 2 of 41 selected")
        self.assertEqual(page.get_attribute("#panel-specializations .lane >> nth=1", "aria-label"), "Gathering, level 9 of 100, 3,300 XP, keystones 2 of 41, in progress, selected")
        self.assertEqual(page.locator("#panel-specializations progress:not([aria-hidden=true])").count(), 0)
        # the associated houses are the houses of the line on this term's board; one opens on the Landsraad tab (a move between tabs, nothing written)
        houses = page.inner_text("#panel-specializations .house-links").lower()
        for expected in ("dyvetz", "kenola", "sor", "tseida", "wayku"):
            self.assertIn(expected, houses)
        page.click("#panel-specializations .house-link:has-text('Kenola')")
        self.assertEqual(page.get_attribute("#tab-landsraad", "aria-selected"), "true")
        self.assertEqual(page.get_attribute("#panel-landsraad .house[data-house='2']", "aria-current"), "true")
        self.assertIn("HOUSE KENOLA", page.inner_text("#board-detail"))
        self.assertFalse(any("Coming soon" in t for t in page.locator(".tab-panel").all_inner_texts()))  # every tab is built now
        self.assertEqual(self.problems, [])

    def test_a_picture_that_cannot_be_loaded_is_replaced_by_a_letter_and_the_name_stays(self):
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        self.addCleanup(page.close)
        page.route("**/img/vehicle/buggy.png", lambda route: route.abort())
        page.goto(self.base + "#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-vehicles")
        page.wait_for_selector("#panel-vehicles .art.none >> nth=1")  # the Ornithopter's letter and the failed Buggy picture
        self.assertEqual(sorted(page.eval_on_selector_all("#panel-vehicles .art.none", "l => l.map(b => b.textContent)")), ["B", "O"])
        self.assertEqual(page.locator("#panel-vehicles img.art").count(), 3)  # the Sandbike and the two containers still show
        self.assertIn("Buggy", page.inner_text("#panel-vehicles"))

    def landsraad_tab(self, pick="d1", width=1280):
        page = self.open("#sample", width)
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=%s]" % pick)
        page.click("#tab-landsraad")
        return page

    def test_the_landsraad_tab_shows_the_banner_the_term_and_the_board_with_pictures(self):
        page = self.landsraad_tab()
        text = page.inner_text("#panel-landsraad")
        for expected in ("HOUSES", "25 houses", "ACTIVE DECREE", "Exclusive Vehicle Import Rights", "Access to a Landsraad Vehicle Vendor", "HELD BY HOUSE ATREIDES", "SYSSELRAAD CONTESTED", "ATREIDES LEAD 8 TO 4 · 13 HOUSES OPEN",
                         "THE REIGNING COURT", "Term and decrees", "ENDS IN", "REIGNING FACTION", "NEXT TERM'S DECREE", "In Honor of the Fallen (Ranged)", "Decree pool", "Earlier terms", "THE GREAT HOUSES", "The Landsraad", "Term 52",
                         "2 top tier · 9 in progress · 14 not started", "SHOW", "What is left", "FIND HOUSE", "25 / 25 shown", "Pledged to Atreides", "Pledged to Harkonnen", "Undecided",
                         "HOUSE INTELLIGENCE", "Choose a House on the board to see its tiers and progress."):
            self.assertIn(expected, text)
        self.assertEqual(page.locator("#panel-landsraad .house").count(), 25)
        self.assertEqual(page.locator("#panel-landsraad .seats .seat").count(), 25)
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .seats .seat", "l => [l.filter(s => s.classList.contains('a')).length, l.filter(s => s.classList.contains('h')).length, l.filter(s => s.classList.contains('open')).length]"), [8, 4, 13])
        self.assertEqual(page.locator("#panel-landsraad .seat.mid").count(), 1)  # the gold 13th seat
        self.assertEqual(page.get_attribute("#panel-landsraad .seats", "aria-label"), "The 25 seats of the Landsraad: 8 Atreides, 13 open, 4 Harkonnen; the 13th seat is gold")
        self.pictures_loaded(page, "#panel-landsraad")
        # every house of the sample has a picture, and a decree has its picture in the banner and in the two decree tiles
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .house > img.art", "l => l.every(i => i.naturalWidth > 0 && i.getAttribute('alt') === '')"), True)
        self.assertEqual(page.locator("#panel-landsraad .house > img.art").count(), 25)
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .decree img.art", "l => l.map(i => [i.getAttribute('src'), i.naturalWidth > 0])"),
                         [["img/decree/specialvendoractivevehicles.png", True], ["img/decree/specialvendoractivevehicles.png", True], ["img/decree/rangeddamageincreased.png", True]])
        # a card: the lane, the pledge, the tier boxes and the earned count (Vernius: taken by Atreides, all five tiers)
        card = page.inner_text("#panel-landsraad .house >> nth=0")
        for expected in ("01", "HOUSE VERNIUS", "SABOTAGE", "PLEDGED TO ATREIDES", "5/5 EARNED"):
            self.assertIn(expected, card.upper())
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .house >> nth=0 >> .tb", "l => l.map(e => e.className)"), ["tb done"] * 5)
        self.assertIn("NO TIERS", page.inner_text("#panel-landsraad .house >> nth=24").upper())  # Ecaz has no tier rows
        self.assertNotIn("0/0", text)
        self.assertEqual(page.locator("#panel-landsraad .house[aria-current=true]").count(), 0)
        self.assertEqual(self.problems, [])

    def test_the_landsraad_filters_find_house_list_and_the_chosen_house_detail(self):
        page = self.landsraad_tab()
        visible = lambda: page.locator("#panel-landsraad .houses > li:not([hidden])").count()
        show = lambda n: page.click("#panel-landsraad .seg[aria-label='Show houses'] button >> nth=%d" % n)
        show(4)  # Top tier
        self.assertEqual(visible(), 2)
        self.assertIn("2 / 25 shown", page.inner_text("#panel-landsraad"))
        self.assertEqual(page.locator("#panel-landsraad .seg[aria-label='Show houses'] button[aria-pressed=true], #panel-landsraad .seg[aria-label=Layout] button[aria-pressed=true]").count(), 2)  # one Show key and one layout key
        show(3)  # In progress
        self.assertEqual(visible(), 9)
        show(2)  # Not started
        self.assertEqual(visible(), 14)
        show(1)  # What is left
        self.assertEqual(visible(), 23)
        show(0)
        page.fill("#panel-landsraad input.find", "ma")  # Maros, Hurata? only names that contain it
        names = page.eval_on_selector_all("#panel-landsraad .houses > li:not([hidden]) .house-name", "l => l.map(e => e.textContent)")
        self.assertTrue(names and all("ma" in n.lower() for n in names), names)
        page.fill("#panel-landsraad input.find", "zzz")
        self.assertEqual(visible(), 0)
        self.assertIn("No house matches that name.", page.inner_text("#panel-landsraad"))
        page.click("#panel-landsraad .empty-filter button")
        self.assertEqual(visible(), 25)
        # the list view is the same houses as a table; a house in it can be chosen too
        page.click("#panel-landsraad .seg[aria-label='Layout'] button >> nth=1")
        self.assertEqual(page.locator("#panel-landsraad .houses").is_visible(), False)
        self.assertEqual(page.locator("#panel-landsraad table tbody tr:not([hidden])").count(), 25)
        head = page.inner_text("#panel-landsraad table thead").upper()
        for col in ("SQUARE", "HOUSE", "PLEDGED TO", "SPECIALIZATION", "YOUR PROGRESS", "TIERS", "NEXT TIER"):
            self.assertIn(col, head)
        for absent in ("LOCATION", "NOT COLLECTED", "CHOOSE", "ACTIONS"):  # data gaps and write columns Tau has
            self.assertNotIn(absent, head)
        names = lambda: page.eval_on_selector_all("#panel-landsraad table tbody tr:not([hidden]):not(.group-row) th[scope=row]", "l => l.map(e => e.textContent)")
        squares = lambda: page.eval_on_selector_all("#panel-landsraad table tbody tr:not([hidden]):not(.group-row) td:first-child", "l => l.map(e => e.textContent)")
        self.assertEqual(squares(), sorted(squares()))  # the default order is the board's
        page.click("#panel-landsraad table thead button:has-text('House')")
        self.assertEqual(page.get_attribute("#panel-landsraad table thead th >> nth=1", "aria-sort"), "ascending")
        self.assertEqual(names(), sorted(names()))
        page.click("#panel-landsraad table thead button:has-text('House')")
        self.assertEqual(page.get_attribute("#panel-landsraad table thead th >> nth=1", "aria-sort"), "descending")
        self.assertEqual(names(), sorted(names(), reverse=True))
        self.assertEqual(page.get_attribute("#panel-landsraad table thead th >> nth=0", "aria-sort"), "none")
        # Tau's Group control is in the Filter menu while the list shows: by specialization, a heading row per line with its count
        page.click("#panel-landsraad .filter-menu summary")
        page.click("#panel-landsraad .seg[aria-label='Group'] button >> nth=1")
        heads = page.eval_on_selector_all("#panel-landsraad table tr.group-row:not([hidden]) td", "l => l.map(e => e.textContent)")
        self.assertTrue(heads and all(" · " in t for t in heads), heads)
        self.assertEqual(sum(int(t.rsplit(" · ", 1)[1]) for t in heads), 25)
        page.click("#panel-landsraad .seg[aria-label='Group'] button >> nth=0")
        self.assertEqual(page.locator("#panel-landsraad table tr.group-row:not([hidden])").count(), 0)
        page.click("#panel-landsraad .seg[aria-label='Layout'] button >> nth=0")
        page.click("#panel-landsraad .house >> nth=2")  # Kenola: taken by Atreides, 1,200 given, three tiers
        detail = page.inner_text("#board-detail")
        for expected in ("HOUSE 03", "HOUSE KENOLA", "PLEDGED TO ATREIDES", "Raises Gathering", "Server progress", "Your contribution", "1,200", "Tiers earned", "3 of 5", "REWARD TIERS", "Earned", "Not earned", "cannot see whether a reward was collected"):
            self.assertIn(expected, detail)
        self.assertNotIn("more needed", detail)  # a taken house has no next tier
        self.assertEqual(page.get_attribute("#panel-landsraad .house >> nth=2", "aria-current"), "true")
        self.assertIn("✓ Selected", page.inner_text("#panel-landsraad .house >> nth=2"))
        self.assertEqual(page.eval_on_selector("#board-dialog-title", "e => e.closest('dialog').open"), False)  # the dialog is for a phone only
        self.assertEqual(page.get_attribute("#panel-landsraad .house >> nth=2", "aria-label"), "House Kenola, number 03, selected, Gathering, pledged to atreides, 3 of 5 tiers earned")
        self.assertNotIn("selected", page.get_attribute("#panel-landsraad .house >> nth=3", "aria-label"))
        page.click("#panel-landsraad .btn:has-text('Go to house intelligence')")
        self.assertEqual(page.eval_on_selector("#board-detail h2", "e => e === document.activeElement"), True)
        page.click("#panel-landsraad .house >> nth=4")  # Thorvald: open, 300 given
        detail = page.inner_text("#board-detail")
        self.assertIn("UNDECIDED", detail)
        self.assertIn("(200 more needed)", detail)
        self.assertIn("Next tier", detail)
        # the line link opens the Specializations tab at that line, and nothing is written
        page.click("#board-detail [data-go]")
        self.assertEqual(page.get_attribute("#tab-specializations", "aria-selected"), "true")
        self.assertTrue(page.eval_on_selector("#panel-specializations .lane[aria-current]", "b => b.textContent.includes('Combat')"))
        page.click("#tab-landsraad")
        show(3)  # In progress hides the chosen house if it is not in the group: the choice is cleared and the detail says so
        show(4)
        self.assertIn("Choose a House", page.inner_text("#board-detail"))
        self.assertEqual(page.locator("#panel-landsraad .house[aria-current=true]").count(), 0)
        self.assertEqual(self.problems, [])

    def test_the_filter_menu_the_victory_rail_and_the_phone_term(self):
        page = self.landsraad_tab()
        visible = lambda: page.locator("#panel-landsraad .houses > li:not([hidden])").count()
        # Imperial victory analysis sits in the rail above House intelligence, with the lines still possible
        rail = " ".join(page.inner_text("#panel-landsraad .victory").upper().split())
        self.assertEqual(rail, "IMPERIAL VICTORY ANALYSIS SYSSELRAAD CONTESTED ATREIDES LEAD 8 TO 4 · 13 HOUSES OPEN LINES OF FIVE STILL POSSIBLE: ATREIDES 4 · HARKONNEN 3")
        top = lambda sel: page.eval_on_selector(sel, "e => Math.round(e.getBoundingClientRect().top)")
        self.assertLess(top("#panel-landsraad .victory"), top("#board-detail"))
        self.assertLess(abs(top("#panel-landsraad .victory") - top("#panel-landsraad .board-layout > .panel")), 3)  # beside the board, not below it
        # the Filter menu: House (All, Undecided, Pledged) and Specialization (one or more lines), Clear filters
        self.assertEqual(page.locator("#panel-landsraad details.filter-menu").get_attribute("open"), None)
        page.click("#panel-landsraad .filter-menu > summary")
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .filter-body .seg[aria-label=House] button", "l => l.map(b => b.textContent)"), ["All", "Undecided", "Pledged"])
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .filter-body .seg[aria-label=Specialization] button", "l => l.map(b => b.textContent)"),
                         ["All", "Crafting", "Gathering", "Exploration", "Combat", "Sabotage"])
        page.click("#panel-landsraad .seg[aria-label=Specialization] button:text-is('Combat')")
        self.assertEqual(visible(), 5)  # Imota, Mikkarol, Moritani, Novebruns, Thorvald
        self.assertIn("5 / 25 shown", page.inner_text("#panel-landsraad"))
        self.assertEqual(" ".join(page.inner_text("#panel-landsraad .filter-menu > summary").split()), "Filter (1)")
        page.click("#panel-landsraad .seg[aria-label=Specialization] button:text-is('Sabotage')")  # a second line adds to the first
        self.assertEqual(visible(), 10)
        page.click("#panel-landsraad .seg[aria-label=House] button:text-is('Pledged')")
        names = page.eval_on_selector_all("#panel-landsraad .houses > li:not([hidden]) .house-state", "l => l.map(e => e.textContent)")
        self.assertTrue(names and all(n.startswith("Pledged") for n in names), names)
        page.click("#panel-landsraad .filter-menu .btn:has-text('Clear filters')")
        self.assertEqual(visible(), 25)
        page.click("#panel-landsraad .seg[aria-label=House] button:text-is('Undecided')")
        self.assertEqual(visible(), 13)
        page.click("#panel-landsraad .seg[aria-label=Specialization] button:text-is('Crafting')")
        page.fill("#panel-landsraad input.find", "zzz")
        page.click("#panel-landsraad .empty-filter button")  # Show all houses clears every filter
        self.assertEqual(visible(), 25)
        self.assertEqual(page.locator("#panel-landsraad .seg[aria-label=Specialization] button[aria-pressed=true]").count(), 1)
        # Tau's wording: top contributors are other players, left out on purpose
        text = page.inner_text("#panel-landsraad")
        self.assertIn("Top contributors per faction are other players, so this page does not show them.", text)
        self.assertEqual(self.problems, [])
        # on a phone the term is after the board and folded to one line, with a Show button
        phone = self.landsraad_tab(width=390)
        self.assertEqual(phone.locator("#term-body").is_hidden(), True)
        self.assertIn("Term 52 · Atreides · Exclusive Vehicle Import Rights", phone.inner_text("#panel-landsraad .term-sum"))
        self.assertEqual(phone.get_attribute("#panel-landsraad .term-toggle", "aria-expanded"), "false")
        board_bottom = phone.eval_on_selector("#panel-landsraad .board-layout", "e => e.getBoundingClientRect().bottom")
        self.assertGreater(phone.eval_on_selector("#panel-landsraad .term-panel", "e => e.getBoundingClientRect().top"), board_bottom)
        phone.click("#panel-landsraad .term-toggle")
        self.assertEqual(phone.locator("#term-body").is_visible(), True)
        self.assertEqual(phone.inner_text("#panel-landsraad .term-toggle"), "Hide")
        self.assertEqual(phone.locator("#panel-landsraad .term-sum").is_hidden(), True)
        # on a wide screen the panel is open and has no toggle
        self.assertEqual(page.locator("#term-body").is_visible(), True)
        self.assertEqual(page.locator("#panel-landsraad .term-toggle").is_hidden(), True)

    def test_the_three_tabs_have_no_write_control_and_make_no_request(self):
        page = self.landsraad_tab()
        requests = []
        page.on("request", lambda r: requests.append((r.method, r.url)))
        for tab in ("landsraad", "skills", "specializations"):
            page.click("#tab-" + tab)
            panel = "#panel-" + tab
            # the only box that takes text is a search box; nothing to set, save, grant, max or reset
            self.assertEqual(page.eval_on_selector_all(panel + " input, " + panel + " textarea, " + panel + " select, " + panel + " form, " + panel + " [contenteditable]",
                                                       "l => l.map(e => e.tagName + ':' + (e.type || ''))"), (["INPUT:search"] if tab != "specializations" else []))
            text = page.inner_text(panel).lower()
            for write in ("apply", "write now", "set decree", "grant", "reset", "max all", "restore", "set unspent", "pay for changes", "fill", "add xp"):
                self.assertIsNone(re.search(r"%s" % write, text), "%s shows %r" % (tab, write))
            self.assertEqual(page.locator(panel + " button[type=submit], " + panel + " [role=radio], " + panel + " [role=switch]").count(), 0)
        page.click("#tab-landsraad")
        page.click("#panel-landsraad .house >> nth=2")
        page.click("#panel-landsraad .filter-menu > summary")
        page.click("#tab-skills")
        page.click("#panel-skills .sk-tab >> nth=1")
        page.click("#tab-specializations")
        page.click("#panel-specializations .lane >> nth=2")
        # nothing was asked of any server by clicking around, but the portal's own pictures (GET, from its own folder)
        self.assertEqual({m for m, _ in requests} - {"GET"}, set(), requests)
        self.assertTrue(all("/portal/img/" in url for _, url in requests), requests)
        self.assertEqual(self.problems, [])

    def test_the_landsraad_says_when_it_cannot_know_your_part_and_never_shows_it_as_zero(self):
        page = self.landsraad_tab("d3")
        text = page.inner_text("#panel-landsraad")
        self.assertIn("has no way to say what your character contributed", text)
        self.assertIn("7 houses have no contribution figure in this copy, so they are only in All.", text)
        self.assertNotIn("top tier ·", text)  # no counts of tiers without your figure
        # a board of 7 houses is not a board: no seats, no verdict, no count, and the reason is on the page
        self.assertIn("HOUSE COUNT UNAVAILABLE", text.upper())
        self.assertIn("Board incomplete: 7 of 25 houses readable", text)
        self.assertEqual(page.locator("#panel-landsraad .seats").count(), 0)
        self.assertNotIn("SYSSELRAAD CONTESTED", text.upper())
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .seg[aria-label='Show houses'] button", "l => l.map(b => [b.textContent, b.disabled])"),
                         [["All", False], ["What is left", True], ["Not started", True], ["In progress", True], ["Top tier", True]])
        self.assertIsNone(re.search(r"[0-9]/[0-9] EARNED", text.upper()))  # no count of earned tiers without the figure
        self.assertIn("NOT REPORTED", text.upper())
        page.click("#panel-landsraad .house >> nth=2")
        detail = page.inner_text("#board-detail")
        self.assertIn("Not reported", detail)
        self.assertIn("Not known", detail)
        self.assertNotIn("Earned\n", detail)
        self.assertEqual(self.problems, [])

    def test_on_a_phone_the_landsraad_detail_opens_in_a_dialog_and_focus_returns_to_the_card(self):
        page = self.landsraad_tab("d1", 390)
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .houses", "l => getComputedStyle(l[0]).gridTemplateColumns.split(' ').length"), 2)
        page.click("#panel-landsraad .house >> nth=2")
        self.assertEqual(page.eval_on_selector("#board-dialog-title", "e => e.closest('dialog').open"), True)
        self.assertIn("HOUSE KENOLA", page.inner_text("dialog"))
        self.assertEqual(page.get_attribute("dialog", "aria-labelledby"), "board-dialog-title m-h")
        self.assertEqual(page.locator("#panel-landsraad .btn:has-text('Go to house intelligence')").is_visible(), False)  # the panel is not there on a phone
        page.click("dialog .btn")
        self.assertEqual(page.eval_on_selector("#board-dialog-title", "e => e.closest('dialog').open"), False)
        self.assertEqual(page.eval_on_selector("#panel-landsraad .house >> nth=2", "e => e === document.activeElement"), True)
        self.assertEqual(self.problems, [])

    def storage_tab(self, pick="d1", width=1280):
        page = self.open("#sample", width)
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=%s]" % pick)
        page.click("#tab-storage")
        return page

    def test_the_storage_tab_lists_bases_groups_containers_and_their_items(self):
        page = self.storage_tab()
        text = page.inner_text("#panel-storage")
        for expected in ("STORAGE", "Bases listed", "Containers", "Item rows in containers", "Vehicles with a cargo hold", "Read-only", "BASES (3)", "Windtrap Ridge", "Sietch Abbir", "OPEN BELOW",
                         "INVENTORY: WINDTRAP RIDGE", "Storage (3)", "Refining (1)", "Crafting (1)", "Other (2)", "Spice store", "Storage Container", "7,734", "Mineral Vault", "Only containers that belong to this base are listed"):
            self.assertIn(expected.upper(), text.upper())  # headings are drawn in capitals
        self.assertEqual(page.get_attribute("#panel-storage .seg button >> nth=0", "aria-pressed"), "true")
        page.click("#panel-storage .seg button >> nth=3")  # Other: the recycler
        self.assertIn("Recycler", page.inner_text("#panel-storage .stor-card"))
        self.assertIn("Quantum cache", page.inner_text("#panel-storage .stor-card"))  # a type the page does not know is Other
        self.assertEqual(page.eval_on_selector("#panel-storage [data-group='other']", "e => e === document.activeElement"), True)  # the row is drawn again, focus stays on the chosen group
        page.click("#panel-storage .seg button >> nth=0")
        page.click("#panel-storage [data-box='0']")  # Spice store
        box = page.inner_text("#stor-box-h")
        self.assertIn("INVENTORY: SPICE STORE", box.upper())
        table = page.inner_text("#panel-storage .stor-card:not([hidden]) >> nth=1")
        for expected in ("Spice Melange", "Iron Ingot", "Copper Ore", "Plasteel Plate", "1,450", "88%"):
            self.assertIn(expected, table)
        self.assertEqual(page.eval_on_selector("#stor-box-h", "e => e === document.activeElement"), True)  # focus goes to the opened items
        self.assertEqual(page.get_attribute("#panel-storage [data-box='0']", "aria-expanded"), "true")
        page.click("#panel-storage [data-box='0']")  # close again: focus returns to the button
        self.assertEqual(page.eval_on_selector("#panel-storage [data-box='0']", "e => e === document.activeElement"), True)
        page.click("#panel-storage [data-box='1']")  # Main chest is empty
        self.assertIn("This container is empty.", page.inner_text("#panel-storage"))
        self.assertEqual(self.problems, [])

    def test_the_storage_tab_says_what_it_cannot_know(self):
        page = self.storage_tab()
        page.click("#panel-storage table tbody tr:has-text('Sietch Annex') button")
        text = page.inner_text("#panel-storage")
        self.assertIn("INVENTORY: SIETCH ANNEX", text.upper())
        # the real data omits a container's type: no groups can be made, so the boxes are listed together and the page says why
        self.assertEqual(page.locator("#panel-storage [data-group]").count(), 0)
        self.assertIn("does not give the type of a container", text)
        self.assertIn("Water spares", text)
        self.assertIn("Mystery box", text)
        self.assertNotIn("TYPE", page.inner_text("#panel-storage .stor-card:not([hidden]) thead").upper())
        self.assertIn("slot capacity is not in this copy", text)
        page.click("#panel-storage table tbody tr:has-text('Outpost Nine') button")
        self.assertIn("No containers in this group.", page.inner_text("#panel-storage"))
        # a copy with no storage section at all: not zero, not an empty list
        page.click("#switch button[data-pick=d3]")
        page.click("#tab-storage")
        text = page.inner_text("#panel-storage")
        self.assertIn("Not reported", text)
        self.assertNotIn("Bases (0)", text)
        self.assertEqual(page.locator("#panel-storage table").count(), 0)
        self.assertEqual(self.problems, [])

    def test_an_empty_group_stays_chosen_and_says_so(self):
        page = self.storage_tab()
        page.click("#panel-storage table tbody tr:has-text('Outpost Nine') button")  # no box at all: Tau's four groups, each at 0
        self.assertEqual(page.locator("#panel-storage [data-group]").count(), 4)
        page.click("#panel-storage [data-group='refining']")  # an empty group stays the chosen one
        self.assertEqual(page.get_attribute("#panel-storage [data-group='refining']", "aria-pressed"), "true")
        self.assertEqual(page.get_attribute("#panel-storage [data-group='storage']", "aria-pressed"), "false")
        self.assertIn("Refining (0)", page.inner_text("#panel-storage"))
        self.assertIn("No containers in this group.", page.inner_text("#panel-storage"))
        self.assertEqual(page.eval_on_selector("#panel-storage [data-group='refining']", "e => e === document.activeElement"), True)

    def test_the_vehicle_cargo_holds_open_with_their_room(self):
        page = self.storage_tab()
        text = page.inner_text("#panel-storage")
        for expected in ("VEHICLES (4)", "17 of 20 slots used", "6 of 6 slots (full)", "12 of 40 slots used", "Carrier Ornithopter Cargo Container", "1 other vehicle has no cargo figures"):
            self.assertIn(expected.upper(), text.upper())
        self.assertEqual(page.locator("#panel-storage .tight.full").count(), 1)
        self.assertEqual(page.locator("#panel-storage .tight:not(.full)").count(), 1)  # 17 of 20 is nearly full
        self.assertIn("(nearly full)", page.locator("#panel-storage .tight:not(.full) .sr").text_content())
        page.click("#panel-storage [data-veh='0']")
        hold = page.inner_text("#panel-storage .stor-card:not([hidden]) >> nth=-1")
        for expected in ("Cargo hold: Buggy", "17 of 20 slots used", "Iron Ingot", "Copper Ore", "Spice Melange", "400", "100%"):
            self.assertIn(expected.upper(), hold.upper())
        self.assertEqual(page.eval_on_selector("#stor-hold-h", "e => e === document.activeElement"), True)
        self.assertEqual(self.problems, [])

    def test_a_base_and_a_vehicle_link_to_their_storage(self):
        page = self.storage_tab()
        page.click("#tab-bases")
        page.click("#panel-bases .item:has-text('Sietch Annex') button:has-text('Open storage')")
        self.assertEqual(page.get_attribute("#tab-storage", "aria-selected"), "true")
        self.assertIn("INVENTORY: SIETCH ANNEX", page.inner_text("#panel-storage").upper())
        page.click("#tab-vehicles")
        page.click("#panel-vehicles .item:has-text('Sandbike') button:has-text('Open storage')")
        self.assertEqual(page.get_attribute("#tab-storage", "aria-selected"), "true")
        self.assertIn("CARGO HOLD: SANDBIKE", page.inner_text("#stor-hold-h").upper())
        page.click("#tab-vehicles")
        self.assertEqual(page.locator("#panel-vehicles .item:has(h3:text-is('Ornithopter')) button:has-text('Open storage')").count(), 0)  # no cargo figures, no link
        self.assertEqual(self.problems, [])

    def test_hiding_names_hides_the_names_in_the_storage_tab(self):
        page = self.storage_tab()
        page.click("#hide-names")
        text = page.inner_text("#panel-storage")
        self.assertNotIn("Windtrap Ridge", text)
        self.assertNotIn("Sietch Abbir", text)
        self.assertIn("Base #", text)
        self.assertEqual(self.problems, [])

    def test_the_market_tab_shows_the_exchange_and_says_when_it_cannot_know_your_listings(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-market")
        text = page.inner_text("#panel-market")
        for expected in ("EXCHANGE, AT A GLANCE", "BUYBACK BOT", "60% of lowest price", "YOUR LISTINGS", "Example Plasteel Plate", "Items on the exchange: 6", "SOLD"):  # a status chip is upper case
            self.assertIn(expected, text)
        self.assertEqual(page.locator("#panel-market .items .item").count(), 3)  # two listings and one result, as cards
        self.assertEqual(page.locator("#panel-market .items table").count(), 0)
        self.assertEqual(page.locator("#panel-market .gauge").count(), 0)  # the players/bot split is in the tiles, not a bar
        self.assertEqual(page.locator("#panel-market .items .chip.ok").count(), 1)  # the sold result
        page.click("#switch button[data-pick=d3]")
        page.click("#tab-market")
        text = page.inner_text("#panel-market")
        self.assertIn("does not say which listings are yours", text)
        self.assertNotIn("You have nothing for sale", text)
        self.assertIn("Not available from this server", text)
        self.assertIn("NOT REPORTED", text.upper())  # the bot's settings are not reported on this sample
        self.assertIn("Items on the exchange: showing 6 of 300", text)
        self.assertEqual(self.problems, [])

    def open_market_with_total(self, total, keep_key=True):
        """The d3 sample's Market tab, its itemsTotal changed on the way in (a number, None for "not reported", or the key left out)."""
        import json

        def change(route):
            response = route.fetch()
            data = response.json()
            market = data["player"]["market"]
            if keep_key:
                market["itemsTotal"] = total
            else:
                market.pop("itemsTotal", None)
            route.fulfill(response=response, body=json.dumps(data))
        page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        self.addCleanup(page.close)
        self.problems = []
        page.on("console", lambda m: self.problems.append(m.text) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        page.route("**/sample/d3.json", change)
        page.goto(self.base + "#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d3]")
        page.click("#tab-market")
        return page.text_content("#panel-market")  # the note sits inside the closed list, which inner_text leaves out

    def test_an_item_total_that_is_not_reported_is_not_shown_as_the_number_of_items_held(self):
        text = self.open_market_with_total(None)
        self.assertIn("Items on the exchange: showing 6, total not reported", text)
        self.assertIn("the list may be cut", text)
        self.assertNotIn("showing 6 of", text)
        self.assertNotIn("Items on the exchange: 6", text)
        self.assertEqual(self.problems, [])
        text = self.open_market_with_total(300)  # a reported total reads as before
        self.assertIn("Items on the exchange: showing 6 of 300", text)
        self.assertNotIn("total not reported", text)
        text = self.open_market_with_total(None, keep_key=False)  # a dataset with no such key at all keeps the older reading: the items held are the whole list
        self.assertIn("Items on the exchange: 6", text)
        self.assertEqual(self.problems, [])

    def test_the_server_activity_and_live_map_tabs(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-server")
        text = page.inner_text("#panel-server")
        for expected in ("SERVER, AT A GLANCE", "READY", "7 of 40", "MESSAGE OF THE DAY", "Welcome to the example server", "The worm does not care", "As of the snapshot", "Daily at 04:30, warns 15 min before", "Open to everyone", "LEAVING HERE IS FREE"):
            self.assertIn(expected, text)
        page.click("#tab-activity")
        text = page.inner_text("#panel-activity")
        for expected in ("ACTIVITY, AT A GLANCE", "ONLINE", "Example Starter Kit", "DELIVERED", "Backpack was full"):
            self.assertIn(expected, text)
        self.assertEqual(page.locator("#panel-activity .items .item").count() >= 1, True)  # care packages are cards, not table rows
        self.assertEqual(page.locator("#panel-activity table").count(), 0)
        page.click("#tab-server")
        self.assertEqual(page.locator("#panel-server .gauge").count(), 1)  # players against capacity
        self.assertEqual(page.locator("#panel-server .chip.ok").count() >= 1, True)  # the state
        page.click("#tab-activity")
        page.click("#tab-map")
        text = page.inner_text("#panel-map")
        for expected in ("LIVE MAP, LAST KNOWN POSITIONS", "not a picture of the map", "1 base has no position", "HAGGA BASIN", "Windtrap Ridge", "-98,000 / 45,000", "Grid lines every"):
            self.assertIn(expected, text)
        self.assertEqual(page.locator("#panel-map svg.plot").count(), 1)
        self.assertEqual(page.locator("#panel-map svg.plot .pt").count(), 7)  # you, one base, five vehicles
        self.assertEqual(page.locator("#panel-map svg.plot .plot-num").count(), 7)  # each marker carries its row number
        self.assertEqual(page.locator("#panel-map table tbody tr").count(), 7)
        # the tools: kinds can be turned off (plot and table both), zoom in centres on the selected marker, Fit brings every point back
        self.assertEqual(page.locator("#panel-map button[aria-pressed=true]").count(), 3)  # You, Base, Vehicle shown
        page.click("#panel-map button:has-text('Vehicle (')")
        self.assertEqual(page.locator("#panel-map svg.plot .pt").count(), 2)
        self.assertEqual(page.locator("#panel-map table tbody tr").count(), 2)
        self.assertIn("Hidden: Vehicle", page.inner_text("#panel-map [role=status]"))
        self.assertIn("(VEHICLE HIDDEN)", page.inner_text("#panel-map table caption"))
        page.click("#panel-map button:has-text('Vehicle (')")
        self.assertEqual(page.locator("#panel-map table tbody tr").count(), 7)
        page.locator("#panel-map svg.plot .pt.base").focus()
        self.assertIn("Selected: 2. Base", page.inner_text("#panel-map .plot-selected"))
        for _ in range(4):
            page.click("#panel-map button:has-text('Zoom in')")
        status = page.inner_text("#panel-map [role=status]")
        self.assertIn("Zoom 4×", status)
        self.assertEqual(page.locator("#panel-map svg.plot .pt.base").count(), 1)  # centred on the selected base, so it stays
        self.assertEqual(page.locator("#panel-map table tbody tr").count(), 7)  # the table keeps every position
        self.assertIn("outside this view", page.inner_text("#panel-map"))
        page.click("#panel-map button:has-text('Fit')")
        self.assertEqual(page.locator("#panel-map svg.plot .pt").count(), 7)
        self.assertNotIn("outside this view", page.inner_text("#panel-map"))
        self.assertEqual(page.locator("#panel-map button:has-text('Same scale')").count(), 0)  # one map: nothing to compare
        page.click("#panel-map button:has-text('Zoom out')")
        page.click("#panel-map button:has-text('Zoom out')")
        self.assertEqual(page.locator("#panel-map button[aria-disabled=true]").count(), 1)  # at 0.5x, and the button says so
        page.click("#panel-map button:has-text('Zoom out')", force=True)  # Playwright treats aria-disabled as not clickable; a person can press it
        self.assertIn("Already at the widest view", page.inner_text("#panel-map [role=status]"))
        page.click("#panel-map button:has-text('Fit')")
        page.click("#panel-map button:has-text('Fit')")
        self.assertIn("Already at Fit", page.inner_text("#panel-map [role=status]"))
        self.assertEqual(page.locator("#panel-map svg.plot .hit").count(), 7)  # a finger-sized area under each marker
        page.click("#switch button[data-pick=d3]")
        page.click("#tab-server")
        text = page.inner_text("#panel-server")
        for expected in ("Europe", "3 of 40", "Deep Desert 1", "Not available from this server"):
            self.assertIn(expected, text)
        self.assertNotIn("MESSAGE OF THE DAY", text)
        page.click("#tab-activity")
        text = page.inner_text("#panel-activity")
        self.assertIn("Not available from this server", text)
        self.assertIn("OFFLINE", text)  # a status chip is upper case
        page.click("#tab-map")
        self.assertEqual(page.locator("#panel-map svg.plot").count(), 1)  # one map at a time, chosen with the buttons
        self.assertEqual(page.locator("#panel-map [aria-label=Map] button").count(), 2)  # Hagga Basin and Deep Desert
        self.assertIn("HAGGA BASIN", page.inner_text("#panel-map"))
        page.click("#panel-map button:has-text('Vehicle (')")  # turned off on Hagga Basin ...
        page.click("#panel-map [aria-label=Map] button:has-text('Deep Desert')")
        # ... it must not stay off on a map that has only vehicles, where there is no button to turn it back on
        self.assertEqual(page.locator("#panel-map svg.plot .pt").count(), 1)
        self.assertEqual(page.locator("#panel-map table tbody tr").count(), 1)
        self.assertEqual(page.locator("#panel-map [aria-label=Map] button[aria-pressed=true]").count(), 1)
        self.assertEqual(page.locator("#panel-map svg.plot").count(), 1)
        self.assertIn("DEEP DESERT", page.inner_text("#panel-map"))
        page.click("#panel-map button:has-text('Same scale')")
        self.assertIn("same scale on every map", page.inner_text("#panel-map [role=status]"))
        page.click("#switch button[data-pick=d2]")
        page.click("#tab-activity")
        self.assertIn("Care packages are off on this server", page.inner_text("#panel-activity"))
        page.click("#tab-server")
        self.assertIn("STARTING", page.inner_text("#panel-server"))  # a status chip is upper case
        self.assertIn("Closing soon", page.inner_text("#panel-server"))
        self.assertEqual(self.problems, [])

    def test_hide_names_replaces_names_everywhere_and_restores_them(self):
        page = self.open("#sample")
        page.wait_for_selector("#viewer:not([hidden])")
        names = ("Test Wanderer", "Test Scout", "Test Alt", "The Dust Walkers", "Windtrap Ridge", "Abbir", "Example Sietch Server", "Example Harko Server")
        everywhere = lambda: page.evaluate("""() => {
            const out = [document.title, document.body.innerText];
            for (const el of document.querySelectorAll("[aria-label],[title]")) out.push(el.getAttribute("aria-label"), el.getAttribute("title"));
            for (const t of document.querySelectorAll("svg title")) out.push(t.textContent);
            return out.filter(Boolean).join("\\n");
        }""")
        page.click("#switch button[data-pick=d1]")
        page.click("#tab-bases")
        before = everywhere()
        for name in names:
            self.assertIn(name, before)
        self.assertEqual(page.get_attribute("#hide-names", "aria-pressed"), "false")
        page.click("#hide-names")
        self.assertEqual(page.get_attribute("#hide-names", "aria-pressed"), "true")
        hidden = everywhere()
        for name in names:
            self.assertNotIn(name, hidden)
        self.assertIn("Character #1", hidden)
        self.assertIn("Base #1", hidden)
        self.assertIn("Server #1", hidden)
        page.click("#tab-map")  # a tab drawn while hidden is hidden too
        self.assertNotIn("Windtrap Ridge", everywhere())
        self.assertIn("Base #1", page.inner_text("#panel-map"))
        page.click("#tab-guild")  # the guild's name is hidden on the character's own Guild tab too
        guild_page = page.inner_text("#panel-guild")
        self.assertNotIn("Dust Walkers", guild_page)
        self.assertIn("Guild #1", guild_page)
        page.click("#tab-server")
        panel = page.inner_text("#panel-server")
        self.assertNotIn("Welcome to the example server", panel)  # the message of the day may name anyone
        self.assertNotIn("The worm does not care", panel)
        self.assertIn("Hidden while names are hidden.", panel)
        page.click("#switch button[data-pick=d3]")  # so is another character, and its page title
        for name in names + ("Alt's Outpost", "Sample Hopper"):
            self.assertNotIn(name, everywhere())
        page.click("#switch button[data-pick=all]")
        page.click("#tab-guilds")
        for name in names:
            self.assertNotIn(name, everywhere())
        page.click("#hide-names")
        self.assertEqual(page.get_attribute("#hide-names", "aria-pressed"), "false")
        self.assertIn("Test Wanderer", page.inner_text("#switch"))  # the switch row is drawn again with real names
        self.assertIn("The Dust Walkers", everywhere())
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
