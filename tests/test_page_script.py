"""The page's own script, run in headless Chromium on a page built from invented data.

Skipped when playwright or its browser is missing, unless REQUIRE_PAGE_TESTS is set: then it fails.
"""
import contextlib, datetime, io, json, os, pathlib, sys, threading, unittest
from urllib.parse import urlsplit
from urllib.request import url2pathname
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_page, serve_page  # noqa: E402
from test_build_page import Folders, data_of, portal_feed, temp_dir  # noqa: E402


def markup(tag):
    """A name that would run script, or at least add an element, if it were ever read as HTML."""
    return '<img src=x onerror="window.__ran=1"><b>%s</b>' % tag


OIL, GROUP, BOX = markup("item"), markup("group"), markup("box")
BASE, SIETCH, LABEL = markup("base"), markup("sietch"), markup("server")
CATALOG = {"columns": ["id", "name", "group", "volume", "maxStack", "sold"], "items": [
    ["Oil", OIL, GROUP, 0.5, 500, False],
    ["Blade", "Ambition", "Weapons and tools", 2, 1, True],
    ["Ore", "Example Ore", "Resources", 1, 500, False],
]}
PHONE, DESKTOP = {"width": 390, "height": 844}, {"width": 1440, "height": 900}
NOW = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
OLD = "2026-01-15T12:00:00Z"
ITEM_ROWS = """() => [...document.querySelectorAll('#view tr.item')].map(tr => [
    tr.querySelector('.rowtoggle > span:not(.pic)').firstChild.textContent, [...tr.cells].slice(1).map(td => td.textContent)])"""
CARDS = """() => Object.fromEntries([...document.querySelectorAll('.card')].map(c =>
    [c.querySelector('span').textContent, c.querySelector('strong').textContent]))"""
TEXTS = "els => els.map(e => e.textContent)"


def feed(rows, bases, boxes, observed=NOW):
    """rows: (box id, item id, grade, quantity); bases: (id, name, Sietch); boxes: id -> (name, base id)."""
    return portal_feed(
        rows, bases=[{"id": i, "name": n, "sietch": s, "ownership": "Owned", "partitionId": 1} for i, n, s in bases],
        containers=[{"id": i, "name": n, "map": "M", "baseId": b} for i, (n, b) in boxes.items()], observed=observed)


def number(text):
    return 0 if text == "–" else int(text.replace(",", ""))


class Browser(unittest.TestCase):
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

    def build(self, servers, catalog=CATALOG):
        """servers: (folder, label, feed). Returns the page's address and its data."""
        folders = Folders(self)
        for name, label, server_feed in servers:
            folders.add(name, config={"source": "file", "label": label}, feed=server_feed)
        work = temp_dir(self)
        items, out = os.path.join(work, "items.json"), os.path.join(work, "page.html")
        with open(items, "w", encoding="utf-8") as f:
            json.dump(catalog, f)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            build_page.build_all(folders.root, items, out)
        with open(out, encoding="utf-8") as f:
            data = data_of(f.read())
        return pathlib.Path(out).as_uri(), data

    def open(self, address, size=DESKTOP):
        """A page that fails the test if it logs an error or asks for anything but itself."""
        context = self.browser.new_context(viewport=size, locale="en-US", timezone_id="UTC")
        self.addCleanup(context.close)
        page = context.new_page()
        page.set_default_timeout(15000)
        errors, requests = [], []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        context.on("request", lambda r: requests.append(r.url))
        page.goto(address)

        def quiet():
            page.wait_for_timeout(100)  # let anything late happen
            self.assertEqual(errors, [])
            self.assertEqual(requests, [address])
        self.addCleanup(quiet)
        return page

    def view(self, page, number_or_hold):
        page.locator("nav button").nth(0 if number_or_hold == "hold" else number_or_hold + 1).click()


class Script(Browser):
    def setUp(self):
        first = feed([(1, "Oil", 0, 40), (2, "Oil", 0, 2), (1, "Blade", 1, 4), (2, "Blade", 5, 2),
                      (3, "Blade", 5, 4), (3, "Blade", 3, 1), (1, "Blade", 1, 3), (1, "Oil", 0, 5)],
                     [(7, BASE, SIETCH), (8, "Example Base B", SIETCH)],
                     {1: (BOX, 7), 2: ("Chest", 7), 3: ("Chest", 8)})
        second = feed([(11, "Oil", 0, 1000), (11, "Ore", 0, 2500), (12, "Blade", 2, 9)],
                      [(5, "Example Base C", "Sietch Sample")], {11: ("Vault", 5), 12: ("Locker", 5)}, observed=OLD)
        self.address, self.data = self.build([("a", LABEL, first), ("b", "Example Two", second)])

    def totals(self, key, server=None):
        found = defaultdict(int)
        for row in self.data["rows"]:
            if server is None or row[0] == server:
                found[key(row)] += row[6]
        return dict(found)

    def label(self, row):
        return self.data["items"][row[4]]["label"]

    def assert_text_only(self, page):
        self.assertEqual(page.locator("b").count(), 0)
        # the only pictures are the game's own icons, built in as data and decorative (the name is beside each one)
        self.assertEqual(page.locator("img:not(.pic), img.pic:not([src^='data:image/webp;base64,']), img.pic:not([alt=''])").count(), 0)
        self.assertIsNone(page.evaluate("window.__ran"))

    def test_names_stay_text_in_every_view(self):
        for size in (DESKTOP, PHONE):
            page = self.open(self.address, size)
            for expected in (LABEL, OIL):
                self.assertIn(expected, page.inner_text("body"))
            self.assertIn(LABEL, page.text_content("#counted"))
            if size is DESKTOP:
                self.assertIn(GROUP, page.text_content("#view"))
            page.locator("[data-item]", has_text="item").click()
            detail = page.text_content("tr.detail")
            for expected in (BOX, BASE, SIETCH):
                self.assertIn(expected, detail)
            self.assert_text_only(page)
            self.view(page, 0)
            self.assertEqual(page.text_content("#title"), LABEL)
            self.assertIn(GROUP, page.locator("#group option").all_text_contents())
            page.get_by_role("button", name="By base").click()
            for summary in page.locator("summary").all():
                summary.click()
            shown = page.text_content("#view")
            for expected in (BOX, BASE, SIETCH, OIL):
                self.assertIn(expected, shown)
            page.fill("#search", "box")
            self.assertIn(BOX, page.text_content("#view"))
            self.assert_text_only(page)

    def test_the_hold_totals_equal_the_data(self):
        page = self.open(self.address)
        everything = self.totals(self.label)
        shown = {name: cells for name, cells in page.evaluate(ITEM_ROWS)}
        self.assertEqual({name: number(cells[-1]) for name, cells in shown.items()}, everything)
        for server in (0, 1):
            mine = self.totals(self.label, server)
            self.assertEqual({name: number(cells[1 + server]) for name, cells in shown.items()},
                             {name: mine.get(name, 0) for name in everything})
        cards = page.evaluate(CARDS)
        self.assertEqual(number(cards["Total quantity"]), sum(r[6] for r in self.data["rows"]))
        self.assertEqual(number(cards["Total quantity"]), 3570)
        self.assertEqual(number(cards["Different items"]), 3)
        self.assertEqual(number(cards["Boxes with cargo"]), 5)

    def test_a_server_view_shows_only_that_server(self):
        page = self.open(self.address)
        for server, bases in ((0, 2), (1, 1)):
            self.view(page, server)
            mine = self.totals(self.label, server)
            self.assertEqual({name: number(cells[-1]) for name, cells in page.evaluate(ITEM_ROWS)}, mine)
            cards = page.evaluate(CARDS)
            self.assertEqual(number(cards["Total quantity"]), sum(mine.values()))
            self.assertEqual(number(cards["Bases"]), bases)
            for button in page.locator("[data-item]").all():
                button.click()
            opened = page.text_content("#view")
            self.assertEqual("Vault" in opened, server == 1)
            self.assertEqual("Chest" in opened, server == 0)
            page.get_by_role("button", name="By base").click()
            by_base = self.totals(lambda r: r[2], server)
            summaries = page.locator("summary").evaluate_all(
                "els => els.map(e => [e.querySelector('strong').textContent, e.lastChild.textContent])")
            self.assertEqual({base: number(text.rsplit(" ", 1)[1]) for base, text in summaries}, by_base)
            self.assertEqual(page.text_content("#counted"), "")
            self.assertFalse(page.is_visible("#counted"))

    def test_grades_are_highest_first_with_their_own_sums(self):
        pills = ["6 at grade 5", "1 at grade 3", "9 at grade 2", "7 at grade 1"]
        headings = ["Grade %d · quantity %d" % pair for pair in ((5, 6), (3, 1), (2, 9), (1, 7))]
        for size, heading in ((DESKTOP, "tr.grade-head th"), (PHONE, "tr.detail .box-name")):
            page = self.open(self.address, size)
            row = page.locator("tr.item", has_text="Ambition")
            self.assertEqual(row.locator(".chip").all_text_contents(), pills)
            row.locator("[data-item]").click()
            self.assertEqual(page.locator(heading).all_text_contents(), headings)
            if size is PHONE:
                grade_5 = page.locator("tr.detail ul").first.locator("li strong").evaluate_all(TEXTS)
                self.assertEqual(grade_5, ["Qty 4", "Qty 2"])
        page = self.open(self.address)
        self.view(page, 0)
        self.assertEqual(page.locator("tr.item", has_text="Ambition").locator(".chip").all_text_contents(),
                         ["6 at grade 5", "1 at grade 3", "7 at grade 1"])

    def test_the_hold_says_when_each_server_was_counted(self):
        today = datetime.datetime.fromisoformat(NOW)
        today = "%s %d, %d" % (today.strftime("%b"), today.day, today.year)
        for size in (DESKTOP, PHONE):
            page = self.open(self.address, size)
            self.assertTrue(page.is_visible("#counted"))
            counted = page.text_content("#counted")
            self.assertIn("Jan\u00a015,\u00a02026", counted)  # a date does not break over two lines
            self.assertEqual(counted.replace("\u00a0", " "),
                             "Last counted: %s (%s) · Example Two (Jan 15, 2026)" % (LABEL, today))
            self.assertIn("Example Two: Out of date. Showing the count from Jan 15", page.text_content("#notices"))
            self.assertEqual(page.locator("nav .badge").all_text_contents(), ["Out of date"])

    def test_a_count_without_a_date_and_a_server_without_a_count(self):
        address, _ = self.build([("a", "No date", feed([(1, "Oil", 0, 1)], [], {1: ("C", 1)}, observed=None)),
                                 ("b", "Nothing yet", None)])
        page = self.open(address)
        self.assertEqual(page.text_content("#counted").replace("\u00a0", " "),
                         "Last counted: No date (date unknown) · Nothing yet (never)")
        self.view(page, 0)
        self.assertEqual(page.text_content("#subtitle"), "Last counted date unknown")


LONG_LABELS = ["The Northern Reach Community Server For Friends", "AVeryLongServerNameWithoutAnySpacesAtAll0001",
               "Example Sietch Collective (EU, weekly reset)", "Another Rather Long Server Label Number Four",
               "Fifth Server With A Similarly Lengthy Name"]


class Layout(Browser):
    def five(self, labels):
        catalog = {"columns": CATALOG["columns"], "items": [
            ["A", "Advanced Particulate Filtration Assembly", "Crafting components", 1, 500, False],
            ["B", "Ambition", "Weapons and tools", 2, 1, True]]}
        rows = [(1, "A", 0, 12345678), (1, "B", 1, 12345), (1, "B", 5, 2)]
        servers = [(str(n), label, feed(rows, [(1, "A fairly long base name for a test", "Sietch Example")],
                                        {1: ("A box with quite a long name too", 1)}, observed=OLD))
                   for n, label in enumerate(labels)]
        return self.build(servers, catalog)[0]

    def total_is_in_view(self, page, when):
        """The Total heading and every total are on screen without scrolling sideways."""
        edges = page.evaluate("""() => {
            const view = document.getElementById('view'), box = view.getBoundingClientRect();
            const cells = [view.querySelector('thead th:last-child'), ...view.querySelectorAll('tr.item td.total')]
                .map(c => c.getBoundingClientRect());
            return [box.left, Math.min(...cells.map(c => c.left)), Math.max(...cells.map(c => c.right)),
                    Math.min(box.right, document.documentElement.clientWidth),
                    document.documentElement.scrollWidth - document.documentElement.clientWidth]; }""")
        start, left, right, end, page_hidden = edges
        self.assertGreaterEqual(left, start - 0.5, (when, edges))
        self.assertLessEqual(right, end + 0.5, (when, edges))
        self.assertLessEqual(page_hidden, 0, (when, edges))

    def test_total_stays_in_view_with_five_long_server_names(self):
        address = self.five(LONG_LABELS)
        for width in (1024, 1280, 1440):
            page = self.open(address, {"width": width, "height": 800})
            self.total_is_in_view(page, width)
            # the long headings wrapped to make room
            self.assertIn("tight", page.get_attribute("#view", "class").split())
            headings = page.eval_on_selector_all("#view thead th.num", "els => els.map(e => e.offsetWidth)")
            self.assertEqual(len(headings), 6)
            self.assertLess(max(headings), 200, (width, headings))
            page.locator("[data-item]").first.click()
            self.total_is_in_view(page, "%d, opened" % width)
        page.set_viewport_size({"width": 1024, "height": 800})
        page.wait_for_timeout(100)
        self.total_is_in_view(page, "after resizing")

    def test_total_stays_pinned_when_a_table_has_to_scroll(self):
        page = self.open(self.five(["Server number %d" % n for n in range(12)]), {"width": 1024, "height": 800})
        self.assertIn("wide", page.get_attribute("#view", "class").split())
        self.total_is_in_view(page, "scrolled to the start")
        page.eval_on_selector("#view", "view => { view.scrollLeft = view.scrollWidth; }")
        self.total_is_in_view(page, "scrolled to the end")

    def test_headings_that_fit_do_not_wrap(self):
        page = self.open(self.five(["Home", "Outpost"]))
        self.assertEqual(page.get_attribute("#view", "class"), "panel")
        self.assertEqual(page.eval_on_selector("th.num", "e => getComputedStyle(e).whiteSpace"), "nowrap")

    def test_the_flag_under_a_heading_is_readable_in_every_theme(self):
        page = self.open(self.five(["Home", "Outpost"]))
        measured = page.evaluate("""() => THEMES.map(t => {
            applyTheme(t.id);
            const flag = document.querySelector('th .flag'), probe = document.createElement('i');
            probe.style.color = 'var(--warning)';
            document.body.append(probe);
            const found = [t.id, getComputedStyle(flag).color,
                           getComputedStyle(flag.closest('th')).backgroundColor, getComputedStyle(probe).color];
            probe.remove();
            return found; })""")
        self.assertGreaterEqual(len(measured), 66)
        for theme, text, behind, warning in measured:
            self.assertGreaterEqual(contrast(text, behind), 4.5, (theme, text, behind))
            if contrast(warning, behind) >= 4.5:  # a theme that was readable keeps its color
                self.assertEqual(text, warning, theme)


class Served(Browser):
    """The page as tools/serve_page.py sends it: with its security headers, from a web address."""

    def test_works_under_the_servers_policy(self):
        address, _ = self.build([("a", "Home", feed([(1, "Oil", 0, 40), (1, "Blade", 3, 2)], [(7, "Example Base", "Sietch Sample")],
                                                    {1: ("Chest", 7)}))])
        server = serve_page.make_server(url2pathname(urlsplit(address).path), port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        page = self.open("http://localhost:%d/" % server.server_port)
        self.assertGreater(page.locator("#view tr.item").count(), 0)
        page.locator("[data-item]").first.click()  # the script runs under the header policy
        self.assertGreater(page.locator("tr.detail").count(), 0)


def channels(css):
    """Red, green and blue from 0 to 1, from "rgb(1, 2, 3)" or "color(srgb 0.1 0.2 0.3)"."""
    scale = 1 if css.startswith("color(srgb ") else 255
    values = css[css.index("(") + 1:css.rindex(")")].replace("srgb", " ").replace(",", " ").split()
    if len(values) > 3 and float(values[-1]) < 1:
        raise AssertionError("not an opaque color: " + css)
    return [float(v) / scale for v in values[:3]]


def contrast(one, other):
    def light(css):
        parts = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels(css)]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    high, low = sorted((light(one), light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


if __name__ == "__main__":
    unittest.main()
