"""The shell page and the stand-in fetch for the editor's vendored page, run in headless Chromium.

The test server below does what the hosted server will do for this page, in the small: it serves the shell at / and its own scripts under /shell/, the editor's files at the root
(only the paths the vendor manifest lists), the design files under /design/, and the portal's sample data under /portal/data/, with the content security policy on every answer.
It answers nothing under /api/: the page's /api/ calls never reach a server, the stand-in answers them in the page.

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails. CHROMIUM_NO_SANDBOX=1 starts the browser without its own sandbox (a box where it runs as nobody).
"""
import datetime, http.server, json, os, re, sys, threading, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PORTAL = os.path.join(ROOT, "portal")
sys.path[:0] = [os.path.join(ROOT, "tools")]

import hosted_static  # noqa: E402  (only for NEUTRAL: the category pictures' addresses, which the real server answers with an empty 200, issue 142)
sys.path[:0] = [HERE]
from portal_guards import NetworkGuard, data_routes, plant_inline_style, write_controls  # noqa: E402  (the guards every browser test of the new page shares, issue 134)

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "font-src 'self'; base-uri 'none'; form-action 'none'")
SHELL_FILES = {"readonly.js", "standin.js", "adapter.js", "source.js", "livemap-stub.js", "shell.css"}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
         ".json": "application/json", ".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".woff2": "font/woff2",
         ".woff": "font/woff", ".ttf": "font/ttf"}
DATA = re.compile(r"/portal/data/(profile|d[1-9][0-9]?)\.json")


def vendored_routes():
    """URL path -> file, for exactly the files the vendor manifest lists: the editor's files at the root, the design module's assets under /design/."""
    with open(os.path.join(PORTAL, "vendor", "MANIFEST.json"), encoding="utf-8") as f:
        files = json.load(f)["files"]
    routes = {}
    for entry in files:
        p = entry["path"]
        if p.startswith("tau/"):
            routes["/" + p[len("tau/"):]] = os.path.join(PORTAL, "vendor", p)
        elif p.startswith("design/assets/"):
            routes["/design/" + p[len("design/assets/"):]] = os.path.join(PORTAL, "vendor", p)
    return routes


class Handler(http.server.BaseHTTPRequestHandler):
    routes = {}
    log = []

    def file_for(self, path):
        if path in ("/", "/index.html"):
            return os.path.join(PORTAL, "shell", "index.html")
        if path.startswith("/shell/") and path[len("/shell/"):] in SHELL_FILES:
            return os.path.join(PORTAL, "shell", path[len("/shell/"):])
        m = DATA.fullmatch(path)
        if m:
            return os.path.join(PORTAL, "sample", m.group(1) + ".json")
        return self.routes.get(path)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        target = self.file_for(path)
        status = 200
        if path in hosted_static.ALL_NEUTRAL or path in hosted_static.REWARD_ADDRESSES:  # what the hosted server does for the category pictures and the two standards: an empty 200 (no picture is vendored); the reward pictures are item pictures there, here an empty 200 is enough
            target, body = "neutral.png", b""
        elif target is None or not os.path.isfile(target):
            status, body = 404, b"not found"
        else:
            with open(target, "rb") as f:
                body = f.read()
        self.log.append((self.command, path, status))
        self.send_response(status)
        self.send_header("Content-Type", TYPES.get(os.path.splitext(target or "")[1], "application/octet-stream") if status == 200 else "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_other(self):
        self.log.append((self.command, self.path, 405))
        self.send_response(405)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_PUT = do_DELETE = do_PATCH = do_other

    def log_message(self, *args):
        pass


def read_json(*parts):
    with open(os.path.join(PORTAL, *parts), encoding="utf-8") as f:
        return json.load(f)


def shown(item):
    """The name the page gives an item id that the snapshot does not name (an item of a container or a vehicle hold, or a Landsraad reward): the words of the id (issues 149 and 164)."""
    return re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", item)


# What the eye reads in a cell: the words only a screen reader gets (the ones in a .sr span, issue 257) are left out. A JS function, to be called with the cell.
EYE = "c => { const h = [...c.querySelectorAll('.sr')]; h.forEach(e => { e.hidden = true; }); const t = c.innerText.trim(); h.forEach(e => { e.hidden = false; }); return t; }"


class PortalShell(unittest.TestCase):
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
        Handler.routes = vendored_routes()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.origin = "http://127.0.0.1:%d" % server.server_port
        cls.static = set(Handler.routes) | {"/shell/" + n for n in SHELL_FILES} | set(hosted_static.ALL_NEUTRAL) | set(hosted_static.REWARD_ADDRESSES)  # every file this server may be asked for, besides the page and the data

    # The sample's snapshot is fixed (30 Nov 2026), so its age in the header ("Old 6 d ago") grows with the calendar and the header's width with it: "9 d ago" fits two rows on a
    # phone, "10 d ago" did not (CI broke on 10 Dec 2026), and "100 d ago" is wider again. A test that holds the header to a number of rows pins the page's clock to SNAPSHOT_PLUS_6_DAYS
    # (`now=`), so the age it measures is the one it was written for and does not depend on the day it runs. The page's own clock only: the test's own times stay relative to now.
    SNAPSHOT_PLUS_6_DAYS = datetime.datetime(2026, 12, 6, 14, 40, tzinfo=datetime.timezone.utc)

    def open(self, dataset=None, viewport=None, path="/", routes=(), clock=False, init="", now=None):
        """The shell, loaded and drawn. Collects console problems, policy violations and every request the browser makes. With a dataset (a dict) the page reads that one in place of
        the sample (the browser answers the request for the first dataset with it). `viewport` sets the window (default 1400 x 1000); `init` is a script that runs in the page before its own."""
        self.context = self.browser.new_context(viewport=viewport or {"width": 1400, "height": 1000})
        self.addCleanup(self.context.close)
        page = self.context.new_page()
        self.problems, self.requests = [], []
        Handler.log.clear()
        page.on("console", lambda m: self.problems.append("%s: %s" % (m.type, m.text)) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        page.on("request", lambda r: self.requests.append(r.url))
        self.net = NetworkGuard(page, self.origin, self.static, ("/", "/index.html"), data=data_routes(3))  # every request on every test: this server, GET only, in the manifest, no /api/, only the profile and the three sample datasets (the sample has three characters)
        self.addCleanup(self.net.assert_clean, self)
        for pattern, handler in routes:  # answers of the test's own, for a request the page makes (the profile with a sync state, issue 185)
            page.route(pattern, handler)
        if clock:
            page.clock.install()  # fake timers on a clock that still runs: a test jumps ahead to the page's next poll instead of waiting for it
        if now is not None:
            page.clock.set_fixed_time(now)  # the page's Date, not the timers: the page still polls and draws as it does
        if dataset is not None:
            body = json.dumps(dataset)
            page.route("**/portal/data/d1.json", lambda route: route.fulfill(status=200, content_type="application/json", body=body))
        page.add_init_script("window.__violations = []; document.addEventListener('securitypolicyviolation', e => window.__violations.push(e.violatedDirective + ' ' + e.blockedURI));")
        if init:  # a script of the test's own that runs before the page's (a view kept in the session's storage, issue 206)
            page.add_init_script(init)
        page.goto(self.origin + path, wait_until="networkidle")
        try:
            page.wait_for_selector("#sumcard", timeout=10000)
        except Exception:  # say what the page did, not only that it did not draw
            self.fail("the page did not draw the summary. problems: %s; failed requests: %s; main: %r; stand-in: %s" % (
                self.problems, [e for e in Handler.log if e[2] >= 400], page.inner_text("#main")[:300], page.evaluate("PortalStandin.stats()")))
        return page

    def open_reputation(self, page):
        page.click('button[data-sub="char:reputation"]')
        page.wait_for_selector("#main :text-is('Faction reputation')", timeout=10000)
        page.wait_for_load_state("networkidle")

    def answer(self, page, path, **init):
        return page.evaluate("async ([p, i]) => { const r = await fetch(p, i); return { status: r.status, text: await r.text() }; }", [path, init])

    # ---- the markup

    def test_the_shell_markup_is_policy_clean_and_sets_the_switch_first(self):
        with open(os.path.join(PORTAL, "shell", "index.html"), encoding="utf-8") as f:
            page = re.sub(r"<!--.*?-->", "", f.read(), flags=re.S)
        scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", page, flags=re.S)
        self.assertTrue(scripts)
        for attrs, body in scripts:  # no inline script: every one is a file of this server
            self.assertEqual(body, "")
            self.assertRegex(attrs, r'src="/[^"]+"')
        self.assertNotRegex(page, r"\sstyle\s*=")  # no inline style attribute
        self.assertNotRegex(page, r"<style\b")
        self.assertNotRegex(page, r"\son[a-z]+\s*=")  # no inline handler
        self.assertNotRegex(page, r'(?:src|href)="(?:https?:)?//')  # nothing from another address
        order = [re.search(r'src="([^"]+)"', a).group(1) for a, _ in scripts]
        self.assertEqual(order[0], "/shell/readonly.js")  # the read-only switch comes before every other script
        self.assertLess(order.index("/shell/standin.js"), order.index("/html.js"))
        self.assertLess(order.index("/shell/source.js"), order.index("/app.js"))
        self.assertEqual([s for s in order if s.startswith("/shell/")], ["/shell/" + n for n in
                         ("readonly.js", "standin.js", "adapter.js", "source.js", "livemap-stub.js")])
        with open(os.path.join(PORTAL, "shell", "readonly.js"), encoding="utf-8") as f:
            self.assertIn("window.TAU_READ_ONLY = true;", f.read())
        for ident in ("main", "nav", "loading", "ask", "toast", "sr", "gamewarn", "verlabel", "theme-host", "synced", "chrome"):
            self.assertIn('id="%s"' % ident, page)

    # ---- the boot

    def test_it_boots_with_no_console_error_no_violation_and_no_outside_request(self):
        page = self.open()
        self.assertEqual(self.problems, [])
        self.assertEqual(page.evaluate("window.__violations"), [])
        self.assertTrue(self.requests)
        for url in self.requests:
            self.assertTrue(url.startswith(self.origin + "/") or url.startswith("data:"), url)
        self.assertTrue(all(status < 400 for _, _, status in Handler.log), [e for e in Handler.log if e[2] >= 400])
        self.assertEqual(page.evaluate("window.TAU_READ_ONLY"), True)
        # the control: a style attribute written as text IS a violation, so the silence above is not a blind spot
        self.assertTrue(plant_inline_style(page))  # one or two events, by directive; not none

    # ---- issue 253: the tab's title names the portal, not the editor

    def test_the_tab_title_names_the_portal_on_every_tab_at_desktop_and_phone_width(self):
        for size in (None, {"width": 390, "height": 844}):
            page = self.open(viewport=size)
            self.assertEqual(page.title(), "Player - Character - Player Portal")  # the page-specific part is kept
            titles = {page.title()}
            for tab in page.eval_on_selector_all("#nav button[data-tab]", "b => b.map(x => x.getAttribute('data-tab'))"):
                page.click('#nav button[data-tab="%s"]' % tab)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(150)
                title = page.title()
                titles.add(title)
                self.assertTrue(title == "Player Portal" or title.endswith(" - Player Portal"), (size, tab, title))
                self.assertNotIn("Tabr Tau", title, (size, tab))
            page.click('button[data-sub="player:skills"]') if page.query_selector('button[data-sub="player:skills"]') else None
            page.wait_for_timeout(150)
            self.assertTrue(page.title().endswith("Player Portal"), page.title())
            self.assertNotIn("Tabr Tau", page.title())
            self.assertGreater(len(titles), 1, "the page-specific part of the title is kept")
            self.assertTrue(any(" - " in t for t in titles), titles)
            # the editor's own writing of its name is rewritten at once, whatever the page-specific part is
            self.assertEqual(page.evaluate("async () => { document.title = 'Landsraad - Tabr Tau'; await new Promise(r => setTimeout(r, 0)); return document.title; }"), "Landsraad - Player Portal")
            self.assertEqual(page.evaluate("async () => { document.title = 'Tabr Tau'; await new Promise(r => setTimeout(r, 0)); return document.title; }"), "Player Portal")
            self.assertEqual(self.problems, [])

    def test_nothing_is_written_to_cookies_or_browser_storage(self):
        page = self.open()
        self.open_reputation(page)
        self.assertEqual(page.evaluate("[Object.keys(localStorage), Object.keys(sessionStorage), document.cookie]"), [[], [], ""])
        self.assertEqual(self.context.cookies(), [])

    def test_no_editor_control_that_writes_is_drawn_on_the_first_tab(self):
        page = self.open()
        self.open_reputation(page)
        self.assertEqual(write_controls(page), 0)
        self.assertNotIn("Account and database ids", page.inner_text("body"))

    # ---- the stand-in, in the real browser

    def test_a_planted_write_is_refused_as_read_only_and_counted(self):
        page = self.open()
        before = page.evaluate("PortalStandin.stats().refused")
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            got = self.answer(page, "/api/player/factions", method=method, body="{}")
            self.assertEqual(got["status"], 409, method)
            self.assertEqual(json.loads(got["text"])["code"], "read_only")
        got = self.answer(page, "/somewhere/else", method="POST", body="x")  # a write to any path is refused, not only /api/
        self.assertEqual(got["status"], 409)
        stats = page.evaluate("PortalStandin.stats()")
        self.assertEqual(stats["refused"] - before, 5)
        self.assertIn("POST /api/player/factions", stats["refusedPaths"])
        self.assertFalse([e for e in Handler.log if e[0] != "GET"])  # nothing but GETs reached the server
        self.assertEqual(page.evaluate("PortalStandin.stats().get"), len(page.evaluate("PortalStandin.stats().paths")))

    def test_an_unknown_path_answers_200_with_an_empty_object(self):
        page = self.open()
        got = self.answer(page, "/api/this/does/not/exist?x=1")
        self.assertEqual((got["status"], json.loads(got["text"])), (200, {}))
        self.assertIn("/api/this/does/not/exist", page.evaluate("PortalStandin.stats().unknown"))
        self.assertFalse([e for e in Handler.log if e[1].startswith("/api/")])  # it never reached the server

    def test_a_request_to_another_origin_is_refused_before_the_network(self):
        page = self.open()
        n = len(self.requests)
        self.assertEqual(page.evaluate("fetch('https://example.org/x').then(() => 'answered', e => e.name)"), "TypeError")
        self.assertEqual(self.requests[n:], [])
        self.assertIn("https://example.org/x", page.evaluate("PortalStandin.stats().blocked"))

    def test_no_answer_carries_an_identity_id_or_a_position(self):
        page = self.open()
        paths = page.evaluate("PortalStandin.stats().paths")
        self.assertIn("/api/player/summary", paths)
        sample = read_json("sample", "d1.json")["player"]
        coords = {str(sample["overview"]["x"]), str(sample["overview"]["y"])}
        for path in sorted(set(paths)):
            text = self.answer(page, path)["text"]
            self.assertNotRegex(text, r"(?i)platform_?id|funcom_?id|fls_?id|account_?id|controller_?id|\"ids\"|\"identity\"", path)
            self.assertNotRegex(text, r'"[xyz]":', path)
            for c in coords:
                self.assertNotIn(c, text, path)

    # ---- the real tabs

    def test_the_page_opens_on_inventory_and_draws_the_portal_rows(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]
        self.assertIn("inventory: %d items carried" % len(sample["inventory"]["rows"]), page.inner_text("#main").lower())
        def table():
            return page.eval_on_selector_all("#main table tbody tr", "rows => rows.map(r => [...r.children].map(c => c.innerText.trim()))")
        names = {r["item"]: r.get("name") or r["item"] for r in sample["inventory"]["rows"]}
        backpack = [r for r in sample["inventory"]["rows"] if r["kind"] == "Backpack"]
        self.assertEqual([row[1] for row in table()], [names[r["item"]] for r in backpack])
        self.assertEqual([row[2] for row in table()], [str(r["stacks"]) for r in backpack])  # a plain number, not a box to type in
        self.assertEqual(page.locator("#main input:not([type=checkbox]), #main select, #main textarea").count(), 1)  # the filter box only
        page.click('button[data-invg="character"]')
        page.wait_for_selector('button[data-invg="character"].on', timeout=10000)  # the view is drawn again after the click
        gear = [r for r in sample["inventory"]["rows"] if r["kind"] == "Gear"]
        self.assertEqual([row[1] for row in table()], [names[r["item"]] for r in gear])
        self.assertIn("410.0 / 500", " ".join(table()[0]))
        # issue 202: the loadout is its own list. The sample's pistol is a Loadout row: it is under Loadout, not under Character, and the buttons count each group.
        loadout = [r for r in sample["inventory"]["rows"] if r["kind"] == "Loadout"]
        self.assertEqual(len(loadout), 1)
        def counts():
            return page.eval_on_selector_all("button[data-invg]", "bs => bs.map(b => [b.dataset.invg, b.innerText.trim()])")
        self.assertEqual(dict(counts())["loadout"], "Loadout (%d)" % len(loadout))
        self.assertEqual(dict(counts())["character"], "Character (%d)" % len(gear))
        page.click('button[data-invg="loadout"]')
        page.wait_for_selector('button[data-invg="loadout"].on', timeout=10000)
        self.assertEqual([row[1] for row in table()], [names[r["item"]] for r in loadout])
        page.wait_for_selector("#portal-note", timeout=10000)  # issue 203: the line above the tab says the unique schematics are unlocks that are counted in the total
        self.assertIn("Unique Schematics are the schematics this character has unlocked, not items it carries, and they are counted in the total.", self.note_text(page))
        self.assertEqual(self.problems, [])

    # ---- the first real tab

    def test_reputation_draws_the_values_of_the_portal_data(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]
        summary = page.inner_text("#sumcard")
        self.assertIn(sample["overview"]["characterName"], summary)
        self.assertIn(sample["overview"]["faction"], summary)
        self.assertIn("{:,}".format(sample["console"]["solarisBackpack"]), summary)
        self.open_reputation(page)
        text = page.inner_text("#main")
        names = page.eval_on_selector_all("#main table tbody tr", "rows => rows.map(r => [...r.children].map(c => c.innerText.trim()))")
        self.assertEqual([r[0] for r in names], [r["faction"] for r in sample["reputation"]])  # Tau's rows, in the snapshot's order
        for row, rep in zip(names, sample["reputation"]):
            if rep.get("reputation") is not None:
                self.assertEqual(row[1].replace(",", ""), str(rep["reputation"]), row)
            else:
                self.assertEqual(row[1], "Not reported", row)  # a faction the data has no number for says so, it is not left blank (issue 191)
        self.assertIn("faction reputation", text.lower())  # the heading is set in capitals by the style, not in the text
        self.assertEqual(self.problems, [])
        self.assertEqual(page.evaluate("window.__violations"), [])
        # the page asked the stand-in for exactly this and the snapshot: one profile, the dataset it shows and the others
        self.assertEqual(sorted(e[1] for e in Handler.log if e[1].startswith("/portal/data/")), sorted(data_routes(3)))  # the sample has three characters: the two others are read for the names on the switch
        self.assertIn("/api/player/factions", page.evaluate("PortalStandin.stats().paths"))

    # ---- group (a) of issue 133 (issue 139): crafting and research (building sets and journey were dropped from the page, issue 206)

    def open_player_tab(self, page, key, ready):
        """Opens one tab of the Player view, waits for its list and for the line the shell puts above it; says what the page did if it does not draw."""
        page.click('button[data-sub="player:%s"]' % key)
        try:
            if ready:
                page.wait_for_selector(ready, timeout=10000)
            page.wait_for_selector("#portal-note", timeout=10000)
        except Exception:
            self.fail("the %s tab did not draw. problems: %s; failed requests: %s; main: %r" % (key, self.problems, [e for e in Handler.log if e[2] >= 400], page.inner_text("#pbody")[:700]))
        page.wait_for_load_state("networkidle")

    def note_text(self, page):
        """The whole text of the note above a tab, the part behind the More button included (the rest stays in the page while it is hidden; inner_text would leave it out)."""
        return page.text_content("#portal-note")

    def assert_clean(self):
        """No console message at all and no failed request. The category icons of the Research and Crafting rails and the two standards of the Landsraad plaque are not vendored
        (the editor's notice does not offer them), and the hosted layer answers their 30 fixed addresses with an empty 200, so the page falls back to the category's name (or hides
        the picture) and the browser writes nothing (issues 142 and 149)."""
        self.assertEqual([e for e in Handler.log if e[2] >= 400], [])
        self.assertEqual(self.problems, [])

    def assert_rail_shows_names(self, page, head):
        """The category rail of Research or Crafting is drawn with the category's name on every button (the pictures are not served, the page's own fallback), and every
        picture it asked for was one of the 28 fixed addresses and was answered with an empty 200."""
        page.wait_for_function("sel => document.querySelectorAll(sel + ' .catbtn').length > 0 && document.querySelectorAll(sel + ' img.catic').length === 0", arg=head, timeout=10000)
        rail = page.eval_on_selector_all(head + " .catbtn", "bs => bs.map(b => [b.classList.contains('cattext'), b.querySelectorAll('img').length, b.innerText.trim()])")
        self.assertGreaterEqual(len(rail), 3)
        for has_text_class, pictures, name in rail:
            self.assertEqual((has_text_class, pictures), (True, 0))
            self.assertTrue(name)
        self.assert_rail_fits(page, head)
        asked = [e for e in Handler.log if e[1].startswith("/categories/")]
        self.assertTrue(asked)
        self.assertEqual([e for e in asked if e[1] not in hosted_static.NEUTRAL or e[2] != 200], [])

    def assert_rail_fits(self, page, head):
        """Without the category pictures the rail lays out as text (issue 191): it is marked as text, so the page's wide layout (made for 76 px pictures) does not apply; the box that repeated the
        chosen name after the last button (a second "All categories", squeezed to one letter per line) is gone; and every button lies inside the rail, with no sideways scroll of the rail."""
        page.wait_for_function("sel => { const r = document.querySelector(sel + ' .catrail'); return r && r.getAttribute('data-n') === 'text'; }", arg=head, timeout=10000)
        got = page.evaluate("""sel => {
            const rail = document.querySelector(sel + ' .catrail'), box = rail.getBoundingClientRect();
            const buttons = [...rail.querySelectorAll('.catbtn')], on = buttons.filter((b) => b.getAttribute('aria-pressed') === 'true');
            return { labels: rail.querySelectorAll('.catrail-label').length, chosen: on.length, chosenText: on.map((b) => b.classList.contains('cattext')),
                     outside: buttons.filter((b) => { const r = b.getBoundingClientRect(); return r.left < box.left - 1 || r.right > box.right + 1; }).length,
                     narrow: buttons.filter((b) => b.getBoundingClientRect().width < 60).length,
                     scrolls: rail.scrollWidth > rail.clientWidth + 1 };
        }""", head)
        self.assertEqual(got["chosen"], 1)
        self.assertEqual(got["labels"], 0, got)  # the chosen button shows its own name: no second box repeating it
        self.assertEqual((got["outside"], got["narrow"], got["scrolls"]), (0, 0, False), got)

    def test_the_category_rail_lays_out_as_text_on_a_phone_too_and_keeps_working_when_another_category_is_chosen(self):
        page = self.open()
        for tab, head, attr in (("research", "#rshead", "data-rscat"), ("crafting", "#crhead", "data-crcat")):
            self.open_player_tab(page, tab, "%s .catbtn" % head)
            self.assert_rail_shows_names(page, head)
            page.set_viewport_size({"width": 390, "height": 844})
            self.assert_rail_fits(page, head)
            page.click("%s .catbtn[%s='Combat']" % (head, attr))
            page.wait_for_selector("%s .catbtn[%s='Combat'][aria-pressed='true']" % (head, attr), timeout=10000)
            self.assert_rail_fits(page, head)  # the page drew the rail again: it is fitted again
            page.set_viewport_size({"width": 1400, "height": 1000})
        self.assert_clean()

    def table(self, page, selector):
        return page.eval_on_selector_all(selector + " tbody tr", "rows => rows.map(r => [...r.children].map(c => c.innerText.trim()))")

    def test_crafting_draws_the_recipes_the_character_knows_and_says_what_it_leaves_out(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]["crafting"]
        self.open_player_tab(page, "crafting", "#crout tbody tr")
        shown = lambda r: r.get("name") or {"Recipe_FoundationBasic": "Foundation Basic"}[r["recipe"]]  # a recipe with no name is shown by the words of its id (issue 191), never by the id
        rows = sorted(sample["rows"], key=lambda r: (shown(r), r["recipe"]))
        got = self.table(page, "#crout")
        self.assertEqual([r[0] for r in got], [shown(r) for r in rows])
        self.assertTrue(all(not re.search(r"Recipe_|BP_", r[0]) for r in got), got)
        self.assertEqual([r[1] for r in got], [r["recipe"] for r in rows])
        self.assertEqual([r[3] for r in got], [r["source"] for r in rows])
        self.assertEqual({r[4] for r in got}, {"Known"})
        note = page.inner_text("#portal-note")
        self.assertIn("recipes this character knows", note)
        self.assertIn("1 recipe has no name in the snapshot yet", note)
        self.assertIn("(%d of %d)" % (len(rows), sample["total"]), note)
        self.assertEqual(page.locator("#portal-note").count(), 1)
        self.assert_rail_shows_names(page, "#crhead")
        self.assert_clean()

    def test_research_draws_the_entries_the_character_has_and_says_what_it_leaves_out(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]["research"]
        self.open_player_tab(page, "research", "#rsout tbody tr")
        got = self.table(page, "#rsout")
        keys = sorted(r["key"] for r in sample["rows"])
        self.assertEqual([r[1] for r in got], keys)
        by = {r[1]: r for r in got}
        self.assertIn("Stillsuit Mk1", by["Research_Stillsuit"][0])
        self.assertEqual(by["Research_WaterSealing"][0], "Water Sealing")  # no name in the data: the words of the key, not the key (issue 191)
        self.assertTrue(all(not re.search(r"Research_|RCP_|BLD_", r[0]) for r in got), got)
        self.assertEqual(by["Research_Stillsuit"][4], "Unlocked")
        self.assertIn("Purchased", by["Research_Sandbike"][4])
        self.assertIn("%d entries" % len(sample["rows"]), page.inner_text("#rshead"))
        self.assert_rail_shows_names(page, "#rshead")
        self.assertEqual(page.locator("#rsout button, #rshead [data-act=rsAll], #main [data-act=rsUnlock]").count(), 0)
        self.assertIn("(%d of %d)" % (len(sample["rows"]), sample["total"]), page.inner_text("#portal-note"))
        self.assert_clean()

    # ---- the three dropped pages (issue 206, the operator's decision): Building sets, Customizations and Journey are not in the page

    DROPPED = ("buildingsets", "customizations", "journey")
    KEPT = ["character", "crafting", "research", "skills", "specialization", "bases", "vehicles"]

    def player_pages(self, page):
        return page.eval_on_selector_all('#main button[data-sub^="player:"]', "bs => bs.map(b => b.getAttribute('data-sub').slice('player:'.length))")

    def test_the_row_of_player_pages_has_no_building_sets_journey_or_customizations(self):
        page = self.open()
        page.wait_for_selector('button[data-sub="player:character"].on', timeout=10000)
        self.assertEqual(self.player_pages(page), self.KEPT)  # the page's own order, minus the three
        labels = page.eval_on_selector_all('#main button[data-sub^="player:"]', "bs => bs.map(b => b.textContent.trim())")
        self.assertEqual(labels, ["Character", "Crafting", "Research", "Skills", "Specialization", "Bases", "Vehicles"])
        for key in ("crafting", "research"):  # the pages that stay still draw, and the row is still without the three after each draw
            self.open_player_tab(page, key, "#crout tbody tr" if key == "crafting" else "#rsout tbody tr")
            self.assertEqual(self.player_pages(page), self.KEPT)
        page.click('button[data-sub="player:bases"]')
        page.wait_for_selector("#portal-note", timeout=10000)
        self.assertEqual(self.player_pages(page), self.KEPT)
        for key in self.DROPPED:
            self.assertEqual(page.locator('#main [data-sub="player:%s"]' % key).count(), 0, key)
        stats = page.evaluate("PortalStandin.stats()")
        for path in ("/api/player/building-sets", "/api/player/journey/browse", "/api/player/tags", "/api/player/customizations"):
            self.assertNotIn(path, stats["paths"])  # nothing asks for them, and nothing answers for them
        self.assert_clean()

    def test_a_view_kept_on_a_dropped_page_opens_on_the_first_page_instead(self):
        view = {"tab": "player", "sub": {"player": "journey", "char": "inventory", "db": "browse"}, "boxes": {}, "ctl": {}, "det": {}, "y": 0}
        for key in self.DROPPED:
            view["sub"]["player"] = key
            page = self.open(init="sessionStorage.setItem('tabr-tau-view', %s)" % json.dumps(json.dumps(view)))
            page.wait_for_selector('button[data-sub="player:character"].on', timeout=10000)
            page.wait_for_selector('button[data-sub="char:inventory"]', timeout=10000)
            page.wait_for_load_state("networkidle")
            self.assertEqual(self.player_pages(page), self.KEPT, key)
            self.assertEqual(page.locator('#main .card.bad').count(), 0, key)  # the page's own error card is not left on the screen
            self.assertEqual(page.locator('#main [data-sub="player:%s"]' % key).count(), 0, key)

    # ---- the notes on a phone (issue 198): a short lead, the rest behind a More button

    NOTE_OF = {"bases": "bases this character owns", "vehicles": "vehicles this character owns", "landsraad": "The houses, goals, tiers and decrees"}

    def wait_note(self, page, key):
        """Waits for the note of this tab: open_player_tab returns when some note is there, which can still be the one of the tab before."""
        page.wait_for_function("t => document.querySelector('#portal-note') && document.querySelector('#portal-note').textContent.includes(t)", arg=self.NOTE_OF[key], timeout=10000)

    def note_state(self, page):
        return page.evaluate("""() => { const n = document.querySelector('#portal-note'), b = n.querySelector('button'), ps = n.querySelectorAll('p');
            return { buttons: n.querySelectorAll('button').length, label: b && b.textContent, expanded: b && b.getAttribute('aria-expanded'), type: b && b.type, height: b && Math.round(b.getBoundingClientRect().height),
                     restShown: ps.length > 1 && ps[1].getBoundingClientRect().height > 0, restHidden: ps.length > 1 && ps[1].hidden, lead: ps[0].textContent, leadHeight: Math.round(ps[0].getBoundingClientRect().height),
                     hasStyle: !!n.querySelector('[style]') || n.hasAttribute('style'), ids: [...n.querySelectorAll('[id]')].length }; }""")

    def one_character(self):
        """The profile of one character: no switch in the bar. The tests of how much of a tab is on the first screen are about the tab's own note and table, not the switch, whose labels now wrap and
        whose height depends on the characters' names (issue 259; the switch's own size is held by the bar tests below)."""
        return [self.profile_route(lambda: self.sample_profile(files=("d1.json",)))]

    def test_on_a_phone_the_first_table_row_of_bases_vehicles_and_landsraad_is_on_the_first_screen(self):
        page = self.open(viewport=self.PHONE, routes=self.one_character())
        height = self.PHONE["height"]
        leads = {}
        for key, ready, row in (("bases", 'button[data-bsopen]', "#pbody button[data-bsopen]"), ("vehicles", "#main tr.vrow", "#main tr.vrow")):
            self.open_player_tab(page, key, ready)
            self.wait_note(page, key)
            end = page.evaluate("s => { const e = document.querySelector(s); return (e.closest('tr') || e).getBoundingClientRect().bottom; }", row)
            self.assertLess(end, height, "%s: the first row ends at %s" % (key, end))  # Bases: the first row ended at 1,006 under the 13-line note
            leads[key] = self.note_state(page)["leadHeight"]
        self.open_landsraad(page)
        self.wait_note(page, "landsraad")
        # the board of 25 houses lies under the decree plaque (the cards of the board are issue 199's): the plaque, the first thing of the board, starts on the first screen and not under ten lines of note
        plaque = page.evaluate("document.querySelector('.lcc-plaque').getBoundingClientRect().top")
        self.assertLess(plaque, height // 2 + 50, "landsraad: the decree plaque starts at %s" % plaque)
        leads["landsraad"] = self.note_state(page)["leadHeight"]
        for key, h in leads.items():
            self.assertLessEqual(h, 4 * 24, "%s: the lead is at most four lines (%s px)" % (key, h))
        self.assert_clean()

    def test_on_a_phone_the_more_button_is_a_44_px_button_that_opens_and_closes_the_rest_of_the_note(self):
        page = self.open(viewport=self.PHONE)
        for key, facts in (("bases", ("listed under Storage", "Water shows all the water containers", "Slots used counts stacks")),
                           ("vehicles", ("Fuel shows a hyphen: the snapshot has the fuel percentage", "The parts of a vehicle are not in the snapshot yet", "A vehicle with no cargo record")),
                           ("landsraad", ("Ends in is the time left as of the data", "earlier terms and the decree rotation are not in the snapshot yet", "text only"))):
            if key == "landsraad":
                self.open_landsraad(page)
            else:
                self.open_player_tab(page, key, 'button[data-bsopen]' if key == "bases" else "#main tr.vrow")
            self.wait_note(page, key)
            closed = self.note_state(page)
            self.assertEqual((closed["buttons"], closed["label"], closed["expanded"], closed["type"]), (1, "More", "false", "button"), key)
            self.assertGreaterEqual(closed["height"], 44, key)
            self.assertTrue(closed["restHidden"] and not closed["restShown"], key)
            self.assertEqual((closed["hasStyle"], closed["ids"]), (False, 2), key)  # no inline style; the two ids inside the note are the button's and the rest's, for aria-controls and the focus (issue 262)
            for fact in facts:
                self.assertIn(fact, self.note_text(page), key)  # nothing is dropped: the rest is in the page while it is hidden
                self.assertNotIn(fact, page.inner_text("#portal-note"), key)  # and it is not on the screen
            page.click("#portal-note button")
            opened = self.note_state(page)
            self.assertEqual((opened["label"], opened["expanded"], opened["restShown"]), ("Less", "true", True), key)
            for fact in facts:
                self.assertIn(fact, page.inner_text("#portal-note"), key)
            page.click("#portal-note button")
            again = self.note_state(page)
            self.assertEqual((again["label"], again["expanded"], again["restShown"]), ("More", "false", False), key)
        self.assertEqual(page.evaluate("PortalStandin.stats()")["refused"], 0)
        self.assert_clean()

    def test_the_more_button_works_above_720_px_too_and_an_opened_note_stays_open_when_the_tab_is_drawn_again(self):
        page = self.open()
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.wait_note(page, "bases")
        self.assertEqual(self.note_state(page)["expanded"], "false")
        page.click("#portal-note button")
        self.assertEqual(self.note_state(page)["restShown"], True)
        self.open_base_tab(page, "water", "Water")  # the page draws the tab again
        self.assertEqual(page.locator("#portal-note").count(), 1)
        self.assertEqual((self.note_state(page)["expanded"], self.note_state(page)["restShown"]), ("true", True))
        self.open_player_tab(page, "vehicles", "#main tr.vrow")  # another tab starts closed
        self.wait_note(page, "vehicles")
        self.assertEqual((self.note_state(page)["expanded"], self.note_state(page)["restShown"]), ("false", False))
        self.assertEqual(page.evaluate("PortalStandin.stats()")["refused"], 0)
        self.assert_clean()

    def test_a_landsraad_note_with_no_progress_in_the_data_says_so_in_the_lead(self):
        d = read_json("sample", "d1.json")
        d["player"]["landsraad"]["contributionsKnown"] = False
        for h in d["player"]["landsraad"]["houses"]:
            h["mine"] = None
        page = self.open(d, viewport=self.PHONE)
        self.open_landsraad(page)
        self.assertIn("Your own progress is not in the snapshot for this server", page.inner_text("#portal-note"))  # the one gap that changes how the board reads is in the lead, not behind More
        self.assertNotIn("What is left, Not started", page.inner_text("#portal-note"))
        self.assertIn("What is left, Not started", self.note_text(page))
        self.assert_clean()

    def test_the_line_above_a_tab_is_text_and_comes_back_when_the_tab_is_drawn_again(self):
        page = self.open()
        self.open_player_tab(page, "crafting", "#crout tbody tr")
        self.assertEqual(page.eval_on_selector("#portal-note", "n => [n.tagName, [...n.children].map(c => c.tagName).join(), n.parentElement.id]"), ["DIV", "P", "pbody"])  # text only; a note with nothing behind More has no button
        page.click('button[data-sub="player:research"]')
        page.wait_for_selector("#rsout tbody tr", timeout=10000)
        page.wait_for_function("() => document.querySelector('#portal-note') && /research entries this character has/.test(document.querySelector('#portal-note').textContent)", timeout=10000)
        self.assertEqual(page.locator("#portal-note").count(), 1)
        page.click('button[data-sub="player:character"]')  # the Character tab says what its Inventory leaves out (issue 145)
        page.wait_for_selector('button[data-sub="char:reputation"]', timeout=10000)
        page.wait_for_function("() => document.querySelector('#portal-note') && /Unique Schematics are the schematics this character has unlocked, not items it carries/.test(document.querySelector('#portal-note').textContent)", timeout=10000)
        page.click('[data-tab="help"]')  # a page with nothing to say has no line
        page.wait_for_function("() => !document.querySelector('#portal-note')", timeout=10000)
        self.assert_clean()

    def test_no_answer_of_any_tab_carries_an_id_or_a_position(self):
        page = self.open()
        for key, ready in (("crafting", "#crout tbody tr"), ("research", "#rsout tbody tr")):
            self.open_player_tab(page, key, ready)
        stats = page.evaluate("PortalStandin.stats()")
        for path in ("/api/player/crafting", "/api/player/research", "/api/portal/notes"):
            self.assertIn(path, stats["paths"])
            self.assertNotIn(path, stats["unknown"])
        sample = read_json("sample", "d1.json")["player"]
        coords = {str(sample["overview"]["x"]), str(sample["overview"]["y"])} | {str(v[k]) for v in sample["vehicles"] + sample["bases"] for k in ("x", "y") if abs(v.get(k) or 0) >= 10000}
        for path in sorted(set(stats["paths"])):
            text = self.answer(page, path)["text"]
            self.assertNotRegex(text, r"(?i)platform_?id|funcom_?id|fls_?id|account_?id|controller_?id|\"ids\"|\"identity\"", path)
            self.assertNotRegex(text, r'"[xyz]":', path)
            for c in coords:
                self.assertNotIn(c, text, path)
        self.assert_clean()


    # ---- group (b) of issue 133 (issue 145): bases, the containers of a base, and vehicles

    def card_rows(self, page, heading):
        """The rows of the table in the card whose heading starts with the text, as the cells' texts; None when there is no such card."""
        return page.evaluate("""h => { const c = [...document.querySelectorAll('#main .card')].find(c => { const t = c.querySelector('h3'); return t && t.textContent.trim().startsWith(h); });
            return c ? [...c.querySelectorAll('tbody tr')].map(r => [...r.children].map(%s)) : null; }""".replace("%s", EYE), heading)  # the words only a screen reader gets (issue 257) are not part of what the eye reads

    def open_base_tab(self, page, tab, heading):
        page.click('button[data-bstab="%s"]' % tab)
        page.wait_for_selector('#main h3:text-is("%s")' % heading, timeout=10000)
        page.wait_for_load_state("networkidle")

    def test_bases_draw_the_list_with_the_counts_of_the_data_and_say_what_is_left_out(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        rows = self.card_rows(page, "Bases (")
        self.assertEqual(len(rows), len(sample["bases"]))
        for row, b in zip(rows, sample["bases"]):
            self.assertEqual(row[:6], [b["name"], b["type"], sample["overview"]["characterName"], b["map"], str(b["generatorCount"]), str(b["buildingCount"])])
        self.assertEqual([r[6] for r in rows], [str(b["placeableCount"]) if "placeableCount" in b else "" for b in sample["bases"]])  # a count the data lacks is an empty cell, not a 0
        self.assertEqual([r[7] for r in rows], ["Hagga Basin", "Hagga Basin"])  # no region in the data: the map's own name, never blank
        self.assertEqual(page.locator("#main th", has_text="Coordinates").count(), 0)
        self.assertEqual(page.locator("button[data-bstab]").evaluate_all("els => els.map(e => e.textContent.trim())"), ["Power", "Water", "Inventory"])  # no Land claim editor, no Structures
        self.assertEqual(page.locator("#main [data-act]:not([data-act=openInv])").count(), 0)  # no button that writes
        note = self.note_text(page)
        self.assertIn("Only the bases this character owns are listed.", note)
        self.assertIn("not in the snapshot yet", note)
        self.assertIn("Where the data gives no region for a base, the name of its map is shown.", note)
        self.assert_clean()

    def test_the_map_column_and_the_summary_name_a_map_as_a_player_knows_it_and_never_by_the_games_id(self):
        d = read_json("sample", "d1.json")
        player = d["player"]
        player["overview"]["map"] = "Survival_1"
        ids = ["Survival_1", "CB_Dungeon_ThePit", "SH_Arrakeen", "Zq9_3x"]  # the game's id of the Hagga Basin, of a dungeon and of Arrakeen, and an id nothing knows
        player["bases"][0]["map"], player["bases"][1]["map"] = ids[0], ids[1]
        for v, game_map in zip(player["vehicles"], ids + ["DeepDesert_1"]):
            v["map"] = game_map
        for b in player["bases"] + player["vehicles"]:
            b.pop("region", None)
        page = self.open(d)
        self.assertIn("Hagga Basin", page.inner_text("#sumcard"))
        self.assertNotIn("Survival_1", page.inner_text("#sumcard"))
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        rows = self.card_rows(page, "Bases (")
        self.assertEqual([[r[3], r[7]] for r in rows], [["Hagga Basin", "Hagga Basin"], ["The Pit", "The Pit"]])
        for game_map in ids[:2]:
            self.assertNotIn(game_map, page.inner_text("#main"))
        self.open_player_tab(page, "vehicles", "#main tr.vrow")
        rows = page.eval_on_selector_all("#main tr.vrow", "rows => rows.map(r => [...r.children].map(" + EYE + "))")
        for row, name in zip(rows, ["Hagga Basin", "The Pit", "Arrakeen", "Zq9_3x", "Deep Desert"]):
            self.assertIn(name, row[0])  # the map is in the first cell, beside the vehicle's name
            self.assertEqual(row[4], name if name != "Zq9_3x" else "")  # the Location column is the region: the map's name here, blank for an id with no name
        for game_map in ("Survival_1", "CB_Dungeon_ThePit", "SH_Arrakeen", "DeepDesert_1"):
            self.assertNotIn(game_map, page.inner_text("#main"))
        self.assert_clean()

    def test_the_power_and_water_tabs_of_a_base_draw_the_totals_of_the_data(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.assertEqual(self.card_rows(page, "Power"), [["Generators", "4", "1,996", "-", "in 5 h 40 min"]])  # the time left is its own cell (the Empty column), not part of the name
        self.open_base_tab(page, "water", "Water")
        self.assertEqual(self.card_rows(page, "Water"), [["Water containers", "2", "2,400", "6,000", "40%"]])
        page.click('button[data-bsopen="2"]')  # the second base: its generators are in the data, their fuel cells are not, so the page draws a hyphen for what they hold
        page.wait_for_selector('#main h3:text-is("Water")', timeout=10000)
        page.wait_for_function("() => [...document.querySelectorAll('#main tbody tr')].some(r => /Water containers/.test(r.textContent) && /8,100/.test(r.textContent))", timeout=10000)
        self.assertEqual(self.card_rows(page, "Water"), [["Water containers", "1", "8,100", "10,000", "81%"]])
        self.open_base_tab(page, "power", "Power")
        self.assertEqual(self.card_rows(page, "Power"), [["Generators", "2", "-", "-", "in 4.9 days"]])  # no fuel cells in the data: a dash, never NaN or a made-up 0
        self.assertIn("the Full column is a hyphen where the data has no fuel capacity", self.note_text(page))  # the one line that says why Full is a dash
        self.assertNotIn("NaN", page.inner_text("#main"))
        self.assertEqual(page.locator("#main [data-act]").count(), 0)  # no Refill power, no Refill water
        self.assert_clean()

    def test_the_inventory_tab_of_a_base_lists_its_containers_by_group_and_opens_one(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]
        boxes = sample["storage"]["bases"][0]["containers"]
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.open_base_tab(page, "inventory", "Inventory")
        self.assertEqual(page.locator("button[data-bsgrp]").evaluate_all("els => els.map(e => e.textContent.trim())"), ["Storage (4)", "Refining (1)", "Crafting (1)", "Other (1)"])
        rows = self.card_rows(page, "Inventory")
        self.assertEqual([r[:2] for r in rows], [[b["name"], b["type"]] for b in boxes if b["type"] in ("Storage Container", "Chest", "Mineral Vault", "Quantum Locker")])
        self.assertEqual(rows[0][2:4], ["12", "12"])  # the slots the rows use, alone where the data has no capacity (never "of undefined", "of null" or a made-up number)
        self.assertEqual(rows[1][2:4], ["0", "0"])
        self.assertNotRegex(" | ".join(c for r in rows for c in r), r"undefined|\bnull\b|NaN")
        self.assertFalse([r for r in rows if " of " in r[3]])  # no "of" in a Slots used cell
        page.click('button[data-bsgrp="refining"]')
        page.wait_for_selector('button[data-bsgrp="refining"].on', timeout=10000)
        self.assertEqual([r[:2] for r in self.card_rows(page, "Inventory")], [["Refinery east", "Medium Ore Refinery"]])
        page.click('button[data-bsgrp="storage"]')
        page.wait_for_selector('button[data-bsgrp="storage"].on', timeout=10000)
        page.click('button[data-act="openInv"]')
        page.wait_for_selector('#inv h3:text-is("Inventory: Spice store")', timeout=10000)
        page.wait_for_load_state("networkidle")
        items = self.card_rows(page, "Inventory: Spice store")
        self.assertEqual(len(items), len(boxes[0]["items"]))
        for row, item in zip(items, boxes[0]["items"]):
            self.assertIn(shown(item["item"]), row[1])
            self.assertEqual(row[2], str(item["quantity"]))  # the total of the stacks, as text and not a box to type in
        self.assertEqual(page.locator("#inv input, #inv select, #inv [data-act=delItem], #inv [data-act=giveInv]").count(), 0)
        self.assertIn("listed under Storage", self.note_text(page))
        self.assert_clean()

    def check_a_container_row_opens_its_container(self, viewport):
        """Issue 209: pressing a container's row (its name, not only its Open button) opens that container's contents under the table, brings the card into view, puts the focus on its
        heading and marks the open row; the Open button does the same; a container with no items says so. Nothing is written and nothing is styled from script (assert_clean, the CSP)."""
        page = self.open(viewport=viewport)
        boxes = read_json("sample", "d1.json")["player"]["storage"]["bases"][0]["containers"]
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.open_base_tab(page, "inventory", "Inventory")
        page.wait_for_selector('button[data-act="openInv"]')
        rows = page.locator('#main table:has(th:text-is("Slots used")) tbody tr')
        self.assertEqual(rows.count(), 4)
        self.assertEqual(page.locator("#inv h3").count(), 0)  # nothing is open yet
        self.assertEqual(page.locator("tr.boxrow").count(), 4)
        in_view = "name => { const h = document.querySelector('#inv h3'), r = h && h.getBoundingClientRect(); return !!h && h.textContent.trim() === name && r.top >= -1 && r.bottom <= innerHeight && document.activeElement === h; }"
        marked = "() => [...document.querySelectorAll('#main table tbody tr')].filter(r => r.classList.contains('boxrow-on')).map(r => r.cells[0].innerText.trim())"

        def items_of(name):
            return [x for x in boxes if x["name"] == name][0]["items"]

        rows.nth(2).locator("td").first.click()  # the name of the third row: Ore vault
        page.wait_for_function(in_view, arg="Inventory: Ore vault", timeout=10000)
        page.wait_for_load_state("networkidle")
        got = self.card_rows(page, "Inventory: Ore vault")
        self.assertEqual(len(got), len(items_of("Ore vault")))
        for row, item in zip(got, items_of("Ore vault")):
            self.assertIn(shown(item["item"]), row[1])
        self.assertEqual(page.evaluate(marked), ["Ore vault"])
        page.locator('button[data-act="openInv"]').first.click()  # the Open button of the first row (Spice store) does the same, and the card under the table is brought into view
        page.wait_for_function(in_view, arg="Inventory: Spice store", timeout=10000)
        self.assertEqual(page.evaluate(marked), ["Spice store"])
        self.assertEqual(len(self.card_rows(page, "Inventory: Spice store")), len(items_of("Spice store")))
        rows.nth(1).locator("td").nth(1).click()  # the Type cell of Main chest, which holds nothing
        page.wait_for_function(in_view, arg="Inventory: Main chest", timeout=10000)
        self.assertIn("This container is empty.", page.inner_text("#inv"))
        self.assertEqual(page.evaluate(marked), ["Main chest"])
        self.assertEqual(page.locator("#inv input, #inv select, #inv [data-act=delItem], #inv [data-act=giveInv]").count(), 0)  # read-only: nothing to change
        self.assert_clean()

    def test_on_a_desktop_a_container_row_opens_its_container_and_brings_it_into_view(self):
        self.check_a_container_row_opens_its_container(None)

    def test_on_a_phone_a_container_row_opens_its_container_and_brings_it_into_view(self):
        self.check_a_container_row_opens_its_container(self.PHONE)

    def test_the_inventory_tab_of_a_base_draws_the_picture_of_each_container_type_that_has_one_and_nothing_for_the_others(self):
        """Issue 212: the Type of a row is the building's name; a row whose type is on the shell's list gets the editor's row-picture plate with the picture of the building's item (from the item
        picture table), at phone width too; Mineral Vault, Quantum Locker and Recycler (not on the list) get no slot at all; nothing is styled from script."""
        pictures = {"Storage Container": "c1ea667cf8dd", "Chest": "7f9f20536cb8", "Medium Ore Refinery": "91bfbf77436e", "Survival Fabricator": "20267d2f2b1b"}
        rows_js = ("() => [...[...document.querySelectorAll('#main table')].find(t => (t.querySelector('thead th') || {}).textContent === 'Container').querySelectorAll('tbody tr')].map(r => [r.children[1].innerText.trim(), [...r.children[0].querySelectorAll('.rowpic.boxpic img.rowimg')].map(i => i.getAttribute('src')),"
                   " r.children[0].querySelectorAll('.boxpic').length, r.children[0].querySelectorAll('.boxpic.rowpic-wait').length])")
        settled = "() => document.querySelectorAll('#main .boxpic').length > 0 && document.querySelectorAll('#main .boxpic.rowpic-wait').length === 0 && [...document.querySelectorAll('#main .boxpic img')].every(i => i.complete)"
        for viewport in (None, {"width": 390, "height": 844}):
            page = self.open(viewport=viewport)
            self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
            self.open_base_tab(page, "inventory", "Inventory")
            page.wait_for_function(settled, timeout=10000)
            storage = page.evaluate(rows_js)
            self.assertEqual([r[0] for r in storage], ["Storage Container", "Chest", "Mineral Vault", "Quantum Locker"])
            self.assertEqual([r[1] for r in storage], [["/item-pictures/c1ea667cf8dd.png"], ["/item-pictures/7f9f20536cb8.png"], [], []])
            self.assertEqual([r[2:] for r in storage], [[1, 0], [1, 0], [0, 0], [0, 0]])  # one slot where there is a picture; no slot, hidden or empty, where there is none
            self.assertTrue(page.evaluate("() => [...document.querySelectorAll('#main .boxpic img')].every(i => i.naturalWidth > 0 && i.alt === '')"))  # the file decoded: a real picture, no alt text
            self.assertTrue(page.evaluate("() => [...document.querySelectorAll('#main .boxpic')].every(s => s.offsetWidth > 0 && s.getAttribute('aria-hidden') === 'true')"))
            self.assertEqual(page.locator("#main table [style]").count(), 0)  # no style attribute anywhere in the table
            page.click('button[data-bsgrp="refining"]')
            page.wait_for_selector('button[data-bsgrp="refining"].on', timeout=10000)
            page.wait_for_function(settled, timeout=10000)
            self.assertEqual([r[:2] for r in page.evaluate(rows_js)], [["Medium Ore Refinery", ["/item-pictures/%s.png" % pictures["Medium Ore Refinery"]]]])
            page.click('button[data-bsgrp="crafting"]')
            page.wait_for_selector('button[data-bsgrp="crafting"].on', timeout=10000)
            page.wait_for_function(settled, timeout=10000)
            self.assertEqual([r[:2] for r in page.evaluate(rows_js)], [["Survival Fabricator", ["/item-pictures/%s.png" % pictures["Survival Fabricator"]]]])
            page.click('button[data-bsgrp="other"]')
            page.wait_for_selector('button[data-bsgrp="other"].on', timeout=10000)
            self.assertEqual([r[:1] + r[2:] for r in page.evaluate(rows_js)], [["Recycler", 0, 0]])  # a placeholder picture is not shown for a building it is not the picture of
            self.assertEqual(page.evaluate("window.__violations"), [])
            self.assert_clean()

    def test_vehicles_draw_the_durability_and_the_cargo_hold_of_the_data(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]["vehicles"]
        self.open_player_tab(page, "vehicles", "#main tr.vrow")
        rows = page.eval_on_selector_all("#main tr.vrow", "rows => rows.map(r => [...r.children].map(" + EYE + "))")
        self.assertEqual(len(rows), len(sample))
        game = {"BP_ContainerVehicle": "Carrier Ornithopter Cargo Container", "BP_WaterContainerVehicle": "Carrier Ornithopter Water Container"}  # the classic portal's names for the blueprint keys (issue 191)
        for row, v in zip(rows, sample):
            self.assertTrue(row[0].startswith(game.get(v.get("name") or v["type"], v.get("name") or v["type"])), row)
            self.assertEqual(row[1:4], [game.get(v["type"], v["type"]), "%d%%" % v["condition_percent"], "-"])  # the fuel is a dash: the data has the percentage only
            self.assertNotIn("BP_", " ".join(row))
            self.assertEqual(row[4], "Hagga Basin")  # no region in the data: the map's own name
        self.assertIn("your vehicles (%d)" % len(sample), page.inner_text("#main").lower())  # the heading is set in capitals by the style
        self.assertEqual(page.locator("#main th", has_text="Location").count(), 1)
        self.assertEqual(page.locator("#main [data-act]").count(), 0)  # no Repair, no Bring to me, no Duplicate
        page.click('button[data-vhopen="1"]')
        page.wait_for_selector("#cargoroom", timeout=10000)
        self.assertRegex(page.inner_text("#cargoroom"), r"17 of 20 slots")
        hold = page.eval_on_selector_all("#vdetail1 .vpane:nth-of-type(2) tbody tr", "rows => rows.map(r => [...r.children].map(c => c.innerText.trim()))")
        self.assertEqual([(r[1], r[2], r[3]) for r in hold], [(shown(c["item"]), str(c["quantity"]), str(c["quality"])) for c in sample[0]["cargo"]["items"]])
        self.assertIn("buggy: 0 components", page.inner_text("#vdetail1").lower())  # the heading is set in capitals by the style
        page.click('button[data-vhopen="3"]')  # the ornithopter has no cargo record
        page.wait_for_selector("#vdetail3:not([hidden])", timeout=10000)
        self.assertIn("This vehicle has no cargo hold.", page.inner_text("#vdetail3"))
        page.click('button[data-vhopen="5"]')  # a hold with no slots: a vehicle with no storage part
        page.wait_for_selector("#vdetail5:not([hidden])", timeout=10000)
        self.assertIn("no cargo hold (no storage part)", page.inner_text("#vdetail5"))
        note = self.note_text(page)
        self.assertIn("Fuel shows a hyphen", note)
        self.assert_clean()

    def test_no_answer_of_the_bases_and_vehicles_tabs_carries_an_id_or_a_position(self):
        page = self.open()
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.open_base_tab(page, "water", "Water")
        self.open_base_tab(page, "inventory", "Inventory")
        page.click('button[data-act="openInv"]')
        page.wait_for_selector('#inv h3:text-is("Inventory: Spice store")', timeout=10000)
        self.open_player_tab(page, "vehicles", "#main tr.vrow")
        stats = page.evaluate("PortalStandin.stats()")
        for path in ("/api/bases/list", "/api/bases/power", "/api/bases/water", "/api/bases/inventory", "/api/bases/storage/items", "/api/vehicles"):
            self.assertIn(path, stats["paths"])
            self.assertNotIn(path, stats["unknown"], path)  # every number the page asked for has an answer
        sample = read_json("sample", "d1.json")["player"]
        urls = ["/api/bases/list", "/api/vehicles"] + ["/api/bases/%s?base=%d" % (t, n) for t in ("power", "water", "inventory") for n in (1, 2)] + ["/api/bases/storage/items?inventory=%d" % n for n in range(1, 10)]
        for url in urls:
            text = self.answer(page, url)["text"]
            self.assertNotEqual(text, "{}", url)
            self.assertNotRegex(text, r"(?i)platform_?id|funcom_?id|fls_?id|account_?id|controller_?id|actor_?id|partition_?id|\"ids\"|\"identity\"", url)
            self.assertNotRegex(text, r'"(x|y|z|place|position|location)":', url)
        for url in ("/api/bases/power?base=99", "/api/bases/storage/items?inventory=-1", "/api/bases/water"):  # a number that is no base's answers an empty object, never another's data
            self.assertEqual(json.loads(self.answer(page, url)["text"]), {}, url)
        listed = json.loads(self.answer(page, "/api/bases/list")["text"]) + json.loads(self.answer(page, "/api/vehicles")["text"])["vehicles"]
        for row in listed:  # the numbers that join rows are positions
            self.assertIn(row.get("base_id", row.get("id")), range(1, 100))
        self.assertEqual(len(sample["bases"]), len(json.loads(self.answer(page, "/api/bases/list")["text"])))
        self.assert_clean()


    # ---- group (d) of issue 133 (issue 149): the Landsraad

    def open_landsraad(self, page):
        page.click('[data-tab="landsraad"]')
        try:
            page.wait_for_selector(".lcc-bd-cell", timeout=10000)
            page.wait_for_selector("#portal-note", timeout=10000)
        except Exception:
            self.fail("the Landsraad tab did not draw. problems: %s; failed requests: %s; main: %r" % (self.problems, [e for e in Handler.log if e[2] >= 400], page.inner_text("#main")[:700]))
        page.wait_for_load_state("networkidle")

    def cells(self, page):
        """One entry per square of the board, in the order of the grid: [the house's name as the card says it, who holds it, the count of tiers earned]."""
        return page.eval_on_selector_all(".lcc-bd-cell", """cs => cs.map(c => [c.querySelector('.lcc-hc-name').textContent.trim(), c.querySelector('.lcc-hc-owner').textContent.trim(),
            c.querySelector('.lcc-hc-count b').textContent.trim()])""")

    def test_the_landsraad_draws_the_board_of_the_data_with_the_term_and_says_what_it_leaves_out(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]["landsraad"]
        self.open_landsraad(page)
        cells = self.cells(page)
        self.assertEqual(len(cells), 25)
        for cell, house in zip(cells, sample["houses"]):  # the squares are in board order, one per house, with who holds it and the tiers of the character's own
            self.assertEqual(cell[0].lower(), "house " + house["name"].lower())
            self.assertEqual(cell[1], "Pledged to " + house["winner"] if house["winner"] else "Undecided", house["name"])
            earned = len([t for t in house["tiers"] if house["mine"] >= t["threshold"]])
            self.assertEqual(cell[2], "%d/%d EARNED" % (earned, len(house["tiers"])) if house["tiers"] else "NO TIERS", house["name"])
        self.assertIn("ATREIDES LEAD 8 TO 4", page.inner_text("#main").upper())  # the count of houses taken, from the winners of the data
        term = page.inner_text(".lcc-bd-termslot")
        self.assertRegex(term, r"ENDS IN\s+187 h 23 m")  # as of the data: the term's end (8 December 09:55) minus the time the data was read (30 November 14:32)
        self.assertRegex(term, r"REIGNING FACTION\s+Atreides")
        self.assertRegex(term, r"ACTIVE DECREE\s+Exclusive Vehicle Import Rights")
        self.assertRegex(term, r"NEXT TERM'S DECREE\s+In Honor of the Fallen \(Ranged\)")
        self.assertRegex(term, r"Decree pool . 2 decrees")  # the two decrees the term names; the rotation is not in the data
        self.assertEqual(page.eval_on_selector("#portal-note", "n => n.parentElement.id"), "main")
        note = self.note_text(page)
        self.assertIn("earlier terms and the decree rotation are not in the snapshot yet", note)
        self.assertNotIn("Your own progress is not in the snapshot", note)  # the sample has it
        # read-only: no control that writes, no faction chosen to act for, no apply, no decree drop-down
        self.assertEqual(page.locator("#main [data-lb], #main [data-act], #main [data-lcb=fac], #main [data-lcb=settier], #main select, #main input[type=checkbox]").count(), 0)
        for word in ("Fill", "Apply", "Complete", "Reopen"):
            self.assertEqual(page.locator("#main button", has_text=word).count(), 0, word)
        self.assertEqual(page.evaluate("PortalStandin.stats()")["refused"], 0)
        self.assert_clean()

    def test_the_landsraad_inspector_names_a_house_its_tiers_its_level_and_what_the_data_does_not_say(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]
        thorvald = next(h for h in sample["landsraad"]["houses"] if h["name"] == "Thorvald")
        self.open_landsraad(page)
        page.click('.lcc-bd-cell:nth-child(%d) [data-lcb="sel"]' % (thorvald["board"] + 1))
        page.wait_for_selector(".lcc-bd-insp :text('HOUSE THORVALD')", timeout=10000)
        insp = page.inner_text(".lcc-bd-insp")
        self.assertRegex(insp, r"Hagga Rift\s+Hagga Basin")  # the place of the house, by its name
        self.assertRegex(insp, r"Combat Specialization\s+Level 12")  # the line of the house and the character's level on it
        self.assertRegex(insp, r"YOUR CONTRIBUTION\s+300 / 2,000\s+200 to T2")
        self.assertRegex(insp, r"1 / 5\s+Tiers earned")
        for n, threshold, amount in ((1, "250", 10), (2, "500", 20), (3, "1,000", 30), (4, "1,500", 40), (5, "2,000", 50)):  # the amount and the item of each tier, and whether it is reached
            delivery = r"\??\s*NO DELIVERY RECORD\s+Earned, delivery unknown" if n == 1 else "Not reached"  # the data does not say whether a reward was collected, and the page says so
            self.assertRegex(insp, r"T%d\s+%s\s+%d T6 Range Finder\s+%s" % (n, threshold, amount, delivery))
        self.assertRegex(insp, r"HOUSE ATREIDES\s+0 / 8,000")  # an open house: the data holds one figure that no faction can be given
        page.click('.lcc-bd-cell:nth-child(1) [data-lcb="sel"]')  # a house that is taken: the figure is the winner's
        page.wait_for_selector(".lcc-bd-insp :text('HOUSE VERNIUS')", timeout=10000)
        insp = page.inner_text(".lcc-bd-insp")
        self.assertRegex(insp, r"HOUSE ATREIDES\s+7,000 / 7,000")
        self.assertRegex(insp, r"HOUSE HARKONNEN\s+0 / 7,000")
        self.assertRegex(insp, r"5 / 5\s+Tiers earned")
        self.assert_clean()

    def test_the_landsraad_filters_count_the_character_s_own_progress_of_the_data(self):
        page = self.open()
        houses = read_json("sample", "d1.json")["player"]["landsraad"]["houses"]
        top = [h for h in houses if h["tiers"] and h["mine"] >= h["tiers"][-1]["threshold"]]
        started = [h for h in houses if h["mine"] > 0 and h not in top]
        fresh = [h for h in houses if h["mine"] <= 0]
        self.open_landsraad(page)
        counts = page.eval_on_selector_all('button.lcc-bd-sumb[data-lcb="filter"]', "bs => bs.map(b => b.textContent.trim().replace(/\\s+/g, ' '))")
        self.assertEqual(counts, ["%d top tier" % len(top), "%d in progress" % len(started), "%d not started" % len(fresh)])
        lit = lambda: page.eval_on_selector_all(".lcc-bd-cell .lcc-hc:not([data-dim])", "cs => cs.map(c => c.querySelector('.lcc-hc-name').textContent.trim().toLowerCase())")
        self.assertEqual(len(lit()), 25)
        for val, wanted in (("left", [h for h in houses if h not in top]), ("part", started), ("new", fresh), ("done", top), ("all", houses)):
            page.click('button.lcc-k-tab[data-lcb="filter"][data-key="show"][data-val="%s"]' % val)
            page.wait_for_function("n => document.querySelectorAll('.lcc-bd-cell .lcc-hc:not([data-dim])').length === n", arg=len(wanted), timeout=10000)
            self.assertEqual(sorted(lit()), sorted(("house " + h["name"]).lower() for h in wanted), val)
        self.assert_clean()

    def test_the_landsraad_places_are_text_and_the_peek_shows_a_picture_only_where_the_portal_has_it(self):
        page = self.open()
        houses = read_json("sample", "d1.json")["player"]["landsraad"]["houses"]
        self.open_landsraad(page)
        pictures = page.evaluate("""() => [...document.querySelectorAll('.lcc-bd-cell')].map(c => [c.querySelector('.lcc-hc-name').textContent.trim().toLowerCase(),
            [...c.querySelectorAll('.pop img')].map(i => i.getAttribute('src'))])""")
        by = {name.replace("house ", ""): srcs for name, srcs in pictures}
        for name in ("wallach", "mutelli", "varota"):
            self.assertEqual(sorted(set(by[name])), ["/maps/arrakeen.png"], name)
        for name in ("alexin", "spinette"):
            self.assertEqual(sorted(set(by[name])), ["/maps/harko-village.png"], name)
        for name, srcs in by.items():  # the Hagga Basin and Deep Desert pictures are held back: nothing asks for them
            self.assertEqual([s for s in srcs if s not in ("/maps/arrakeen.png", "/maps/harko-village.png")], [], name)
        self.assertEqual([r for r in self.requests if "hagga-basin" in r or "deep-desert" in r], [])
        for name, words in (("Mutelli", ("Arrakeen",)), ("Maros", ("Deep Desert", "B8")), ("Tseida", ("Eastern Vermillius Gap", "The Anvil Tradepost"))):
            page.click('.lcc-bd-cell:nth-child(%d) [data-lcb="sel"]' % (1 + next(h["board"] for h in houses if h["name"] == name)))
            page.wait_for_selector(".lcc-bd-insp :text('HOUSE %s')" % name.upper(), timeout=10000)
            for word in words:
                self.assertIn(word, page.inner_text(".lcc-bd-insp"), name)
        self.assert_clean()

    def test_a_dataset_with_no_contribution_of_the_character_and_one_with_no_board_still_draw_and_say_so(self):
        d = read_json("sample", "d1.json")
        d["player"]["landsraad"]["contributionsKnown"] = False
        for h in d["player"]["landsraad"]["houses"]:
            h["mine"] = None
        page = self.open(d)
        self.open_landsraad(page)
        self.assertIn("Your own progress is not in the snapshot for this server", self.note_text(page))
        counts = sorted(set(c[2] for c in self.cells(page)))
        self.assertEqual([c for c in counts if re.match(r"[1-9][0-9]*/", c)], [], counts)  # no tier is claimed for the character: the count reads 0 or says there are no tiers
        self.assert_clean()
        d = read_json("sample", "d1.json")
        del d["player"]["landsraad"]
        page = self.open(d)
        page.click('[data-tab="landsraad"]')
        page.wait_for_load_state("networkidle")
        page.wait_for_function("() => document.querySelector('#main').innerText.trim().length > 0", timeout=10000)
        self.assertEqual(page.locator(".lcc-bd-cell").count(), 0)
        self.assertEqual(self.problems, [])
        self.assertEqual(page.evaluate("PortalStandin.stats()")["failed"], [])

    def test_the_landsraad_answer_carries_no_id_no_other_player_and_a_pin_only_for_the_two_pictures_the_portal_has(self):
        page = self.open()
        self.open_landsraad(page)
        stats = page.evaluate("PortalStandin.stats()")
        self.assertIn("/api/landsraad", stats["paths"])
        self.assertNotIn("/api/landsraad", stats["unknown"])
        text = self.answer(page, "/api/landsraad")["text"]
        self.assertNotRegex(text, r"(?i)platform_?id|funcom_?id|fls_?id|account_?id|controller_?id|actor_?id|player_?id|player_contributions|guild|\"ids\"|\"identity\"")
        answer = json.loads(text)
        self.assertEqual([t["id"] for t in answer["tasks"]], list(range(1, 26)))  # positions
        self.assertEqual(sorted(answer["term"]), ["active_decree_id", "elected_decree_id", "end_time", "reigning_faction_id", "term_id"])
        pinned = sorted(t["house_name"] for t in answer["tasks"] if "x" in t["location"] or "y" in t["location"])
        self.assertEqual(pinned, ["Alexin", "Mutelli", "Spinette", "Varota", "Wallach"])  # the fixed places of five representatives on the two pictures the portal vendors
        sample = read_json("sample", "d1.json")["player"]
        for c in (str(sample["overview"]["x"]), str(sample["overview"]["y"])):
            self.assertNotIn(c, text)
        self.assertEqual([e for e in Handler.log if e[2] >= 400], [])

    # ---- group (c) of issue 133 (issue 148): Skills and Specialization

    def test_skills_draw_the_skills_of_the_data_by_school_and_say_what_is_left_out(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]
        spec, level = sample["specializations"], sample["console"]
        self.open_player_tab(page, "skills", "#skout .sk-row")
        # the three point totals are the data's (earned, spent in skills, unspent)
        stats = page.eval_on_selector_all("#skpts .sk-stat", "ns => ns.map(n => [n.querySelector('b').innerText.trim(), n.querySelector('span').innerText.trim()])")
        self.assertEqual([[n, w.lower()] for n, w in stats], [[str(level["totalSkillPoints"]), "earned in total"], [str(spec["spentSkillPoints"]), "spent in skills"], [str(spec["unspentSkillPoints"]), "unspent"]])  # the style sets the words in capitals
        # the rail: the schools the data has a skill of, then the skills with no school
        tabs = page.eval_on_selector_all("#skhead .sk-tab", "ts => ts.map(t => t.innerText)")
        for label in ("Trooper", "Mentat", "Planetologist", "Bene Gesserit", "Swordmaster", "School not reported"):
            self.assertTrue(any(label.lower() in t.lower() for t in tabs), (label, tabs))
        self.assertEqual(len(tabs), 6)
        def rows():
            return page.eval_on_selector_all("#skout .sk-row", "rs => rs.map(r => [r.querySelector('.sk-nm').innerText.trim(), r.querySelector('.sk-chip').innerText.trim(), r.querySelector('.sk-rk').innerText.trim(), r.querySelectorAll('.sk-pip').length])")
        trooper = sorted([k for k in spec["skills"] if k.get("school") == "Trooper"], key=lambda k: k["name"])
        self.assertEqual([r[0].lower() for r in rows()], [k["name"].lower() for k in trooper])
        self.assertEqual([r[2] for r in rows()], ["%d/%d" % (k["rank"], k["maxRank"]) for k in trooper])
        self.assertEqual([r[3] for r in rows()], [k["maxRank"] + 1 for k in trooper])  # a pip for each rank and one for rank 0
        self.assertEqual(dict((r[0].lower(), r[1].lower()) for r in rows())["suspensor efficiency"], "passive")  # the game's kind Attribute is the chip Passive
        self.assertRegex(re.sub(r"\s+", " ", page.inner_text("#skschool")), r"%d / %d" % (len(trooper), len(trooper)))
        self.assertIn(str(sum(k["pointsSpent"] for k in trooper)), page.inner_text("#skschool"))
        self.assertEqual(page.locator("#skout button.sk-pip, #skout [role=radio], #main [data-act=skRank]").count(), 0)  # the pips show the rank, they do not change it
        self.assertEqual(page.locator("#skpts input, #skbal input").count(), 0)  # no box for the unspent points, no Pay for changes
        page.click('button[data-skgrp="Unplaced"]')
        page.wait_for_selector('button[data-skgrp="Unplaced"][aria-selected="true"]', timeout=10000)
        self.assertEqual([r[0].lower() for r in rows()], [k["name"].lower() for k in spec["skills"] if not k.get("school")])
        page.fill("#skQ", "no such skill")
        page.wait_for_selector("#skout .sk-nomatch", timeout=10000)
        note = page.inner_text("#portal-note")
        self.assertIn("Only the skills the snapshot holds are listed (%d)" % len(spec["skills"]), note)
        self.assertIn('listed under "School not reported"', note)
        self.assertEqual(page.locator("#portal-note").count(), 1)
        self.assert_clean()
        self.assertEqual(page.evaluate("window.__violations"), [])

    def test_specialization_draws_the_five_tracks_of_the_data_with_the_keystone_counts_and_no_list(self):
        page = self.open()
        sample = read_json("sample", "d1.json")["player"]["specializations"]
        self.open_player_tab(page, "specialization", "#lcs-root .lcc-sp-lane")
        tracks = {t["name"]: t for t in sample["tracks"]}
        lanes = page.eval_on_selector_all("#lcs-root .lcc-sp-lane", "ls => ls.map(l => [l.getAttribute('data-track'), l.querySelector('.lcc-sp-lane-nums').innerText.trim()])")
        self.assertEqual(sorted(l[0] for l in lanes), sorted(n.lower() for n in tracks))
        for key, nums in lanes:
            t = tracks[key.capitalize()]
            self.assertEqual(nums.lower(), "{:,} xp \u00b7 {}/{} keystones".format(t["xp"], t["keystones"], t["keystoneTotal"]))
        self.assertEqual([l[0] for l in lanes], ["crafting", "gathering", "exploration", "combat", "sabotage"])  # the page's own order
        owned, total = sum(t["keystones"] for t in tracks.values()), sum(t["keystoneTotal"] for t in tracks.values())
        self.assertIn("%d / %d" % (owned, total), page.inner_text("#lcs-keycount"))
        self.assertEqual(page.inner_text("#lcs-xp").split("/")[1].strip(), "44,182")  # the highest XP of a specialization is the editor's
        self.assertEqual(page.locator("#lcs-keylist").count(), 0)  # the list of keystones is not in the data: no list is drawn, the counts say how many
        page.click('[data-lcs-lane="combat"]')
        page.wait_for_selector('[data-lcs-lane="combat"][aria-pressed="true"]', timeout=10000)
        self.assertIn("{:,}".format(tracks["Combat"]["xp"]), page.inner_text("#lcs-xp"))
        self.assertEqual(page.locator("#lcs-root [data-act]").count(), 0)  # no Add XP, no Grant, no Reset
        self.assertEqual(page.locator("#lcs-root input, #lcs-root select").count(), 0)
        note = page.inner_text("#portal-note")
        self.assertIn("keystone list", note)
        self.assertEqual(page.locator("#portal-note").count(), 1)
        self.assert_clean()
        self.assertEqual(page.evaluate("window.__violations"), [])

    def test_no_answer_of_the_skills_and_specialization_tabs_carries_an_id_or_a_position(self):
        page = self.open()
        self.open_player_tab(page, "skills", "#skout .sk-row")
        self.open_player_tab(page, "specialization", "#lcs-root .lcc-sp-lane")
        stats = page.evaluate("PortalStandin.stats()")
        for path in ("/api/player/skills", "/api/player/specs", "/api/portal/notes"):
            self.assertIn(path, stats["paths"])
            self.assertNotIn(path, stats["unknown"], path)
        sample = read_json("sample", "d1.json")["player"]
        coords = {str(sample["overview"]["x"]), str(sample["overview"]["y"])}
        for url in ("/api/player/skills", "/api/player/specs"):
            text = self.answer(page, url)["text"]
            self.assertNotEqual(text, "{}", url)
            self.assertNotRegex(text, r"(?i)platform_?id|funcom_?id|fls_?id|account_?id|controller_?id|module_?id|track_?id|keystone_?id|\"ids\"|\"identity\"", url)
            self.assertNotRegex(text, r'"(x|y|z|place|position|location)":', url)
            for c in coords:
                self.assertNotIn(c, text, url)
        for m in json.loads(self.answer(page, "/api/player/skills")["text"])["modules"]:
            self.assertRegex(m["id"], r"^(Skills\.[A-Za-z0-9_.]+|skill-[0-9]{1,3})$")  # a tag of the game, or a position
        self.assert_clean()


    # ---- groups (e) and (f): the Help tab, the skills' pictures and the item names

    def test_help_draws_the_one_page_of_the_portal_with_no_link_and_no_stored_choice(self):
        page = self.open()
        page.click('#nav button[data-tab="help"]')
        page.wait_for_selector("#helpbody h3", timeout=10000)
        page.wait_for_load_state("networkidle")
        self.assertEqual(page.inner_text("#helpbody h3").strip().lower(), "the player portal")  # the page draws a page's first heading three levels down (base 3)
        body = page.inner_text("#helpbody").lower()
        self.assertIn("read-only", body)
        self.assertNotIn("could not be read", page.inner_text("#main").lower())
        self.assertEqual(page.locator("#helpbody a, .helpgh").count(), 0)
        self.assertEqual(page.locator("#main [data-act]").count(), 0)  # the Help page has no control but its page buttons
        self.assertEqual(page.evaluate("[Object.keys(localStorage), Object.keys(sessionStorage), document.cookie]"), [["tab"], [], ""])  # only the editor's own note of the last top tab, as for the Landsraad: no page choice, no data
        self.assert_clean()

    def test_the_skills_the_data_names_get_their_pictures_from_the_vendored_table_and_nothing_else(self):
        page = self.open()
        self.open_player_tab(page, "skills", "#skout .sk-row")
        page.wait_for_selector("#skout img.skimg", timeout=10000)
        page.wait_for_load_state("networkidle")
        srcs = page.eval_on_selector_all("#skout img.skimg", "is => is.map(i => i.getAttribute('src'))")
        self.assertTrue(srcs)
        for src in srcs:
            self.assertRegex(src, r"^/skill-pictures/[A-Za-z0-9_-]+\.png$")
        self.assertTrue(page.evaluate("[...document.querySelectorAll('#skout img.skimg')].every(i => i.complete && i.naturalWidth > 0)"), "every picture loaded")
        rows = json.loads(self.answer(page, "/api/player/skills")["text"])["modules"]
        ids = [m["id"] for m in rows]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertTrue(all(re.fullmatch(r"Skills\.[A-Za-z0-9_.]+|skill-[0-9]{1,3}", i) for i in ids), ids)
        self.assertIn("Skills.Ability.AssaultSeeker", ids)
        self.assertEqual(self.requests.count(self.origin + "/skill-pictures/map.json") >= 1, True)
        self.assert_clean()

    def check_no_empty_skill_square(self, viewport):
        """Issue 205: every plate of the Skills tab (the school tabs, the school's heading, each skill) holds a picture that loaded or, where the portal has none, initials (a school the data does not give: a question mark);
        none is the editor's hatched empty square. No card line says "pts to max" (the data has no cost of a rank, so the figure would be a 0 made up)."""
        page = self.open(viewport=viewport)
        self.open_player_tab(page, "skills", "#skout .sk-row")
        page.wait_for_selector("#skout img.skimg", timeout=10000)
        page.wait_for_load_state("networkidle")
        plates_js = "#skhead .sk-ic, #skschool .sk-ic, #skout .sk-ic"
        # every plate is settled: a picture plate has its picture loaded (a picture the page asked for after a tab press can still be on its way when the network is idle), a plain plate has its initials
        settled = "sel => { const ps = [...document.querySelectorAll(sel)]; return ps.length > 0 && ps.every(p => { const i = p.querySelector('img'); return i ? i.complete : p.textContent.trim() !== ''; }); }"
        look = """() => [...document.querySelectorAll('#skhead .sk-ic, #skschool .sk-ic, #skout .sk-ic')].map(p => { const img = p.querySelector('img'), r = p.getBoundingClientRect(), row = p.closest('.sk-row, .sk-tab, .sk-shead');
            return { name: ((row.querySelector('.sk-nm, .sk-tt b, .sk-sname') || {}).textContent || '').trim(), picture: !!img && img.complete && img.naturalWidth > 0, src: img ? img.getAttribute('src') : null, text: p.textContent.trim(), plain: p.classList.contains('sk-ph'),
                     size: [r.width, r.height], fits: p.scrollWidth <= p.clientWidth && p.scrollHeight <= p.clientHeight, font: parseFloat(getComputedStyle(p).fontSize), dashed: getComputedStyle(p).borderStyle }; })"""

        def check(label):
            page.wait_for_function(settled, arg=plates_js, timeout=10000)
            plates = page.evaluate(look)
            self.assertTrue(plates, label)
            for p in plates:
                self.assertTrue(p["picture"] or (p["plain"] and 1 <= len(p["text"]) <= 2), "%s: an empty square: %r" % (label, p))
                self.assertGreater(min(p["size"]), 20, "%s: %r" % (label, p))
                if not p["picture"]:
                    self.assertTrue(p["fits"] and p["font"] >= 12 and p["dashed"] == "solid", "%s: %r" % (label, p))
            self.assertNotIn("to max", page.inner_text("#skout"), label)
            return {p["name"]: p for p in plates}

        trooper = check("Trooper")
        self.assertTrue(trooper["Assault Seeker"]["picture"])
        self.assertEqual((trooper["Shigawire Claw"]["picture"], trooper["Shigawire Claw"]["text"]), (False, "SC"))  # no picture in the table for it: its initials
        self.assertEqual(trooper["Iron Grip"]["text"], "IG")
        page.click('button[data-skgrp="Unplaced"]')
        page.wait_for_selector('button[data-skgrp="Unplaced"][aria-selected="true"]', timeout=10000)
        page.wait_for_function(settled, arg=plates_js, timeout=10000)
        plates = page.evaluate(look)
        self.assertTrue([p for p in plates if p["name"] == "School not reported" and p["text"] == "?"], plates)  # the tab, and the heading of the school
        self.assertEqual(len([p for p in plates if p["text"] == "?"]), 2)
        check("School not reported")
        self.assert_clean()

    def test_on_a_desktop_no_square_of_the_skills_tab_is_empty_and_no_card_says_pts_to_max(self):
        self.check_no_empty_skill_square(None)

    def test_on_a_phone_no_square_of_the_skills_tab_is_empty_and_no_card_says_pts_to_max(self):
        self.check_no_empty_skill_square(self.PHONE)

    # ---- the phone layout (issue 190): portal/shell/shell.css, loaded after the editor page's style sheets

    PHONE = {"width": 390, "height": 844}

    def test_the_shell_style_sheet_is_the_last_one_and_is_served(self):
        page = self.open(viewport=self.PHONE)
        sheets = page.evaluate("[...document.querySelectorAll('link[rel=stylesheet]')].map(l => new URL(l.href).pathname)")
        self.assertEqual(sheets[-1], "/shell/shell.css")  # after the editor page's own sheets, so that it can adjust them
        self.assertIn(("GET", "/shell/shell.css", 200), Handler.log)
        self.assertTrue(page.evaluate("[...document.styleSheets].some(s => s.href.endsWith('/shell/shell.css') && s.cssRules.length > 0)"))

    def test_on_a_phone_the_summary_is_compact_and_the_tab_starts_on_the_first_screen(self):
        page = self.open(viewport=self.PHONE, routes=[self.profile_route(lambda: self.sample_profile(files=("d1.json",)))])  # one character: no switch, so the player's bar (issue 185) is one row
        page.wait_for_selector("#portal-note")  # the tab under the summary is drawn
        box = page.evaluate("""() => { const r = s => document.querySelector(s).getBoundingClientRect();
            return { summary: r('#sumcard').height, sub: r('#sumcard ~ .sub').top, note: r('#portal-note').top, tiles: document.querySelectorAll('#sumcard .kv').length,
                     grid: getComputedStyle(document.querySelector('#sumcard .grid')).gridTemplateRows.split(' ').length }; }""")
        self.assertEqual(box["tiles"], 17)  # nothing is dropped: every tile is still in the page
        self.assertEqual(box["grid"], 2)  # two rows of tiles, the rest scrolls sideways
        self.assertLess(box["summary"], 260)  # it was 1,215 px (17 tiles in one column)
        self.assertLess(box["note"], self.PHONE["height"] * 3 // 4)  # the line above the tab, and so the tab, is on the first screen (the player's bar of issue 185 is two rows above it: the limit was a half screen)
        for key, ready in (("bases", 'button[data-bstab="power"]'), ("vehicles", "#main tr.vrow")):
            self.open_player_tab(page, key, ready)
            self.assertLess(page.evaluate("document.querySelector('#pbody .card').getBoundingClientRect().top"), self.PHONE["height"], key)

    def test_on_a_phone_the_header_is_at_most_two_rows_and_the_two_read_only_pills_are_one(self):
        page = self.open(viewport=self.PHONE, now=self.SNAPSHOT_PLUS_6_DAYS)
        rows = page.evaluate("""() => { const kids = [...document.querySelectorAll('header.d-bar > *')].filter(e => e.getBoundingClientRect().height > 0)
            .map(e => e.getBoundingClientRect()).sort((a, b) => a.top - b.top); const rows = [];
            for (const r of kids) { if (!rows.length || r.top >= rows[rows.length - 1] - 2) rows.push(r.bottom); else rows[rows.length - 1] = Math.max(rows[rows.length - 1], r.bottom); } return rows.length; }""")
        self.assertLessEqual(rows, 2)
        self.assertEqual(page.evaluate("[...document.querySelectorAll('header .d-pill:not(#synced)')].filter(e => e.getBoundingClientRect().height > 0).length"), 1)
        self.assertLessEqual(page.evaluate("document.querySelector('header.d-bar').getBoundingClientRect().height"), 104)

    def test_on_a_phone_the_tab_rows_theme_button_and_sub_tab_buttons_are_44_px(self):
        page = self.open(viewport=self.PHONE)  # a fine pointer on purpose: the size follows the width, not only the pointer
        small = page.evaluate("""() => [...document.querySelectorAll('#nav button, .sub button, #theme-bulb, #theme-btn, #verlabel, #pbody input:not([type=checkbox]), #pbody select')]
            .filter(e => e.getBoundingClientRect().height > 0 && (e.getBoundingClientRect().height < 43.5 || e.getBoundingClientRect().width < 43.5))
            .map(e => (e.id || e.textContent.trim().slice(0, 20)) + ' ' + Math.round(e.getBoundingClientRect().width) + 'x' + Math.round(e.getBoundingClientRect().height))""")
        self.assertEqual(small, [])
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.assertEqual(page.evaluate("[...document.querySelectorAll('#pbody .sub button, #pbody td button')].filter(e => e.getBoundingClientRect().height < 43.5).length"), 0)

    def test_on_a_phone_every_row_and_table_that_scrolls_sideways_shows_it_at_the_edge(self):
        page = self.open(viewport=self.PHONE)
        read = "e => { const c = getComputedStyle(e); return [e.scrollLeft, e.scrollWidth > e.clientWidth, c.getPropertyValue('--fl'), c.getPropertyValue('--fr'), c.maskImage !== 'none']; }"
        for sel in ("#sumcard .grid", "#sumcard ~ .sub"):
            box = page.query_selector(sel)
            self.assertEqual(page.evaluate(read, box), [0, True, "0px", "28px", True], sel)  # at the start: nothing hidden on the left, a fade on the right
            page.evaluate("e => { e.scrollLeft = 10000; }", box)
            page.wait_for_timeout(100)
            left, scrolls, fl, fr, masked = page.evaluate(read, box)
            self.assertEqual((scrolls, fl, fr, masked), (True, "28px", "0px", True), sel)  # at the end: a fade on the left, none on the right
        nav = page.query_selector("#nav")  # a row that fits has no fade at all
        self.assertEqual(page.evaluate("e => e.scrollWidth <= e.clientWidth", nav), True)
        self.assertEqual(page.evaluate(read, nav)[2:4], ["0px", "0px"])
        # a wide table is the same, and its first column goes under the left fade when it scrolls
        page.wait_for_selector("#pbody .scroll table")  # the page opens on Inventory; no click, so no redraw can replace the table under the check
        table = page.query_selector("#pbody .scroll")
        self.assertEqual(page.evaluate(read, table)[1:], [True, "0px", "28px", True])

    def test_on_a_phone_the_bases_list_keeps_its_open_button_in_view_and_the_region_column_can_be_scrolled_to(self):
        page = self.open(viewport=self.PHONE)
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        box = page.query_selector("#pbody .scroll")
        geometry = """e => { const s = e.getBoundingClientRect(), o = [...e.querySelectorAll('td button, td .tag')].map(x => x.getBoundingClientRect()),
            region = [...e.querySelectorAll('th')].find(h => h.textContent.trim() === 'Region').getBoundingClientRect();
            return { scrolls: e.scrollWidth > e.clientWidth, open: o.every(r => r.left >= s.left && r.right <= s.right + 1), region: region.left >= s.left && region.right <= s.right + 1 }; }"""
        start = page.evaluate(geometry, box)
        self.assertTrue(start["scrolls"])  # the table is wider than a phone: it scrolls
        self.assertTrue(start["open"])  # the Open column stays at the right edge
        self.assertFalse(start["region"])  # the Region column is not in view yet ...
        page.evaluate("e => { e.scrollLeft = 10000; }", box)
        page.wait_for_timeout(100)
        end = page.evaluate(geometry, box)
        self.assertTrue(end["region"])  # ... and is reached by scrolling, with the Open button still in view
        self.assertTrue(end["open"])

    # ---- issue 199: the Open button of the pinned column keeps its word, the Top contributors cards close

    OPEN_GEOMETRY = """sel => [...document.querySelectorAll(sel)].map(b => { const s = b.closest('.scroll').getBoundingClientRect(), r = b.getBoundingClientRect(),
        range = document.createRange(); range.selectNodeContents(b);
        return { text: b.textContent.trim(), width: r.width, height: r.height, lines: range.getClientRects().length, inView: r.left >= s.left - 1 && r.right <= s.right + 1,
                 pinned: getComputedStyle(b.closest('td')).position === 'sticky', wraps: getComputedStyle(b).whiteSpace }; })"""

    def assert_open_buttons(self, page, count, label, sel="button[data-act=openInv]"):
        buttons = page.evaluate(self.OPEN_GEOMETRY, sel)
        self.assertEqual(len(buttons), count, label)
        for b in buttons:
            self.assertEqual(b["text"], "Open", label)
            self.assertEqual(b["lines"], 1, "%s: the word wraps (%r)" % (label, b))  # not "O / p / e / n"
            self.assertGreaterEqual(b["width"], 44, "%s: %r" % (label, b))  # as wide as a finger
            self.assertAlmostEqual(b["height"], 44, delta=1, msg="%s: %r" % (label, b))  # and as high, not 50 with four lines of one letter
            self.assertTrue(b["inView"], "%s: the button is out of view (%r)" % (label, b))
            self.assertTrue(b["pinned"], "%s: the column is no longer pinned (%r)" % (label, b))

    def test_on_a_phone_the_open_button_of_bases_inventory_and_bases_keeps_its_word_on_one_line_at_44_px_and_in_view(self):
        page = self.open(viewport=self.PHONE)
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.assert_open_buttons(page, 1, "the Bases list", "button[data-bsopen]")  # the first base is the one that is open (it says "Open below")
        self.open_base_tab(page, "inventory", "Inventory")
        page.wait_for_selector('button[data-act="openInv"]')
        self.assert_open_buttons(page, 4, "Bases > Inventory, Storage")
        page.click('button[data-bsgrp="refining"]')
        page.wait_for_selector('button[data-bsgrp="refining"].on', timeout=10000)
        self.assert_open_buttons(page, 1, "Bases > Inventory, Refining")
        self.assert_clean()

    def test_on_a_phone_a_table_too_wide_for_the_screen_still_has_its_open_button_whole_and_in_view_at_both_ends(self):
        d = read_json("sample", "d1.json")
        for c in d["player"]["storage"]["bases"][0]["containers"]:
            c["name"] = "Extraordinarilylongunbrokencontainername " + c["name"]  # one long word: the Container column cannot wrap it, so the table is wider than the phone (the type stays, it sorts the group)
        page = self.open(d, viewport=self.PHONE)
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.open_base_tab(page, "inventory", "Inventory")
        page.wait_for_selector('button[data-act="openInv"]')
        box = page.query_selector("#pbody .scroll:has(button[data-act=openInv])")
        self.assertTrue(page.evaluate("e => e.scrollWidth > e.clientWidth", box), "the long names make the table scroll sideways")
        self.assert_open_buttons(page, 4, "scrolled to the start")
        page.evaluate("e => { e.scrollLeft = 10000; }", box)
        page.wait_for_timeout(100)
        self.assert_open_buttons(page, 4, "scrolled to the end")

    def test_above_720_px_the_open_button_is_what_it_was(self):
        page = self.open()  # 1400 x 1000
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.open_base_tab(page, "inventory", "Inventory")
        page.wait_for_selector('button[data-act="openInv"]')
        look = page.evaluate("""() => [...document.querySelectorAll('button[data-act=openInv]')].map(b => [getComputedStyle(b).whiteSpace, getComputedStyle(b).overflowWrap, getComputedStyle(b.closest('td')).position])""")
        self.assertEqual(look, [["normal", "anywhere", "static"]] * 4)

    def test_on_a_phone_the_two_empty_top_contributors_banners_are_one_quiet_line_and_a_banner_with_names_is_still_drawn(self):
        for size in (self.PHONE, {"width": 360, "height": 740}, {"width": 320, "height": 700}, {"width": 860, "height": 900}):
            page = self.open(viewport=size)
            self.open_landsraad(page)
            look = page.evaluate("""() => { const p = document.querySelector('.lcc-plaque'), st = document.querySelector('.lcc-pl-standing');
                return { shown: [...p.querySelectorAll('.lcc-standard')].filter(s => getComputedStyle(s).display !== 'none').length, line: getComputedStyle(st, '::after').content, lineSize: parseFloat(getComputedStyle(st, '::after').fontSize),
                         whole: p.scrollWidth <= p.clientWidth + 1 && p.scrollHeight <= p.clientHeight + 1, standing: st.getBoundingClientRect().bottom <= p.getBoundingClientRect().bottom }; }""")
            self.assertEqual(look["shown"], 0, size)  # no empty box
            self.assertEqual(look["line"], '"Top contributors: names not shown"', size)
            self.assertGreaterEqual(look["lineSize"], 12, size)
            self.assertTrue(look["whole"] and look["standing"], (size, look))
            # a plaque that does have names keeps its banners (the rule asks for two empty ones)
            page.evaluate("""() => { for (const n of document.querySelectorAll('.lcc-plaque .lcc-standard-none')) { const ol = document.createElement('ol'); ol.className = 'lcc-standard-list'; ol.innerHTML = '<li><span class="lcc-standard-name">A name</span></li>'; n.replaceWith(ol); } }""")
            self.assertEqual(page.evaluate("[...document.querySelectorAll('.lcc-plaque .lcc-standard')].filter(s => getComputedStyle(s).display !== 'none').length"), 2, size)
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('.lcc-pl-standing'), '::after').content"), "none", size)
            self.assert_clean()

    def test_above_940_px_the_landsraad_plaque_cards_are_what_they_were(self):
        page = self.open()  # 1400 x 1000: the wide layout draws the points in the artwork
        self.open_landsraad(page)
        look = page.evaluate("""() => [...document.querySelectorAll('.lcc-plaque .lcc-standard')].map(s => { const c = s.querySelector('.lcc-standard-cloth'); return [getComputedStyle(c).display, getComputedStyle(c).borderBottomWidth,
            s.querySelector('.lcc-standard-foot') ? getComputedStyle(s.querySelector('.lcc-standard-foot')).display : null]; })""")
        self.assertEqual(look, [["contents", "0px", "none"]] * 2)

    def test_above_720_px_the_page_is_what_it_was(self):
        page = self.open()  # 1400 x 1000
        look = page.evaluate("""() => { const c = s => getComputedStyle(document.querySelector(s));
            return { hit: c(':root').getPropertyValue('--hit').trim(), cols: c('#sumcard .grid').gridTemplateColumns.split(' ').length, rows: c('#sumcard .grid').gridTemplateRows.split(' ').length,
                     mask: [c('#sumcard .grid').maskImage, c('#nav').maskImage, c('.sub').maskImage], anim: c('.sub').animationName,
                     pills: [...document.querySelectorAll('header .d-pill:not(#synced)')].filter(e => e.getBoundingClientRect().height > 0).length, header: document.querySelector('header.d-bar').getBoundingClientRect().height }; }""")
        self.assertEqual(look["hit"], "32px")
        self.assertGreaterEqual(look["cols"], 4)
        self.assertEqual(look["mask"], ["none", "none", "none"])
        self.assertEqual(look["anim"], "none")
        self.assertEqual(look["pills"], 1)  # one pill at every width since issue 192 (it was both pills above 720 px)
        self.assertLessEqual(look["header"], 60)
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        self.assertEqual(page.evaluate("[getComputedStyle(document.querySelector('#pbody .scroll')).maskImage, getComputedStyle(document.querySelector('#pbody .scroll td:last-child')).position]"), ["none", "static"])

    # ---- issue 192: the Landsraad plaque, the Power table, one Read-only pill, the Cold tile

    WIDTHS = ({"width": 1400, "height": 1000}, {"width": 1000, "height": 900}, {"width": 1920, "height": 1000}, {"width": 390, "height": 844}, {"width": 320, "height": 700})

    def test_there_is_one_read_only_pill_at_every_width(self):
        for size in self.WIDTHS:
            page = self.open(viewport=size)
            shown = page.evaluate("[...document.querySelectorAll('header .d-pill:not(#synced)')].filter(e => e.getBoundingClientRect().height > 0).map(e => e.textContent.trim())")
            self.assertEqual(shown, ["Read-only view"], size)

    # ---- issue 254: the Read-only pill is plain text; the editor's About dialog (its name, "not recorded" rows, no Close button) cannot be opened

    def test_the_read_only_pill_is_plain_text_and_the_editors_about_dialog_cannot_be_opened_by_mouse_touch_or_keyboard(self):
        for size in self.WIDTHS:
            page = self.open(viewport=size)
            self.assertEqual(page.evaluate("[...document.querySelectorAll('header button, header [role=button], header [aria-haspopup], header [tabindex]')].filter(e => !e.closest('.theme-host')).length"), 0, size)  # nothing in the header but the theme menu is a control
            pill = page.locator("header .d-pill:not(#synced)")
            self.assertEqual(pill.count(), 2)  # the editor's hidden version element and the one pill
            self.assertEqual(page.evaluate("getComputedStyle(document.getElementById('verlabel')).display"), "none", size)
            self.assertEqual(page.evaluate("document.getElementById('verlabel').localName"), "span")
            visible = pill.filter(has_text="Read-only view")
            self.assertEqual(visible.count(), 1)
            visible.click()  # a tap or a click on the pill opens nothing
            page.wait_for_timeout(200)
            self.assertEqual(page.evaluate("document.getElementById('ask').className"), "hide", size)
            page.keyboard.press("Tab")  # the keyboard never lands on the hidden element
            for _ in range(8):
                self.assertNotEqual(page.evaluate("document.activeElement && document.activeElement.id"), "verlabel", size)
                page.keyboard.press("Tab")
            self.assertEqual(page.evaluate("document.getElementById('ask').className"), "hide", size)
            text = page.evaluate("document.body.innerText")  # the tab's title is issue 253's
            for word in ("About Tabr Tau", "not recorded", "Tabr Tau"):
                self.assertNotIn(word.lower(), text.lower(), (size, word))
            self.assertEqual(self.problems, [])

    def test_the_house_nameplates_of_the_landsraad_plaque_stay_on_their_ribbon_at_every_width(self):
        for size in self.WIDTHS:
            page = self.open(viewport=size)
            self.open_landsraad(page)
            boxes = page.evaluate("""() => [...document.querySelectorAll('.lcc-pl-nameplate')].map(e => { const f = e.closest('.lcc-pl-faction').getBoundingClientRect(), b = e.getBoundingClientRect();
                return { text: e.textContent, ratio: b.width / f.width, inside: b.left >= f.left - 1 && b.right <= f.right + 1, fits: e.scrollWidth <= e.clientWidth + 1, wide: document.querySelector('.lcc-plaque').getBoundingClientRect().width >= 940 }; })""")
            self.assertEqual([b["text"] for b in boxes], ["HOUSE ATREIDES", "HOUSE HARKONNEN"], size)
            for b in boxes:
                self.assertTrue(b["inside"] and b["fits"], (size, b))
                if b["wide"]:  # the ribbon is the plaque's artwork, a little narrower than its box: the words took 98 percent of the box before, 83 to 94 now (the page's 12 px floor, issue 208)
                    self.assertLess(b["ratio"], 0.95, (size, b))

    def test_an_empty_top_contributors_banner_says_names_not_shown_and_the_key_names_the_question_mark_box(self):
        for size in self.WIDTHS[:1] + self.WIDTHS[3:4]:
            page = self.open(viewport=size)
            self.open_landsraad(page)
            banners = page.evaluate("""() => [...document.querySelectorAll('.lcc-standard-none')].map(e => ({ text: e.textContent, size: parseFloat(getComputedStyle(e).fontSize), generated: getComputedStyle(e, '::after').content, hover: e.getAttribute('title') }))""")
            self.assertEqual(len(banners), 2, size)
            for b in banners:  # the words are in the page (issue 261), not generated over a hidden dash
                self.assertEqual((b["text"], b["generated"], b["hover"]), ("Names not shown", "none", "Not in the save"), (size, b))
                self.assertGreaterEqual(b["size"], 12, (size, b))
            key = page.evaluate("""() => { const k = document.querySelector('.lcc-bd-headlines .tier-key'); return [k.textContent, parseFloat(getComputedStyle(k).fontSize), getComputedStyle(k.parentNode, '::after').content]; }""")
            self.assertEqual(key, ["Filled number = tier earned, delivery not recorded", 12, "none"], size)
            self.assertGreater(page.locator(".lcc-hc-t.uncertain").count(), 0)  # the box the key speaks of is on the board

    # ---- issue 208: the Landsraad banner reads cleanly at every width

    PLAQUE_WIDTHS = (1920, 1440, 1280, 1100, 1000, 980, 960, 860, 721, 600, 430, 390, 360, 320)
    PLAQUE_LOOK = """() => { const p = document.querySelector('.lcc-plaque'), pr = p.getBoundingClientRect(), small = [], clipped = [], outside = [];
        for (const e of p.querySelectorAll('*')) { const cs = getComputedStyle(e), b = e.getBoundingClientRect(); if (cs.display === 'none' || cs.visibility === 'hidden' || b.width === 0) continue;
            const own = [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()); if (!own || cs.fontSize === '0px') continue;  // a word set to 0 px is not drawn (the dash of an empty banner: its note is the ::after)
            const name = (e.className.baseVal === undefined ? e.className : '') || e.tagName;
            if (parseFloat(cs.fontSize) < 12) small.push([name, cs.fontSize, e.textContent.trim().slice(0, 24)]);
            if (cs.overflow !== 'visible' && (e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1)) clipped.push([name, e.scrollWidth, e.clientWidth, e.scrollHeight, e.clientHeight]);
            if (b.left < pr.left - 1 || b.right > pr.right + 1 || b.top < pr.top - 1 || b.bottom > pr.bottom + 1) outside.push([name, e.textContent.trim().slice(0, 24)]); }
        const plates = [...p.querySelectorAll('.lcc-pl-nameplate')].map(e => { const f = e.closest('.lcc-pl-faction').getBoundingClientRect(), r = document.createRange(); r.selectNodeContents(e); const t = r.getBoundingClientRect();
            return { text: e.textContent, ratio: t.width / f.width, inside: t.left >= f.left - 1 && t.right <= f.right + 1, top: Math.round(e.getBoundingClientRect().top) }; });
        const counts = [...p.querySelectorAll('.lcc-pl-count')].map(e => Math.round(e.getBoundingClientRect().top));
        return { width: Math.round(pr.width), wide: pr.width >= 940, small, clipped, outside, plates, counts, pageScroll: document.documentElement.scrollWidth - innerWidth }; }"""

    def test_the_landsraad_plaque_has_no_word_under_12_px_nothing_cut_off_and_stays_in_its_frame_at_every_width(self):
        for w in self.PLAQUE_WIDTHS:
            page = self.open(viewport={"width": w, "height": 900})
            self.open_landsraad(page)
            look = page.evaluate(self.PLAQUE_LOOK)
            self.assertEqual(look["small"], [], (w, look["width"]))  # the text floor is 12 px
            self.assertEqual(look["clipped"], [], (w, look["width"]))
            self.assertEqual(look["outside"], [], (w, look["width"]))
            self.assertLessEqual(look["pageScroll"], 0, w)
            self.assertEqual([p["text"] for p in look["plates"]], ["HOUSE ATREIDES", "HOUSE HARKONNEN"], w)
            for pl in look["plates"]:
                self.assertTrue(pl["inside"], (w, pl))  # each name is inside its own ribbon box
                if look["wide"]:
                    self.assertLess(pl["ratio"], 0.95, (w, look["width"], pl))  # and leaves a margin on the artwork's ribbon
            if not look["wide"]:
                self.assertEqual(look["plates"][0]["top"], look["plates"][1]["top"], w)  # the two nameplates stand level (one used to wrap and push its count)
                self.assertEqual(look["counts"][0], look["counts"][1], w)
            self.assert_clean()

    def test_the_landsraad_lead_and_its_more_button_share_one_row_and_the_button_is_a_finger_size_on_a_phone(self):
        for size in (self.PHONE, {"width": 1400, "height": 1000}):
            page = self.open(viewport=size, routes=self.one_character())
            self.open_landsraad(page)
            self.wait_note(page, "landsraad")
            row = page.evaluate("""() => { const n = document.querySelector('#portal-note'), p = n.querySelector('p').getBoundingClientRect(), b = n.querySelector('button').getBoundingClientRect(), plaque = document.querySelector('.lcc-plaque').getBoundingClientRect();
                return { sameRow: b.top < p.bottom && b.bottom > p.top, buttonH: Math.round(b.height), leadH: Math.round(p.height), noteH: Math.round(n.getBoundingClientRect().height), plaqueTop: Math.round(plaque.top) }; }""")
            self.assertTrue(row["sameRow"], (size, row))
            self.assertLessEqual(row["leadH"], 3 * 24, (size, row))  # a lead of a line or two
            if size["width"] < 720:
                self.assertGreaterEqual(row["buttonH"], 44, row)
                self.assertLess(row["plaqueTop"], 400, row)  # the banner starts on the first screen
        self.assert_clean()

    def test_the_tier_boxes_of_an_earned_tier_with_no_delivery_record_show_the_number_of_the_tier_as_real_text_and_are_named_for_a_screen_reader(self):
        page = self.open()
        self.open_landsraad(page)
        boxes = page.evaluate("""() => [...document.querySelectorAll('.lcc-hc-t.uncertain')].map(e => ({ size: getComputedStyle(e).fontSize, generated: getComputedStyle(e, '::before').content, w: Math.round(e.getBoundingClientRect().width), text: e.textContent.trim(), label: e.getAttribute('aria-label'), role: e.getAttribute('role') }))""")
        self.assertGreater(len(boxes), 0)
        for b in boxes:  # the number is text in the box (issue 261), the box is still one picture with a name that says why it is filled
            self.assertEqual((b["size"], b["generated"], b["role"]), ("12px", "none", "img"), b)
            self.assertEqual(b["text"], re.search(r", tier (\d+),", b["label"]).group(1), b)
            self.assertGreaterEqual(b["w"], 18, b)
            self.assertIn("no delivery record", b["label"].lower(), b)
        self.assert_clean()

    def test_a_reward_picture_the_portal_does_not_serve_is_an_empty_answer_and_no_console_error(self):
        page = self.open()
        self.open_landsraad(page)
        page.hover('.lcc-hc-t[data-item="T6RangeFinder"]')
        page.wait_for_function("() => document.querySelector('.lcc-rtip') && !document.querySelector('.lcc-rtip').hidden", timeout=10000)
        page.wait_for_function("() => [...document.querySelectorAll('.lcc-rtip img')].every(i => i.complete)", timeout=10000)
        self.assertIn(("GET", "/lcc/art/items/T6RangeFinder.webp", 200), Handler.log)  # asked for once and answered quietly (it was a 404 and a console error)
        self.assertEqual(page.evaluate("[...document.querySelectorAll('.lcc-rtip img')].every(i => i.hidden)"), True)  # the page's own handler hid the picture: the name and the numbers remain
        self.assertIn("T6 Range Finder", page.inner_text(".lcc-rtip"))
        self.assert_clean()

    def test_the_cold_tile_of_the_summary_wraps_between_words_never_inside_one(self):
        for size in self.WIDTHS[:2]:
            page = self.open(viewport=size)
            broken = page.evaluate("""() => { const out = []; for (const sp of document.querySelectorAll('#sumcard .kv span')) { const w = document.createTreeWalker(sp, NodeFilter.SHOW_TEXT);
                for (let n = w.nextNode(); n; n = w.nextNode()) { let off = 0; for (const word of n.textContent.split(/(\\s+)/)) { if (word.trim()) { const r = document.createRange(); r.setStart(n, off); r.setEnd(n, off + word.length);
                    if (r.getClientRects().length > 1) out.push(word); } off += word.length; } } } return out; }""")
            self.assertEqual(broken, [], size)
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#sumcard .kv span')).wordBreak"), "normal")

    def test_every_cell_of_the_power_table_says_something(self):
        page = self.open()
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
        for base in ("1", "2"):
            if base == "2":
                page.click('button[data-bsopen="2"]')
                page.wait_for_function("() => /4\\.9 days/.test(document.querySelector('#main').innerText)", timeout=10000)
            cells = page.evaluate("""() => { const c = [...document.querySelectorAll('#main .card')].find(c => { const t = c.querySelector('h3'); return t && t.textContent.trim() === 'Power'; });
                return [...c.querySelectorAll('th')].map(h => h.textContent.trim()).concat([...c.querySelectorAll('tbody td')].map(x => x.innerText.trim())); }""")
            self.assertEqual(cells[:5], ["Building", "Built", "Holds", "Full", "Empty"])
            self.assertNotIn("", cells, cells)  # no empty cell
            self.assertNotIn("fuel for at least", cells[5], cells)  # the time left is not in the row's name

    SAYS_NOTHING = """() => [...document.querySelectorAll('#main td, #main .kv > span')].filter(c => !c.querySelector('img, svg, button, a, input, select')).map(c => {
        const read = n => n.nodeType === 3 ? n.nodeValue : n.nodeType === 1 && n.getAttribute('aria-hidden') !== 'true' ? [...n.childNodes].map(read).join('') : '';
        return [read(c).trim(), c.textContent.trim()]; }).filter(([heard]) => /^[-–—]?$/.test(heard)).map(([, seen]) => seen)"""

    def test_no_table_cell_or_summary_tile_is_empty_to_a_screen_reader_and_a_dash_stays_visible(self):
        """Issue 257: a cell with nothing in it, or a bare dash, is read as "Not reported" (the dash is not read), and the eye still sees the dash."""
        sparse = read_json("sample", "d1.json")
        sparse["player"].pop("console")  # no vitals, skill points or intel: those tiles are dashes
        for viewport in (None, {"width": 390, "height": 844}):
            page = self.open(dataset=sparse, viewport=viewport)
            tiles = page.eval_on_selector_all("#sumcard .kv > span", "els => els.map(e => [e.textContent.trim(), e.querySelector('.sr') !== null])")
            self.assertTrue(any(seen.startswith("-") and said for seen, said in tiles), tiles)  # a summary tile with a dash says so too
            self.assertEqual(page.evaluate(self.SAYS_NOTHING), [], "summary")
            seen = 0
            self.open_reputation(page)
            self.assertEqual(page.evaluate(self.SAYS_NOTHING), [], "reputation")
            self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
            for tab in (None, "water", "inventory"):
                if tab:
                    page.click('button[data-bstab="%s"]' % tab)
                    page.wait_for_load_state("networkidle")
                self.assertEqual(page.evaluate(self.SAYS_NOTHING), [], "bases %s" % tab)
                seen += page.locator("#main td .sr").count()
            self.open_player_tab(page, "vehicles", "#main tr.vrow")
            self.assertEqual(page.evaluate(self.SAYS_NOTHING), [], "vehicles")
            seen += page.locator("#main td .sr").count()
            self.assertGreater(seen, 0)  # the sample has dashes and blanks in these tables: the check above looked at something
            dash = page.locator("#main td > span[aria-hidden=true]").first
            self.assertRegex(dash.inner_text(), r"^[-–—]$")  # the dash stays visible
            self.assertEqual(page.locator("#main td > span[aria-hidden=true] + .sr").first.text_content(), "Not reported")
            self.assertEqual(self.problems, [])

    def test_the_page_has_a_skip_link_named_landmarks_column_headers_and_a_named_more_button_that_keeps_the_focus(self):
        """Issue 262, at both widths: the first Tab stop skips to the content; the navigation, the bar and the note are named; header cells have a scope, tables a name; the More button is named and controls the rest."""
        for viewport in (None, {"width": 390, "height": 844}):
            page = self.open(viewport=viewport)
            self.assertLess(page.locator(".skip").bounding_box()["y"], 0)  # above the page until it has the focus
            page.keyboard.press("Tab")
            self.assertEqual(page.evaluate("document.activeElement.className"), "d-btn skip")
            self.assertGreaterEqual(page.locator(".skip").bounding_box()["y"], 0)
            page.keyboard.press("Enter")
            self.assertEqual(page.evaluate("document.activeElement.id"), "main")  # the content, past the header, the bar and the tab row
            self.assertEqual(page.evaluate("[...document.querySelectorAll('nav, main, #chrome')].map(e => [e.id, e.getAttribute('role'), e.getAttribute('aria-label')])"),
                             [["chrome", "region", "Character, names and account"], ["nav", None, "Portal sections"], ["main", None, None]])
            self.open_player_tab(page, "bases", 'button[data-bstab="power"]')
            self.assertEqual(page.evaluate("[...document.querySelectorAll('#main thead th')].filter(th => th.getAttribute('scope') !== 'col').length"), 0)
            self.assertEqual(page.evaluate("[...document.querySelectorAll('#main table')].filter(t => !(t.getAttribute('aria-label') || '').trim()).length"), 0)
            label, heading = page.evaluate("() => { const t = document.querySelector('#main table'); return [t.getAttribute('aria-label'), t.closest('.card').querySelector('h3').textContent.trim()]; }")
            self.assertEqual(label, heading)
            note, button = page.locator("#portal-note"), page.locator("#portal-note-btn")
            self.assertEqual((note.get_attribute("role"), note.get_attribute("aria-label")), ("note", "About this tab"))
            self.assertEqual((button.inner_text(), button.get_attribute("aria-label"), button.get_attribute("aria-expanded")), ("More", "More about this tab", "false"))
            self.assertTrue(page.evaluate("() => { const b = document.getElementById('portal-note-btn'); return document.getElementById(b.getAttribute('aria-controls')).parentNode === b.parentNode; }"))
            button.click()
            self.assertEqual((button.inner_text(), button.get_attribute("aria-label"), button.get_attribute("aria-expanded")), ("Less", "Less about this tab", "true"))
            # the page draws the tab again while the button has the focus: the new button gets it back, and an opened note stays open
            page.focus("#portal-note-btn")
            page.evaluate("window.__old = document.getElementById('portal-note-btn'); document.querySelector('button[data-bstab=\"water\"]').click()")
            page.wait_for_function("() => document.getElementById('portal-note-btn') !== window.__old", timeout=10000)
            self.assertEqual(page.evaluate("document.activeElement.id"), "portal-note-btn")
            self.assertEqual(page.get_attribute("#portal-note-btn", "aria-expanded"), "true")
            self.assertEqual(self.problems, [])

    def every_tab(self, page, visit):
        """Opens each top tab and, in it, each sub tab (by script, so a tab that scrolls out of the row is no problem), and calls visit(name) once the tab has drawn."""
        for tab in page.eval_on_selector_all("#nav button[data-tab]", "els => els.map(e => e.getAttribute('data-tab'))"):
            page.evaluate("t => document.querySelector('#nav button[data-tab=\"' + t + '\"]').click()", tab)
            page.wait_for_timeout(400)
            for sub in [None] + page.eval_on_selector_all(".sub button[data-sub]", "els => els.map(e => e.getAttribute('data-sub'))"):
                if sub:
                    page.evaluate("t => { const b = document.querySelector('.sub button[data-sub=\"' + t + '\"]'); if (b) b.click(); }", sub)
                    page.wait_for_timeout(400)
                visit("%s/%s" % (tab, sub))

    def test_names_and_headings_are_12_px_a_summary_row_is_24_px_and_on_a_phone_sortable_headers_and_the_landsraad_switches_are_44_px(self):
        """Issue 261, at both widths, in every tab: no heading under 12 px; every About row at least 24 px (44 on a phone); a sortable header 44 px high and the Landsraad's Grid, List and All 44 px wide on a phone."""
        for phone in (False, True):
            page = self.open(viewport=self.PHONE if phone else None)
            seen = {"small": [], "summary": [], "sortable": [], "switch": []}
            def visit(name):
                seen["small"] += [(name, t) for t in page.evaluate("""() => [...document.querySelectorAll('#main h2, #main h3')].filter(e => e.getBoundingClientRect().width && parseFloat(getComputedStyle(e).fontSize) < 12).map(e => e.tagName + ' ' + e.textContent.trim().slice(0, 30))""")]
                seen["summary"] += page.evaluate("() => [...document.querySelectorAll('#main details > summary')].filter(e => e.getBoundingClientRect().width).map(e => e.getBoundingClientRect().height)")
                seen["sortable"] += page.evaluate("() => [...document.querySelectorAll('#main th[aria-sort]')].filter(e => e.getBoundingClientRect().width).map(e => e.getBoundingClientRect().height)")
                seen["switch"] += page.evaluate("() => [...document.querySelectorAll('#main .lcc-bd-layout button, #main .lcc-k-tab')].filter(e => e.getBoundingClientRect().width).map(e => e.getBoundingClientRect().width)")
            visit("summary")
            self.every_tab(page, visit)
            self.assertEqual(seen["small"], [], phone)
            self.assertGreater(len(seen["summary"]), 0)
            self.assertGreaterEqual(min(seen["summary"]), 44 if phone else 24, seen["summary"])
            if phone:
                self.assertGreater(len(seen["sortable"]), 0)
                self.assertGreaterEqual(min(seen["sortable"]), 44, seen["sortable"])
                self.assertGreater(len(seen["switch"]), 0)
                self.assertGreaterEqual(min(seen["switch"]), 44, seen["switch"])
            self.assertEqual(self.problems, [])

    def test_with_motion_off_the_fade_at_the_edge_of_a_row_that_scrolls_sideways_still_follows_the_scrolling(self):
        """Issue 261: the design module stops every animation when Motion is Off, which also stopped the fade that shows there is more to scroll; a fade that follows the scrolling is not motion."""
        page = self.open(viewport=self.PHONE)
        page.evaluate("document.documentElement.setAttribute('data-motion', 'off')")
        read = "e => { const c = getComputedStyle(e); return [e.scrollLeft, e.scrollWidth > e.clientWidth, c.getPropertyValue('--fl'), c.getPropertyValue('--fr'), c.maskImage !== 'none', c.animationName]; }"
        for sel in ("#sumcard .grid", "#sumcard ~ .sub"):
            box = page.query_selector(sel)
            self.assertEqual(page.evaluate(read, box), [0, True, "0px", "28px", True, "shell-cue-l, shell-cue-r"], sel)
            page.evaluate("e => { e.scrollLeft = 10000; }", box)
            page.wait_for_timeout(100)
            left, scrolls, fl, fr, masked, name = page.evaluate(read, box)
            self.assertEqual((scrolls, fl, fr, masked), (True, "28px", "0px", True), sel)
        self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#sumcard .card h3')).animationName"), "none")  # nothing else animates: the rule is for the five rows only
        self.assertEqual(self.problems, [])

    def test_on_a_phone_the_player_summary_is_a_named_region_the_keyboard_can_enter_and_scroll_and_on_a_desktop_it_is_not_a_tab_stop(self):
        """Issue 260: 17 tiles sit in a box that scrolls sideways with no scrollbar and no focusable child; the box takes the focus, is named, and the arrow keys move it."""
        page = self.open(viewport=self.PHONE)
        grid = page.locator("#sumcard .grid")
        self.assertEqual([grid.get_attribute("tabindex"), grid.get_attribute("role"), grid.get_attribute("aria-label")], ["0", "region", "Player summary tiles"])
        self.assertTrue(page.evaluate("e => e.scrollWidth > e.clientWidth * 2", grid.element_handle()))  # it does scroll sideways, by a lot
        page.focus("#sumcard .grid")
        self.assertEqual(page.evaluate("document.activeElement === document.querySelector('#sumcard .grid')"), True)
        for _ in range(3):
            page.keyboard.press("ArrowRight")
        page.wait_for_timeout(300)
        self.assertGreater(page.evaluate("document.querySelector('#sumcard .grid').scrollLeft"), 0)  # the tiles behind the edge can be reached by keyboard
        page.keyboard.press("Tab")  # and the tab order goes on, not stuck in the box
        self.assertNotEqual(page.evaluate("document.activeElement === document.querySelector('#sumcard .grid')"), True)
        page.set_viewport_size({"width": 1400, "height": 1000})  # the window grows past the phone width: the box wraps and is a plain box again
        page.wait_for_function("() => !document.querySelector('#sumcard .grid').hasAttribute('tabindex')", timeout=10000)
        self.assertEqual([grid.get_attribute("role"), grid.get_attribute("aria-label")], [None, None])
        page.set_viewport_size(self.PHONE)  # and back
        page.wait_for_function("() => document.querySelector('#sumcard .grid').getAttribute('tabindex') === '0'", timeout=10000)
        desktop = self.open()
        self.assertEqual(desktop.locator("#sumcard .grid").get_attribute("tabindex"), None)
        self.assertEqual(self.problems, [])

    def test_the_items_of_a_container_and_a_vehicle_hold_are_named_by_the_words_of_the_id(self):
        page = self.open()
        items = json.loads(self.answer(page, "/api/catalog/items")["text"])
        names = {i["id"]: i["name"] for i in items}
        for item in ("IronIngot", "CopperOre", "LasgunBattery", "LiteralWaterBottle"):
            self.assertEqual(names[item], shown(item))
        self.assertEqual(names["ProcessedIce"], "Processed Ice")  # the inventory's own name stays
        self.assertEqual(len(names), len(items))
        self.assert_clean()

    # ---- issue 185: the player's chrome (the time of the snapshot, the character switch, the sync banner, Hide names, the link home)

    SAMPLE_NAMES = ["Test Wanderer", "Test Scout", "Test Alt", "The Dust Walkers", "Harko Raiders", "Sietch Abbir", "Sietch Tabr", "Windtrap Ridge", "Scout Lodge", "Example Sietch Server",
                    "Example Harko Server", "Wanderer family", "Sample Smith", "Outpost Nine"]

    def sample_profile(self, sync=None, files=("d1.json", "d2.json", "d3.json")):
        """The sample's profile as the page reads it, with a sync state if given (what the hosted server adds) and the datasets it lists."""
        body = {"schema": 1, "generated": "2026-11-30T14:40:00+00:00", "datasets": [{"id": f[:-5], "file": f} for f in files]}
        if sync is not None:
            body["sync"] = sync
        return json.dumps(body)

    def profile_route(self, body):
        """A route handler for the profile: `body()` gives the text to answer with at each request."""
        return ("**/portal/data/profile.json", lambda route: route.fulfill(status=200, content_type="application/json", body=body()))

    def iso_ago(self, **delta):
        return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(**delta)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def hidden_text(self, page):
        """Everything of the page that a reader or a screenshot shows, and the words that hold a name for a screen reader: text, title, and the title, alt and aria-label of each element."""
        return page.evaluate("""() => document.body.innerText + ' ' + document.title + ' ' + [...document.querySelectorAll('[title],[alt],[aria-label]')]
            .map(e => [e.getAttribute('title'), e.getAttribute('alt'), e.getAttribute('aria-label')].join(' ')).join(' ')""")

    def character_name(self, page):
        return json.loads(self.answer(page, "/api/player/summary")["text"])["name"]

    def test_the_header_says_when_the_snapshot_was_made_and_calls_an_old_one_old_in_words(self):
        fresh = dict(read_json("sample", "d1.json"), observedAt=self.iso_ago(minutes=5))
        page = self.open(dataset=fresh)
        pill = page.locator("header #synced")
        self.assertTrue(pill.is_visible())
        self.assertRegex(pill.text_content(), r"^Synced (\d{1,2} \w{3} )?\d\d:\d\d$")
        self.assertRegex(pill.get_attribute("title"), r"^Snapshot .*, [3-7] min ago$")
        self.assertEqual(pill.evaluate("e => e.localName"), "time")
        page = self.open(dataset=dict(fresh, observedAt=self.iso_ago(days=3)))
        self.assertRegex(page.text_content("header #synced"), r"^Old [23] d ago$")  # the word and the age change with the snapshot, so colour is never the only signal (issue 258)
        self.assertRegex(page.get_attribute("header #synced", "title"), r"^Old snapshot \d{1,2} \w{3} \d{4}, \d\d:\d\d, [23] d ago$")
        page = self.open(dataset=dict(fresh, observedAt=self.iso_ago(days=400)))
        self.assertRegex(page.text_content("header #synced"), r"^Old 40\d d ago$")
        self.assertRegex(page.get_attribute("header #synced", "title"), r"^Old snapshot \d{1,2} \w{3} \d{4}, \d\d:\d\d, 40\d d ago$")
        page = self.open(dataset=dict(fresh, observedAt=""))
        self.assertEqual(page.text_content("header #synced"), "No snapshot time")
        self.assertEqual(page.get_attribute("header #synced", "title"), "Snapshot time not reported")
        self.assert_clean()

    def test_with_three_characters_the_bar_has_a_switch_and_a_click_shows_that_character(self):
        page = self.open()
        page.wait_for_selector('#chrome .d-seg a[data-pos="3"]')
        shown = page.eval_on_selector_all("#chrome .d-seg a", "bs => bs.map(b => [b.textContent, b.getAttribute('aria-current'), b.getAttribute('data-pos')])")
        self.assertEqual(shown, [["Test Wanderer \u00b7 Example Sietch Server", "true", "1"], ["Test Scout \u00b7 Example Harko Server", None, "2"], ["Test Alt \u00b7 Example Sietch Server", None, "3"]])
        self.assertEqual(page.get_attribute("#chrome .d-seg", "role"), "group")
        self.assertEqual(page.get_attribute("#chrome .d-seg", "aria-label"), "Character")
        self.assertEqual(page.inner_text("#sync"), "")  # no sync in the profile: no banner
        self.assertEqual(self.character_name(page), "Test Wanderer")
        for pos, name in ((2, "Test Scout"), (3, "Test Alt"), (1, "Test Wanderer")):
            page.click('#chrome .d-seg a[data-pos="%d"]' % pos)
            page.wait_for_function("p => new URLSearchParams(location.search).get('c') === (p === 1 ? null : String(p))", arg=pos, timeout=10000)
            page.wait_for_selector("#sumcard", timeout=10000)
            page.wait_for_selector('#chrome .d-seg a[data-pos="3"]', timeout=10000)
            page.wait_for_load_state("networkidle")
            self.assertEqual(self.character_name(page), name)
            self.assertEqual(page.eval_on_selector_all("#chrome .d-seg a", "bs => bs.map(b => b.getAttribute('aria-current'))"), ["true" if i + 1 == pos else None for i in range(3)])
        self.assertEqual(self.net.reads(), sorted(data_routes(3)))  # the profile and the three datasets: nothing else
        self.assertFalse([e for e in Handler.log if e[0] != "GET"])  # a switch is a GET of this page's own address
        self.assert_clean()

    def test_the_switch_is_links_that_are_real_addresses_and_the_one_shown_is_marked_with_aria_current(self):
        """Issue 259: links, not buttons that navigate; each opens as itself (a new tab too), and the current one is said to be current."""
        page = self.open(path="/?c=2")
        page.wait_for_selector('#chrome .d-seg a[data-pos="3"]', timeout=10000)
        self.assertEqual(page.locator("#chrome .d-seg button, #chrome .d-seg [aria-pressed]").count(), 0)
        self.assertEqual(page.eval_on_selector_all("#chrome .d-seg a", "as => as.map(a => [a.getAttribute('href'), a.getAttribute('aria-current')])"), [["/#shown", None], ["/?c=2#shown", "true"], ["/?c=3#shown", None]])
        self.assertEqual(page.eval_on_selector_all("#chrome .d-seg a", "as => as.map(a => getComputedStyle(a).textDecorationLine)"), ["none", "none", "none"])  # the look of the design module's segmented control, not an underlined link
        page.focus("#chrome .d-seg a >> nth=2")
        page.keyboard.press("Enter")  # a link is followed with Enter (a button's Space is not needed)
        page.wait_for_function("() => location.search === '?c=3'", timeout=10000)
        self.arrived(page, "Showing Test Alt · Example Sietch Server")  # the page that loads says it and has the focus on the work area
        self.assert_clean()

    def test_on_a_phone_a_long_character_label_wraps_in_its_link_and_no_label_sits_behind_a_fade(self):
        """Issue 259: one long label no longer fills a row that scrolls with the others out of sight."""
        long_one = "Test Wanderer With A Rather Long Character Name That Goes On"
        dataset = read_json("sample", "d1.json")
        dataset["player"]["overview"]["characterName"] = long_one
        for size in (self.PHONE, {"width": 320, "height": 700}):
            page = self.open(viewport=size, dataset=dataset)
            page.wait_for_selector('#chrome .d-seg a[data-pos="3"]', timeout=10000)
            got = page.evaluate("""() => { const g = document.querySelector('#chrome .d-seg'), links = [...g.querySelectorAll('a')], w = document.documentElement.clientWidth;
                return { across: g.scrollWidth - g.clientWidth, mask: getComputedStyle(g).maskImage, inside: links.every(a => { const r = a.getBoundingClientRect(); return r.left >= 0 && r.right <= w + 1; }),
                    cut: links.filter(a => a.scrollWidth > a.clientWidth + 1).length, lines: (() => { const r = document.createRange(); r.selectNodeContents(links[0]); return r.getClientRects().length; })(), size: getComputedStyle(links[0]).fontSize,
                    rows: new Set(links.map(a => Math.round(a.getBoundingClientRect().top))).size }; }""")
            self.assertLessEqual(got["across"], 1, size)  # nothing to scroll sideways
            self.assertEqual(got["mask"], "none", size)  # and no fade over the edge
            self.assertTrue(got["inside"], size)
            self.assertEqual(got["cut"], 0, size)  # every word is in its link
            self.assertGreaterEqual(got["lines"], 2, size)  # the long label is on more than one line, whole
            self.assertGreaterEqual(float(got["size"][:-2]), 12, size)  # the text floor
            self.assertGreaterEqual(got["rows"], 2, size)
        self.assert_clean()

    def test_an_address_that_names_no_character_shows_the_first(self):
        for search in ("?c=9", "?c=0", "?c=x", "?c=02", "?c=-1", "?c=1&c=2"):
            page = self.open(path="/" + search)
            self.assertEqual(self.character_name(page), "Test Wanderer", search)
        page = self.open(path="/?c=2")
        self.assertEqual(self.character_name(page), "Test Scout")
        self.assert_clean()

    def test_with_one_character_there_is_no_switch_and_the_other_datasets_are_not_read(self):
        page = self.open(routes=[self.profile_route(lambda: self.sample_profile(files=("d1.json",)))])
        page.wait_for_selector("#home-link")
        self.assertEqual(page.locator("#chrome .d-seg").count(), 0)
        self.assertEqual(self.net.reads(), sorted(data_routes(1)))
        self.assert_clean()

    def test_with_a_second_dataset_that_cannot_be_read_the_switch_is_not_drawn_and_the_page_is_still_whole(self):
        page = self.open(routes=[("**/portal/data/d2.json", lambda route: route.fulfill(status=404, body="not found")),
                                 ("**/portal/data/d3.json", lambda route: route.fulfill(status=404, body="not found"))])
        page.wait_for_selector("#home-link")
        page.wait_for_load_state("networkidle")
        self.assertEqual(page.locator("#chrome .d-seg").count(), 0)  # one character is left: there is nothing to switch to
        self.assertEqual(self.character_name(page), "Test Wanderer")
        self.problems[:] = [p for p in self.problems if "404" not in p]  # the browser says so for each failed read
        self.assertEqual(self.problems, [])

    def test_the_bar_says_how_to_sign_out_and_delete_data_by_a_link_to_the_home_page_and_has_no_form_or_field(self):
        page = self.open()
        link = page.locator("#chrome #home-link")
        self.assertEqual((link.evaluate("e => e.localName"), link.get_attribute("href")), ("a", "/"))
        self.assertEqual(link.text_content(), "Account page: sign out or delete data")  # its purpose is in its words (issue 262), not only in the hover text
        for word in ("Imperium home", "Sign out", "Sign out everywhere", "Unlink and delete my data"):  # the classic wording of the home page's controls, in the link's title
            self.assertIn(word, link.get_attribute("title"))
        self.assertEqual(page.locator("#chrome form, #chrome input, #chrome select, #chrome textarea").count(), 0)
        self.assertEqual([b for b in page.eval_on_selector_all("#chrome button", "bs => bs.map(b => b.type)") if b != "button"], [])
        self.assert_clean()

    def test_hide_names_replaces_every_name_on_the_page_and_in_its_labels_and_keeps_to_the_address(self):
        page = self.open()
        self.assertIn("Test Wanderer", self.hidden_text(page))
        self.assertEqual(page.get_attribute("#hide-names", "aria-pressed"), "false")
        page.click("#hide-names")
        page.wait_for_function("() => new URLSearchParams(location.search).get('h') === '1'", timeout=10000)
        page.wait_for_selector("#sumcard", timeout=10000)
        page.wait_for_selector('#chrome .d-seg a[data-pos="3"]', timeout=10000)
        page.wait_for_load_state("networkidle")
        self.assertEqual(page.get_attribute("#hide-names", "aria-pressed"), "true")
        text = self.hidden_text(page)
        self.assertEqual([n for n in self.SAMPLE_NAMES if n.lower() in text.lower()], [])
        self.assertEqual(page.eval_on_selector_all("#chrome .d-seg a", "bs => bs.map(b => b.textContent)"), ["Character #1 \u00b7 Server #1", "Character #2 \u00b7 Server #2", "Character #3 \u00b7 Server #1"])
        self.open_player_tab(page, "bases", 'button[data-bstab="power"]')  # a tab drawn after the switch is hidden too
        text = self.hidden_text(page)
        self.assertEqual([n for n in self.SAMPLE_NAMES if n.lower() in text.lower()], [])
        self.assertIn("Base #1", page.inner_text("#pbody"))
        self.assertEqual(self.character_name(page), "Test Wanderer")  # only what is shown is hidden: the data the page was given is the character's
        page.click('#chrome .d-seg a[data-pos="2"]')  # the choice goes with the switch
        page.wait_for_function("() => location.search === '?c=2&h=1'", timeout=10000)
        page.wait_for_selector("#sumcard", timeout=10000)
        page.wait_for_selector('#chrome .d-seg a[data-pos="3"]', timeout=10000)
        page.wait_for_load_state("networkidle")
        self.assertEqual([n for n in self.SAMPLE_NAMES if n.lower() in self.hidden_text(page).lower()], [])
        self.assertEqual(page.eval_on_selector_all("#chrome .d-seg a", "bs => bs.map(b => b.getAttribute('aria-current'))"), [None, "true", None])
        page.click("#hide-names")  # and off again: the page without the switch shows the names
        page.wait_for_function("() => location.search === '?c=2'", timeout=10000)
        page.wait_for_selector("#sumcard", timeout=10000)
        self.assertEqual(page.get_attribute("#hide-names", "aria-pressed"), "false")
        self.assertIn("Test Scout", self.hidden_text(page))
        self.assertFalse([e for e in Handler.log if e[0] != "GET"])
        self.assertEqual(page.evaluate("[Object.keys(localStorage), Object.keys(sessionStorage), document.cookie]"), [[], [], ""])  # nothing is kept: the address is the whole of it
        self.assert_clean()

    def test_hide_names_hides_a_name_that_starts_with_a_letter_that_is_two_in_lower_case_in_text_title_and_aria(self):
        """Issue 248: the dotted capital I is two letters in lower case; the name stays hidden at its start, in a title and in an aria-label."""
        data = read_json("sample", "d1.json")
        data["player"]["overview"]["characterName"] = "\u0130stanbul Scout"
        page = self.open(dataset=data, path="/?h=1")
        page.evaluate("() => { const e = document.querySelector('#chrome'); e.setAttribute('title', '\u0130STANBUL SCOUT'); e.setAttribute('aria-label', 'about \u0130stanbul Scout'); e.append(document.createTextNode(' \u0130stanbul Scout')); }")  # put in after the first pass: the observer hides it too
        page.wait_for_function("() => { const e = document.querySelector('#chrome'); return !/stanbul/i.test(e.getAttribute('title') + e.getAttribute('aria-label') + e.textContent); }", timeout=10000)
        text = self.hidden_text(page)
        self.assertNotIn("stanbul", text.lower())
        self.assertIn("Character #1", text)
        self.assert_clean()

    def test_hide_names_from_the_address_hides_the_first_draw_too(self):
        page = self.open(path="/?h=1")
        text = self.hidden_text(page)
        self.assertEqual([n for n in self.SAMPLE_NAMES if n.lower() in text.lower()], [])
        self.assertIn("Character #1", text)
        self.assert_clean()

    def test_a_snapshot_that_is_being_made_is_said_in_a_banner_with_the_classic_words_and_a_newer_one_is_offered_by_a_button(self):
        state = {"sync": {"state": "updating", "snapshotAt": "2026-11-30T14:32:00+00:00", "requestedAt": "2026-12-01T10:00:00+00:00"}}
        page = self.open(routes=[self.profile_route(lambda: self.sample_profile(state["sync"]))], clock=True)
        page.wait_for_selector("#sync .d-alert", timeout=10000)
        text = page.text_content("#sync")
        self.assertRegex(text, r"^Update\s*Updating your data\. You are looking at the snapshot from (\d{1,2} \w{3} )?\d\d:\d\d\. This takes a few minutes\.$")
        self.assertEqual(page.get_attribute("#sync", "role"), "status")
        self.assertEqual(page.locator("#sync-show").count(), 0)
        state["sync"] = {"state": "delayed", "snapshotAt": "2026-11-30T14:32:00+00:00", "requestedAt": "2026-12-01T10:00:00+00:00"}
        page.clock.fast_forward(21000)  # the page asks the profile again after 20 s while an update is being made
        page.wait_for_function("() => /taking longer than expected/.test(document.querySelector('#sync').innerText)", timeout=10000)
        self.assertRegex(page.text_content("#sync"), r"Your update is taking longer than expected\. You are looking at the snapshot from (\d{1,2} \w{3} )?\d\d:\d\d\.$")
        self.assertEqual(page.locator("#sync-show").count(), 0)
        state["sync"] = {"state": "current", "snapshotAt": "2026-12-01T10:05:00+00:00"}
        page.clock.fast_forward(61000)  # a late update is asked for more slowly: after 60 s
        page.wait_for_selector("#sync-show", timeout=10000)
        self.assertIn("Updated. A newer snapshot of your data is ready.", page.text_content("#sync"))
        self.assertEqual(page.text_content("#sync-show"), "Show the new data")
        page.click("#sync-show")  # the page is loaded again, which reads the newer data; the banner is gone
        page.wait_for_selector("#sumcard", timeout=10000)
        page.wait_for_selector("#home-link", timeout=10000)
        page.wait_for_load_state("networkidle")
        self.assertEqual(page.inner_text("#sync"), "")
        self.assertFalse([e for e in Handler.log if e[0] != "GET"])
        self.assert_clean()

    def arrived(self, page, words):
        """The page that loads after a switch, Hide names or the new-data button: the focus is on the work area, the live line says what changed, and the mark in the address is gone."""
        page.wait_for_selector("#sumcard", timeout=10000)
        page.wait_for_function("w => document.getElementById('sr').textContent === w", arg=words, timeout=10000)
        self.assertEqual(page.evaluate("document.activeElement.id"), "main")
        self.assertEqual(page.evaluate("location.hash"), "")

    def test_after_a_character_switch_hide_names_or_the_new_data_button_the_focus_is_on_the_work_area_and_the_change_is_said_at_both_widths(self):
        """Issue 259: these load the page again; the focus no longer starts over at the top with nothing said."""
        for viewport in (None, self.PHONE):
            plain = self.open(viewport=viewport)
            self.assertEqual((plain.evaluate("document.activeElement.localName"), plain.evaluate("document.getElementById('sr').textContent"), plain.evaluate("location.hash")), ("body", "", ""))  # an ordinary load says nothing and moves nothing
            plain.wait_for_selector('#chrome .d-seg a[data-pos="3"]', timeout=10000)
            plain.click('#chrome .d-seg a[data-pos="2"]')
            plain.wait_for_function("() => location.search === '?c=2'", timeout=10000)
            self.arrived(plain, "Showing Test Scout · Example Harko Server")
            plain.wait_for_selector("#hide-names", timeout=10000)
            plain.click("#hide-names")
            plain.wait_for_function("() => location.search === '?c=2&h=1'", timeout=10000)
            self.arrived(plain, "Names hidden")
            plain.click("#hide-names")
            plain.wait_for_function("() => location.search === '?c=2'", timeout=10000)
            self.arrived(plain, "Names shown")
            self.assertEqual(self.problems, [])
        state = {"sync": {"state": "updating", "snapshotAt": "2026-11-30T14:32:00+00:00", "requestedAt": "2026-12-01T10:00:00+00:00"}}
        page = self.open(routes=[self.profile_route(lambda: self.sample_profile(state["sync"]))], clock=True, viewport=self.PHONE)
        page.wait_for_selector("#sync .d-alert", timeout=10000)
        state["sync"] = {"state": "current", "snapshotAt": "2026-12-01T10:05:00+00:00"}
        page.clock.fast_forward(21000)
        page.wait_for_selector("#sync-show", timeout=10000)
        page.click("#sync-show")
        self.arrived(page, "Showing the new data")
        self.assertEqual(self.problems, [])

    def test_the_status_region_of_the_update_banner_is_there_empty_before_the_first_banner_is_put_in_it(self):
        """Issue 259: a live region that is created and filled in one step is probably not announced."""
        page = self.open(routes=[self.profile_route(lambda: self.sample_profile({"state": "updating", "snapshotAt": "2026-11-30T14:32:00+00:00", "requestedAt": "2026-12-01T10:00:00+00:00"}))], clock=True,
                         init="window.__sync = []; new MutationObserver(() => { const s = document.getElementById('sync'); if (s && !window.__sync.length) window.__sync.push(s.textContent); }).observe(document, { childList: true, subtree: true });")
        page.wait_for_selector("#sync .d-alert", timeout=10000)
        self.assertEqual(page.evaluate("window.__sync"), [""])  # empty when first seen, with the role already on it
        self.assertEqual(page.get_attribute("#sync", "role"), "status")
        self.assertIn("Updating your data", page.text_content("#sync"))
        self.assertEqual(self.problems, [])

    def test_a_current_profile_that_is_no_newer_says_nothing_and_the_banner_is_polled_only_while_it_is_up(self):
        page = self.open(routes=[self.profile_route(lambda: self.sample_profile({"state": "current", "snapshotAt": "2026-11-30T14:32:00+00:00"}))], clock=True)
        page.wait_for_selector("#home-link", timeout=10000)
        asked = len([u for u in self.requests if u.endswith("/portal/data/profile.json")])
        page.clock.fast_forward(120000)
        page.wait_for_timeout(300)
        self.assertEqual(page.inner_text("#sync"), "")
        self.assertEqual(len([u for u in self.requests if u.endswith("/portal/data/profile.json")]), asked)  # nothing polls when nothing is being made
        self.assert_clean()

    # ---- issues 255 and 256: a first read that fails, and polls that fail after the page was drawn

    def advance(self, page, ms, step=5000):
        """The page's clock goes forward `ms` in steps of the page's own status poll (5 s), with a moment of real time after each so that the answers of its requests come in."""
        for _ in range(ms // step):
            page.clock.run_for(step)
            page.wait_for_timeout(60)

    def profile_reads(self):
        return len([u for u in self.requests if u.endswith("/portal/data/profile.json")])

    def open_unread(self, status=404, headers=None, viewport=None):
        """The shell on a clock the test drives, when the profile cannot be read (`self.profile_state['status']` changes what the server answers from then on). The page is not expected to draw the summary."""
        self.profile_state = {"status": status, "headers": headers or {}}
        self.context = self.browser.new_context(viewport=viewport or {"width": 1400, "height": 1000})
        self.addCleanup(self.context.close)
        page = self.context.new_page()
        self.problems, self.requests = [], []
        Handler.log.clear()
        page.on("console", lambda m: self.problems.append("%s: %s" % (m.type, m.text)) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        page.on("request", lambda r: self.requests.append(r.url))
        self.net = NetworkGuard(page, self.origin, self.static, ("/", "/index.html"), data=data_routes(3))
        self.addCleanup(self.net.assert_clean, self)

        def answer(route):
            st = self.profile_state
            if st["status"] == 200:
                route.fulfill(status=200, content_type="application/json", body=self.sample_profile({"state": "current", "snapshotAt": "2026-11-30T14:32:00+00:00"}))
            else:
                route.fulfill(status=st["status"], content_type="text/plain", body="Not found", headers=st["headers"])
        page.route("**/portal/data/profile.json", answer)
        page.clock.install()
        page.goto(self.origin + "/", wait_until="networkidle")
        page.wait_for_selector("#portal-empty", timeout=10000)
        return page

    def test_a_first_read_that_fails_says_so_once_in_the_portals_words_with_a_way_home_and_asks_slowly_at_both_widths(self):
        for size in (None, self.PHONE):
            page = self.open_unread(viewport=size)
            main = page.text_content("#main")  # the heading is drawn in capitals by the design module; the words are as written
            self.assertIn("Your data is not here yet", main)
            self.assertIn("There is no data to show for you right now. Your account may not be linked yet, your link may be on hold, or the first snapshot may still be on its way (it can take a few minutes after you link). Go to the home page to check your link, or try again later.", main)
            self.assertEqual(page.locator("#portal-empty").count(), 1)
            self.assertEqual(self.profile_reads(), 1, size)  # every call of the page at the start shares one read
            home = page.locator("#empty-home")
            self.assertEqual(home.get_attribute("href"), "/")
            self.assertTrue(home.is_visible() and page.locator("#empty-retry").is_visible())
            self.assertTrue(page.evaluate("!!(document.getElementById('empty-home').compareDocumentPosition(document.getElementById('empty-retry')) & Node.DOCUMENT_POSITION_FOLLOWING)"), "the link home comes before Try again")  # issue 336
            if size:  # a finger-size target on a phone, and nothing runs out of the window
                for sel in ("#empty-home", "#empty-retry"):
                    box = page.locator(sel).bounding_box()
                    self.assertGreaterEqual(box["height"], 43.5, sel)
                    self.assertLessEqual(box["x"] + box["width"], size["width"] + 1, sel)
            self.advance(page, 60000)  # a minute of the page's own status poll (every 5 s): at most the first read and two more
            self.assertLessEqual(self.profile_reads(), 3, size)
            self.advance(page, 1200000)  # twenty minutes: it gives up after five reads, until the page is loaded again
            self.assertEqual(self.profile_reads(), 5, size)
            # nothing the page says names the editor or claims a contact that was never there
            text = page.evaluate("document.body.innerText")
            for word in ("did not answer", "Lost contact", "editor", "Tabr Tau", "the save", "just linked"):
                self.assertNotIn(word.lower(), text.lower(), (size, word))
            self.assertNotEqual(page.get_attribute("#gamewarn", "class"), "warn")
            self.assertFalse(page.locator("#gamewarn").is_visible())
            self.assertFalse([e for e in Handler.log if e[0] != "GET"])
        self.assertEqual([p for p in self.problems if not p.startswith("error: Failed to load resource")], [])  # the browser's own line about the 404 is the only console text

    def test_a_server_that_fails_with_retry_after_is_not_asked_before_that_time_and_the_message_says_it_could_not_be_read(self):
        page = self.open_unread(status=503, headers={"Retry-After": "120"})
        self.assertIn("Your data could not be read", page.text_content("#main"))
        self.assertEqual(page.locator("#empty-home").get_attribute("href"), "/")
        self.advance(page, 100000)
        self.assertEqual(self.profile_reads(), 1)  # the server said 120 s
        self.advance(page, 30000)
        self.assertEqual(self.profile_reads(), 2)

    def test_a_profile_that_comes_back_after_a_failed_first_read_loads_the_page_without_a_button(self):
        page = self.open_unread()
        self.profile_state["status"] = 200
        try:
            self.advance(page, 60000)  # the next read is due after 15 s; the page loads itself again when it works
        except Exception:  # the clock call of a page that is going away
            pass
        page.wait_for_selector("#sumcard", timeout=10000)
        self.assertEqual(page.locator("#portal-empty").count(), 0)
        self.assertEqual(page.locator("#gamewarn.warn").count(), 0)

    def test_try_again_loads_the_page_again_and_reads_at_once(self):
        page = self.open_unread()
        self.profile_state["status"] = 200
        page.click("#empty-retry")
        page.wait_for_selector("#sumcard", timeout=10000)
        self.assertEqual(self.profile_reads(), 2)

    def test_three_failed_polls_in_a_row_after_the_page_was_drawn_say_signed_out_with_a_link_and_the_polls_back_off_and_stop_at_both_widths(self):
        for size in (None, self.PHONE):
            ctl = {"status": 200}

            def handler(route, _request=None):
                if ctl["status"] == 200:
                    route.fulfill(status=200, content_type="application/json", body=self.sample_profile({"state": "updating", "snapshotAt": "2026-11-30T14:32:00+00:00"}))
                else:
                    route.fulfill(status=ctl["status"], content_type="text/plain", body="Not found")
            page = self.open(viewport=size, routes=[("**/portal/data/profile.json", handler)], clock=True)
            page.wait_for_selector("#sync .d-alert", timeout=10000)
            base = self.profile_reads()
            ctl["status"] = 404
            self.advance(page, 25000)  # poll 1 (20 s)
            self.assertEqual(self.profile_reads(), base + 1)
            self.assertNotIn("signed out", page.inner_text("#sync"))
            self.advance(page, 40000)  # poll 2, 40 s later
            self.assertEqual(self.profile_reads(), base + 2)
            self.assertNotIn("signed out", page.inner_text("#sync"))
            self.advance(page, 80000)  # poll 3, 80 s later: the line is there
            self.assertEqual(self.profile_reads(), base + 3)
            self.assertEqual(page.text_content("#sync-out > span:last-child").strip(), "You were signed out. Sign in again to see new data.")
            self.assertEqual(page.get_attribute("#sync-signin", "href"), "/")
            self.assertEqual(page.get_attribute("#sync", "role"), "status")
            if size:
                self.assertTrue(page.evaluate("document.querySelector('#chrome').scrollWidth <= document.querySelector('#chrome').clientWidth + 1"))
                box = page.locator("#sync-signin").bounding_box()
                self.assertTrue(box and box["x"] >= 0 and box["x"] + box["width"] <= size["width"] + 1)
            self.advance(page, 3600000, 60000)  # an hour: the polls double to five minutes and stop after eight in all
            self.assertEqual(self.profile_reads(), base + 8)
            self.assertIn("You were signed out", page.inner_text("#sync"))
            self.assertEqual(page.locator("#sumcard").count(), 1)  # the data that was shown stays
        self.assertEqual([p for p in self.problems if not p.startswith("error: Failed to load resource")], [])  # the browser's own line about each failed read is the only console text

    def test_a_poll_that_works_again_takes_the_signed_out_line_away_and_a_failure_that_is_not_a_missing_page_says_the_portal_could_not_be_reached(self):
        ctl = {"status": 200}

        def handler(route):
            if ctl["status"] == 200:
                route.fulfill(status=200, content_type="application/json", body=self.sample_profile({"state": "updating", "snapshotAt": "2026-11-30T14:32:00+00:00"}))
            else:
                route.fulfill(status=ctl["status"], content_type="text/plain", body="x")
        page = self.open(routes=[("**/portal/data/profile.json", handler)], clock=True)
        page.wait_for_selector("#sync .d-alert", timeout=10000)
        ctl["status"] = 500
        self.advance(page, 160000)
        self.assertIn("The portal could not be reached to look for new data. It tries again.", page.inner_text("#sync"))
        self.assertNotIn("signed out", page.inner_text("#sync"))
        ctl["status"] = 200
        self.advance(page, 400000)
        self.assertNotIn("could not be reached", page.inner_text("#sync"))
        self.assertIn("Updating your data", page.inner_text("#sync"))

    def test_on_a_phone_the_bar_and_the_header_fit_and_every_control_of_the_bar_is_44_px(self):
        for size in (self.PHONE, {"width": 320, "height": 700}):
            page = self.open(viewport=size, now=self.SNAPSHOT_PLUS_6_DAYS, routes=[self.profile_route(lambda: self.sample_profile({"state": "updating", "snapshotAt": "2026-11-30T14:32:00+00:00"}))])
            page.wait_for_selector('#chrome .d-seg a[data-pos="3"]', timeout=10000)
            page.wait_for_selector("#sync .d-alert", timeout=10000)
            small = page.evaluate("""() => [...document.querySelectorAll('#chrome button, #chrome a')].filter(e => e.getBoundingClientRect().height < 43.5)
                .map(e => (e.id || e.textContent.trim().slice(0, 20)) + ' ' + Math.round(e.getBoundingClientRect().width) + 'x' + Math.round(e.getBoundingClientRect().height))""")
            self.assertEqual(small, [], size)
            self.assertLessEqual(page.evaluate("document.querySelector('#chrome').getBoundingClientRect().height - document.querySelector('#sync').getBoundingClientRect().height"), 200, size)  # three characters: at most one row each (their labels wrap, issue 259) and the actions row
            self.assertTrue(page.evaluate("document.querySelector('#chrome').scrollWidth <= document.querySelector('#chrome').clientWidth + 1"), size)  # the bar holds its own width: nothing runs out of it
            rows = page.evaluate("""() => { const kids = [...document.querySelectorAll('header.d-bar > *')].filter(e => e.getBoundingClientRect().height > 0)
                .map(e => e.getBoundingClientRect()).sort((a, b) => a.top - b.top); const rows = [];
                for (const r of kids) { if (!rows.length || r.top >= rows[rows.length - 1] - 2) rows.push(r.bottom); else rows[rows.length - 1] = Math.max(rows[rows.length - 1], r.bottom); } return rows.length; }""")
            if size == self.PHONE:
                self.assertLessEqual(rows, 2, size)  # with the snapshot's time in it, the header is still two rows at most (at 390 px, the phone the issue names)
            for sel in ("#chrome", "#chrome .d-seg", "#home-link", "#hide-names"):
                inside = page.evaluate("s => { const r = document.querySelector(s).getBoundingClientRect(); return r.left >= 0 && r.right <= document.documentElement.clientWidth + 1; }", sel)
                self.assertTrue(inside, "%s %s" % (size, sel))
        self.assert_clean()

    def test_above_720_px_the_bar_is_one_short_row_under_the_header(self):
        page = self.open()
        page.wait_for_selector('#chrome .d-seg a[data-pos="3"]', timeout=10000)
        box = page.evaluate("""() => { const r = s => document.querySelector(s).getBoundingClientRect(); return { bar: r('#chrome').height, header: r('header.d-bar').bottom, top: r('#chrome').top,
            hit: getComputedStyle(document.querySelector('#hide-names')).minHeight }; }""")
        self.assertLessEqual(box["bar"], 70)
        self.assertAlmostEqual(box["top"], box["header"], delta=2)
        self.assertEqual(box["hit"], "32px")  # the editor's own small button, as it was


if __name__ == "__main__":
    unittest.main()
