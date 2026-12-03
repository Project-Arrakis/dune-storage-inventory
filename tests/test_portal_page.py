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
        self.assertEqual(page.locator("[role=tab]").count(), 10)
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
            if page.eval_on_selector_all(panel + " img.art", "l => l.every(i => i.complete)"):
                return
            page.wait_for_timeout(50)
        self.fail("pictures did not finish loading in " + panel)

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
                         [["img/vehicle/buggy.png", True, ""], ["img/vehicle/sandbike.png", True, ""]])
        self.assertEqual(page.eval_on_selector_all("#panel-vehicles .art.none", "l => l.map(b => [b.textContent, b.getAttribute('aria-hidden')])"), [["O", "true"]])
        self.assertNotIn("img/", page.inner_text("#panel-vehicles"))
        page.click("#tab-skills")
        text = page.inner_text("#panel-skills")
        for expected in ("SKILLS WITH A RANK", "3 of 5", "Assault Seeker", "3 of 3", "ABILITY SKILLS", "PASSIVE SKILLS"):
            self.assertIn(expected, text)
        for expected in ("SKILL SCHOOLS", "Rank points", "4 of 7", "Showing all schools, 5 skills"):
            self.assertIn(expected, text)
        page.click("#panel-skills .seg button >> nth=2")  # the Passive school only
        self.assertEqual(page.inner_text("#panel-skills [role=status]"), "Showing Passive, 2 of 5 skills, list below")
        self.assertEqual(page.locator("#panel-skills .seg button[aria-pressed=true]").count(), 1)
        self.assertEqual(page.locator("#panel-skills section.panel:not([hidden]) table caption").all_inner_texts(), ["PASSIVE SKILLS"])
        self.assertEqual(page.locator("#panel-skills section.panel .cut[aria-current=true], #panel-skills li[aria-current=true]").count(), 1)  # the chosen school's card is marked
        page.click("#panel-skills .seg button >> nth=0")
        self.assertEqual(page.inner_text("#panel-skills [role=status]"), "Showing all schools, 5 skills")
        page.click("#tab-specializations")
        text = page.inner_text("#panel-specializations")
        for expected in ("COMBAT", "4 of 41", "5,400", "UNSPENT SKILL POINTS", "TRACKS AT TOP LEVEL", "0 of 5", "KEYSTONES BOUGHT", "7 of 205"):
            self.assertIn(expected, text)
        self.assertEqual(page.locator("#panel-specializations .lane").count(), 5)
        self.pictures_loaded(page, "#panel-specializations")
        self.assertEqual(page.eval_on_selector_all("#panel-specializations .lane img.art", "l => l.every(i => i.naturalWidth > 0 && i.getAttribute('alt') === '')"), True)
        self.assertEqual(page.locator("#panel-specializations .lane img.art").count(), 5)
        self.assertTrue(page.eval_on_selector("#panel-specializations .lane[aria-current]", "b => b.textContent.includes('Combat')"))
        self.assertIn("12", page.inner_text("#spec-dossier"))  # the first path is open, with its level
        page.click("#panel-specializations .lane >> nth=3")  # the Gathering path
        dossier = page.inner_text("#spec-dossier")
        for expected in ("GATHERING", "3,300", "2 of 41", "/ 100"):
            self.assertIn(expected, dossier)
        self.assertEqual(page.locator("#panel-specializations .lane[aria-current]").count(), 1)  # one path is current at a time
        self.assertEqual(page.eval_on_selector("#spec-dossier progress", "p => [p.value, p.max]"), [9, 100])
        # a reader gets one sentence when a path is chosen, the button's name says the same and which path is current, and
        # the bars (which only repeat the words) are hidden from it
        self.assertEqual(page.inner_text("#panel-specializations [role=status]"), "Gathering, level 9 of 100, 3,300 XP, keystones 2 of 41 selected")
        self.assertEqual(page.get_attribute("#panel-specializations .lane >> nth=3", "aria-label"), "Gathering, level 9 of 100, 3,300 XP, keystones 2 of 41, selected")
        self.assertEqual(page.locator("#panel-specializations progress:not([aria-hidden=true])").count(), 0)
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
        self.assertEqual(page.locator("#panel-vehicles img.art").count(), 1)  # the Sandbike's still shows
        self.assertIn("Buggy", page.inner_text("#panel-vehicles"))

    def landsraad_tab(self, pick="d1", width=1280):
        page = self.open("#sample", width)
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#switch button[data-pick=%s]" % pick)
        page.click("#tab-landsraad")
        return page

    def test_the_landsraad_tab_shows_the_term_the_scores_and_the_board_with_pictures(self):
        page = self.landsraad_tab()
        text = page.inner_text("#panel-landsraad")
        for expected in ("The Landsraad", "TERM", "52", "REIGNING", "Atreides", "ACTIVE DECREE", "Special Vendor Active Armor", "(your time), in", "HOUSE ATREIDES", "HOUSE HARKONNEN",
                         "Also: 5 still open.", "The Landsraad board", "Showing 7 of 7 houses", "All (7)", "Where I gave (4)", "Still open (5)", "Sysselraad", "You gave 2,600"):
            self.assertIn(expected, text)
        self.assertEqual(page.locator("#panel-landsraad .house").count(), 7)
        self.pictures_loaded(page, "#panel-landsraad")
        # a house the picture table knows (Lindaren) shows its picture; the invented ones show their board number in a box; a decree has its picture
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .house img.art", "l => l.map(i => [i.getAttribute('src'), i.naturalWidth > 0, i.getAttribute('alt')])"), [["img/house/lindaren.png", True, ""]])
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .house .art.none", "l => l.map(b => b.textContent)"), ["01", "02", "03", "04", "05", "06"])
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .term-facts img.art", "l => l.map(i => [i.getAttribute('src'), i.naturalWidth > 0])"), [["img/decree/specialvendoractivearmor.png", True]])
        # "You gave 0" is never drawn: only a known figure above zero is
        self.assertNotIn("You gave 0", text)
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .house-mine.gave", "l => l.map(e => e.textContent)"), ["You gave 2,600", "You gave 1,200", "You gave 300", "You gave 150"])
        self.assertEqual(page.locator("#panel-landsraad .house[aria-current=true]").count(), 0)
        self.assertEqual(self.problems, [])

    def test_the_landsraad_filters_and_the_chosen_house_detail(self):
        page = self.landsraad_tab()
        visible = lambda: page.locator("#panel-landsraad .houses > li:not([hidden])").count()
        page.click("#panel-landsraad .seg button >> nth=1")  # Where I gave
        self.assertEqual(visible(), 4)
        self.assertIn("Showing 4 of 7 houses", page.inner_text("#panel-landsraad"))
        self.assertEqual(page.locator("#panel-landsraad .seg button[aria-pressed=true]").count(), 1)
        page.click("#panel-landsraad .seg button >> nth=2")  # Still open
        self.assertEqual(visible(), 5)
        page.click("#panel-landsraad .seg button >> nth=0")
        page.click("#panel-landsraad .house >> nth=2")  # Example Corrin: 1,200 given, open
        detail = page.inner_text("#board-detail")
        for expected in ("HOUSE 03", "EXAMPLE CORRIN", "STILL OPEN", "Server progress", "Your contribution", "1,200", "Thresholds met", "3 of 5", "(300 more needed)", "REWARD TIERS", "Threshold met", "Next threshold", "Not met", "cannot see whether one was collected"):
            self.assertIn(expected, detail)
        self.assertEqual(page.get_attribute("#panel-landsraad .house >> nth=2", "aria-current"), "true")
        self.assertIn("✓ Selected", page.inner_text("#panel-landsraad .house >> nth=2"))
        self.assertEqual(page.eval_on_selector("#board-dialog-title", "e => e.closest('dialog').open"), False)  # the dialog is for a phone only
        # the card's name carries the house number and the chosen state; a way to the detail is offered once a house is chosen
        self.assertEqual(page.get_attribute("#panel-landsraad .house >> nth=2", "aria-label"), "House 03, Example Corrin, selected, still open, 2,400 of 9,000, you gave 1,200")
        self.assertNotIn("selected", page.get_attribute("#panel-landsraad .house >> nth=3", "aria-label"))
        page.click("#panel-landsraad .btn:has-text('Go to house detail')")
        self.assertEqual(page.eval_on_selector("#board-detail h2", "e => e === document.activeElement"), True)
        page.click("#panel-landsraad .house >> nth=0")  # Example Atrea: taken by Atreides, so no 'next' reward
        detail = page.inner_text("#board-detail")
        self.assertIn("TAKEN BY ATREIDES", detail)
        self.assertNotIn("(300 more needed)", detail)
        self.assertEqual(page.locator("#panel-landsraad .house[aria-current=true]").count(), 1)
        page.click("#panel-landsraad .seg button >> nth=2")  # Still open hides the chosen (taken) house: the choice is cleared and the detail says so
        self.assertIn("Choose a house", page.inner_text("#board-detail"))
        self.assertEqual(page.locator("#panel-landsraad .house[aria-current=true]").count(), 0)
        self.assertEqual(self.problems, [])

    def test_the_landsraad_says_when_it_cannot_know_your_part_and_never_shows_it_as_zero(self):
        page = self.landsraad_tab("d3")
        text = page.inner_text("#panel-landsraad")
        self.assertIn("has no way to say what your character contributed", text)
        self.assertIn("7 houses have no contribution figure in this copy.", text)
        self.assertIn("Where I gave (0)", text)
        self.assertNotIn("You gave", text)
        page.click("#panel-landsraad .house >> nth=2")
        detail = page.inner_text("#board-detail")
        self.assertIn("Not reported", detail)
        self.assertIn("Not known", detail)
        self.assertNotIn("Threshold met", detail)
        page.click("#panel-landsraad .seg button >> nth=1")
        self.assertEqual(page.locator("#panel-landsraad .houses > li:not([hidden])").count(), 0)
        self.assertIn("Your contributions are not reported in this copy.", page.inner_text("#panel-landsraad"))
        page.click("#panel-landsraad .empty-filter button")
        self.assertEqual(page.locator("#panel-landsraad .houses > li:not([hidden])").count(), 7)
        self.assertEqual(self.problems, [])

    def test_on_a_phone_the_landsraad_detail_opens_in_a_dialog_and_focus_returns_to_the_card(self):
        page = self.landsraad_tab("d1", 390)
        self.assertEqual(page.eval_on_selector_all("#panel-landsraad .houses", "l => getComputedStyle(l[0]).gridTemplateColumns.split(' ').length"), 2)
        page.click("#panel-landsraad .house >> nth=2")
        self.assertEqual(page.eval_on_selector("#board-dialog-title", "e => e.closest('dialog').open"), True)
        self.assertIn("EXAMPLE CORRIN", page.inner_text("dialog"))
        self.assertEqual(page.get_attribute("dialog", "aria-labelledby"), "board-dialog-title m-h")
        self.assertEqual(page.locator("#panel-landsraad .btn:has-text('Go to house detail')").is_visible(), False)  # the panel is not there on a phone
        page.click("dialog .btn")
        self.assertEqual(page.eval_on_selector("#board-dialog-title", "e => e.closest('dialog').open"), False)
        self.assertEqual(page.eval_on_selector("#panel-landsraad .house >> nth=2", "e => e === document.activeElement"), True)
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
        self.assertEqual(page.locator("#panel-map svg.plot .pt").count(), 5)  # you, one base, three vehicles
        self.assertEqual(page.locator("#panel-map svg.plot .plot-num").count(), 5)  # each marker carries its row number
        self.assertEqual(page.locator("#panel-map table tbody tr").count(), 5)
        # the tools: kinds can be turned off (plot and table both), zoom in centres on the selected marker, Fit brings every point back
        self.assertEqual(page.locator("#panel-map button[aria-pressed=true]").count(), 3)  # You, Base, Vehicle shown
        page.click("#panel-map button:has-text('Vehicle (')")
        self.assertEqual(page.locator("#panel-map svg.plot .pt").count(), 2)
        self.assertEqual(page.locator("#panel-map table tbody tr").count(), 2)
        self.assertIn("Hidden: Vehicle", page.inner_text("#panel-map [role=status]"))
        self.assertIn("(VEHICLE HIDDEN)", page.inner_text("#panel-map table caption"))
        page.click("#panel-map button:has-text('Vehicle (')")
        self.assertEqual(page.locator("#panel-map table tbody tr").count(), 5)
        page.locator("#panel-map svg.plot .pt.base").focus()
        self.assertIn("Selected: 2. Base", page.inner_text("#panel-map .plot-selected"))
        for _ in range(4):
            page.click("#panel-map button:has-text('Zoom in')")
        status = page.inner_text("#panel-map [role=status]")
        self.assertIn("Zoom 4×", status)
        self.assertEqual(page.locator("#panel-map svg.plot .pt.base").count(), 1)  # centred on the selected base, so it stays
        self.assertEqual(page.locator("#panel-map table tbody tr").count(), 5)  # the table keeps every position
        self.assertIn("outside this view", page.inner_text("#panel-map"))
        page.click("#panel-map button:has-text('Fit')")
        self.assertEqual(page.locator("#panel-map svg.plot .pt").count(), 5)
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
        self.assertEqual(page.locator("#panel-map svg.plot .hit").count(), 5)  # a finger-sized area under each marker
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
