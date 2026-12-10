"""The Appearance tab in headless Chromium, against the REAL hosted server (tools/hosted_pilot.py), signed in, at a desktop and a phone width.

The pictures are real (small, made here with Pillow, nothing of anyone's character), written into a capture folder the server is started with. What is
checked is what a reader sees: the tab draws, the pictures load and fit the screen, nothing scrolls sideways, the hood buttons switch the pictures and
can be reached with the keyboard, every picture has a name for a screen reader, the page asks only its own server, and an empty folder gives the
clean empty state.

Skipped when playwright, its browser or Pillow is missing, unless REQUIRE_PAGE_TESTS is set: then it fails. CHROMIUM_NO_SANDBOX=1 starts the browser without its own sandbox.
"""
import hashlib, io, json, os, shutil, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import appearance  # noqa: E402
import test_appearance as ta  # noqa: E402  (its dates and rows only)
from test_hosted_pilot import Browser, Env, STEAM_A  # noqa: E402
from test_hosted_appearance import put_inventory, stem_of  # noqa: E402


def webp(size, colour):
    from PIL import Image, ImageDraw
    image = Image.new("RGB", size, colour)
    ImageDraw.Draw(image).rectangle((size[0] // 4, size[1] // 8, size[0] * 3 // 4, size[1] * 7 // 8), fill=(200, 160, 90))
    out = io.BytesIO()
    image.save(out, "WEBP")
    return out.getvalue()


def picture(n, view, variant, size, colour, approved=True):
    body = webp(size, colour)
    e = ta.entry(n, view, variant, approved=approved)
    e.update(width=size[0], height=size[1], bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
    return e, body


class AppearancePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import PIL  # noqa: F401
            from playwright.sync_api import sync_playwright
            playwright = sync_playwright().start()
            cls.addClassCleanup(playwright.stop)
            args = ["--no-sandbox"] if os.environ.get("CHROMIUM_NO_SANDBOX") else []
            cls.browser = playwright.chromium.launch(timeout=60000, args=args)
        except Exception as e:  # not installed, or no browser for it
            if os.environ.get("REQUIRE_PAGE_TESTS"):
                raise
            raise unittest.SkipTest("no headless browser or Pillow: %s" % str(e).strip().split("\n")[0])
        cls.addClassCleanup(cls.browser.close)

    def start(self, pictures=True):
        self.caps = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.caps, True)
        self.env = Env(self, app_kw={"captures": self.caps})
        put_inventory(self.env, "Aaa")
        if pictures:
            made = [picture(1, "avatar", "hooded", (320, 320), (30, 40, 60)), picture(2, "avatar", "unhooded", (320, 320), (60, 40, 30)),
                    picture(3, "card", "hooded", (300, 900), (30, 40, 60)), picture(4, "card", "unhooded", (300, 900), (60, 40, 30))]
            folder = os.path.join(self.caps, stem_of(self.env, "Aaa"))
            os.makedirs(folder)
            for e, body in made:
                with open(os.path.join(folder, "i%d.webp" % e["n"]), "wb") as f:
                    f.write(body)
            with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump({"schema": 1, "images": [e for e, _ in made], "preferences": {"variant": "hooded"}}, f)
        self.origin = "http://127.0.0.1:%d" % self.env.port
        jar = Browser(self.env)
        self.env.sign_in(jar, STEAM_A)
        self.assertTrue(jar.sid())
        self.cookie = {"name": self.env.app.cookie_session, "value": jar.sid(), "url": self.origin, "httpOnly": True}

    def open(self, width, height):
        context = self.browser.new_context(viewport={"width": width, "height": height})
        self.addCleanup(context.close)
        context.add_cookies([self.cookie])
        page = context.new_page()
        self.problems, self.requests = [], []
        page.on("console", lambda m: self.problems.append("%s: %s" % (m.type, m.text)) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        page.on("request", lambda r: self.requests.append(r.url))
        page.goto(self.origin + "/portal/")
        page.wait_for_selector("#viewer:not([hidden])")
        page.click("#tab-appearance")
        page.wait_for_selector("#panel-appearance:not([hidden])")
        return page

    def until(self, page, expression, seconds=10):
        """Poll an expression in the page (the page's policy forbids the string evaluation page.wait_for_function does)."""
        for _ in range(int(seconds * 10)):
            if page.evaluate(expression):
                return
            page.wait_for_timeout(100)
        self.fail("the page never reached: %s" % expression)

    def loaded(self, page, count):
        """Every picture is in the page and has its pixels (they are lazy, so each is scrolled to first)."""
        try:
            self.until(page, "document.querySelectorAll('#panel-appearance img').length === %d" % count)
            page.evaluate("document.querySelectorAll('#panel-appearance img').forEach(i => i.scrollIntoView())")
            self.until(page, "[...document.querySelectorAll('#panel-appearance img')].every(i => i.complete && i.naturalWidth > 0)")
        except AssertionError:
            seen = page.evaluate("[...document.querySelectorAll('#panel-appearance img')].map(i => [i.getAttribute('src'), i.currentSrc, i.complete, i.naturalWidth])")
            self.fail("pictures did not load: %s; requests %s; problems %s; text %r" % (seen, [u for u in self.requests if "appearance" in u], self.problems, page.inner_text("#panel-appearance")[:300]))

    def check_fit(self, page, width):
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)  # nothing scrolls sideways
        for box in page.eval_on_selector_all("#panel-appearance img", "els => els.map(e => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.width, r.height]; })"):
            self.assertGreaterEqual(box[0], 0)
            self.assertLessEqual(box[1], width + 0.5)
            self.assertGreater(box[2], 40)
            self.assertGreater(box[3], 40)

    def test_both_views_draw_fit_and_switch_on_a_desktop_and_a_phone(self):
        self.start()
        for width, height in ((1280, 900), (390, 844)):
            page = self.open(width, height)
            self.loaded(page, 2)
            self.check_fit(page, width)
            first = page.eval_on_selector_all("#panel-appearance img", "els => els.map(e => e.getAttribute('src'))")
            self.assertEqual(first, ["data/d1/appearance/i1.webp", "data/d1/appearance/i3.webp"])  # the manifest's hooded default: the avatar and the card
            for alt in page.eval_on_selector_all("#panel-appearance img", "els => els.map(e => e.alt)"):
                self.assertGreater(len(alt.strip()), 8)
            self.assertEqual(page.get_attribute("#panel-appearance [aria-label=Hood] button:first-of-type", "aria-pressed"), "true")
            page.click("#panel-appearance [aria-label=Hood] button:nth-of-type(2)")
            self.until(page, "document.querySelector('#panel-appearance img').getAttribute('src') === 'data/d1/appearance/i2.webp'")
            self.loaded(page, 2)
            self.check_fit(page, width)
            self.assertEqual(page.eval_on_selector_all("#panel-appearance img", "els => els.map(e => e.getAttribute('src'))"), ["data/d1/appearance/i2.webp", "data/d1/appearance/i4.webp"])
            self.assertIn("worn", page.inner_text("#panel-appearance").lower())
            self.assertIn("not reported", page.inner_text("#panel-appearance").lower())
            self.assertEqual(self.problems, [])
            mine = [u for u in self.requests if "/portal/data/" in u]
            self.assertTrue(all(u.startswith((self.origin + "/portal/data/d1/appearance", self.origin + "/portal/data/d1.json", self.origin + "/portal/data/profile.json")) for u in mine), mine)  # the page asks only its own server, for its own character
            page.context.close()

    def test_the_hood_buttons_are_reached_with_the_keyboard_and_show_a_focus_ring(self):
        self.start()
        page = self.open(1280, 900)
        self.loaded(page, 2)
        page.focus("#panel-appearance [aria-label=Hood] button:first-of-type")
        page.keyboard.press("Tab")
        self.assertEqual(page.evaluate("document.activeElement.textContent"), page.inner_text("#panel-appearance [aria-label=Hood] button:nth-of-type(2)"))
        page.keyboard.press("Enter")
        self.until(page, "document.querySelector('#panel-appearance img').getAttribute('src') === 'data/d1/appearance/i2.webp'")
        self.assertEqual(page.evaluate("document.activeElement.textContent"), "Unhooded")  # the pressed button keeps the focus after the pictures change
        ring = page.evaluate("(() => { const s = getComputedStyle(document.activeElement); return [s.outlineStyle, parseFloat(s.outlineWidth)]; })()")
        self.assertNotEqual(ring[0], "none")
        self.assertGreater(ring[1], 0)

    def test_a_picture_the_server_cannot_give_is_a_sentence_in_its_tile_and_the_rest_still_draws(self):
        self.start()
        os.remove(os.path.join(self.caps, stem_of(self.env, "Aaa"), "i1.webp"))  # the manifest lists it, the file is gone: the server answers "not found"
        for width, height in ((1280, 900), (390, 844)):
            page = self.open(width, height)
            self.until(page, "document.querySelectorAll('#panel-appearance img, #panel-appearance .ap-img-failed').length === 2")
            page.evaluate("document.querySelectorAll('#panel-appearance img').forEach(i => i.scrollIntoView())")
            self.until(page, "document.querySelectorAll('#panel-appearance .ap-img-failed').length === 1")
            self.assertEqual(page.inner_text("#panel-appearance .ap-img-failed"), "This picture could not be loaded.")
            self.assertEqual(page.eval_on_selector_all("#panel-appearance img", "els => els.map(e => e.getAttribute('src'))"), ["data/d1/appearance/i3.webp"])  # the full-body card is still there
            self.assertIn("worn", page.inner_text("#panel-appearance").lower())  # and so is the gear
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
            self.assertEqual([p for p in self.problems if "Failed to load resource" not in p], [])  # the browser's own line about the missing file is the only message
            page.context.close()

    def test_a_character_with_no_pictures_gets_the_empty_state_and_the_gear(self):
        self.start(pictures=False)
        for width, height in ((1280, 900), (390, 844)):
            page = self.open(width, height)
            page.wait_for_selector("#panel-appearance .ap-empty")
            text = page.inner_text("#panel-appearance")
            self.assertIn("No picture of this character yet", text)
            self.assertIn("worn", text.lower())  # (the small headings are upper-cased by the style)
            self.assertEqual(page.locator("#panel-appearance img").count(), 0)
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
            self.assertEqual(self.problems, [])
            page.context.close()


if __name__ == "__main__":
    unittest.main()
