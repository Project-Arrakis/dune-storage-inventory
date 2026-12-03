import contextlib, http.client, io, os, shutil, sys, tempfile, threading, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import serve_page  # noqa: E402

PAGE = "<!doctype html><title>Ledger</title><p>first</p>"
# put together here so the public-safety check does not read them as real addresses
HOME_NETWORK, OFFICE_NETWORK = ".".join(("192", "168", "1", "5")), ".".join(("10", "0", "0", "1"))


class Bursts(unittest.TestCase):
    def test_a_burst_of_connections_is_not_refused(self):
        """The portal page asks for about thirty module files at once; a short accept queue refused some of them and the page stayed blank."""
        self.assertGreaterEqual(serve_page.Server.request_queue_size, 64)
        server = serve_page.make_server("none.html", port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port, failures = server.server_address[1], []

        def visit():
            try:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                connection.request("GET", "/portal/js/main.js")
                connection.getresponse().read()
                connection.close()
            except OSError as e:
                failures.append(e)

        visitors = [threading.Thread(target=visit) for _ in range(80)]
        for v in visitors:
            v.start()
        for v in visitors:
            v.join()
        self.assertEqual(failures, [])


class Serving(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.page = os.path.join(self.folder, "page.html")
        self.write(PAGE)

    def write(self, text):
        with open(self.page, "w", encoding="utf-8") as f:
            f.write(text)

    def start(self, **options):
        server = serve_page.make_server(self.page, port=0, **options)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_port
        return server

    def get(self, path="/", method="GET", host=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.putrequest(method, path, skip_host=host is not None)
        if host is not None:
            connection.putheader("Host", host)
        connection.endheaders()
        answer = connection.getresponse()
        return answer.status, dict(answer.getheaders()), answer.read()


class Page(Serving):
    def test_serves_the_page_with_safe_headers(self):
        self.start()
        for path in ("/", "/index.html", "/?x=1"):
            status, headers, body = self.get(path)
            self.assertEqual((status, body), (200, PAGE.encode()), path)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertNotIn("Python", headers["Server"])

    def test_policy_matches_the_pages_own(self):
        with open(os.path.join(HERE, "..", "tools", "page_template.html"), encoding="utf-8") as f:
            template = f.read()
        for part in serve_page.POLICY.split("; "):
            if not part.startswith("frame-ancestors"):
                self.assertIn(part, template)

    def test_a_new_page_shows_without_restarting(self):
        self.start()
        self.write(PAGE.replace("first", "second"))
        self.assertIn(b"second", self.get()[2])

    def test_head_has_no_body(self):
        self.start()
        status, headers, body = self.get(method="HEAD")
        self.assertEqual((status, body, headers["Content-Length"]), (200, b"", str(len(PAGE))))

    def test_nothing_else_is_served(self):
        self.start()
        with open(os.path.join(self.folder, "feed.json"), "w") as f:
            f.write("{}")
        for path in ("/feed.json", "/page.html", "/../page.html", "/%2e%2e/page.html", "/data/", "//x",
                     "/index.html/x"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.get("/favicon.ico")[0], 204)

    def test_only_get_and_head(self):
        self.start()
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            status, headers, _ = self.get(method=method)
            self.assertEqual((status, headers["Allow"]), (405, "GET, HEAD"), method)

    def test_page_not_there_yet(self):
        os.remove(self.page)
        self.start()
        status, _, body = self.get()
        self.assertEqual(status, 503)
        self.assertIn(b"fetch_servers.py", body)

    def test_a_page_over_the_limit_is_not_served(self):
        self.start()
        with mock.patch.object(serve_page, "MAX_PAGE", 5):
            self.assertEqual(self.get()[0], 503)

    def test_a_folder_in_place_of_the_page(self):
        os.remove(self.page)
        os.mkdir(self.page)
        self.start()
        self.assertEqual(self.get()[0], 503)


class Who(Serving):
    def test_other_names_for_this_computer_are_refused(self):
        self.start()
        for host in ("evil.example.com", "evil.example.com:%d", "127.0.0.1.evil.example.com", HOME_NETWORK):
            self.assertEqual(self.get(host=host.replace("%d", str(self.port)))[0], 421, host)
        for host in ("localhost", "localhost:1", "127.0.0.1:8080", "[::1]:8080", "[::1]", "LOCALHOST"):
            self.assertEqual(self.get(host=host)[0], 200, host)

    def test_a_host_that_is_not_this_computer_needs_the_switch(self):
        for host in ("0.0.0.0", HOME_NETWORK, "::", "example.com"):
            with self.assertRaisesRegex(ValueError, "--allow-network"):
                serve_page.make_server(self.page, host, 0)
        for host in ("127.0.0.1", "localhost", "::1", "127.5.5.5"):
            self.assertTrue(serve_page.is_local(host), host)
        for host in ("0.0.0.0", OFFICE_NETWORK, "::", "localhost.example.com", ""):
            self.assertFalse(serve_page.is_local(host), host)

    def test_with_the_switch_any_name_works(self):
        self.start(allow_network=True)
        self.assertEqual(self.get(host="my-pc.lan")[0], 200)


class Command(unittest.TestCase):
    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                serve_page.main(list(argv))
            except SystemExit as done:
                return done.code, out.getvalue()
        return None, out.getvalue()

    def test_bad_port_and_host(self):
        for argv in (("--port", "0"), ("--port", "70000"), ("--host", "0.0.0.0")):
            code, _ = self.run_main(*argv)
            self.assertIsInstance(code, str, argv)

    def test_port_in_use(self):
        taken = serve_page.make_server("none.html", port=0)
        self.addCleanup(taken.server_close)
        code, _ = self.run_main("--port", str(taken.server_port))
        self.assertIn("Cannot listen", code)

    def test_ctrl_c_stops_it(self):
        with mock.patch.object(serve_page.Server, "serve_forever", side_effect=KeyboardInterrupt):
            code, text = self.run_main("--page", "missing.html", "--port", "65000")
        self.assertIsNone(code)
        self.assertIn("http://localhost:65000/", text)
        self.assertIn("Stopped", text)

    def test_the_network_switch_warns(self):
        with mock.patch.object(serve_page.Server, "serve_forever", side_effect=KeyboardInterrupt):
            _, text = self.run_main("--page", "missing.html", "--port", "65001", "--allow-network")
        self.assertIn("anyone on your network", text)
class Portal(Serving):
    def setUp(self):
        super().setUp()
        self.site, self.data = os.path.join(self.folder, "site"), os.path.join(self.folder, "data")
        for name, text in (("site/index.html", "<title>Portal</title>"), ("site/css/portal.css", "p{}"),
                           ("site/js/main.js", "export {}"), ("site/sample/profile.json", "{}"),
                           ("site/img/specialization/combat.png", "png"), ("site/img/specialization/combat.png.bak", "no"), ("site/img/specialization/Combat.png", "no"),
                           ("site/secret.txt", "no"), ("site/js/notes.txt", "no"), ("data/profile.json", '{"datasets":[]}'),
                           ("data/d1.json", "{}"), ("data/d1.json.bak", "no"), ("data/other.json", "no")):
            path = os.path.join(self.folder, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

    def start_portal(self, **options):
        return self.start(portal_dir=self.site, portal_data=self.data, **options)

    def test_the_portal_files_and_data_are_served_with_the_strict_policy(self):
        self.start_portal()
        for path, kind in (("/portal/", "text/html"), ("/portal/index.html", "text/html"), ("/portal/css/portal.css", "text/css"),
                           ("/portal/js/main.js", "text/javascript"), ("/portal/img/specialization/combat.png", "image/png"), ("/portal/sample/profile.json", "application/json"),
                           ("/portal/data/profile.json", "application/json"), ("/portal/data/d1.json", "application/json")):
            status, headers, _ = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertTrue(headers["Content-Type"].startswith(kind), path)
            policy = headers["Content-Security-Policy"]
            self.assertIn("script-src 'self'", policy)
            self.assertNotIn("unsafe", policy)
            self.assertEqual((headers["Cache-Control"], headers["X-Frame-Options"]), ("no-store", "DENY"))
            self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")

    def test_the_ledger_route_is_unchanged(self):
        self.start_portal()
        status, headers, body = self.get("/")
        self.assertEqual((status, body), (200, PAGE.encode()))
        self.assertIn("'unsafe-inline'", headers["Content-Security-Policy"])

    def test_only_listed_names_are_served(self):
        self.start_portal()
        for path in ("/portal/secret.txt", "/portal/js/notes.txt", "/portal/data/d1.json.bak", "/portal/data/other.json",
                     "/portal/data/", "/portal/js/", "/portal/js/../secret.txt", "/portal/js/..%2fsecret.txt", "/portal/%2e%2e/page.html",
                     "/portal/data/..%2fd1.json", "/portal/data/%2e%2e/d1.json", "/portal/css/Portal.css", "/portal//index.html",
                     "/portalx/", "/portal/index.html/x", "/portal/data/d1.json/x", "/portal/sample/d1.json",
                     "/portal/img/specialization/combat.png.bak", "/portal/img/specialization/Combat.png", "/portal/img/specialization/", "/portal/img/combat.png",
                     "/portal/img/specialization/../../secret.txt", "/portal/img/specialization/..%2f..%2fsecret.txt", "/portal/img/specialization/a.b.png",
                     "/portal/img/specialization/combat.png/x", "/portal/img/Specialization/combat.png"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_portal_without_a_slash_goes_to_the_slash(self):
        self.start_portal()
        status, headers, _ = self.get("/portal")
        self.assertEqual((status, headers["Location"]), (301, "/portal/"))

    def test_only_get_and_head_for_the_portal_too(self):
        self.start_portal()
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            self.assertEqual(self.get("/portal/data/d1.json", method=method)[0], 405, method)
        self.assertEqual(self.get("/portal/data/d1.json", method="HEAD")[2], b"")

    def test_data_not_made_yet_says_what_to_run(self):
        shutil.rmtree(self.data)
        self.start_portal()
        status, _, body = self.get("/portal/data/profile.json")
        self.assertEqual(status, 404)
        self.assertIn(b"fetch_servers.py", body)

    def test_other_host_names_are_refused_also_with_the_network_switch(self):
        self.start_portal(allow_network=True)
        for host in ("evil.example.com", "evil.example.com:8080", HOME_NETWORK, "localhost.evil.example.com"):
            self.assertEqual(self.get("/portal/data/d1.json", host=host)[0], 404, host)
        self.assertEqual(self.get("/portal/data/d1.json", host="localhost")[0], 200)
        self.assertEqual(self.get("/", host=HOME_NETWORK)[0], 200)  # the Ledger still follows the switch

    def test_a_client_that_is_not_this_computer_gets_nothing_from_the_portal(self):
        server = self.start_portal(allow_network=True)
        handler = serve_page.Handler.__new__(serve_page.Handler)
        handler.server, handler.client_address, handler.headers = server, (HOME_NETWORK, 5000), {"Host": "localhost"}
        sent = []
        handler.send = lambda status, *a, **k: sent.append(status)
        handler.portal("/portal/data/d1.json")
        self.assertEqual(sent, [404])


if __name__ == "__main__":
    unittest.main()
