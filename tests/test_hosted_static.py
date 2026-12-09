"""The vendored page's static layer (tools/hosted_static.py) behind the real hosted server (tools/hosted_pilot.py), over real sockets.

Part one is the manifest and the headers, with a small tree made for the test (so every class is covered whatever the editor ships) and with the
real portal/vendor tree. Part two (class Load) is the load test of the connection model; its PASS LINE is stated there and in
docs/HOSTED-PORTAL-THREAT-MODEL.md section 11a. Steam's answer is a stub; nothing here reaches the internet.
"""
import collections, concurrent.futures, hashlib, http.client, json, os, re, shutil, sys, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import hosted_pilot, hosted_static  # noqa: E402
from test_build_hosted import markers  # noqa: E402
from test_hosted_pilot import Browser, Env, STEAM_A, STEAM_B, in_flight, stall, wait_until  # noqa: E402

REAL = os.path.join(ROOT, "portal", "vendor")
# The policy of the issue, word for word; the server adds frame-ancestors 'none' (a further restriction).
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; "
       "base-uri 'none'; form-action 'none'")
REVALIDATE, IMMUTABLE = "private, no-cache", "private, max-age=31536000, immutable"


def digest(body):
    return hashlib.sha256(body).hexdigest()


def write_tree(folder, files, rows=None):
    """A vendor folder: the files, and a manifest for them (rows: a replacement list of manifest rows, to plant faults)."""
    for path, body in files.items():
        full = os.path.join(folder, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(body)
    if rows is None:
        rows = [{"path": p, "size": len(b), "sha256": digest(b)} for p, b in sorted(files.items())]
    with open(os.path.join(folder, "MANIFEST.json"), "w", encoding="utf-8") as f:
        json.dump({"schema": 1, "files": rows}, f)


PIC = b"\x89PNG\r\n\x1a\n" + b"a picture"
OTHER = b"\x89PNG\r\n\x1a\n" + b"another picture"
SYNTHETIC = {
    "tau/app.js": b"window.boot = 1;\n",
    "tau/app.css": b"body { margin: 0 }\n",
    "tau/page.html": b"<!doctype html><title>t</title>\n",
    "tau/index.html": b"<!doctype html><title>the editor's own page</title>\n",
    "tau/locked.html": b"<!doctype html><title>locked</title>\n",
    "tau/item-pictures/map.json": b'{"ids":{}}',
    "tau/item-pictures/%s.png" % digest(PIC)[:12]: PIC,
    "tau/item-pictures/aaaaaaaaaaaa.png": OTHER,  # looks like a hash name, is not its own hash: an ordinary name
    "tau/houses/alexin.webp": b"RIFF....WEBP",
    "tau/favicon.svg": b"<svg xmlns='http://www.w3.org/2000/svg'/>",
    "tau/notes.txt": b"a type that is not served",
    "design/assets/tokens.css": b":root { --a: 1 }\n",
    "design/assets/fonts/Face.ttf": b"\x00\x01\x00\x00face",
    "design/assets/fonts/SHA256SUMS": b"sums",
    "design/CHANGELOG.md": b"# notes",
    "design/LICENSE": b"licence",
    "notices/tau-LICENSE": b"licence",
}
HASHED = "/item-pictures/%s.png" % digest(PIC)[:12]


def switch(env, text):
    """Write the switch file the way an operator would, and make sure the server sees that it changed."""
    path = env.app.switch_path
    if text is None:
        if os.path.exists(path):
            os.remove(path)
        return
    with open(path, "wb") as f:
        f.write(text if isinstance(text, bytes) else text.encode())
    env._switch_bump = getattr(env, "_switch_bump", 0) + 1
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000 * env._switch_bump))


class Site:
    """An Env serving a vendor tree made for the test, signed in as player A, with the switch on."""

    def __init__(self, test, vendor=None, on=True, **kw):
        self.test = test
        if vendor is None:
            vendor = tempfile.mkdtemp()
            test.addCleanup(shutil.rmtree, vendor, True)
            write_tree(vendor, SYNTHETIC)
        self.vendor = vendor
        if kw.get("limits") is None:  # these walks make many requests as a visitor from one address: the visitors' per-address limit has its own tests
            kw["limits"] = dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0), post=(1000, 100.0),
                                login_all=(1000, 100.0), callback_all=(1000, 100.0), anon=(10**6, 1e3))
        self.env = Env(test, app_kw=dict(vendor_dir=vendor, **kw.pop("app_kw", {})), **kw)
        self.a = Browser(self.env)
        self.env.sign_in(self.a, STEAM_A)
        if on:
            switch(self.env, "on\n")


class Table(unittest.TestCase):
    def test_the_real_manifest_gives_one_address_per_served_file_and_each_matches_its_hash(self):
        table = hosted_static.Table.load(REAL)
        with open(os.path.join(REAL, "MANIFEST.json"), encoding="utf-8") as f:
            rows = json.load(f)["files"]
        expected = {}
        for row in rows:
            tree, _, rest = row["path"].partition("/")
            ext = os.path.splitext(rest)[1].lower()
            if row["path"] in hosted_static.NOT_SERVED or ext not in hosted_static.TYPES or (ext == ".txt" and row["path"] not in hosted_static.SERVED_TEXT):
                continue
            if tree == "tau":
                expected["/" + rest] = row
            elif tree == "notices":
                expected["/notices/" + rest] = row
            elif tree == "design" and rest.startswith("assets/"):
                expected["/design/" + rest[len("assets/"):]] = row
        self.assertEqual(sorted(table.entries), sorted(expected))
        self.assertGreater(len(expected), 2000)
        for url, row in expected.items():
            entry = table.get(url)
            self.assertEqual((entry.sha256, len(entry.body)), (row["sha256"], row["size"]), url)

    def test_the_known_addresses_are_there_and_the_ones_that_must_not_be_are_not(self):
        table = hosted_static.Table.load(REAL)
        for url in ("/app.js", "/app.css", "/lcc/lcc.js", "/favicon.svg", "/design/tokens-fremen.css", "/design/components.css",
                    "/design/fonts/DuneRise.ttf", "/design/icons.svg", "/item-pictures/map.json", "/row-pictures/map.json",
                    "/skill-pictures/map.json", "/maps/arrakeen.png", "/maps/harko-village.png", "/notices/tau-HOSTED-NOTICES.txt"):
            self.assertIsNotNone(table.get(url), url)
        for url in ("/index.html", "/locked.html", "/", "/maps/hagga-basin.png", "/maps/deep-desert.png", "/maps/sink-basin.png",
                    "/maps/icons/Base.webp", "/design/CHANGELOG.md", "/design/LICENSE", "/design/NOTICE", "/design/VERSION",
                    "/design/PROVENANCE.md", "/design/fonts/DuneRise-OFL.txt", "/design/fonts/SHA256SUMS", "/design/assets/tokens.css",
                    "/notices/tau-LICENSE", "/notices/tau-art-notice.md", "/MANIFEST.json",
                    "/tau/app.js", "/design/assets/tokens-fremen.css"):
            self.assertIsNone(table.get(url), url)

    def test_no_address_shadows_a_route_of_the_portal(self):
        table = hosted_static.Table.load(REAL)
        for url in table.entries:
            self.assertFalse(hosted_static.reserved(url), url)
            self.assertFalse(url.startswith(("/portal", "/classic", "/api", "/assets")), url)
        t = hosted_static.Table()
        for url in ("/", "/login", "/auth/callback", "/logout", "/logout-all", "/unlink", "/assets/imperium.css", "/portal/x.js",
                    "/classic/x.js", "/api/state.json", "/api"):
            with self.assertRaises(ValueError, msg=url):
                t.add(url, b"x", ".js")
        for url in ("", "app.js", "/a//b.js", "/a/../b.js", "/a/./b.js", "/a b.js", "/a%2fb.js", "/dir/", "/ü.js"):
            with self.assertRaises(ValueError, msg=url):
                t.add(url, b"x", ".js")
        with self.assertRaises(ValueError):
            t.add("/x.bin", b"x", ".bin")
        t.add("/ok.js", b"x", ".js")
        with self.assertRaises(ValueError):
            t.add("/ok.js", b"y", ".js")

    def test_the_page_the_editor_ships_can_find_every_file_it_loads(self):
        table = hosted_static.Table.load(REAL)
        with open(os.path.join(REAL, "tau", "index.html"), encoding="utf-8") as f:
            page = f.read()
        wanted = re.findall(r'(?:src|href)="(/[^"#?]*)"', page)
        self.assertGreater(len(wanted), 20)
        for url in wanted:
            self.assertIsNotNone(table.get(url), url)
        for folder in ("design/assets",):  # a style sheet's own relative addresses (the typeface) resolve to served files
            for name in os.listdir(os.path.join(REAL, folder)):
                if name.endswith(".css"):
                    with open(os.path.join(REAL, folder, name), encoding="utf-8") as f:
                        for ref in re.findall(r"url\(['\"]?([^'\")]+)['\"]?\)", f.read()):
                            if not ref.startswith(("data:", "/", "#")):
                                self.assertIsNotNone(table.get("/design/" + ref), (name, ref))

    def test_the_licence_texts_are_served_as_plain_text_and_no_other_text_file_is(self):
        table = hosted_static.Table.load(REAL)
        with open(os.path.join(REAL, "MANIFEST.json"), encoding="utf-8") as f:
            rows = json.load(f)["files"]
        texts = [row["path"] for row in rows if row["path"].lower().endswith(".txt")]
        self.assertIn("design/assets/fonts/DuneRise-OFL.txt", texts)  # a second .txt file is in the manifest and is not served
        self.assertEqual(hosted_static.SERVED_TEXT, ("notices/tau-HOSTED-NOTICES.txt",))
        self.assertEqual(sorted(u for u in table.entries if u.endswith(".txt")), ["/notices/tau-HOSTED-NOTICES.txt"])
        entry = table.get("/notices/tau-HOSTED-NOTICES.txt")
        self.assertEqual((entry.content_type, entry.kind, entry.cache, entry.immutable), ("text/plain; charset=utf-8", "text", REVALIDATE, False))
        self.assertIn(b"MIT License", entry.body)
        self.assertIsNone(table.get("/notices/tau-art-notice.md"))
        self.assertIsNone(table.get("/notices/tau-LICENSE"))
        self.assertIsNone(table.get("/design/fonts/DuneRise-OFL.txt"))

    def test_classes_follow_the_type_and_a_picture_is_immutable_only_when_its_name_is_its_own_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            write_tree(folder, SYNTHETIC)
            table = hosted_static.Table.load(folder)
        self.assertEqual(sorted(table.entries), sorted([
            "/app.js", "/app.css", "/page.html", "/item-pictures/map.json", HASHED, "/item-pictures/aaaaaaaaaaaa.png", "/houses/alexin.webp",
            "/favicon.svg", "/design/tokens.css", "/design/fonts/Face.ttf"]))
        kinds = {url: (e.kind, e.cache, e.content_type) for url, e in table.entries.items()}
        self.assertEqual(kinds["/app.js"], ("script", REVALIDATE, "text/javascript; charset=utf-8"))
        self.assertEqual(kinds["/app.css"], ("style", REVALIDATE, "text/css; charset=utf-8"))
        self.assertEqual(kinds["/page.html"], ("html", REVALIDATE, "text/html; charset=utf-8"))
        self.assertEqual(kinds["/item-pictures/map.json"], ("json", REVALIDATE, "application/json"))
        self.assertEqual(kinds[HASHED], ("picture", IMMUTABLE, "image/png"))
        self.assertEqual(kinds["/item-pictures/aaaaaaaaaaaa.png"], ("picture", REVALIDATE, "image/png"))
        self.assertEqual(kinds["/houses/alexin.webp"], ("picture", REVALIDATE, "image/webp"))
        self.assertEqual(kinds["/favicon.svg"], ("other", REVALIDATE, "image/svg+xml"))
        self.assertEqual(kinds["/design/fonts/Face.ttf"], ("other", REVALIDATE, "font/ttf"))
        self.assertEqual(kinds["/design/tokens.css"][1], REVALIDATE)
        # the real tree: the two picture folders named by content are immutable, 1953 files at the pin, nothing else is
        real = hosted_static.Table.load(REAL)
        immutable = [u for u, e in real.entries.items() if e.immutable]
        self.assertTrue(immutable)
        for url in immutable:
            self.assertRegex(url, r"/(?:item|row)-pictures/[0-9a-f]{12}\.(?:png|webp)")
            self.assertTrue(real.get(url).sha256.startswith(url.rpartition("/")[2].split(".")[0]), url)
        for url, e in real.entries.items():
            self.assertEqual(e.cache, IMMUTABLE if url in immutable else REVALIDATE, url)
            if e.kind in ("script", "style", "html", "json"):
                self.assertFalse(e.immutable, url)

    def test_a_manifest_or_a_file_that_is_not_right_builds_no_table(self):
        def put(name, data):
            def write(folder):
                with open(os.path.join(folder, *name.split("/")), "wb") as f:
                    f.write(data)
            return write

        def refused(files=None, rows=None, mutate=None, text=None):
            with tempfile.TemporaryDirectory() as folder:
                write_tree(folder, files or {"tau/app.js": b"x"}, rows)
                if mutate:
                    mutate(folder)
                if text is not None:
                    with open(os.path.join(folder, "MANIFEST.json"), "w", encoding="utf-8") as f:
                        f.write(text)
                with self.assertRaises(ValueError):
                    hosted_static.Table.load(folder)
        good = {"path": "tau/app.js", "size": 1, "sha256": digest(b"x")}
        refused(mutate=put("tau/app.js", b"y"))  # same size, other bytes
        refused(mutate=put("tau/app.js", b"xx"))  # other size
        refused(mutate=lambda d: os.remove(os.path.join(d, "tau", "app.js")))  # in the manifest, not on disk
        refused(rows=[dict(good, sha256="0" * 64)])
        refused(rows=[dict(good, size=2)])
        refused(rows=[dict(good, sha256="ABC")])
        refused(rows=[dict(good, path="tau/../app.js")])
        refused(rows=[dict(good, path="tau/a b.js")])
        refused(rows=[dict(good, path="/tau/app.js")])
        refused(rows=[good, good])  # the same path twice
        refused(rows=[dict(good, size="1")])
        refused(rows=["tau/app.js"])
        refused(rows=[])
        refused(text="not json")
        refused(text=json.dumps({"schema": 2, "files": [good]}))
        refused(text=json.dumps({"files": [good]}))
        refused(text=json.dumps([good]))
        refused(files={"tau/index.html": b"x"})  # nothing in it may be served
        refused(files={"tau/login": b"x"})  # a name with no served type: nothing to serve
        refused(files={"tau/portal/x.js": b"x"})  # is /portal/x.js: shadows a route
        refused(files={"tau/classic/x.js": b"x"})
        refused(files={"tau/api/x.js": b"x"})
        refused(files={"tau/assets/x.css": b"x"})
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                hosted_static.Table.load(folder)  # no manifest at all

    def test_a_file_that_is_a_link_out_of_the_folder_is_refused(self):
        if not hasattr(os, "symlink"):
            self.skipTest("no symbolic links here")
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            with open(os.path.join(outside, "secret.js"), "wb") as f:
                f.write(b"x")
            write_tree(folder, {"tau/ok.js": b"x"})
            os.remove(os.path.join(folder, "tau", "ok.js"))
            try:
                os.symlink(os.path.join(outside, "secret.js"), os.path.join(folder, "tau", "ok.js"))
            except OSError:
                self.skipTest("cannot make a symbolic link here")
            with self.assertRaises(ValueError):
                hosted_static.Table.load(folder)

    def test_etag_comparison(self):
        tag = '"%s"' % ("a" * 64)
        for header, expected in ((tag, True), ("W/" + tag, True), ("*", True), ('"x", ' + tag, True), (tag + ", " + '"y"', True),
                                 ("", False), (None, False), ('"x"', False), (tag[:-1], False), ("a" * 64, False)):
            self.assertEqual(hosted_static.etag_matches(header, tag), expected, header)


class Answers(unittest.TestCase):
    """The headers of each class over the real server, 304, 404, the session and the switch."""

    def check_security(self, headers, where):
        self.assertEqual(headers["x-content-type-options"], "nosniff", where)
        self.assertEqual(headers["content-security-policy"], CSP + "; frame-ancestors 'none'", where)
        self.assertEqual(headers["content-security-policy"], hosted_static.STATIC_POLICY, where)
        for part in CSP.split("; "):
            self.assertIn(part, headers["content-security-policy"].split("; "), where)
        self.assertIn("private", headers["cache-control"], where)
        self.assertNotIn("public", headers["cache-control"], where)
        self.assertEqual(headers["vary"], "Cookie", where)
        self.assertEqual(headers["cross-origin-resource-policy"], "same-origin", where)
        self.assertNotIn("set-cookie", headers, where)

    def test_headers_by_class(self):
        site = Site(self)
        cases = (("/app.js", "text/javascript; charset=utf-8", REVALIDATE), ("/app.css", "text/css; charset=utf-8", REVALIDATE),
                 ("/page.html", "text/html; charset=utf-8", REVALIDATE), ("/item-pictures/map.json", "application/json", REVALIDATE),
                 (HASHED, "image/png", IMMUTABLE), ("/item-pictures/aaaaaaaaaaaa.png", "image/png", REVALIDATE),
                 ("/houses/alexin.webp", "image/webp", REVALIDATE), ("/favicon.svg", "image/svg+xml", REVALIDATE),
                 ("/design/tokens.css", "text/css; charset=utf-8", REVALIDATE), ("/design/fonts/Face.ttf", "font/ttf", REVALIDATE))
        for url, kind, cache in cases:
            status, headers, body = site.a.get(url)
            self.assertEqual(status, 200, url)
            self.assertEqual(headers["content-type"], kind, url)
            self.assertEqual(headers["cache-control"], cache, url)
            entry = site.env.app.vendored.get(url)
            self.assertEqual(body, entry.body, url)
            self.assertEqual(headers["etag"], '"%s"' % digest(body), url)
            self.assertEqual(headers["content-length"], str(len(body)), url)
            self.check_security(headers, url)

    def test_the_real_page_files_carry_the_headers_too(self):
        site = Site(self, vendor=REAL)
        for url in ("/app.js", "/design/tokens-fremen.css", "/item-pictures/map.json", "/design/fonts/DuneRise.ttf", "/maps/arrakeen.png",
                    "/favicon.svg", "/lcc/lcc.js"):
            status, headers, body = site.a.get(url)
            self.assertEqual(status, 200, url)
            self.assertEqual(headers["cache-control"], REVALIDATE, url)
            self.assertEqual(headers["etag"], '"%s"' % digest(body), url)
            self.check_security(headers, url)
        url = next(u for u, e in site.env.app.vendored.entries.items() if e.immutable)
        status, headers, _ = site.a.get(url)
        self.assertEqual((status, headers["cache-control"]), (200, IMMUTABLE))
        self.check_security(headers, url)

    def test_a_repeat_with_the_etag_is_a_304_that_keeps_every_header_and_has_no_body(self):
        site = Site(self)
        for url in ("/app.js", "/page.html", "/item-pictures/map.json", HASHED, "/houses/alexin.webp", "/design/fonts/Face.ttf"):
            _, first, _ = site.a.get(url)
            tag = first["etag"]
            for value in (tag, "W/" + tag, '"nope", ' + tag, "*"):
                status, headers, body = site.a.get(url, headers={"If-None-Match": value})
                self.assertEqual((status, body), (304, b""), (url, value))
                self.assertEqual(headers["etag"], tag)
                self.assertEqual(headers["cache-control"], first["cache-control"])
                self.assertNotIn("content-length", headers)
                self.check_security(headers, url)
            for value in ('"stale"', "", tag[:-1] + 'x"'):
                status, _, body = site.a.get(url, headers={"If-None-Match": value})
                self.assertEqual(status, 200, (url, value))
                self.assertEqual(body, site.env.app.vendored.get(url).body)
        status, headers, body = site.a.request("HEAD", "/app.js")[:3]
        self.assertEqual((status, body), (200, b""))
        self.assertEqual(headers["content-length"], str(len(SYNTHETIC["tau/app.js"])))

    def test_a_changed_file_has_a_new_etag(self):
        one, two = Site(self), Site(self)
        newer = dict(SYNTHETIC, **{"tau/app.js": b"window.boot = 2;\n"})
        self.assertEqual(one.a.get("/app.js")[0], 200)
        self.assertEqual(two.a.get("/app.js")[0], 200)
        write_tree(two.vendor, newer)
        switch(two.env, "off")
        switch(two.env, "on")  # a fresh table is built when the switch goes on
        self.assertNotEqual(one.a.get("/app.js")[1]["etag"], two.a.get("/app.js")[1]["etag"])

    def test_unknown_paths_answer_404_and_serve_nothing_of_the_tree(self):
        site = Site(self)
        paths = ["/nope.js", "/app.js/", "/app.js/x", "/APP.JS", "/App.js", "/app.js%00", "/%61pp.js", "/app%2ejs", "/lcc/../app.js", "/./app.js",
                 "/design/../app.js", "/design/%2e%2e/app.js", "/index.html", "/locked.html", "/tau/app.js", "/design/assets/tokens.css",
                 "/design/CHANGELOG.md", "/design/LICENSE", "/design/fonts/SHA256SUMS", "/notices/tau-LICENSE", "/notes.txt", "/MANIFEST.json",
                 "/item-pictures/", "/item-pictures", "/design/", "/design", "/houses/alexin.png", "/app.js;x", "/app.js%20", "/app.js.",
                 "/item-pictures/%s.png" % ("0" * 12), "/.git/config", "/..%2f..%2fetc/passwd", "/%2e%2e/%2e%2e/app.js", "/app.js\\x"]
        for path in paths:
            status, headers, body = site.a.get(path)
            self.assertEqual(status, 404, path)
            self.assertEqual(headers["cache-control"], "no-store", path)
            self.assertNotIn(b"window.boot", body, path)
            self.assertNotIn(b"licence", body, path)
        self.assertEqual(site.a.get("/app.js?v=1")[0], 200)  # a query is not part of the name
        for method in ("POST", "PUT", "DELETE", "OPTIONS", "PATCH"):  # nothing but a GET (or HEAD) is ever answered with a file
            status, _, body, _ = site.a.request(method, "/app.js", b"", {"Content-Type": "application/x-www-form-urlencoded"})
            self.assertIn(status, (404, 405), method)
            self.assertNotIn(b"window.boot", body)

    def test_nothing_under_api_is_routed(self):
        site = Site(self)
        for who in (site.a, Browser(site.env)):
            for path in ("/api/state", "/api/", "/api", "/api/save", "/api/inventory/items", "/api/../app.js"):
                for method in ("GET", "HEAD", "POST"):
                    status, _, body, _ = who.request(method, path, b"" if method == "POST" else None,
                                                     {"Content-Length": "0", "Content-Type": "application/x-www-form-urlencoded"} if method == "POST" else None)
                    self.assertEqual(status, 404, (method, path))
                    self.assertNotIn(b"{", body)

    def test_a_visitor_without_a_session_gets_the_same_404_as_for_nothing(self):
        site = Site(self)
        visitor = Browser(site.env)
        nothing = visitor.get("/not-in-the-table.js")
        for url in ("/app.js", "/page.html", "/item-pictures/map.json", HASHED, "/design/fonts/Face.ttf"):
            status, headers, body = visitor.get(url)
            self.assertEqual((status, body), (404, nothing[2]), url)
            self.assertEqual(headers["cache-control"], "no-store", url)
            status, _, _ = visitor.get(url, headers={"If-None-Match": "*"})
            self.assertEqual(status, 404, url)  # a 304 would tell a visitor which names exist
        self.assertEqual(site.a.get("/app.js")[0], 200)
        site.a.post("/logout")
        self.assertEqual(site.a.get("/app.js")[0], 404)

    # ---- the category pictures (issue 142): 28 fixed addresses, each an empty 200 and no file behind it

    def test_the_category_addresses_are_the_ones_the_vendored_page_asks_for_and_no_others(self):
        with open(os.path.join(REAL, "tau", "app.js"), encoding="utf-8") as f:
            source = f.read()
        block = re.search(r"const CATICONS = \{(.*?)\n\};", source, re.S).group(1)
        asked = {"/categories/" + name for name in re.findall(r"'([a-z_]+\.png)'", block)}
        self.assertEqual(len(asked), 28)
        self.assertEqual(set(hosted_static.NEUTRAL), asked)  # a re-pin that adds or renames a picture fails here, not in a reader's console
        self.assertEqual(len(hosted_static.NEUTRAL), len(set(hosted_static.NEUTRAL)))
        table = hosted_static.Table.load(REAL)
        self.assertEqual(sorted(table.neutral.keys() - set(hosted_static.NEUTRAL_STANDARDS)), sorted(asked))  # the 28, and the two standards of issue 149 beside them (the 96 reward pictures of issue 192 are aliases since issue 212)
        self.assertEqual(sorted(table.entries.keys() & asked), [])  # nothing vendored stands behind one
        self.assertFalse(any(u.startswith("/categories/") for u in table.entries))
        for url in ("/categories/", "/categories", "/categories/combat_icon.PNG", "/categories/Combat_icon.png", "/categories/combat_icon.png/",
                    "/categories/combat_icon.png%2e", "/categories/../app.js", "/categories/extra_icon.png", "/categories/combat_icon.webp",
                    "/categories//combat_icon.png", "/categories/combat_icon.png.png", "/category/combat_icon.png"):
            self.assertIsNone(table.get(url), url)
        for url in asked:
            entry = table.get(url)
            self.assertEqual((entry.body, entry.content_type, entry.kind, entry.cache), (b"", "image/png", "neutral", REVALIDATE), url)

    def test_the_two_standard_addresses_are_the_ones_the_vendored_board_asks_for_and_each_is_an_empty_200(self):
        with open(os.path.join(REAL, "tau", "lcc", "lcc.js"), encoding="utf-8") as f:
            source = f.read()
        block = re.search(r"const TIP_FILES = Object\.freeze\(\{(.*?)\}\)", source, re.S).group(1)
        asked = {"/lcc/art/standards/" + name + ".png" for name in re.findall(r"'([a-z-]+)'", block)}
        self.assertEqual(len(asked), 2)
        self.assertEqual(set(hosted_static.NEUTRAL_STANDARDS), asked)  # a re-pin that adds or renames a standard fails here, not in a reader's console
        table = hosted_static.Table.load(REAL)
        self.assertEqual(sorted(table.entries.keys() & asked), [])  # nothing vendored stands behind one
        self.assertFalse(any(u.startswith("/lcc/art/standards/") for u in table.entries))
        for url in ("/lcc/art/standards/", "/lcc/art/standards", "/lcc/art/standards/atreides-tip.PNG", "/lcc/art/standards/atreides-tip.png/", "/lcc/art/standards/other.png",
                    "/lcc/art/standards/atreides-tip.webp", "/lcc/art/standards/../lcc.js", "/lcc/art/standards//atreides-tip.png"):
            self.assertIsNone(table.get(url), url)
        site = Site(self, vendor=REAL)
        for url in sorted(asked):
            entry = table.get(url)
            self.assertEqual((entry.body, entry.content_type, entry.kind, entry.cache), (b"", "image/png", "neutral", REVALIDATE), url)
            status, headers, body = site.a.get(url)
            self.assertEqual((status, body, headers["content-type"], headers["content-length"], headers["cache-control"]), (200, b"", "image/png", "0", REVALIDATE), url)
            self.check_security(headers, url)
        self.assertEqual(site.a.get("/lcc/art/standards/other.png")[0], 404)
        self.assertEqual(Browser(site.env).get(sorted(asked)[0])[0], 404)  # no session, no answer

    def test_the_96_reward_picture_addresses_are_the_ones_the_vendored_board_can_ask_for_and_each_is_the_item_picture_it_names(self):
        """Issue 212: each reward address is an alias of the vendored item picture of that item (no new bytes), found through the item table's own ids."""
        with open(os.path.join(REAL, "tau", "lcc", "lcc.js"), encoding="utf-8") as f:
            source = f.read()
        block = re.search(r"const ITEM_PICS = new Set\(\[(.*?)\]\);", source, re.S).group(1)
        names = re.findall(r"'([A-Za-z0-9_]+)'", block)
        asked = {"/lcc/art/items/" + name + ".webp" for name in names}
        self.assertEqual(len(asked), 96)
        self.assertEqual(set(hosted_static.REWARD_ADDRESSES), asked)  # a re-pin that adds or renames a reward picture fails here, not in a reader's console
        self.assertEqual(len(hosted_static.REWARD_ADDRESSES), len(set(hosted_static.REWARD_ADDRESSES)))
        self.assertIn("/lcc/art/items/T6RangeFinder.webp", asked)  # the one the preview run asked for
        table = hosted_static.Table.load(REAL)
        self.assertEqual(sorted(table.entries.keys() & asked), [])  # nothing is vendored under the reward's own address
        self.assertFalse(any(u.startswith("/lcc/art/items/") for u in table.entries))
        self.assertEqual(sorted(table.aliases), sorted(asked))  # every one resolved: none fell back to the empty answer
        self.assertEqual(sorted(table.neutral.keys() & asked), [])
        with open(os.path.join(REAL, "tau", "item-pictures", "map.json"), encoding="utf-8") as f:
            item_map = json.load(f)
        by_index = {n: t for t, n in item_map["textures"].items()}
        files = set()
        for name in names:
            self.assertIn(name, item_map["ids"], name)  # the reward's name is an item id of the item table
            index = item_map["ids"][name]
            self.assertNotIn(index, item_map["generic"], name)  # an own texture, never one of the shared generic ones
            target = "/item-pictures/%s.png" % by_index[index]
            files.add(target)
            entry, source_entry = table.get("/lcc/art/items/%s.webp" % name), table.entries[target]
            self.assertIs(entry.body, source_entry.body, name)  # the same bytes: nothing was added
            self.assertEqual((entry.content_type, entry.kind, entry.cache, entry.etag, entry.sha256), ("image/png", "alias", REVALIDATE, source_entry.etag, source_entry.sha256), name)
            self.assertTrue(entry.body.startswith(b"\x89PNG\r\n\x1a\n") and entry.body, name)
            self.assertEqual(digest(entry.body)[:12], by_index[index], name)  # and the file really is the one its hash name says
        self.assertEqual(len(files), 92)  # 96 names, 92 distinct pictures (some rewards share one)
        from portal_guards import load_budgets  # the picture block of the budgets file (issue 212): what the stage adds to what is served
        pictures = load_budgets()["pictures"]
        self.assertEqual(len(table.aliases), pictures["reward aliases"])
        vendored = {id(e.body) for e in table.entries.values()}
        self.assertEqual(sum(len(e.body) for e in table.aliases.values() if id(e.body) not in vendored), pictures["reward alias new bytes"])  # no byte that is not already served
        self.assertEqual(pictures["new picture files"], 0)
        self.assertFalse(os.path.exists(os.path.join(ROOT, "portal", "art")), "a picture file was added: raise 'new picture files' and add portal/art/MANIFEST.json")
        for url in ("/lcc/art/items/", "/lcc/art/items", "/lcc/art/items/T6RangeFinder.WEBP", "/lcc/art/items/t6rangefinder.webp", "/lcc/art/items/T6RangeFinder.webp/",
                    "/lcc/art/items/T6RangeFinder.png", "/lcc/art/items/Other.webp", "/lcc/art/items/../lcc.js", "/lcc/art/items//T6RangeFinder.webp", "/lcc/art/items/manifest.json",
                    "/lcc/art/items/StorageContainer_Patent.webp", "/lcc/art/items/T6RangeFinder.webp%2e"):
            self.assertIsNone(table.get(url), url)  # another item of the table is not a reward address: only the fixed 96 are
        site = Site(self, vendor=REAL)
        for url in ("/lcc/art/items/T6RangeFinder.webp", sorted(asked)[0], sorted(asked)[-1]):
            entry = table.get(url)
            status, headers, body = site.a.get(url)
            self.assertEqual((status, body, headers["content-type"], headers["content-length"], headers["cache-control"], headers["etag"]),
                             (200, entry.body, "image/png", str(len(entry.body)), REVALIDATE, entry.etag), url)
            self.check_security(headers, url)
            status, headers, body = site.a.get(url, headers={"If-None-Match": entry.etag})
            self.assertEqual((status, body), (304, b""), url)
            self.check_security(headers, "304 " + url)
        self.assertEqual(site.a.get("/lcc/art/items/Other.webp")[0], 404)
        visitor = Browser(site.env)
        self.assertEqual(visitor.get("/lcc/art/items/T6RangeFinder.webp")[0], 404)  # no session, no answer
        status, headers, _ = visitor.get("/lcc/art/items/T6RangeFinder.webp", headers={"If-None-Match": "*"})
        self.assertEqual((status, headers["cache-control"]), (404, "no-store"))  # a 304 would tell a visitor which names exist
        switch(site.env, "off\n")
        self.assertEqual(site.a.get("/lcc/art/items/T6RangeFinder.webp")[0], 404)  # one switch, all or nothing
        switch(site.env, "on\n")
        self.assertEqual(site.a.get("/lcc/art/items/T6RangeFinder.webp")[0], 200)

    def test_a_reward_address_whose_item_the_table_cannot_resolve_is_the_old_empty_200_and_a_bad_alias_is_refused(self):
        table = hosted_static.Table()
        self.assertIsNone(table.item_picture_for("T6RangeFinder"))  # no table at all
        url = hosted_static.REWARD_ADDRESSES[0]
        table.add_neutral(url)
        self.assertEqual(table.get(url).body, b"")
        t = hosted_static.Table()
        t.add("/item-pictures/map.json", b'{"ids":{"T6RangeFinder":0,"Bad":1},"textures":{"%s":0,"zz":1}}' % digest(PIC)[:12].encode(), ".json")
        t.add(HASHED, PIC, ".png", immutable=True)
        t.add("/app.js", b"x", ".js")
        self.assertEqual(t.item_picture_for("T6RangeFinder"), HASHED)
        self.assertIsNone(t.item_picture_for("Bad"))  # a texture name that is not 12 hex digits is never an address
        self.assertIsNone(t.item_picture_for("Nobody"))
        self.assertIsNone(t.item_picture_for("__proto__"))
        g = hosted_static.Table()
        g.add("/item-pictures/map.json", b'{"ids":{"G":0,"Two":1},"textures":{"%s":0,"%s":1,"bbbbbbbbbbbb":1},"generic":[0]}' % (digest(PIC)[:12].encode(), digest(OTHER)[:12].encode()), ".json")
        g.add(HASHED, PIC, ".png", immutable=True)
        self.assertIsNone(g.item_picture_for("G"))  # the table's own picture is a shared generic texture: never a reward's or a building's picture
        self.assertIsNone(g.item_picture_for("Two"))  # two textures claim one index: none (the page's script agrees)
        reward = "/lcc/art/items/T6RangeFinder.webp"
        t.add_alias(reward, HASHED)
        self.assertEqual((t.get(reward).body, t.get(reward).kind), (PIC, "alias"))
        for url, target in ((reward, HASHED), ("/lcc/art/items/Other.webp", HASHED), ("/categories/combat_icon.png", HASHED), ("/lcc/art/items/T6BladePart.webp", "/app.js"),
                            ("/lcc/art/items/T6BladePart.webp", "/item-pictures/map.json"), ("/lcc/art/items/T6BladePart.webp", "/item-pictures/aaaaaaaaaaaa.png")):
            with self.assertRaises(ValueError, msg=(url, target)):
                t.add_alias(url, target)  # twice, not a reward address, not under /item-pictures/, not a picture, not in the table

    def test_a_category_address_is_an_empty_200_with_every_header_of_a_static_answer_and_a_304_on_repeat(self):
        site = Site(self, vendor=REAL)
        for url in hosted_static.NEUTRAL:
            status, headers, body = site.a.get(url)
            self.assertEqual((status, body), (200, b""), url)
            self.assertEqual(headers["content-type"], "image/png", url)
            self.assertEqual(headers["content-length"], "0", url)
            self.assertEqual(headers["cache-control"], REVALIDATE, url)
            self.assertEqual(headers["etag"], '"%s"' % digest(b""), url)
            self.check_security(headers, url)
        status, headers, body = site.a.get(hosted_static.NEUTRAL[0], headers={"If-None-Match": '"%s"' % digest(b"")})
        self.assertEqual((status, body), (304, b""))
        self.check_security(headers, "304")
        for url in ("/categories/", "/categories/other.png", "/categories/combat_icon.PNG", "/categories/combat_icon.png/", "/categories/%63ombat_icon.png",
                    "/categories/combat%5Ficon.png"):
            status, headers, body = site.a.get(url)
            self.assertEqual(status, 404, url)
            self.assertEqual(headers["cache-control"], "no-store", url)

    def test_a_visitor_without_a_session_or_with_the_switch_off_gets_the_404_of_any_unknown_path_for_a_category_address(self):
        site = Site(self, vendor=REAL)
        visitor = Browser(site.env)
        nothing = visitor.get("/not-in-the-table.png")
        for url in hosted_static.NEUTRAL[:3]:
            status, headers, body = visitor.get(url)
            self.assertEqual((status, body), (404, nothing[2]), url)
            self.assertEqual(headers["cache-control"], "no-store", url)
            status, _, _ = visitor.get(url, headers={"If-None-Match": "*"})
            self.assertEqual(status, 404, url)
        switch(site.env, "off\n")
        self.assertEqual(site.a.get(hosted_static.NEUTRAL[0])[0], 404)
        switch(site.env, "on\n")
        self.assertEqual(site.a.get(hosted_static.NEUTRAL[0])[0], 200)

    def test_neutral_answers_cannot_be_added_by_another_name_or_by_a_vendored_file(self):
        t = hosted_static.Table()
        for url in ("/categories/x.png", "/categories/", "/other/combat_icon.png"):
            with self.assertRaises(ValueError, msg=url):
                t.add_neutral(url)
        for url in ("/categories/x.png", "/categories/combat_icon.png"):
            with self.assertRaises(ValueError, msg=url):
                t.add(url, b"x", ".png")  # a vendored file may not take an address under /categories/
        t.add_neutral(hosted_static.NEUTRAL[0])
        with self.assertRaises(ValueError):
            t.add_neutral(hosted_static.NEUTRAL[0])
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        write_tree(folder, dict(SYNTHETIC, **{"tau/categories/combat_icon.png": PIC}))
        with self.assertRaises(ValueError):
            hosted_static.Table.load(folder)  # a manifest that names a picture there builds no table at all

    def test_a_signed_out_request_gets_no_player_data_from_any_route(self):
        # one visitor walks every route twice from one address: the per-address limit for visitors has its own tests
        env = Env(self, app_kw=dict(vendor_dir=REAL), limits=dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0),
                                                                post=(1000, 100.0), login_all=(1000, 100.0), callback_all=(1000, 100.0),
                                                                anon=(10**6, 1e3)))
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertIn("CharAaa", a.get("/portal/data/d1.json")[2].decode())  # the data is there, for the one signed in
        secrets = markers("Aaa") + markers("Bbb") + list(env.tokens.values()) + [STEAM_A, STEAM_B]
        routes = ["/", "/portal", "/portal/", "/portal/index.html", "/portal/js/load.js", "/portal/js/main.js", "/portal/css/portal.css",
                  "/portal/data/profile.json", "/portal/data/d1.json", "/portal/data/d2.json", "/classic", "/classic/", "/classic/index.html",
                  "/classic/js/load.js", "/classic/data/profile.json", "/classic/data/d1.json", "/classic/data/d2.json",
                  "/app.js", "/item-pictures/map.json", "/design/tokens-fremen.css", "/maps/arrakeen.png", "/api/state", "/api/save",
                  "/assets/imperium.css", "/login", "/logout", "/unlink", "/" + env.tokens["Aaa"], "/portal/data/" + env.tokens["Aaa"]]
        for state in ("on", None):
            switch(env, state)
            visitor = Browser(env)
            for path in routes:
                status, headers, body = visitor.get(path)
                text = body.decode("utf-8", "replace")
                self.assertEqual(has_any(text, secrets), [], (state, path))
                if "/data/" in path:
                    self.assertEqual(status, 404, (state, path))
                if path not in ("/", "/login", "/logout", "/unlink", "/portal", "/portal/", "/classic", "/classic/", "/assets/imperium.css"):
                    self.assertIn(status, (404, 405), (state, path))
                if status != 200:
                    self.assertIn(headers.get("cache-control"), ("no-store", None), (state, path))

    def test_the_data_routes_and_every_error_answer_are_no_store(self):
        site = Site(self, vendor=REAL)
        for path in ("/portal/data/profile.json", "/portal/data/d1.json", "/classic/data/profile.json", "/classic/data/d1.json",
                     "/portal/data/d9.json", "/", "/nope"):
            status, headers, _ = site.a.get(path)
            self.assertEqual(headers["cache-control"], "no-store", (path, status))
        self.assertEqual(Browser(site.env).get("/app.js")[1]["cache-control"], "no-store")

    def test_the_switch(self):
        site = Site(self, on=False)
        env, urls = site.env, ["/app.js", "/page.html", HASHED, "/design/fonts/Face.ttf"]

        def answers():
            return [site.a.get(u)[0] for u in urls]
        self.assertEqual(answers(), [404] * 4)  # no file: off
        self.assertIsNone(env.app.vendored)
        switch(env, "on\n")
        self.assertEqual(answers(), [200] * 4)
        self.assertIsNotNone(env.app.vendored)
        switch(env, "off\n")  # off again, at once, no restart
        self.assertEqual(answers(), [404] * 4)
        self.assertIsNone(env.app.vendored)
        switch(env, "on")
        self.assertEqual(answers(), [200] * 4)
        switch(env, None)  # the file removed
        self.assertEqual(answers(), [404] * 4)
        for text in ("ON", "On", "yes", "1", "true", "on please", "onn", "", " ", "\x00on", "on\x00", "o", "x" * 1000, b"\xff\xfe", "off", "on off"):
            switch(env, text)
            self.assertEqual(answers(), [404] * 4, repr(text))
            self.assertIsNone(env.app.vendored, repr(text))
        for text in ("on", "on\n", "on\r\n", "  on  \n"):
            switch(env, text)
            self.assertEqual(answers(), [200] * 4, repr(text))
        switch(env, "on")
        # the old pages and the sign-in are not behind the switch
        for state in (None, "on"):
            switch(env, state)
            self.assertEqual(site.a.get("/portal/data/d1.json")[0], 200)
            self.assertEqual(site.a.get("/portal/js/load.js")[0], 200)
            self.assertEqual(site.a.get("/classic/data/d1.json")[0], 200)
            self.assertEqual(Browser(env).get("/")[0], 200)

    def test_a_switch_that_is_on_with_a_table_that_cannot_be_built_stays_off_and_says_so_once(self):
        site = Site(self, on=False)
        env = site.env
        with open(os.path.join(site.vendor, "tau", "app.js"), "wb") as f:
            f.write(b"tampered")
        switch(env, "on")
        for _ in range(3):
            self.assertEqual(site.a.get("/app.js")[0], 404)
            self.assertEqual(site.a.get("/page.html")[0], 404)
        self.assertIsNone(env.app.vendored)
        self.assertEqual(env.logbuf.getvalue().count("event=vendored status=500"), 1, env.logbuf.getvalue())  # not one per request
        self.assertIn("err=TableRefused", env.logbuf.getvalue())
        for line in env.logbuf.getvalue().strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
            self.assertNotIn("app.js", line)
        with open(os.path.join(site.vendor, "tau", "app.js"), "wb") as f:  # put it right: it takes the next change of the file
            f.write(SYNTHETIC["tau/app.js"])
        switch(env, "on\n")
        self.assertEqual(site.a.get("/app.js")[0], 200)

    def test_a_server_that_starts_with_the_switch_on_and_a_wrong_tree_starts_with_the_new_routes_off(self):
        vendor, switch_dir = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, vendor, True)
        self.addCleanup(shutil.rmtree, switch_dir, True)
        write_tree(vendor, SYNTHETIC)
        with open(os.path.join(vendor, "tau", "app.js"), "wb") as f:
            f.write(b"tampered")
        switch_file = os.path.join(switch_dir, "sw")
        with open(switch_file, "w", encoding="utf-8") as f:
            f.write("on\n")  # already on when the server starts
        env = Env(self, app_kw=dict(vendor_dir=vendor, switch_file=switch_file))  # make_server must not raise
        self.assertIsNone(env.app.vendored)
        self.assertIn("app.js", env.app.vendored_failure)  # for the start-up FLAG line: a public file name, never in the log
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(Browser(env).get("/")[0], 200)  # the sign-in page
        self.assertEqual(a.get("/")[0], 200)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 200)  # the classic page's data
        self.assertEqual(a.get("/classic/data/d1.json")[0], 200)
        self.assertEqual(a.get("/portal/js/load.js")[0], 200)
        self.assertEqual(a.get("/app.js")[0], 404)  # the new routes are off
        self.assertEqual(a.get("/new/")[0], 503)
        text = env.logbuf.getvalue()
        self.assertEqual(text.count("event=vendored status=500"), 1, text)  # one line, not one per request
        self.assertIn("err=TableRefused", text)
        for line in text.strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
            self.assertNotIn("app.js", line)
        with open(os.path.join(vendor, "tau", "app.js"), "wb") as f:  # put right and flip the switch: the routes come on without a restart
            f.write(SYNTHETIC["tau/app.js"])
        switch(env, "off")
        switch(env, "on\n")
        self.assertEqual(a.get("/app.js")[0], 200)
        self.assertIsNone(env.app.vendored_failure)

    def test_a_wrong_tree_with_the_switch_off_starts_and_is_not_looked_at(self):
        vendor, switch_dir = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, vendor, True)
        self.addCleanup(shutil.rmtree, switch_dir, True)
        write_tree(vendor, SYNTHETIC)
        with open(os.path.join(vendor, "tau", "app.js"), "wb") as f:
            f.write(b"tampered")
        switch_file = os.path.join(switch_dir, "sw")
        with open(switch_file, "w", encoding="utf-8") as f:
            f.write("off")
        env = Env(self, app_kw=dict(vendor_dir=vendor, switch_file=switch_file))
        self.assertIsNone(env.app.vendored)
        self.assertIsNone(env.app.vendored_failure)
        self.assertNotIn("event=vendored", env.logbuf.getvalue())

    def test_the_switch_file_is_beside_the_state_file_by_default_and_the_default_is_off(self):
        env = Env(self)
        self.assertEqual(env.app.switch_path, os.path.join(os.path.dirname(env.state_path), hosted_pilot.SWITCH_FILE))
        self.assertIsNone(env.app.vendored)
        self.assertEqual(Browser(env).get("/app.js")[0], 404)

    def test_static_requests_charge_neither_the_read_nor_the_all_bucket(self):
        site = Site(self)
        env, a = site.env, site.a
        for _ in range(3):
            a.get("/portal/data/d1.json")  # the data route does charge them
        before = {k: v[0] for k, v in env.app.limiter.buckets.items()}
        self.assertIn(("all", "*"), before)
        for _ in range(60):
            for url in ("/app.js", "/page.html", HASHED):
                a.get(url)
            a.get("/app.js", headers={"If-None-Match": "*"})
            Browser(env).get("/app.js")  # a visitor too
            a.get("/not-in-the-table.js")  # this one is not static: it is not part of the check below
        after = {k: v[0] for k, v in env.app.limiter.buckets.items()}
        self.assertTrue(any(k[0] == "static" for k in after))
        self.assertEqual(env.app.limiter.buckets[("static_all", "*")][0], hosted_pilot.DEFAULT_LIMITS["static_all"][0] - 60 * 4 * 1.0)  # the signed-in reader's four requests a round
        self.assertEqual(env.app.limiter.buckets[("anon_all", "*")][0], hosted_pilot.DEFAULT_LIMITS["anon_all"][0] - 60)  # the visitor's one a round: the anonymous budget
        # "all" paid only for the 60 unknown paths (the clock is fixed, so there is no refill to blur the count)
        self.assertEqual(before[("all", "*")] - after[("all", "*")], 60)

    def test_the_static_buckets_refuse_with_429_and_leave_the_data_route_alone(self):
        limits = dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0), post=(1000, 100.0), login_all=(1000, 100.0), callback_all=(1000, 100.0), anon=(1000, 100.0), player=(1000, 100.0), player_static=(1000, 100.0),
                      static=(5, 0.0001), static_all=(1000, 0.0001))
        site = Site(self, limits=limits)
        answers = [site.a.get("/app.js")[:2] for _ in range(8)]
        self.assertEqual([s for s, _ in answers], [200] * 5 + [429] * 3)
        self.assertTrue(answers[5][1]["retry-after"].isdigit())
        self.assertEqual(answers[5][1]["cache-control"], "no-store")
        for _ in range(20):  # the same client's data is not behind the static limit
            self.assertEqual(site.a.get("/portal/data/d1.json")[0], 200)
        limits["static"], limits["static_all"] = (1000, 0.0001), (4, 0.0001)  # the shared one: another client, the same wall
        other = Site(self, limits=limits)
        self.assertEqual([other.a.get("/app.js")[0] for _ in range(6)], [200] * 4 + [429] * 2)
        self.assertEqual(other.a.get("/portal/data/d1.json")[0], 200)
        self.assertEqual(other.a.get("/")[0], 200)

    def test_when_every_place_for_a_static_file_is_taken_the_data_still_answers(self):
        site = Site(self)
        site.env.app.static_cap = 0
        status, headers, _ = site.a.get("/app.js")
        self.assertEqual((status, headers["retry-after"], headers["cache-control"]), (503, "1", "no-store"))
        self.assertEqual(site.a.get("/portal/data/d1.json")[0], 200)
        self.assertEqual(site.a.get("/")[0], 200)
        site.env.app.static_cap = hosted_pilot.STATIC_MAX_ACTIVE
        self.assertEqual(site.a.get("/app.js")[0], 200)
        for _ in range(5):
            site.a.get("/app.js")
            site.a.get("/app.js", headers={"If-None-Match": "*"})
        self.assertEqual(site.env.app.static_active, 0)  # every place was given back

    def test_with_the_cap_per_client_the_static_share_and_the_data_reserve_still_hold(self):
        site = Site(self, app_kw=dict(forwarded_header="X-Real", per_client=3))
        env, app = site.env, site.env.app
        for _ in range(3):
            stall(self, env, "198.51.100.1")  # one client at its cap, on connections that carry no static request
        self.assertTrue(wait_until(lambda: sum(env.server.in_flight.values()) == 3))
        other = [("X-Real", "198.51.100.2")]
        self.assertEqual(site.a.get("/app.js", headers=[("X-Real", "198.51.100.1")])[0], 503)  # the client at its cap: refused before any route
        self.assertEqual(site.a.get("/app.js", headers=other)[0], 200)  # another client's static file is served
        app.static_cap = 0  # and when every static place is taken ...
        status, headers, _ = site.a.get("/app.js", headers=other)
        self.assertEqual((status, headers["retry-after"]), (503, "1"))
        self.assertEqual(site.a.get("/portal/data/d1.json", headers=other)[0], 200)  # ... the data route and the pages are still answered
        self.assertEqual(site.a.get("/", headers=other)[0], 200)
        app.static_cap = hosted_pilot.STATIC_MAX_ACTIVE
        self.assertEqual(app.static_active, 0)

    def test_a_static_request_does_not_read_the_link_table_or_sweep_but_the_data_route_does(self):
        site = Site(self)
        calls = []
        real = site.env.app.refresh
        site.env.app.refresh = lambda: (calls.append(1), real())[1]
        for _ in range(10):
            site.a.get("/app.js")
            site.a.get(HASHED)
        self.assertEqual(calls, [])
        site.a.get("/portal/data/d1.json")
        self.assertTrue(calls)

    def test_the_documented_defaults(self):
        self.assertEqual((hosted_pilot.MAX_CONNECTIONS, hosted_pilot.STATIC_MAX_ACTIVE), (256, 192))
        self.assertLess(hosted_pilot.STATIC_MAX_ACTIVE, hosted_pilot.MAX_CONNECTIONS)
        self.assertEqual(hosted_pilot.DEFAULT_LIMITS["static"], (400, 40.0))
        self.assertEqual(hosted_pilot.DEFAULT_LIMITS["static_all"], (1200, 200.0))
        self.assertEqual((hosted_pilot.DEFAULT_LIMITS["read"], hosted_pilot.DEFAULT_LIMITS["all"]), ((150, 5.0), (400, 40.0)))  # the data route's own
        self.assertEqual(hosted_pilot.SWITCH_FILE, "hosted-new-portal")


def has_any(text, words):
    return [w for w in words if w in text]


class Classic(unittest.TestCase):
    """The classic pages keep their own address, with the same data routes, with the switch off and on."""

    def test_the_classic_pages_and_their_data_are_at_classic_and_equal_the_portal_ones(self):
        site = Site(self, vendor=REAL, on=False)
        env, a = site.env, site.a
        for state in (None, "on"):
            switch(env, state)
            status, headers, body = a.get("/classic/")
            self.assertEqual(status, 200)
            self.assertEqual(body, a.get("/portal/")[2])
            self.assertIn(b"<title>Imperium</title>", body)
            self.assertEqual(headers["content-type"], "text/html; charset=utf-8")
            for path in ("js/load.js", "js/main.js", "css/portal.css", "css/tokens.css", "index.html"):
                one, two = a.get("/classic/" + path), a.get("/portal/" + path)
                self.assertEqual((one[0], one[2]), (200, two[2]), path)
                self.assertEqual(one[1]["cache-control"], REVALIDATE)  # a file of the page: revalidated with its ETag (issue 239), the data stays no-store
            self.assertIn(b'credentials: "same-origin"', a.get("/classic/js/load.js")[2])
            status, headers, body = a.get("/classic/data/profile.json")
            self.assertEqual((status, headers["cache-control"]), (200, "no-store"))
            self.assertEqual(json.loads(body)["datasets"], [{"id": "d1", "file": "d1.json"}])
            status, headers, body = a.get("/classic/data/d1.json")
            self.assertEqual((status, headers["cache-control"], body), (200, "no-store", a.get("/portal/data/d1.json")[2]))
            self.assertIn("CharAaa", body.decode())
            self.assertEqual(a.get("/classic/data/d2.json")[0], 404)
            self.assertEqual(a.get("/classic/data/%s" % env.tokens["Aaa"])[0], 404)
            self.assertEqual(a.get("/classic/nope.js")[0], 404)
            self.assertEqual(a.get("/classicx/")[0], 404)
            self.assertEqual(a.get("/classic/../portal/data/d1.json")[0], 404)
            status, headers, _ = a.get("/classic")
            self.assertEqual((status, headers["location"]), (302, "/classic/"))
            status, headers, _ = Browser(env).get("/classic/")
            self.assertEqual((status, headers["location"]), (303, "/"))
            self.assertEqual(Browser(env).get("/classic/data/d1.json")[0], 404)

    def test_the_classic_files_are_cached_by_etag_and_answer_304_but_only_to_a_signed_in_player(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        paths = ["/portal/", "/classic/", "/portal/index.html", "/portal/js/main.js", "/classic/js/load.js", "/portal/css/portal.css",
                 "/portal/img/specialization/combat.png"]
        for path in paths:
            status, headers, body = a.get(path)
            self.assertEqual(status, 200, path)
            self.assertEqual(headers["etag"], '"%s"' % digest(body), path)  # a strong ETag: the SHA-256 of the bytes sent
            self.assertEqual((headers["cache-control"], headers["vary"]), (REVALIDATE, "Cookie"), path)
            self.assertEqual(headers["x-content-type-options"], "nosniff")
            self.assertNotIn("immutable", headers["cache-control"])
            self.assertNotIn("public", headers["cache-control"])
            csp = headers["content-security-policy"]  # the pages' own policy: no typeface here, forms nowhere
            self.assertIn("default-src 'none'", csp)
            self.assertIn("form-action 'none'", csp)
            self.assertNotIn("font-src", csp)
            self.assertNotIn("unsafe", csp)
            for tag in (headers["etag"], "W/" + headers["etag"], '"other", ' + headers["etag"], "*"):
                status, again, empty = a.get(path, headers={"If-None-Match": tag})
                self.assertEqual((status, empty, again["etag"], again["cache-control"]), (304, b"", headers["etag"], REVALIDATE), (path, tag))
            self.assertEqual(a.get(path, headers={"If-None-Match": '"nope"'})[0], 200, path)
            visitor = Browser(env)  # no session: the plain 404 (the page itself goes to the sign-in home), never a 304 and never an ETag
            status, h, _ = visitor.get(path, headers={"If-None-Match": headers["etag"]})
            self.assertEqual(status, 303 if path in ("/portal/", "/classic/") else 404, path)
            self.assertNotIn("etag", h)
            self.assertEqual(h["cache-control"], "no-store")
        self.assertEqual(a.get("/portal/")[1]["etag"], a.get("/classic/")[1]["etag"])
        self.assertEqual(a.get("/portal/")[1]["etag"], a.get("/portal/index.html")[1]["etag"])
        self.assertNotEqual(a.get("/portal/js/main.js")[1]["etag"], a.get("/portal/js/load.js")[1]["etag"])
        self.assertIn(b'credentials: "same-origin"', a.get("/portal/js/load.js")[2])  # the one change on the way out is part of what the ETag names
        # a head request answers the headers and no body
        status, headers, body = a.request("HEAD", "/portal/js/main.js")[:3]
        self.assertEqual((status, body), (200, b""))
        self.assertEqual(headers["etag"], a.get("/portal/js/main.js")[1]["etag"])

    def test_the_classic_files_are_in_the_static_buckets_and_never_charge_the_data_route(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, **{"read": (3, 0.0001), "all": (5, 0.0001)}))
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        env.app.limiter.buckets.clear()
        names = hosted_pilot.classic_names(hosted_pilot.PORTAL_DIR)
        self.assertGreater(len(names), 45)
        statuses = collections.Counter(a.get("/portal/" + n)[0] for n in names)
        self.assertEqual(statuses, {200: len(names)})  # far more than the data route's own budget of 3 and 5
        self.assertEqual([k for k in env.app.limiter.buckets if k[0] in ("read", "all")], [])
        self.assertEqual(a.get("/portal/data/profile.json")[0], 200)  # the data route still has its whole budget
        # and the static bucket is real: when it is empty the page's files answer 429, the data route does not
        env2 = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, **{"static": (4, 0.0001)}))
        b = Browser(env2)
        env2.sign_in(b, STEAM_A)
        got = [b.get("/portal/js/%s.js" % n)[0] for n in ("main", "load", "tabs", "views", "dom", "nav")]
        self.assertEqual(got[:4], [200] * 4)
        self.assertEqual(got[4:], [429, 429])
        self.assertEqual(b.get("/portal/data/profile.json")[0], 200)

    def test_only_the_files_the_pattern_names_are_in_the_classic_table(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("index.html", "css/a.css", "css/B.css", "css/a.css.bak", "js/x.js", "js/notes.txt", "js/sub/y.js", "img/dec/a1.png", "img/dec/B.png",
                         "img/dec/a1.png.bak", "img/x.png", "img/manifest.json", "sample/p.json", "vendor/v.js", "shell/s.js", "node_modules/m.js", "secret.txt"):
                full = os.path.join(folder, *name.split("/"))
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as f:
                    f.write(b"x")
            link = os.path.join(folder, "js", "link.js")
            try:
                os.symlink(os.path.join(folder, "secret.txt"), link)
            except (OSError, NotImplementedError, AttributeError):
                pass
            self.assertEqual(hosted_pilot.classic_names(folder), ["index.html", "css/a.css", "js/x.js", "img/dec/a1.png"])
            self.assertEqual(hosted_pilot.classic_names(os.path.join(folder, "missing")), [])
        for path in ("/portal/", "/portal", "/classic/", "/classic/index.html", "/portal/js/main.js", "/classic/css/portal.css", "/portal/img/decree/favoredsurvivors.png"):
            self.assertIsNotNone(hosted_pilot.classic_key(path), path)
        for path in ("/portal/data/d1.json", "/portal/js/", "/portal/js/Main.js", "/portal/js/../x.js", "/classicx/", "/classic", "/portal/sample/profile.json",
                     "/portal/index.html/x", "/portal//index.html", "/portal/js/main.js%00", "/portal/img/decree/", "/shell/s.js", "/"):
            self.assertIsNone(hosted_pilot.classic_key(path), path)

    def test_the_classic_table_is_whole_or_not_built_and_is_the_page_the_old_server_sent(self):
        table = hosted_pilot.build_classic(hosted_pilot.PORTAL_DIR)
        names = hosted_pilot.classic_names(hosted_pilot.PORTAL_DIR)
        self.assertEqual(sorted(table), sorted("/portal/" + n for n in names))
        with open(os.path.join(hosted_pilot.PORTAL_DIR, "js", "main.js"), "rb") as f:  # the one script that changes besides load.js: its two local-script messages (issue 335)
            main = f.read()
        self.assertEqual(table["/portal/js/main.js"].body, main.replace(b"Run python tools/fetch" + b"_servers.py again.", b"Ask the operator."))
        self.assertNotEqual(table["/portal/js/main.js"].body, main)
        for name in ("css/portal.css", "img/specialization/combat.png"):
            with open(os.path.join(hosted_pilot.PORTAL_DIR, *name.split("/")), "rb") as f:
                self.assertEqual(table["/portal/" + name].body, f.read(), name)  # a file that needs no change goes out as it is
        self.assertNotIn(b'"omit"', table["/portal/js/load.js"].body)
        self.assertIn(b"<title>Imperium</title>", table["/portal/index.html"].body)
        for entry in table.values():
            self.assertEqual(entry.etag, '"%s"' % digest(entry.body))
        # a folder that no longer says what the server changes builds no table at all
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(hosted_pilot.PORTAL_DIR, os.path.join(folder, "p"), ignore=shutil.ignore_patterns("vendor", "tests", "node_modules", "sample"))
            load = os.path.join(folder, "p", "js", "load.js")
            with open(load, "wb") as f:
                f.write(b"fetch(x, { credentials: 'include' })")
            with self.assertRaises(ValueError):
                hosted_pilot.build_classic(os.path.join(folder, "p"))

    def test_each_player_reads_only_their_own_through_classic_too(self):
        env = Env(self)
        a, b = Browser(env), Browser(env)
        env.sign_in(a, STEAM_A)
        env.sign_in(b, STEAM_B)
        self.assertEqual(has_any(a.get("/classic/data/d1.json")[2].decode(), markers("Bbb")), [])
        self.assertIn("CharBbb", b.get("/classic/data/d1.json")[2].decode())


# ---------------------------------------------------------------------------------------------------------------------------------
# The load test of the connection model.
#
#   PASS LINE (every line must hold; a failing line fails the test, and the numbers it measured are printed with "LOAD"):
#   1. ONE PAGE, A HUNDRED STREAMS. One signed-in player's page boot (the editor's index.html files, the three picture maps, the typeface, the
#      data) plus pictures, 100 requests at once, each on its own connection (no keep-alive, as through the tunnel): all 100 answered 200, no
#      connection refused (server.refused == 0), no 429, no 503.
#   2. A WHOLE SESSION. The same player boots, opens Inventory (70 pictures), scrolls the whole Crafting list (every row picture), looks at
#      5 Houses and both map pictures, at no more than 50 static requests a second, 6 at a time (about 850 requests): every one 200, none
#      refused, no 429, no 503, and the data route's two buckets ("read", "all") are charged only for the data requests themselves. At twice
#      the pace the static bucket does answer 429 (the limit is real) and the data route still answers.
#   3. NO STARVATION. While 48 other clients (each its own address) hammer static files for 3 seconds as fast as they can, enough to empty
#      the shared static bucket, a player's data requests (5 a second) are every one answered 200 with `Cache-Control: no-store`, the slowest in
#      under 2 seconds, none refused, and the "all" bucket is as full as the data requests alone leave it.
#   Sizes can be raised for a harder run on the home machine's twin: HOSTED_LOAD_CLIENTS, HOSTED_LOAD_SECONDS.
# ---------------------------------------------------------------------------------------------------------------------------------

def get_one(env, cookie, path, address=None):
    """One GET on its own connection (no keep-alive, as through the tunnel): (status or 0, headers, seconds)."""
    started = time.monotonic()
    conn = http.client.HTTPConnection("127.0.0.1", env.port, timeout=30)
    try:
        conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
        conn.putheader("Host", env.host)
        conn.putheader("Cookie", cookie)
        if address:
            conn.putheader("X-Forwarded-For", address)
        conn.endheaders()
        r = conn.getresponse()
        r.read()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, time.monotonic() - started
    except OSError:
        return 0, {}, time.monotonic() - started
    finally:
        conn.close()


def fetch_all(env, cookie, paths, workers):
    """GET every path, `workers` at a time. Returns [(status or 0, headers, seconds)] in order."""
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        return list(pool.map(lambda path: get_one(env, cookie, path), paths))


def boot_paths(table):
    with open(os.path.join(REAL, "tau", "index.html"), encoding="utf-8") as f:
        page = re.findall(r'(?:src|href)="(/[^"#?]*)"', f.read())
    boot = page + ["/item-pictures/map.json", "/row-pictures/map.json", "/skill-pictures/map.json", "/design/fonts/DuneRise.ttf", "/design/icons.svg",
                   "/design/grain.svg", "/maps/arrakeen.png"]
    return boot


class Load(unittest.TestCase):
    def setUp(self):
        self.table = hosted_static.Table.load(REAL)
        self.pictures = sorted(u for u, e in self.table.entries.items() if e.immutable and u.startswith("/item-pictures/"))
        self.rows = sorted(u for u, e in self.table.entries.items() if e.immutable and u.startswith("/row-pictures/"))

    def player(self, **kw):
        site = Site(self, vendor=REAL, **kw)
        self.assertEqual(site.a.get("/app.js")[0], 200)  # the table is built now, not during the test's first burst
        return site, "%s=%s" % (site.env.app.cookie_session, site.a.sid())

    def test_1_one_page_with_a_hundred_streams_open(self):
        site, cookie = self.player()
        paths = (boot_paths(self.table) + ["/portal/data/profile.json", "/portal/data/d1.json"] + self.pictures[:48])[:50] * 2
        self.assertEqual(len(paths), 100)
        results = fetch_all(site.env, cookie, paths, workers=100)
        counts = collections.Counter(s for s, _, _ in results)
        print("LOAD 1: %d requests at once, statuses %s, refused %d, most connections at one moment %d, slowest %.2f s" % (
            len(paths), dict(counts), site.env.server.refused, site.env.server.peak, max(t for _, _, t in results)))
        self.assertEqual(counts, {200: 100})
        self.assertEqual(site.env.server.refused, 0)
        self.assertNotIn("event=busy", site.env.logbuf.getvalue())

    def session(self, pace):
        """A whole session, `pace` static requests a second (on the server's clock, which the test moves), 6 at a time. Returns (statuses, env)."""
        site, cookie = self.player()
        env = site.env
        env.app.limiter.buckets.clear()
        sequence = (boot_paths(self.table) + ["/portal/data/profile.json", "/portal/data/d1.json"]
                    + self.pictures[:70] + ["/row-pictures/map.json"] + self.rows
                    + sorted(u for u in self.table.entries if u.startswith("/houses/"))[:5]
                    + sorted(u for u in self.table.entries if u.startswith("/lcc/art/houses/") or u.startswith("/lcc/art/"))[:5]
                    + ["/maps/arrakeen.png", "/maps/harko-village.png"])
        statuses = collections.Counter()
        for i in range(0, len(sequence), 6):
            chunk = sequence[i:i + 6]
            env.clock.now += len(chunk) / pace
            for status, _, _ in fetch_all(env, cookie, chunk, workers=6):
                statuses[status] += 1
        return sequence, statuses, site, cookie

    def test_2_a_whole_session_at_a_human_pace_is_served_in_full(self):
        sequence, statuses, site, cookie = self.session(pace=50)
        env = site.env
        data = sum(1 for p in sequence if p.startswith("/portal/data/"))
        print("LOAD 2: %d requests at 50 a second, statuses %s, refused %d, 'all' bucket left %.1f of 400" % (
            len(sequence), dict(statuses), env.server.refused, env.app.limiter.buckets[("all", "*")][0]))
        self.assertGreater(len(sequence), 800)
        self.assertEqual(statuses, {200: len(sequence)})
        self.assertEqual(env.server.refused, 0)
        buckets = env.app.limiter.buckets
        # the data route's buckets paid for the data requests only: 800 static requests at 50 a second, charged to "all" at 40 a second of
        # refill, would have drained it by more than 150
        reads = [v[0] for k, v in buckets.items() if k[0] == "read"]
        self.assertEqual(len(reads), 1)
        self.assertLessEqual(150 - reads[0], data)
        self.assertLessEqual(400 - buckets[("all", "*")][0], data)

    def test_2b_at_twice_the_pace_the_static_bucket_answers_429_and_the_data_route_is_untouched(self):
        sequence, statuses, site, cookie = self.session(pace=100)
        print("LOAD 2b: %d requests at 100 a second, statuses %s" % (len(sequence), dict(statuses)))
        self.assertGreater(statuses[429], 0)
        self.assertEqual(set(statuses), {200, 429})
        self.assertEqual(site.env.server.refused, 0)
        # no time passes: the data route is asked at the moment the static bucket is empty
        for path in ("/portal/data/profile.json", "/portal/data/d1.json"):
            self.assertEqual(site.a.get(path)[0], 200)

    def test_2c_several_players_opening_the_classic_page_in_the_same_seconds_all_get_every_file(self):
        """Issue 239: the classic page's 47 files used to be charged to the data route's buckets, so a few players opening the page together got "Too many
        requests" on a script file (a blank page). Now they are static requests: 20 players (each their own address), each booting the whole page and
        reading their data, all at once, are all answered 200."""
        players = int(os.environ.get("HOSTED_CLASSIC_PLAYERS", "20"))
        limits = dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0), post=(1000, 100.0), login_all=(1000, 100.0), callback_all=(1000, 100.0), anon=(1000, 100.0), player=(1000, 100.0), player_static=(1000, 100.0))
        site, cookie = self.player(limits=limits, app_kw=dict(forwarded_header="X-Forwarded-For"))
        env = site.env
        env.app.clock = env.app.limiter.clock = time.time
        env.app.limiter.buckets.clear()
        names = hosted_pilot.classic_names(hosted_pilot.PORTAL_DIR)
        boot = ["/portal/"] + ["/portal/" + n for n in names if n.startswith(("css/", "js/"))] + ["/portal/data/profile.json", "/portal/data/d1.json"]
        self.assertGreaterEqual(len(boot), 47)
        results = collections.defaultdict(list)
        lock = threading.Lock()

        def one_player(n):
            address = "203.0.%d.%d" % (n // 250, n % 250 + 1)
            got = [get_one(env, cookie, path, address)[0] for path in boot]
            with lock:
                results[n] = got
        threads = [threading.Thread(target=one_player, args=(n,), daemon=True) for n in range(players)]
        started = time.monotonic()
        for t in threads:
            t.start()
        for t in threads:
            t.join(120)
        counts = collections.Counter(s for got in results.values() for s in got)
        print("LOAD 2c: %d players each booting the classic page (%d requests), %d requests in %.1f s, statuses %s, refused %d" % (
            players, len(boot), players * len(boot), time.monotonic() - started, dict(counts), env.server.refused))
        self.assertEqual(len(results), players)
        self.assertEqual(counts, {200: players * len(boot)})
        self.assertEqual(env.server.refused, 0)
        buckets = env.app.limiter.buckets
        self.assertLessEqual(len([k for k in buckets if k[0] == "read"]), players)  # only each player's two data reads
        self.assertGreaterEqual(buckets[("all", "*")][0], 400 - 2 * players - 5)  # "all" paid for the data requests alone

    def test_3_static_hammering_cannot_starve_the_data_route(self):
        clients = int(os.environ.get("HOSTED_LOAD_CLIENTS", "48"))
        seconds = float(os.environ.get("HOSTED_LOAD_SECONDS", "3"))
        limits = dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0), post=(1000, 100.0), login_all=(1000, 100.0), callback_all=(1000, 100.0), anon=(1000, 100.0), player=(1000, 100.0), player_static=(1000, 100.0), static_all=(300, 100.0))
        site, cookie = self.player(limits=limits, app_kw=dict(forwarded_header="X-Forwarded-For"))
        env = site.env
        env.app.clock = env.app.limiter.clock = time.time  # real time: the buckets refill while the test runs
        env.app.limiter.buckets.clear()
        stop, lock = threading.Event(), threading.Lock()
        hammered = collections.Counter()
        big = ["/app.js", "/app.css", "/maps/arrakeen.png", "/item-pictures/map.json"] + self.pictures[:20]

        def hammer(n):
            mine, i = collections.Counter(), 0
            address = "203.0.%d.%d" % (n // 250, n % 250 + 1)
            while not stop.is_set():
                i += 1
                mine[get_one(env, cookie, big[(i + n) % len(big)], address)[0]] += 1
            with lock:
                hammered.update(mine)
        threads = [threading.Thread(target=hammer, args=(n,), daemon=True) for n in range(clients)]
        for t in threads:
            t.start()
        probes, end = [], time.monotonic() + seconds
        try:
            while time.monotonic() < end:
                for path in ("/portal/data/profile.json", "/portal/data/d1.json"):
                    probes.append(get_one(env, cookie, path, "192.0.2.77"))
                time.sleep(0.4)
        finally:
            stop.set()
            for t in threads:
                t.join(30)
        slowest = max(t for _, _, t in probes)
        print("LOAD 3: %d clients for %.0f s: static answers %s; %d data requests, statuses %s, slowest %.3f s, refused %d, most connections at one moment %d" % (
            clients, seconds, dict(hammered), len(probes), dict(collections.Counter(s for s, _, _ in probes)), slowest, env.server.refused, env.server.peak))
        self.assertGreater(hammered[429], 0, "the hammering did not even empty the shared static bucket: nothing was proved")
        self.assertGreater(hammered[200], 0)
        self.assertGreaterEqual(len(probes), 8)
        self.assertEqual({s for s, _, _ in probes}, {200})
        self.assertEqual({h.get("cache-control") for _, h, _ in probes}, {"no-store"})
        self.assertLess(slowest, 2.0)
        self.assertEqual(env.server.refused, 0)
        self.assertEqual(set(hammered) - {200, 429}, set(), "a static request got something other than a file or a 429")
        # the hammering did not spend the data route's buckets: "all" lost at most the data requests and the sign-in's few, plus refill
        self.assertGreaterEqual(env.app.limiter.buckets[("all", "*")][0], 400 - len(probes) - 5)
        self.assertLessEqual(len([k for k in env.app.limiter.buckets if k[0] == "read"]), 2)


if __name__ == "__main__":
    unittest.main()
