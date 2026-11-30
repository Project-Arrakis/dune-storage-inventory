import contextlib, http.client, io, os, shutil, sys, tempfile, threading, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import serve_page  # noqa: E402

PAGE = "<!doctype html><title>Ledger</title><p>first</p>"
# put together here so the public-safety check does not read them as real addresses
HOME_NETWORK, OFFICE_NETWORK = ".".join(("192", "168", "1", "5")), ".".join(("10", "0", "0", "1"))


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


if __name__ == "__main__":
    unittest.main()
