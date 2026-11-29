import base64, hashlib, os, shutil, ssl, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools")]

import console_api  # noqa: E402
from fake_console import KEY, FakeConsole  # noqa: E402
from console_api import Console, ConsoleError  # noqa: E402


class Fetch(unittest.TestCase):
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.waits = []

    def console(self, key=KEY):
        return Console(self.fake.url, key, sleep=self.waits.append)

    def test_feed_holds_only_my_bases_that_are_in_a_sietch(self):
        feed = console_api.fetch(self.console(), "Tester")
        player = feed["player"]
        self.assertEqual([(b["id"], b["name"], b["sietch"]) for b in player["bases"]],
                         [("5", "Example Base A", "Sietch Example"), ("6", "Unnamed base 6", "Sietch Sample")])
        self.assertEqual([b["id"] for b in player["skippedBases"]], ["7"])
        for leaked in ("SomeoneElse", "Neighbour", "'x'"):
            self.assertNotIn(leaked, repr(feed))

    def test_boxes_and_grades(self):
        storage = console_api.fetch(self.console(), "Tester")["player"]["storage"]
        self.assertFalse(storage["truncated"])
        self.assertEqual([(c["id"], c["name"], c["totalQuantity"]) for c in storage["containers"]],
                         [("987601", "Refined Out", 12), ("987602", "Storage Container", 0),
                          ("987603", "Storage Container", 1)])
        self.assertEqual([(r["containerId"], r["templateId"], r["qualityLevel"], r["quantity"], r["stackCount"])
                          for r in storage["items"]], [("987601", "Oil", 0, 12, 2), ("987603", "Blade", 3, 1, 1)])

    def test_only_get_requests_and_empty_boxes_are_not_opened(self):
        console_api.fetch(self.console(), "Tester")
        self.assertEqual({method for method, _ in self.fake.requests}, {"GET"})
        self.assertFalse([p for _, p in self.fake.requests if p.endswith("/containers/987602")])

    def test_without_grades_no_box_is_opened(self):
        feed = console_api.fetch(self.console(), "Tester", grades=False)
        self.assertFalse(feed["grades"])
        self.assertFalse([p for _, p in self.fake.requests if "/containers/" in p])
        self.assertEqual({r["qualityLevel"] for r in feed["player"]["storage"]["items"]}, {0})

    def test_sietch_names_are_optional(self):
        self.fake.override["/api/sietches/dimensions"] = (403, {"error": "missing scope"})
        feed = console_api.fetch(self.console(), "Tester", sietch_override={"2": "My Name"})
        self.assertEqual([b["sietch"] for b in feed["player"]["bases"]], ["Partition 1", "My Name"])
        self.assertIn("Sietches", feed["warnings"][0])

    def test_removed_box_is_left_out_and_reported(self):
        self.fake.override["/api/bases/6/containers/987603"] = (200, {"supported": True, "found": False,
                                                                      "inventories": []})
        feed = console_api.fetch(self.console(), "Tester")
        self.assertNotIn("987603", [c["id"] for c in feed["player"]["storage"]["containers"]])
        self.assertTrue(any("987603" in w for w in feed["warnings"]))

    def test_bad_answers_fail_the_whole_server(self):
        for path, answer in (("/api/bases/5/inventory", (500, {})), ("/api/bases/5/inventory", (200, {"x": 1})),
                             ("/api/bases/5/containers/987601", (200, {"supported": False})),
                             ("/api/bases", (403, {})), ("/api/bases", (302, {}, [("Location", "/elsewhere")]))):
            self.fake.override = {path: answer}
            self.fake.requests.clear()
            with self.assertRaises(ConsoleError):
                console_api.fetch(self.console(), "Tester")
            self.assertNotIn("/elsewhere", [p for _, p in self.fake.requests])

    def test_no_live_base_is_an_error(self):
        with self.assertRaisesRegex(ConsoleError, "no base"):
            console_api.fetch(self.console(), "Nobody")

    def test_waits_when_asked_to_slow_down(self):
        self.fake.limit_once = True
        console_api.fetch(self.console(), "Tester")
        self.assertEqual(self.waits, [3])

    def test_wrong_key_stops_at_once_and_is_not_repeated_back(self):
        with self.assertRaises(ConsoleError) as raised:
            console_api.fetch(self.console("dak_wrong_secret"), "Tester")
        self.assertIn("refused the key", str(raised.exception))
        self.assertNotIn("dak_wrong_secret", str(raised.exception))
        self.assertEqual(len(self.fake.requests), 1)


class Addresses(unittest.TestCase):
    def test_plain_http_only_to_this_machine_or_a_private_address(self):
        Console("http://127.0.0.1:1", KEY)
        Console("http://localhost:1", KEY)
        Console("http://example.com:1", KEY, allow_http=True)
        for url in ("http://example.com", "http://console.example.com:8088", "ftp://example.com",
                    "https://user:pw@127.0.0.1", "example.com"):
            with self.assertRaises(ConsoleError):
                Console(url, KEY)

    def test_pin_needs_https(self):
        with self.assertRaises(ConsoleError):
            Console("http://127.0.0.1:1", KEY, pin="sha256/abc")


@unittest.skipUnless(shutil.which("openssl"), "openssl not available")
class Pinned(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.mkdtemp()
        cls.cert, key = os.path.join(d, "cert.pem"), os.path.join(d, "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-keyout", key, "-out", cls.cert],
                       check=True, capture_output=True)
        public = subprocess.run(["openssl", "x509", "-in", cls.cert, "-noout", "-pubkey"],
                                check=True, capture_output=True, text=True).stdout
        der = base64.b64decode("".join(line for line in public.splitlines() if not line.startswith("-")))
        cls.pin = "sha256/" + base64.urlsafe_b64encode(hashlib.sha256(der).digest()).decode().rstrip("=")
        cls.fake = FakeConsole(cls.cert, key)
        cls.addClassCleanup(cls.fake.close)

    def setUp(self):
        self.fake.requests.clear()

    def test_pin_matches_openssl(self):
        with open(self.cert) as f:
            self.assertEqual(console_api.spki_pin(ssl.PEM_cert_to_DER_cert(f.read())), self.pin)
        feed = console_api.fetch(Console(self.fake.url, KEY, pin=self.pin), "Tester")
        self.assertEqual(len(feed["player"]["bases"]), 2)

    def test_wrong_pin_sends_nothing(self):
        with self.assertRaisesRegex(ConsoleError, "not sent"):
            console_api.fetch(Console(self.fake.url, KEY, pin="sha256/AAAA"), "Tester")
        self.assertEqual(self.fake.requests, [])

    def test_unknown_certificate_without_pin_sends_nothing(self):
        with self.assertRaisesRegex(ConsoleError, "could not reach"):
            console_api.fetch(Console(self.fake.url, KEY), "Tester")
        self.assertEqual(self.fake.requests, [])


class Keys(unittest.TestCase):
    def key_file(self, text):
        path = os.path.join(tempfile.mkdtemp(), "api.key")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_from_environment(self):
        os.environ["TEST_DUNE_KEY"] = KEY
        self.addCleanup(os.environ.pop, "TEST_DUNE_KEY")
        self.assertEqual(console_api.load_key("unused", "TEST_DUNE_KEY"), KEY)
        with self.assertRaises(ConsoleError):
            console_api.load_key("unused", "TEST_DUNE_KEY_NOT_SET")

    def test_plain_text_key_file_is_refused_without_echoing_it(self):
        with self.assertRaises(ConsoleError) as raised:
            console_api.load_key(self.key_file(KEY))
        self.assertNotIn(KEY, str(raised.exception))

    def test_missing_file(self):
        with self.assertRaisesRegex(ConsoleError, "does not exist"):
            console_api.load_key(os.path.join(tempfile.mkdtemp(), "api.key"))

    @unittest.skipUnless(os.name == "nt", "Windows encryption")
    def test_key_saved_by_windows_is_read(self):
        # the command the README gives, with a made-up key
        script = "ConvertTo-SecureString '%s' -AsPlainText -Force | ConvertFrom-SecureString" % KEY
        shell = shutil.which("pwsh") or shutil.which("powershell")
        out = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                             check=True, capture_output=True, text=True).stdout.strip()
        self.assertEqual(console_api.load_key(self.key_file("﻿" + out + "\n")), KEY)


if __name__ == "__main__":
    unittest.main()
