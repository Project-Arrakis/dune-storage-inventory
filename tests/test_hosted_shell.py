"""The shell page, its Notices page and its five scripts behind the real hosted server (tools/hosted_static.py, tools/hosted_pilot.py), over real sockets.

The page is at /new/ and the scripts are at /shell/<name>: one fixed table pinned by portal/shell/MANIFEST.json, in the same table as the vendored
files and behind the same switch. These tests cover the table, the headers, the 404 for every other name, the switch, the session, the rate buckets
and what happens when a pinned file is not what the manifest says. The browser run against this same server is tests/test_portal_shell_hosted.py.
Steam's answer is a stub; nothing here reaches the internet.
"""
import hashlib, io, json, os, re, shutil, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import hosted_pilot, hosted_static  # noqa: E402
from test_hosted_pilot import Browser, Env, STEAM_A  # noqa: E402
from test_hosted_static import CSP, HASHED, REVALIDATE, REAL, SYNTHETIC, Site, switch, write_tree  # noqa: E402

SHELL = os.path.join(ROOT, "portal", "shell")
FILES = {"index.html": "/new/", "readonly.js": "/shell/readonly.js", "standin.js": "/shell/standin.js", "adapter.js": "/shell/adapter.js",
         "source.js": "/shell/source.js", "livemap-stub.js": "/shell/livemap-stub.js", "shell.css": "/shell/shell.css",
         "notices.html": "/new/notices"}
URLS = sorted(FILES.values())


def read(name):
    with open(os.path.join(SHELL, name), "rb") as f:
        return f.read()


def copy_shell(test):
    folder = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, folder, True)
    for name in list(FILES) + ["MANIFEST.json"]:
        shutil.copy(os.path.join(SHELL, name), os.path.join(folder, name))
    return folder


class ShellTable(unittest.TestCase):
    def test_the_manifest_names_exactly_the_eight_files_and_each_matches_its_hash(self):
        with open(os.path.join(SHELL, "MANIFEST.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        self.assertEqual(manifest["schema"], 1)
        self.assertEqual(sorted(r["path"] for r in manifest["files"]), sorted(FILES))
        for row in manifest["files"]:
            body = read(row["path"])
            self.assertEqual((row["size"], row["sha256"]), (len(body), hashlib.sha256(body).hexdigest()), row["path"])
        self.assertEqual(sorted(os.listdir(SHELL)), sorted(list(FILES) + ["MANIFEST.json"]))  # nothing else is in the folder

    def test_the_table_holds_the_page_and_the_scripts_at_their_fixed_addresses_and_nothing_else_under_shell(self):
        table = hosted_static.Table.load(REAL)
        self.assertEqual(sorted(table.shell), URLS)
        for name, url in FILES.items():
            entry = table.get(url)
            self.assertEqual((entry.body, entry.sha256), (read(name), hashlib.sha256(read(name)).hexdigest()), url)
            self.assertEqual(entry.cache, REVALIDATE)
            self.assertFalse(entry.immutable)
        self.assertEqual(table.get("/new/").content_type, "text/html; charset=utf-8")
        for url in URLS[1:]:
            want = "text/javascript; charset=utf-8" if url.endswith(".js") else "text/css; charset=utf-8" if url.endswith(".css") else "text/html; charset=utf-8"
            self.assertEqual(table.get(url).content_type, want)
        self.assertEqual(len(table), len(table.entries) + 8 + len(hosted_static.ALL_NEUTRAL) + len(hosted_static.REWARD_ADDRESSES))  # the shell's eight (the page, five scripts, the style sheet and the Notices page, issue 186), the category pictures' 28 empty answers (issue 142), the two standards' (issue 149) and the 96 reward addresses (aliases of item pictures, issue 212)
        self.assertEqual([u for u in table.entries if u.startswith(("/shell", "/new"))], [])  # the vendored files never use these addresses
        for url in table.shell:
            self.assertFalse(hosted_static.reserved(url), url)
            self.assertNotIn(url, ("/", "/login", "/auth/callback", "/logout", "/logout-all", "/unlink"))
            self.assertFalse(url.startswith(("/portal", "/classic", "/api", "/assets")), url)

    def test_the_page_loads_neither_file_of_the_skin_studio_and_nothing_of_the_table_names_one_for_the_theme_menu(self):
        """Issue 321: the studio's dialog speaks in the editor's name and keeps named profiles in the browser, which the notices do not list. The theme menu only
        offers it where its script ran first, so the page names neither its script nor its style (the vendored files themselves stay as they are)."""
        page = read("index.html").decode("utf-8")
        self.assertNotIn("skin-studio", page)
        self.assertNotIn("studio", page.lower())
        self.assertIn('<script src="/theme-menu.js"></script>', page)  # the menu itself is still there
        self.assertIn('<script src="/skin-boot.js"></script>', page)  # and the saved look is still applied

    def test_the_scripts_are_the_ones_the_page_names_in_the_order_it_names_them(self):
        page = read("index.html").decode("utf-8")
        named = re.findall(r'src="(/shell/[^"]+)"', page)
        self.assertEqual(named, ["/shell/" + n for n in ("readonly.js", "standin.js", "adapter.js", "source.js", "livemap-stub.js")])
        table = hosted_static.Table.load(REAL)
        for url in named:
            self.assertIsNotNone(table.get(url), url)

    def test_a_vendored_file_may_not_take_an_address_under_shell(self):
        t = hosted_static.Table()
        for url in ("/shell/x.js", "/shell/readonly.js", "/shell/a/b.js"):
            with self.assertRaises(ValueError, msg=url):
                t.add(url, b"x", ".js")
        with tempfile.TemporaryDirectory() as folder:
            write_tree(folder, {"tau/app.js": b"x", "tau/shell/readonly.js": b"evil"})
            with self.assertRaises(ValueError):
                hosted_static.Table.load(folder)  # a vendored folder that would shadow a shell script builds no table
        with self.assertRaises(ValueError):
            hosted_static.Table().add_shell("MANIFEST.json", b"x")  # only the eight
        with self.assertRaises(ValueError):
            hosted_static.Table().add_shell("../app.js", b"x")

    def test_a_shell_that_is_not_what_the_manifest_says_builds_no_table_at_all(self):
        def table_refused(change):
            folder = copy_shell(self)
            change(folder)
            with self.assertRaises(ValueError):
                hosted_static.Table.load(REAL, shell_dir=folder)

        def edit(name, data):
            def run(folder):
                with open(os.path.join(folder, name), "wb") as f:
                    f.write(data)
            return run

        def manifest(change):
            def run(folder):
                path = os.path.join(folder, "MANIFEST.json")
                with open(path, encoding="utf-8") as f:
                    m = json.load(f)
                change(m)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(m, f)
            return run
        table_refused(edit("adapter.js", read("adapter.js") + b"\n"))  # one byte more
        table_refused(edit("source.js", read("source.js").replace(b"same-origin", b"omit", 1)))  # same size is not needed: other bytes
        table_refused(edit("index.html", read("index.html") + b" "))
        table_refused(lambda d: os.remove(os.path.join(d, "standin.js")))  # in the manifest, not on disk
        table_refused(lambda d: os.remove(os.path.join(d, "notices.html")))  # the Notices page too
        table_refused(lambda d: os.remove(os.path.join(d, "MANIFEST.json")))
        table_refused(edit("MANIFEST.json", b"not json"))
        table_refused(edit("MANIFEST.json", b"[]"))
        table_refused(manifest(lambda m: m.update(schema=2)))
        table_refused(manifest(lambda m: m["files"].pop()))  # one row short
        table_refused(manifest(lambda m: m["files"].append(dict(m["files"][0], path="extra.js"))))  # a ninth
        table_refused(manifest(lambda m: m["files"][0].update(path="../app.js")))
        table_refused(manifest(lambda m: m["files"][0].update(path="MANIFEST.json")))
        table_refused(manifest(lambda m: m["files"][0].update(sha256="0" * 64)))
        table_refused(manifest(lambda m: m["files"][0].update(sha256="ABC")))
        table_refused(manifest(lambda m: m["files"][0].update(size="1")))
        table_refused(manifest(lambda m: m["files"][1].update(path=m["files"][0]["path"])))  # one file twice, another missing
        table_refused(manifest(lambda m: m["files"].__setitem__(0, "adapter.js")))

    def test_a_shell_file_that_is_a_link_out_of_the_folder_is_refused(self):
        if not hasattr(os, "symlink"):
            self.skipTest("no symbolic links here")
        folder = copy_shell(self)
        with tempfile.TemporaryDirectory() as outside:
            target = os.path.join(outside, "adapter.js")
            with open(target, "wb") as f:
                f.write(read("adapter.js"))  # the same bytes: only the place is wrong
            os.remove(os.path.join(folder, "adapter.js"))
            try:
                os.symlink(target, os.path.join(folder, "adapter.js"))
            except OSError:
                self.skipTest("cannot make a symbolic link here")
            with self.assertRaises(ValueError):
                hosted_static.Table.load(REAL, shell_dir=folder)

    def test_the_shell_can_be_left_out_of_a_table_made_for_another_purpose(self):
        self.assertEqual(hosted_static.Table.load(REAL, shell_dir=None).shell, {})


class ShellAnswers(unittest.TestCase):
    def check_headers(self, headers, where):
        self.assertEqual(headers["x-content-type-options"], "nosniff", where)
        self.assertEqual(headers["content-security-policy"], hosted_static.STATIC_POLICY, where)
        for part in CSP.split("; "):
            self.assertIn(part, headers["content-security-policy"].split("; "), where)
        self.assertIn("frame-ancestors 'none'", headers["content-security-policy"], where)
        self.assertEqual(headers["cache-control"], REVALIDATE, where)
        self.assertEqual(headers["vary"], "Cookie", where)
        self.assertEqual(headers["cross-origin-resource-policy"], "same-origin", where)
        self.assertNotIn("set-cookie", headers, where)

    def test_the_page_and_each_script_answer_with_the_right_type_and_headers(self):
        site = Site(self)
        for name, url in FILES.items():
            status, headers, body = site.a.get(url)
            self.assertEqual(status, 200, url)
            self.assertEqual(body, read(name), url)
            self.assertEqual(headers["content-type"], {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}[os.path.splitext(name)[1]], url)
            self.assertEqual(headers["etag"], '"%s"' % hashlib.sha256(body).hexdigest(), url)
            self.assertEqual(headers["content-length"], str(len(body)), url)
            self.check_headers(headers, url)

    def test_a_repeat_with_the_etag_is_a_304_with_every_header_and_no_body_and_another_tag_is_a_200(self):
        site = Site(self)
        for url in URLS:
            _, first, body = site.a.get(url)
            for value in (first["etag"], "W/" + first["etag"], "*", '"x", ' + first["etag"]):
                status, headers, again = site.a.get(url, headers={"If-None-Match": value})
                self.assertEqual((status, again), (304, b""), (url, value))
                self.check_headers(headers, url)
                self.assertEqual(headers["etag"], first["etag"])
            status, _, again = site.a.get(url, headers={"If-None-Match": '"nope"'})
            self.assertEqual((status, again), (200, body), url)

    def test_every_other_name_under_shell_and_near_the_page_is_404_and_serves_nothing(self):
        site = Site(self)
        others = ["/shell", "/shell/", "/shell//", "/shell/index.html", "/shell/MANIFEST.json", "/shell/standin.js/", "/shell/Standin.js",
                  "/shell/READONLY.JS", "/shell/readonly.js.map", "/shell/readonly.jsx", "/shell/extra.js", "/shell/../app.js", "/shell/./readonly.js",
                  "/shell/%72eadonly.js", "/shell/%2e%2e/app.js", "/shell/a/readonly.js", "/shell//readonly.js", "/shell/readonly.js%00",
                  "/shell/readonly.js;x", "/shell/readonly.js%20", "/shell/%C3%A9.js", "/new", "/new/index.html", "/new//", "/new/x", "/new/shell/readonly.js",
                  "/NEW/", "/New/", "/%6eew/", "/new%2f", "/new/%2e", "/new/.", "/new/notices/", "/new/Notices", "/new/NOTICES", "/new/notices.html", "/new/notices%2f", "/new/%6eotices", "/shell/notices.html"]
        for url in others:
            for headers in ({}, {"If-None-Match": "*"}):
                status, h, body = site.a.get(url, headers=headers)
                self.assertEqual(status, 404, url)
                self.assertEqual(h["cache-control"], "no-store", url)
                for name in FILES:
                    self.assertNotIn(read(name)[:60], body, url)
        for method in ("POST", "PUT", "DELETE", "PATCH"):  # nothing under it takes a write
            for url in URLS:
                self.assertIn(site.a.request(method, url, b"x=1", {"Content-Type": "application/x-www-form-urlencoded"})[0], (403, 404, 405), (method, url))
        status, _, body = site.a.get("/shell/")
        self.assertEqual(status, 404)  # no directory listing
        self.assertNotIn(b"readonly.js", body)

    def test_the_page_is_not_served_when_the_switch_is_off_and_comes_back_when_it_is_on(self):
        site = Site(self, on=False)
        env = site.env

        def answers():
            return [site.a.get(u)[0] for u in URLS]
        off = [503 if u == "/new/" else 404 for u in URLS]  # issue 256: the entry address says "temporarily off" to a signed-in player; every other name is the plain 404
        self.assertEqual(answers(), off)  # no file
        self.assertIsNone(env.app.vendored)
        switch(env, "on\n")
        self.assertEqual(answers(), [200] * len(URLS))
        switch(env, "off\n")
        self.assertEqual(answers(), off)
        for text in ("ON", "yes", "1", "", "on please", "x" * 1000, b"\xff\xfe"):
            switch(env, text)
            self.assertEqual(answers(), off, repr(text))
        switch(env, "on")
        self.assertEqual(answers(), [200] * len(URLS))
        switch(env, None)
        self.assertEqual(answers(), off)
        for url in URLS:  # off: not even a conditional answer
            self.assertEqual(site.a.get(url, headers={"If-None-Match": "*"})[0], 503 if url == "/new/" else 404)

    def test_a_signed_out_request_gets_neither_the_page_nor_the_data(self):
        site = Site(self)
        env = site.env
        visitor = Browser(env)
        nothing = visitor.get("/not-in-the-table.js")
        self.assertEqual(site.a.get("/portal/data/d1.json")[0], 200)
        for url in URLS:
            status, headers, body = visitor.get(url)
            if url == "/new/":  # issue 256: the entry address only: a small page with the sign-in link, and nothing of the page
                self.assertEqual(status, 403, url)
                self.assertIn(b'href="/login"', body)
                self.assertNotIn(read("index.html")[:60], body)
                for other in ("shell/", "readonly.js", "adapter.js", "vendor", "portal/", "app.js"):
                    self.assertNotIn(other.encode(), body, other)  # no file is named
            else:
                self.assertEqual((status, body), (404, nothing[2]), url)  # the same answer as for a name that is not there
            self.assertEqual(headers["cache-control"], "no-store", url)
            self.assertNotIn("etag", headers, url)
            self.assertEqual(visitor.get(url, headers={"If-None-Match": "*"})[0], 403 if url == "/new/" else 404, url)  # never a 304
            self.assertEqual(visitor.get(url, headers={"If-None-Match": site.a.get(url)[1]["etag"]})[0], 403 if url == "/new/" else 404, url)
        for url in ("/portal/data/profile.json", "/portal/data/d1.json", "/portal/data/d2.json", "/classic/data/profile.json", "/classic/data/d1.json"):
            status, headers, body = visitor.get(url)
            self.assertEqual(status, 404, url)
            self.assertNotIn(b"Char", body)
        # signed in, then signed out again: the page goes with the session
        self.assertEqual(site.a.get("/new/")[0], 200)
        site.a.post("/logout")
        for url in URLS:
            self.assertEqual(site.a.get(url)[0], 403 if url == "/new/" else 404, url)
        self.assertEqual(site.a.get("/portal/data/d1.json")[0], 404)

    def test_the_entry_address_explains_itself_to_a_visitor_with_no_session_and_says_nothing_about_files(self):
        """Issue 256: /new/ and only /new/ answers a visitor with no session (or an expired one) with a small page and the sign-in link."""
        site = Site(self)
        env = site.env
        nothing = Browser(env).get("/not-in-the-table.js")
        pages = []
        for state in ("on", "off", None):  # the same page whatever the switch says: a visitor learns nothing about it
            switch(env, state)
            visitor = Browser(env)
            for path in ("/new/", "/new/?c=2", "/new/?x=" + "a" * 20):
                status, headers, body = visitor.get(path)
                self.assertEqual(status, 403, (state, path))
                self.assertIn(b'<a class="btn" href="/login">Sign in with Steam</a>', body)
                self.assertIn(b"signed in", body)
                self.assertEqual(headers["cache-control"], "no-store")
                self.assertEqual(headers["x-content-type-options"], "nosniff")
                self.assertIn("default-src 'none'", headers["content-security-policy"])
                self.assertIn("form-action 'none'", headers["content-security-policy"])
                self.assertNotIn("etag", headers)
                self.assertNotIn("set-cookie", headers)
                pages.append(body)
            status, headers, body = visitor.request("HEAD", "/new/")[:3]
            self.assertEqual((status, body), (403, b""))
            self.assertEqual(visitor.get("/new/", headers={"If-None-Match": "*"})[0], 403)
        self.assertEqual(len(set(pages)), 1)
        text = pages[0].decode()
        own = re.sub(r"/assets/[a-z.]+(\?v=[0-9a-f]{12})?", "", text)  # the look of every page of the server (the same files the sign-in home loads)
        for word in ("/shell/", "/portal/", "/classic/", "readonly.js", "adapter.js", "manifest", "switch", "vendor", "temporarily off", "app.js"):
            self.assertNotIn(word, own, word)
        # every other address is the plain 404 it was, with the switch on, off or missing: nothing about files is revealed
        for state in ("on", "off", None):
            switch(env, state)
            visitor = Browser(env)
            for url in URLS[1:] + ["/new", "/new/x", "/new//", "/new/index.html", "/NEW/", "/shell/", "/shell", "/app.js", "/page.html", HASHED, "/design/fonts/Face.ttf",
                                   "/new/%2e", "/%6eew/"]:
                status, headers, body = visitor.get(url)
                self.assertEqual((status, body), (404, nothing[2]), (state, url))
                self.assertEqual(visitor.get(url, headers={"If-None-Match": "*"})[0], 404, (state, url))
            for method in ("POST", "PUT", "DELETE"):  # the entry address takes no write
                self.assertIn(visitor.request(method, "/new/", b"x=1", {"Content-Type": "application/x-www-form-urlencoded"})[0], (403, 404, 405), method)
        # a session that ran out is a visitor with no session
        switch(env, "on\n")
        self.assertEqual(site.a.get("/new/")[0], 200)
        env.clock.now += hosted_pilot.ABSOLUTE_EXPIRY + 60
        status, _, body = site.a.get("/new/")
        self.assertEqual((status, body), (403, pages[0]))
        for line in env.logbuf.getvalue().strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
            self.assertNotIn("/new", line)
            self.assertNotIn("/shell", line)

    def test_a_signed_in_player_is_told_the_new_page_is_temporarily_off_while_the_switch_is_off(self):
        site = Site(self, on=False)
        env = site.env
        for state in (None, "off\n", "on please", b"\xff"):
            switch(env, state)
            status, headers, body = site.a.get("/new/")
            self.assertEqual(status, 503, repr(state))
            self.assertEqual(headers["retry-after"], "300")
            self.assertEqual(headers["cache-control"], "no-store")
            self.assertIn(b"temporarily off", body)
            self.assertIn(b'href="/"', body)  # a way back to the home page
            self.assertNotIn(b"/login", body)  # signed in already
            self.assertNotIn(b"/shell/", body)
            self.assertEqual(site.a.get("/shell/readonly.js")[0], 404)  # and no other file is hinted at
        self.assertIn("err=SwitchOff", env.logbuf.getvalue())
        switch(env, "on\n")
        self.assertEqual(site.a.get("/new/")[0], 200)
        # a table that cannot be built is off too
        with open(os.path.join(site.vendor, "tau", "app.js"), "wb") as f:
            f.write(b"tampered")
        switch(env, "off\n")
        switch(env, "on\n")
        status, _, body = site.a.get("/new/")
        self.assertEqual(status, 503)
        self.assertIn(b"temporarily off", body)
        self.assertNotIn(b"app.js", body)

    def test_the_entry_address_pages_use_the_static_buckets_and_not_the_data_routes(self):
        limits = dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0), post=(1000, 100.0), login_all=(1000, 100.0), callback_all=(1000, 100.0), player=(1000, 100.0), player_static=(1000, 100.0), anon=(5, 0.0001), static_all=(1000, 0.0001))
        site = Site(self, limits=limits, on=False)
        env = site.env
        env.app.limiter.buckets.clear()
        before = {k: v[0] for k, v in env.app.limiter.buckets.items()}
        visitor = Browser(env)
        codes = [visitor.get("/new/")[0] for _ in range(8)]
        self.assertEqual(codes[:5], [403] * 5)
        self.assertEqual(set(codes[5:]), {429})  # the same static limit as the page itself
        self.assertEqual([k for k in env.app.limiter.buckets if k[0] in ("read", "all")], [k for k in before if k[0] in ("read", "all")])
        self.assertEqual(site.a.get("/portal/data/d1.json")[0], 200)

    def test_a_player_with_no_linked_data_still_gets_the_page_and_no_data(self):
        # the page is the same for every signed-in reader; what is drawn comes only from the reader's own data route
        env = Env(self, players=(("Aaa", 1, STEAM_A),), links=[], app_kw=dict(vendor_dir=REAL))
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        switch(env, "on\n")
        self.assertEqual(a.get("/new/")[0], 200)
        self.assertEqual(a.get("/portal/data/profile.json")[0], 404)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 404)

    def test_the_data_route_the_shell_reads_is_as_it_was(self):
        site = Site(self)
        for state in ("on", None):
            switch(site.env, state)
            status, headers, body = site.a.get("/portal/data/profile.json")
            self.assertEqual(status, 200)
            self.assertEqual(headers["cache-control"], "no-store")
            self.assertEqual(headers["content-type"], "application/json")
            profile = json.loads(body)
            self.assertEqual([d["file"] for d in profile["datasets"]], ["d1.json"])
            status, headers, body = site.a.get("/portal/data/d1.json")
            self.assertEqual((status, headers["cache-control"]), (200, "no-store"))
            self.assertIn(b"CharAaa", body)
            self.assertEqual(site.a.get("/portal/data/d2.json")[0], 404)  # a position past the end is not yours

    def test_shell_requests_charge_the_static_buckets_and_neither_read_nor_all(self):
        site = Site(self)
        env, a = site.env, site.a
        for _ in range(3):
            a.get("/portal/data/d1.json")
        before = {k: v[0] for k, v in env.app.limiter.buckets.items()}
        for _ in range(20):
            for url in URLS:
                a.get(url)
            Browser(env).get("/new/")  # a visitor too
        after = {k: v[0] for k, v in env.app.limiter.buckets.items()}
        self.assertEqual(env.app.limiter.buckets[("static_all", "*")][0], hosted_pilot.DEFAULT_LIMITS["static_all"][0] - 20 * len(URLS))  # the signed-in reader's files only
        self.assertEqual(env.app.limiter.buckets[("anon_all", "*")][0], hosted_pilot.DEFAULT_LIMITS["anon_all"][0] - 20)  # the visitor's 20 pages: the anonymous budget, never the signed-in one
        self.assertEqual(before[("all", "*")], after[("all", "*")])
        self.assertEqual([k for k in after if k[0] == "read" and after[k] != before.get(k)], [])

    def test_the_static_bucket_refuses_shell_requests_with_429_and_the_data_route_answers(self):
        limits = dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0), post=(1000, 100.0), login_all=(1000, 100.0), callback_all=(1000, 100.0), anon=(1000, 100.0), player=(1000, 100.0), player_static=(1000, 100.0),
                      static=(5, 0.0001), static_all=(1000, 0.0001))
        site = Site(self, limits=limits)
        codes = [site.a.get("/new/")[0] for _ in range(8)]
        self.assertEqual(codes[:5], [200] * 5)
        self.assertEqual(set(codes[5:]), {429})
        self.assertEqual(site.a.get("/portal/data/d1.json")[0], 200)

    def test_when_every_place_for_a_static_file_is_taken_the_shell_waits_and_the_data_still_answers(self):
        site = Site(self)
        app = site.env.app
        app.static_cap = 0
        status, headers, _ = site.a.get("/shell/standin.js")
        self.assertEqual((status, headers.get("retry-after")), (503, "1"))
        self.assertEqual(site.a.get("/portal/data/d1.json")[0], 200)

    def test_a_pinned_file_that_changes_while_the_switch_is_on_is_not_served_after_the_next_switch_change(self):
        # the table is built when the switch goes on, from bytes read then: a file edited on disk afterwards changes nothing until the
        # operator flips the switch, and then a file that no longer matches the manifest builds no table: nothing is served
        shell = copy_shell(self)
        site = Site(self, app_kw=dict(shell_dir=shell))
        env = site.env
        first = site.a.get("/shell/adapter.js")[2]
        self.assertEqual(first, read("adapter.js"))
        with open(os.path.join(shell, "adapter.js"), "ab") as f:
            f.write(b"\n// planted")
        self.assertEqual(site.a.get("/shell/adapter.js")[2], first)  # the table in memory is the one that was checked
        switch(env, "off\n")
        switch(env, "on\n")
        for url in URLS + ["/app.js"]:
            self.assertEqual(site.a.get(url)[0], 503 if url == "/new/" else 404, url)  # fail closed: the vendored files go too (the entry address says "temporarily off")
        self.assertIsNone(env.app.vendored)
        self.assertIn("err=TableRefused", env.logbuf.getvalue())
        for line in env.logbuf.getvalue().strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
            self.assertNotIn("adapter", line)

    def test_a_server_that_starts_with_the_switch_on_and_a_wrong_shell_starts_with_the_new_routes_off(self):
        shell = copy_shell(self)
        with open(os.path.join(shell, "source.js"), "ab") as f:
            f.write(b"\n// planted")
        with tempfile.TemporaryDirectory() as work:
            for name, content in (("revoked.json", '{"revoked": []}'), ("links.json", '{"links": []}'), ("sw", "on\n")):
                with open(os.path.join(work, name), "w", encoding="utf-8") as f:
                    f.write(content)
            os.mkdir(os.path.join(work, "datasets"))
            args = (os.path.join(work, "datasets"), os.path.join(work, "links.json"), os.path.join(work, "revoked.json"))
            log = io.StringIO()
            server = hosted_pilot.make_server(*args, port=0, shell_dir=shell, switch_file=os.path.join(work, "sw"), log=hosted_pilot.Log(log))  # no refusal to start
            self.addCleanup(server.server_close)
            self.assertIsNone(server.app.vendored)
            self.assertIn("source.js", server.app.vendored_failure)  # for the start-up FLAG line only
            self.assertEqual(log.getvalue().count("event=vendored status=500"), 1)
            self.assertIn("err=TableRefused", log.getvalue())
            self.assertNotIn("source.js", log.getvalue())
            with open(os.path.join(work, "sw"), "w", encoding="utf-8") as f:
                f.write("off")  # the same folder with the switch off starts too: it is not looked at
            server2 = hosted_pilot.make_server(*args, port=0, shell_dir=shell, switch_file=os.path.join(work, "sw"))
            self.addCleanup(server2.server_close)
            self.assertIsNone(server2.app.vendored)
            self.assertIsNone(server2.app.vendored_failure)

    def test_the_synthetic_vendor_tree_does_not_change_what_the_shell_is(self):
        site = Site(self)  # a vendor tree made for the test; the shell is still the real one
        self.assertEqual(site.a.get("/new/")[2], read("index.html"))
        self.assertEqual(site.a.get("/app.js")[2], SYNTHETIC["tau/app.js"])


if __name__ == "__main__":
    unittest.main()
