"""The shell page, in headless Chromium, against the REAL hosted server (tools/hosted_pilot.py), signed in, with the switch on.

tests/test_portal_shell.py runs the shell against a small server of its own. This file runs it the way a reader gets it: the pilot server over a real socket,
a session cookie from the sign-in (Steam's answer is a stub), the page at /new/, its scripts at /shell/, the vendored files and the reader's own data from the
data route. Two readers have different data, so "drawn from the reader's own data" is a comparison, not a coincidence.

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails. CHROMIUM_NO_SANDBOX=1 starts the browser without its own sandbox.
"""
import json, os, re, sys, unittest
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_hosted, hosted_pilot, hosted_static  # noqa: E402
from test_build_hosted import feed  # noqa: E402
from test_hosted_pilot import Browser, Env, STEAM_A, STEAM_B  # noqa: E402
from test_hosted_static import REAL, switch  # noqa: E402
from portal_scan import PLANT, plant, scan_text, scan_value  # noqa: E402
from portal_guards import DATA_ROUTES, SHELL_SCRIPTS, data_routes, NetworkGuard, asset_kind, load_budgets, over_budget, plant_inline_style, write_controls  # noqa: E402  (the guards every browser test of the new page shares, issue 134)


def dataset(tag, n):
    """A hosted dataset (cut by the same allow-list the collector uses) with inventory, reputation and the console's numbers, all of it marked by `tag`."""
    f = feed(tag, n)
    f["player"]["inventory"] = {"maxSlots": 40, "maxVolume": 300, "truncated": False, "rows": [
        {"item": "Literjon", "name": "Literjon " + tag, "category": "Water", "stacks": 3 + n, "slot": 0, "kind": "Backpack"},
        {"item": "ProcessedIce", "name": "Ice " + tag, "category": "Resources", "stacks": 4000 + n, "slot": 1, "kind": "Backpack"},
        {"item": "StillsuitBody", "name": "Suit " + tag, "category": "Armor", "stacks": 1, "quality": 3, "slot": 0, "kind": "Gear",
         "durability": 400 + n, "maxDurability": 500},
        {"item": "Maula", "name": "Pistol " + tag, "category": "Weapons", "stacks": 1, "quality": 2, "slot": 1, "kind": "Loadout", "durability": 90, "maxDurability": 90}]}
    f["player"]["reputation"] = [{"faction": "Atreides", "reputation": 8000 + n, "rank": 4, "rankLimit": 10000},
                                 {"faction": "Harkonnen", "reputation": 100 + n, "rank": 1, "rankLimit": 1000}]
    f["player"]["crafting"] = {"total": 40, "unlocked": 2, "truncated": False, "rows": [
        {"recipe": "Recipe_Suit" + tag, "name": "Suit recipe " + tag, "category": "Essentials", "source": "Schematics", "quality": 1},
        {"recipe": "Recipe_Bike" + tag, "name": "Bike recipe " + tag, "category": "Vehicles", "source": "Schematics"}]}
    console = {"level": 60 + n, "xp": 148000 + n, "solarisBackpack": 5000 + n, "health": 250, "maxHealth": 260}
    return build_hosted.hosted_dataset(f, {}, n, "S%d" % n, console=console)


class Hosted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
            playwright = sync_playwright().start()
            cls.addClassCleanup(playwright.stop)
            args = ["--no-sandbox"] if os.environ.get("CHROMIUM_NO_SANDBOX") else []
            cls.browser = playwright.chromium.launch(timeout=60000, args=args)
        except Exception as e:  # not installed, or no browser for it
            if os.environ.get("REQUIRE_PAGE_TESTS"):
                raise
            raise unittest.SkipTest("no headless browser: %s" % str(e).strip().split("\n")[0])
        cls.addClassCleanup(cls.browser.close)
        table = hosted_static.Table.load(REAL)
        cls.static = set(table.entries) | set(table.shell) | set(hosted_static.ALL_NEUTRAL) | set(table.aliases)  # every file the server may be asked for, besides the page and the data
        cls.error_page = {"/assets/" + n for n in hosted_pilot.ASSET_FILES}  # what the server's own 404 page loads

    def setUp(self):
        self.env = Env(self, app_kw=dict(vendor_dir=REAL))
        self.data = {}
        for tag, n in (("Aaa", 1), ("Bbb", 2)):
            self.data[tag] = dataset(tag, n)
            with open(os.path.join(self.env.datasets, self.env.tokens[tag]), "w", encoding="utf-8") as f:
                json.dump(self.data[tag], f)
        self.origin = "http://127.0.0.1:%d" % self.env.port
        self.assertEqual(self.env.app.host, "127.0.0.1:%d" % self.env.port)
        switch(self.env, "on\n")

    def reader(self, steam_id):
        """A browser context that holds the session cookie of a reader who signed in through the real sign-in flow."""
        jar = Browser(self.env)
        self.env.sign_in(jar, steam_id)
        self.assertTrue(jar.sid())
        context = self.browser.new_context(viewport={"width": 1400, "height": 1000})
        self.addCleanup(context.close)
        context.add_cookies([{"name": self.env.app.cookie_session, "value": jar.sid(), "url": self.origin, "httpOnly": True}])
        return context

    def open(self, context, path="/new/", draws=True, data=DATA_ROUTES):
        page = context.new_page()
        self.problems, self.responses, self.requests, self.bodies = [], [], [], {}
        page.on("console", lambda m: self.problems.append("%s: %s" % (m.type, m.text)) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        page.on("request", lambda r: self.requests.append(r.url))
        # every request on every test: this server, GET only, in the manifest, no /api/, two data reads at most. A page that is not expected to draw is the server's own plain answer, which loads its own few files.
        self.net = NetworkGuard(page, self.origin, self.static if draws else self.static | self.error_page, ("/new/",), data=data, log=self.env.logbuf)
        self.addCleanup(self.net.assert_clean, self)

        def seen(r):
            self.responses.append((r.url, r.status, {k.lower(): v for k, v in r.headers.items()}))
            if "/portal/data/" in r.url:
                try:
                    self.bodies[r.url] = r.text()
                except Exception:
                    pass
        page.on("response", seen)
        page.add_init_script("window.__violations = []; document.addEventListener('securitypolicyviolation', e => window.__violations.push(e.violatedDirective + ' ' + e.blockedURI));")
        page.goto(self.origin + path, wait_until="networkidle")
        if draws:
            try:
                page.wait_for_selector("#sumcard", timeout=10000)
            except Exception:
                self.fail("the page did not draw the summary. problems: %s; failed: %s; main: %r" % (
                    self.problems, [(u.replace(self.origin, ""), s) for u, s, _ in self.responses if s >= 400], page.inner_text("#main")[:300]))
        return page

    def table(self, page):
        return page.eval_on_selector_all("#main table tbody tr", "rows => rows.map(r => [...r.children].map(c => c.innerText.trim()))")

    def draws_inventory_and_reputation_of(self, page, tag, n):
        mine = self.data[tag]["player"]
        text = page.inner_text("body").lower()
        self.assertIn(mine["overview"]["characterName"].lower(), text)
        self.assertIn("inventory: %d items carried" % len(mine["inventory"]["rows"]), page.inner_text("#main").lower())
        self.assertIn("{:,}".format(5000 + n), page.inner_text("#sumcard"))  # the console number of this reader
        backpack = [r for r in mine["inventory"]["rows"] if r["kind"] == "Backpack"]
        self.assertEqual([row[1] for row in self.table(page)], [r["name"] for r in backpack])
        self.assertEqual([row[2] for row in self.table(page)], [str(r["stacks"]) for r in backpack])
        page.click('button[data-invg="character"]')
        page.wait_for_selector('button[data-invg="character"].on', timeout=10000)
        gear = [r for r in mine["inventory"]["rows"] if r["kind"] == "Gear"]
        self.assertEqual([row[1] for row in self.table(page)], [r["name"] for r in gear])
        page.click('button[data-invg="loadout"]')  # issue 202: the loadout survives the hosted build and is its own list
        page.wait_for_selector('button[data-invg="loadout"].on', timeout=10000)
        loadout = [r for r in mine["inventory"]["rows"] if r["kind"] == "Loadout"]
        self.assertEqual(len(loadout), 1)
        self.assertEqual([row[1] for row in self.table(page)], [r["name"] for r in loadout])
        page.click('button[data-sub="char:reputation"]')
        page.wait_for_selector("#main :text-is('Faction reputation')", timeout=10000)
        page.wait_for_load_state("networkidle")
        rows = self.table(page)
        self.assertEqual([r[0] for r in rows], [r["faction"] for r in mine["reputation"]])
        for row, rep in zip(rows, mine["reputation"]):
            self.assertEqual(row[1].replace(",", ""), str(rep["reputation"]), row)

    # ---- the done-when of the issue

    def test_a_signed_in_reader_sees_inventory_and_reputation_from_their_own_data_with_no_error_and_no_violation(self):
        page = self.open(self.reader(STEAM_A))
        self.draws_inventory_and_reputation_of(page, "Aaa", 1)
        self.assertEqual(self.problems, [])
        self.assertEqual(page.evaluate("window.__violations"), [])
        # the control: a style attribute written as text IS a violation, so the silence above is not a blind spot
        self.assertTrue(plant_inline_style(page))
        # the other reader's values are nowhere in the page, in what it asked for, or in what the server sent it
        everything = page.content() + "\n".join(self.bodies.values()) + "\n".join(self.requests)
        for word in ("CharBbb", "GuildBbb", "Literjon Bbb", "Ice Bbb", "Suit Bbb", "MateABbb", "BaseBbb", "VehBbb"):
            self.assertNotIn(word, everything, word)
        shown = page.inner_text("body") + chr(10).join(self.bodies.values())
        for number in ("8002", "8,002", "5002", "5,002"):  # the other reader's numbers, in what is drawn and what was sent
            self.assertNotIn(number, shown, number)
        self.assertEqual(page.evaluate("[Object.keys(localStorage), Object.keys(sessionStorage)]"), [[], []])

    def test_the_theme_menu_has_no_skin_studio_and_the_page_loads_neither_of_its_files(self):
        """Issue 321: the studio's dialog names the editor and keeps named profiles in the browser; the hosted page does not offer it."""
        page = self.open(self.reader(STEAM_A))
        asked = [u[len(self.origin):] for u in self.requests if u.startswith(self.origin)]
        self.assertEqual([p for p in asked if "skin-studio" in p], [])  # neither the script nor the style is asked for
        self.assertIn("/theme-menu.js", asked)  # the menu itself is loaded
        self.assertEqual(page.evaluate("typeof window.TauSkinStudio"), "undefined")
        page.click("#theme-btn")
        page.wait_for_selector("#theme-menu:not([hidden])")
        self.assertEqual(page.locator("#theme-menu [role=menuitemradio]").count() > 10, True)  # the menu is open and has its choices, so the next lines are not blind
        self.assertEqual(page.locator("#theme-studio").count(), 0)
        self.assertEqual(page.locator("#theme-menu [role=menuitem]").count(), 0)  # the studio was the only item that was not a choice
        menu = page.inner_text("#theme-menu").lower()
        for word in ("studio", "skin"):
            self.assertNotIn(word, menu, word)
        self.assertEqual(page.evaluate("document.body.innerText.toLowerCase().includes('studio')"), False)
        self.assertEqual(self.problems, [])

    def test_every_request_goes_to_this_server_and_the_data_read_is_the_profile_and_the_first_dataset_only(self):
        page = self.open(self.reader(STEAM_A))
        self.draws_inventory_and_reputation_of(page, "Aaa", 1)
        self.assertTrue(self.requests)
        for url in self.requests:
            self.assertTrue(url.startswith(self.origin + "/") or url.startswith("data:"), url)
        paths = [u[len(self.origin):] for u, _, _ in self.responses if u.startswith(self.origin)]
        self.assertEqual(sorted(p for p in paths if p.startswith("/portal/")), ["/portal/data/d1.json", "/portal/data/profile.json"])
        self.assertEqual([p for p in paths if p.startswith("/api/")], [])  # the stand-in answers these in the page; none reaches the server
        self.assertEqual(sorted(p for p in paths if p.startswith("/shell/")),
                         sorted("/shell/" + n for n in ("readonly.js", "standin.js", "adapter.js", "source.js", "livemap-stub.js", "shell.css")))
        self.assertIn("/new/", paths)
        self.assertTrue(all(status < 400 for _, status, _ in self.responses), [(u, s) for u, s, _ in self.responses if s >= 400])
        log = self.env.logbuf.getvalue()
        self.assertEqual(re.findall(r"status=(?:4|5)\d\d", log), [], log)  # the server logged no refusal, limit or error for the whole boot
        for line in log.strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
        self.assertEqual(self.problems, [])

    def test_every_answer_to_the_page_carries_the_policy_and_nosniff(self):
        self.open(self.reader(STEAM_A))
        self.assertGreater(len(self.responses), 30)  # a boot is dozens of files
        for url, status, headers in self.responses:
            if not url.startswith(self.origin):
                continue
            where = url[len(self.origin):]
            self.assertEqual(headers.get("x-content-type-options"), "nosniff", where)
            policy = headers.get("content-security-policy", "")
            self.assertIn("default-src 'none'", policy, where)
            self.assertIn("frame-ancestors 'none'", policy, where)
            self.assertNotIn("unsafe", policy, where)
            if where.startswith("/portal/data/"):
                self.assertEqual(headers.get("cache-control"), "no-store", where)
            else:
                self.assertEqual(policy, hosted_static.STATIC_POLICY, where)
                self.assertIn("private", headers.get("cache-control", ""), where)
                self.assertNotIn("public", headers.get("cache-control", ""), where)
                self.assertEqual(headers.get("vary"), "Cookie", where)
            if where in ("/new/",) or where.startswith("/shell/"):
                self.assertEqual(headers.get("cache-control"), "private, no-cache", where)
                self.assertRegex(headers.get("etag", ""), r'^"[0-9a-f]{64}"$', where)

    def test_a_second_reader_sees_their_own_data_and_not_the_first_readers(self):
        a = self.open(self.reader(STEAM_A))
        self.draws_inventory_and_reputation_of(a, "Aaa", 1)
        b = self.open(self.reader(STEAM_B))
        self.draws_inventory_and_reputation_of(b, "Bbb", 2)
        self.assertEqual(b.locator("#chrome .d-seg").count(), 0)  # one character: no switch (issue 185)
        everything = b.content() + "\n".join(self.bodies.values())
        for word in ("CharAaa", "GuildAaa", "Literjon Aaa", "Ice Aaa", "Suit Aaa", "MateAAaa", "BaseAaa", "VehAaa"):
            self.assertNotIn(word, everything, word)
        self.assertEqual(self.problems, [])

    def test_a_signed_out_browser_gets_neither_the_page_nor_the_data(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page = self.open(context, draws=False)
        self.assertEqual(page.locator("#sumcard, #main table, #nav button").count(), 0)
        self.assertEqual([s for u, s, _ in self.responses if u == self.origin + "/new/"], [403])  # issue 256: a small page, not a bare "Not found"
        self.assertEqual(page.locator('a[href="/login"]').count(), 1)  # with the sign-in link
        self.assertIn("signed in", page.inner_text("main").lower())
        self.assertEqual([u for u, _, _ in self.responses if "/shell/" in u or "/portal/data/" in u], [])  # it never got far enough to ask
        for path in ("/shell/adapter.js", "/portal/data/profile.json", "/portal/data/d1.json"):
            got = page.evaluate("async p => { const r = await fetch(p, {credentials: 'same-origin'}); const t = await r.text(); return [r.status, /Char|TAU_READ_ONLY|PortalStandin|PortalAdapter/.test(t)]; }", path)
            self.assertEqual(got, [404, False], path)
        self.assertNotIn("CharAaa", page.content())

    def test_with_the_switch_off_the_page_is_not_served_even_to_a_signed_in_reader(self):
        context = self.reader(STEAM_A)
        switch(self.env, "off\n")
        page = self.open(context, draws=False)
        self.assertEqual([s for u, s, _ in self.responses if u == self.origin + "/new/"], [503])  # issue 256: "temporarily off", for a signed-in player
        self.assertIn("temporarily off", page.inner_text("main").lower())
        self.assertEqual(page.locator("#sumcard").count(), 0)
        for path in ("/shell/adapter.js", "/shell/readonly.js", "/app.js"):
            self.assertEqual(page.evaluate("p => fetch(p).then(r => r.status)", path), 404, path)
        self.assertEqual(page.evaluate("fetch('/portal/data/d1.json').then(r => r.status)"), 200)  # the old data route is not behind the switch
        switch(self.env, "on\n")
        page = self.open(context)  # and back on, the same session draws it
        self.assertEqual(self.problems, [])

    def test_crafting_draws_its_category_rail_with_names_and_no_console_message_and_no_failed_request(self):
        """Issue 142: the rail asks for pictures that are not vendored. The server answers their 28 fixed addresses with an empty 200, so the page shows
        each category's name and the browser writes nothing, and the server logs no refusal."""
        page = self.open(self.reader(STEAM_A))
        page.click('button[data-sub="player:crafting"]')
        page.wait_for_selector("#crout tbody tr", timeout=10000)
        page.wait_for_function("() => document.querySelectorAll('#crhead .catbtn').length > 0 && document.querySelectorAll('#crhead img.catic').length === 0", timeout=10000)  # an arrow function: the page's policy forbids evaluating a string
        page.wait_for_load_state("networkidle")
        self.assertEqual(self.problems, [])
        self.assertEqual(page.evaluate("window.__violations"), [])
        self.assertEqual([(u[len(self.origin):], s) for u, s, _ in self.responses if s >= 400], [])
        asked = sorted(u[len(self.origin):] for u, _, _ in self.responses if "/categories/" in u)
        self.assertTrue(asked)
        for path in asked:
            self.assertIn(path, hosted_static.NEUTRAL)
        for url, status, headers in self.responses:
            if "/categories/" in url:
                self.assertEqual((status, headers.get("content-type"), headers.get("content-length")), (200, "image/png", "0"), url)
        rail = page.eval_on_selector_all("#crhead .catbtn", "bs => bs.map(b => [b.classList.contains('cattext'), b.querySelectorAll('img').length, b.innerText.trim()])")
        self.assertGreaterEqual(len(rail), 3)
        for has_text_class, pictures, name in rail:
            self.assertEqual((has_text_class, pictures), (True, 0))
            self.assertTrue(name)
        log = self.env.logbuf.getvalue()
        self.assertEqual(re.findall(r"status=(?:4|5)\d\d", log), [], log)

    def test_a_planted_write_from_the_page_is_refused_in_the_page_and_never_reaches_the_server(self):
        page = self.open(self.reader(STEAM_A))
        before = self.env.logbuf.getvalue()
        page.wait_for_selector("#home-link")  # the player's bar is drawn: its controls are the ones a planted write would imitate (issue 185)
        for action in ("/unlink", "/logout", "/logout-all"):
            got = page.evaluate("async (p) => { const r = await fetch(p, {method: 'POST', body: 'confirm=delete'}); return [r.status, (await r.json()).code]; }", action)
            self.assertEqual(got, [409, "read_only"], action)
        self.assertEqual(self.env.logbuf.getvalue(), before)  # the stand-in refused them before the network
        self.assertEqual(self.problems, [])

    # ---- the budgets (issue 134): what one boot asks for, and how soon the first tab is drawn

    def boot_measure(self, page, drawn_ms):
        """The numbers a boot is held to: requests and bytes by kind (the data answers are counted as requests, not as bytes: their size is the reader's own), and the time to the first drawn tab."""
        size = {"page": 0, "script": 0, "style": 0, "font": 0, "image": 0, "other": 0}
        mine = [(u[len(self.origin):], h) for u, s, h in self.responses if u.startswith(self.origin)]
        for path, headers in mine:
            kind = asset_kind(path.split("?", 1)[0])
            if kind == "data":
                continue
            self.assertIn("content-length", headers, path)  # the server sends the length of every file it serves; a missing one would let a file slip past the byte count
            size[kind] += int(headers["content-length"])
        return {"requests": len(mine), "total bytes": sum(size.values()), "script bytes": size["script"], "style bytes": size["style"],
                "font bytes": size["font"], "image bytes": size["image"], "draw ms": drawn_ms}

    def test_one_boot_stays_inside_the_request_byte_and_first_draw_budgets(self):
        """Requests and bytes of a boot are exact for a given tree, so they are held tightly (the limit is the measured value plus a margin). The time to the first drawn tab depends on the machine, so it is
        only a hang catcher with a wide margin (the page is drawn within a second on a CI runner); the real first-paint guard is what holds the paint up (the static budget of the render-blocking files)."""
        context = self.reader(STEAM_A)
        context.add_init_script("window.__drawn = null; new MutationObserver(() => { if (window.__drawn === null && document.querySelector('#sumcard')) window.__drawn = performance.now(); }).observe(document, {childList: true, subtree: true});")
        page = self.open(context)
        page.wait_for_function("() => window.__drawn !== null", timeout=10000)  # an arrow function: the page's policy forbids evaluating a string
        measured = self.boot_measure(page, round(page.evaluate("window.__drawn")))
        self.assertEqual(over_budget(measured, load_budgets()["runtime"]), [], "measured: %s" % measured)
        peak = self.env.server.peak_client  # a real browser opens a few connections at once; the cap per client is sized for a whole boot's requests at once (the front door may open that many)
        print("BOOT: %d requests, most in flight at once from this one client %d, cap per client %d" % (measured["requests"], peak, hosted_pilot.MAX_PER_CLIENT))
        self.assertLessEqual(peak, hosted_pilot.MAX_PER_CLIENT)
        self.assertGreaterEqual(hosted_pilot.MAX_PER_CLIENT, measured["requests"])
        self.assertEqual(self.problems, [])

    def test_the_budget_rule_reports_each_kind_of_growth_of_a_boot(self):
        """Planted failures of the check above: a boot that asks for one more file, a bigger script, a slow first draw, and a limit that nothing measures."""
        limits = load_budgets()["runtime"]
        self.assertTrue(limits, "the runtime budgets are set")
        fine = dict(limits)  # a boot exactly at every limit is inside the budget
        self.assertEqual(over_budget(fine, limits), [])
        for key in limits:
            grown = dict(fine, **{key: limits[key] + 1})
            self.assertEqual([p.split(":")[0] for p in over_budget(grown, limits)], [key], key)
        self.assertEqual(len(over_budget({}, limits)), len(limits))

    # ---- the test layer (issue 134): what the guards watch, and the proof that each one fires

    def test_every_request_of_a_boot_and_two_tabs_is_a_get_of_the_manifest_and_only_the_two_data_routes_are_read(self):
        page = self.open(self.reader(STEAM_A))
        self.draws_inventory_and_reputation_of(page, "Aaa", 1)
        page.click('button[data-sub="player:crafting"]')
        page.wait_for_selector("#crout tbody tr", timeout=10000)
        page.wait_for_load_state("networkidle")
        self.assertEqual(self.net.problems(), [])
        self.assertEqual(self.net.reads(), sorted(DATA_ROUTES))  # the profile, then the first dataset it names: nothing else is ever read
        self.assertTrue(all(method == "GET" for method, _ in self.net.requests))
        self.assertEqual([u for _, u in self.net.requests if "/api/" in u], [])  # the stand-in answers these inside the page: none reaches the server
        self.assertGreater(len(self.net.requests), 30)
        self.assertEqual(sorted(u[len(self.origin):] for _, u in self.net.requests if "/shell/" in u), sorted(SHELL_SCRIPTS))
        events = set(self.net.server_events())
        self.assertTrue(events <= {"static", "data", "vendored"}, "the server logged more than files and data for the page: %s" % sorted(events))  # what the server logged for the page

    def test_PLANTED_a_request_the_page_must_not_make_is_reported_by_the_guard_and_is_not_silent(self):
        page = self.open(self.reader(STEAM_A))
        self.assertEqual(self.net.take(), [])  # clean to begin with
        planted = {
            "an /api/ read that reaches the network": ("() => { new Image().src = '/api/planted.png'; }", "/api/ request reached the network"),
            "a write (a beacon)": ("() => navigator.sendBeacon('/planted-beacon', 'x=1')", "is a write"),
            "a GET of a file that is not in the manifest": ("() => { new Image().src = '/planted-not-in-the-manifest.png'; }", "is not in the manifest"),
            "a data route that is not the page's": ("() => fetch('/portal/data/d2.json').then(r => r.status)", "data route the page may not read"),
            "a data route with a query": ("() => fetch('/portal/data/d1.json?planted=1').then(r => r.status)", "carries a query"),
        }
        for what, (script, words) in planted.items():
            page.evaluate(script)
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(200)
            found = self.net.take()
            self.assertTrue(any(words in f for f in found), "%s was not reported: %s" % (what, found))
        # a write that the stand-in refuses never leaves the page: the guard sees nothing, and that is the stand-in's doing
        self.assertEqual(page.evaluate("fetch('/unlink', {method: 'POST', body: 'x'}).then(r => r.status)"), 409)
        self.assertEqual(self.net.take(), [])
        # another host is stopped by the page's policy (a violation) or, failing that, seen by the guard: one of the two layers fires
        page.evaluate("() => { new Image().src = 'http://127.0.0.1:1/planted-other-host.png'; }")
        page.wait_for_timeout(500)
        self.assertTrue(page.evaluate("window.__violations.length > 0") or self.net.take(), "another host was neither refused by the policy nor seen by the guard")
        self.net.take()

    def test_PLANTED_an_inline_style_and_a_control_that_writes_are_found(self):
        page = self.open(self.reader(STEAM_A))
        self.assertEqual(page.evaluate("window.__violations"), [])
        before = write_controls(page)  # the Inventory tab has a search field; the count is what is compared
        self.assertTrue(plant_inline_style(page))  # the policy refuses it and says so
        page.evaluate("() => { const i = document.createElement('input'); i.type = 'text'; document.querySelector('#main').appendChild(i); }")
        self.assertEqual(write_controls(page), before + 1)
        page.evaluate("() => { const b = document.createElement('button'); b.id = 'btnDiscard'; document.body.appendChild(b); }")
        self.assertEqual(write_controls(page), before + 2)

    def test_a_planted_id_in_the_data_is_refused_by_the_server_and_never_reaches_an_answer_of_the_adapter(self):
        """Two lines of defence, each shown to hold. A collector that forgot to cut sends an identity and a secret in every object: the server refuses such a dataset (its own
        re-check, which the data route runs on every read). And if one reached the page anyway, the adapter must not pass it on: every answer it builds from the planted data is clean."""
        planted = plant(self.data["Aaa"])
        self.assertTrue(build_hosted.forbidden_keys(planted))  # the control: the server's check does see the plant
        context = self.reader(STEAM_A)
        page = self.open(context)
        self.draws_inventory_and_reputation_of(page, "Aaa", 1)
        routes = page.evaluate("d => PortalAdapter.build(d)", planted)  # the second line: every answer the adapter builds from the planted data
        self.assertGreater(len(routes), 15)
        for route, answer in routes.items():
            self.assertEqual(scan_value(answer, route), [], route)
        for what, value in PLANT.items():
            self.assertNotIn(value, json.dumps(routes), what)
        with open(os.path.join(self.env.datasets, self.env.tokens["Aaa"]), "w", encoding="utf-8") as f:  # the first line: the server, with the plant in the file it reads
            json.dump(planted, f)
        for path in ("/portal/data/d1.json", "/portal/data/profile.json"):
            got = context.request.get(self.origin + path)
            body = got.text()
            for what, value in PLANT.items():
                self.assertNotIn(value, body, "%s: %s" % (path, what))
            if path.endswith("d1.json"):
                self.assertEqual(got.status, 404, path)  # a dataset that is not clean is not served
        self.assertEqual(self.net.problems(), [])

    # ---- the Notices page (issue 186)

    NOTICES = ("Game artwork", "Your data", "Unlink and delete")

    def check_notices_page(self, page, storage=([], [])):
        """What the Notices page must show and must not be: the three notices, the art notice's lists, no control, no script of the shell, no storage, no data."""
        page.wait_for_selector("h2:text-is('Notices')", timeout=10000)
        self.assertEqual(page.title(), "Notices - Player Portal")
        self.assertEqual([h.strip() for h in page.eval_on_selector_all("main h3", "hs => hs.map(h => h.textContent)")], list(self.NOTICES))
        text = page.inner_text("main")
        for words in ("The artwork belongs to Funcom", "Pictures shown", "Pictures not shown", "Hagga Basin and Deep Desert map pictures", "taken out",
                      "Nothing you do here changes your game, your character or your data", "Unlink and delete my data", "never by coordinates",
                      "are read in passing too", "a third-party service that ends the secure connection for the operator", "can technically see what is sent",
                      "at most every five minutes", "kept for 14 days", "kept for up to 30 days", "local and session storage"):
            self.assertIn(words.lower(), text.lower().replace("\n", " "), words)
        self.assertEqual(page.locator("form, input, button, select, textarea, img, iframe").count(), 0)  # no control of any kind, and no picture
        self.assertEqual(write_controls(page), 0)
        self.assertEqual(page.eval_on_selector_all("script", "s => s.map(x => x.getAttribute('src'))"), ["/look-boot.js"])  # none of the shell's scripts, nothing inline
        self.assertEqual(page.eval_on_selector_all("a", "a => a.map(x => x.getAttribute('href'))"), ["/new/", "/notices/tau-HOSTED-NOTICES.txt", "/"])
        # issue 337: no word under 12 px (a card's heading was 11), and a line of text is a column, not the width of a wide window
        self.assertEqual(page.evaluate("[...document.querySelectorAll('main *')].filter(e => [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 12).map(e => e.tagName + ' ' + getComputedStyle(e).fontSize)"), [])
        self.assertLessEqual(page.evaluate("document.querySelector('main').getBoundingClientRect().width"), 720)
        self.assertEqual(page.evaluate("window.__violations"), [])
        self.assertEqual(page.evaluate("[Object.keys(localStorage), Object.keys(sessionStorage)]"), [list(k) for k in storage])  # the page writes nothing: what the tab held before is all there is
        # no player's data: neither reader's character, guild, base or numbers, and nothing the scan rules know
        for word in ("CharAaa", "CharBbb", "GuildAaa", "GuildBbb", "BaseAaa", "BaseBbb", "VehAaa", "VehBbb", "Literjon", "5001", "5002", "76561"):
            self.assertNotIn(word, text + page.content(), word)
        self.assertEqual(scan_text(page.content() + "\n" + text), [])

    def test_the_notices_page_is_one_click_from_the_portal_page_shows_the_notices_and_asks_for_nothing_else(self):
        page = self.open(self.reader(STEAM_A))
        self.assertEqual(page.get_attribute("#notices-link", "href"), "/new/notices")
        self.assertEqual(self.net.take(), [])
        before = len(self.requests)
        page.click("#notices-link")
        page.wait_for_url(self.origin + "/new/notices")
        page.wait_for_load_state("networkidle")
        self.check_notices_page(page, ([], ["tabr-tau-view"]))  # the editor's page saved its last view in the tab when it was left (its own code, on pagehide); the Notices page writes nothing
        asked = [u[len(self.origin):] for u in self.requests[before:]]
        self.assertIn("/new/notices", asked)
        self.assertEqual([p for p in asked if p.startswith(("/portal/", "/api/", "/shell/"))], ["/shell/shell.css"])  # no data read, no stand-in, no script of the shell; its style sheet only (issue 337)
        for url in self.requests[before:]:
            self.assertTrue(url.startswith(self.origin + "/") or url.startswith("data:"), url)
        self.assertEqual(self.net.problems(), [])  # every request: this server, GET, a file of the table
        self.assertEqual(self.problems, [])
        # the policy and the headers of the page itself are the static ones
        headers = [h for u, s, h in self.responses if u == self.origin + "/new/notices"][0]
        self.assertEqual(headers.get("content-security-policy"), hosted_static.STATIC_POLICY)
        self.assertEqual((headers.get("x-content-type-options"), headers.get("cache-control"), headers.get("vary")), ("nosniff", "private, no-cache", "Cookie"))
        self.assertTrue(plant_inline_style(page))  # the control: the policy would refuse an inline style, so the silence above is not a blind spot
        # the way back is a link, and the portal page draws again from the reader's own data
        page.click("#back-link")
        page.wait_for_url(self.origin + "/new/")
        page.wait_for_selector("#sumcard", timeout=10000)
        self.draws_inventory_and_reputation_of(page, "Aaa", 1)

    def test_the_notices_page_opened_directly_is_the_same_page_for_every_reader_and_holds_no_one_s_data(self):
        for steam_id in (STEAM_A, STEAM_B):
            context = self.reader(steam_id)
            page = self.open(context, "/new/notices", draws=False)
            self.check_notices_page(page)
            self.assertEqual([u for u in self.requests if "/portal/" in u or "/api/" in u], [])
            self.assertEqual(self.problems, [])
            self.assertEqual(self.net.problems(), [])
            with open(os.path.join(ROOT, "portal", "shell", "notices.html"), "rb") as f:
                self.assertEqual(context.request.get(self.origin + "/new/notices").body(), f.read())  # byte for byte the committed file, the same for both readers

    def test_a_visitor_with_no_session_gets_no_notices_page(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        got = context.request.get(self.origin + "/new/notices")
        self.assertEqual(got.status, 404)
        self.assertNotIn("Funcom", got.text())
        got = context.request.get(self.origin + "/notices/tau-HOSTED-NOTICES.txt")
        self.assertEqual(got.status, 404)
        self.assertNotIn("MIT License", got.text())

    def test_the_licence_texts_the_page_links_to_are_one_plain_text_file_for_a_signed_in_reader(self):
        context = self.reader(STEAM_A)
        page = self.open(context, "/new/notices", draws=False)
        self.assertEqual(page.get_attribute("#licences-link", "href"), "/notices/tau-HOSTED-NOTICES.txt")
        got = context.request.get(self.origin + "/notices/tau-HOSTED-NOTICES.txt")
        self.assertEqual(got.status, 200)
        self.assertEqual((got.headers.get("content-type"), got.headers.get("x-content-type-options"), got.headers.get("cache-control")), ("text/plain; charset=utf-8", "nosniff", "private, no-cache"))
        self.assertEqual(got.headers.get("content-security-policy"), hosted_static.STATIC_POLICY)
        with open(os.path.join(ROOT, "portal", "vendor", "notices", "tau-HOSTED-NOTICES.txt"), "rb") as f:
            self.assertEqual(got.body(), f.read())  # byte for byte the vendored file
        self.assertIn("MIT License", got.text())  # the scan of the served files (tests/test_portal_scan.py) reads this file; it holds one public commit id, which that test names
        for name in ("tau-art-notice.md", "tau-LICENSE"):
            self.assertEqual(context.request.get(self.origin + "/notices/" + name).status, 404, name)  # the rest of the folder is not served

    def test_the_data_the_server_sends_and_the_page_it_draws_pass_the_scan(self):
        page = self.open(self.reader(STEAM_A))
        self.draws_inventory_and_reputation_of(page, "Aaa", 1)
        for url, body in self.bodies.items():
            self.assertEqual(scan_value(json.loads(body), url[len(self.origin):]), [], url)
        self.assertEqual(scan_text(page.content() + "\n" + page.inner_text("body")), [])
        self.assertEqual(self.net.reads(), sorted(DATA_ROUTES))

    # ---- issue 185: the player's chrome against the real server

    def two_characters(self):
        """A reader with two characters: two datasets linked to one Steam id, which the server allows. Replaces the two readers of setUp."""
        self.env = Env(self, players=(("Aaa", 1, STEAM_A), ("Bbb", 2, STEAM_A)), app_kw=dict(vendor_dir=REAL))
        for tag, n in (("Aaa", 1), ("Bbb", 2)):
            self.data[tag] = dataset(tag, n)
            with open(os.path.join(self.env.datasets, self.env.tokens[tag]), "w", encoding="utf-8") as f:
                json.dump(self.data[tag], f)
        self.origin = "http://127.0.0.1:%d" % self.env.port
        switch(self.env, "on\n")

    def test_a_reader_with_two_characters_gets_a_switch_and_each_character_is_drawn_from_its_own_dataset(self):
        self.two_characters()
        page = self.open(self.reader(STEAM_A), data=data_routes(2))
        page.wait_for_selector('#chrome .d-seg button[data-pos="2"]', timeout=10000)
        labels = page.eval_on_selector_all("#chrome .d-seg button", "bs => bs.map(b => [b.textContent, b.getAttribute('aria-pressed')])")
        self.assertEqual([(t.split(" ")[0], p) for t, p in labels], [("CharAaa", "true"), ("CharBbb", "false")])
        self.assertEqual(page.inner_text("#sync"), "")  # a current snapshot: no banner
        self.assertTrue(page.text_content("header #synced").strip())
        self.draws_inventory_and_reputation_of(page, "Aaa", 1)
        page.click('#chrome .d-seg button[data-pos="2"]')
        page.wait_for_function("() => location.search === '?c=2'", timeout=10000)
        page.wait_for_selector("#sumcard", timeout=10000)
        page.wait_for_selector('#chrome .d-seg button[data-pos="2"]', timeout=10000)
        page.wait_for_load_state("networkidle")
        self.assertEqual(page.eval_on_selector_all("#chrome .d-seg button", "bs => bs.map(b => b.getAttribute('aria-pressed'))"), ["false", "true"])
        self.assertIn("charbbb", page.inner_text("#sumcard").lower())  # the second character, from its own dataset
        self.assertNotIn("charaaa", page.inner_text("#sumcard").lower())
        self.assertEqual(self.net.reads(), sorted(data_routes(2)))  # the profile and the reader's own two datasets, by position: nothing else
        self.assertEqual(self.net.problems(), [])
        self.assertEqual(self.problems, [])
        # the whole second character, in a fresh browser (the page remembers the tab last looked at, and the first look moved it)
        again = self.open(self.reader(STEAM_A), path="/new/?c=2", data=data_routes(2))
        self.draws_inventory_and_reputation_of(again, "Bbb", 2)
        self.assertEqual(self.problems, [])

    def test_a_position_past_the_readers_datasets_shows_the_first_and_never_another_readers(self):
        self.two_characters()
        page = self.open(self.reader(STEAM_A), path="/new/?c=7", data=data_routes(2))
        self.draws_inventory_and_reputation_of(page, "Aaa", 1)
        self.assertEqual(self.problems, [])

    def test_the_link_home_leads_to_the_home_page_where_sign_out_and_delete_are_and_the_page_never_reads_that_page(self):
        context = self.reader(STEAM_A)
        page = self.open(context)
        page.wait_for_selector("#home-link")
        page.click("#hide-names")
        page.wait_for_function("() => location.search === '?h=1'", timeout=10000)
        page.wait_for_selector("#sumcard", timeout=10000)
        page.click("#hide-names")
        page.wait_for_function("() => location.search === ''", timeout=10000)
        page.wait_for_selector("#sumcard", timeout=10000)
        page.wait_for_selector("#home-link")
        page.wait_for_load_state("networkidle")
        self.assertEqual(self.net.problems(), [])
        # the home page carries the token of its forms; the shell page never asks for it, so no script of the page can read it
        self.assertEqual([u for _, u in self.net.requests if urlsplit(u).path == "/"], [])
        self.assertEqual(page.get_attribute("#home-link", "href"), "/")
        page.click("#home-link")
        page.wait_for_url(self.origin + "/", timeout=10000)
        body = page.inner_text("body")
        for words in ("Sign out", "Sign out everywhere", "Unlink and delete my data"):
            self.assertIn(words, body)
        self.assertEqual(page.locator('form[action="/unlink"] input[name="confirm"]').count(), 1)  # the confirmation of the delete is the home page's own tick box
        self.net.take()  # the home page is another page, with its own files
        log = self.env.logbuf.getvalue()
        self.assertEqual(re.findall(r" event=(logout|logout-all|unlink) ", log), [])  # nothing was signed out or deleted by getting there
        self.assertEqual(context.request.get(self.origin + "/portal/data/profile.json").status, 200)  # still signed in, data still there


if __name__ == "__main__":
    unittest.main()
