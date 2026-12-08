"""The test layer of the new portal page (issue 134), the parts that need no browser.

1. The rules of the network guard (tests/portal_guards.py), tried on planted lists of requests: each rule fires on the failure it exists for, and a clean list is clean.
2. The identifier and secret scan (rules: portal/tests/fixtures/scan-rules.json; the Node side is portal/tests/scan.test.mjs, which scans every adapter answer), tried on planted
   values and keys, and then run over every file the hosted server can serve for the new page: the vendored editor files and the shell's own eight, by value (the bytes of the
   pictures and the font too), and by key for the files that are data.
3. What the scripts that are served can ask the network for (docs/HOSTED-PORTAL-THREAT-MODEL.md section 11a, "a test that reads every vendored script for a request to anything but
   this server's GET routes"): every use of fetch, XMLHttpRequest, WebSocket, a beacon, a worker, a dynamic import, a form, a window open, and every web address in a served text file, counted per
   file against portal/tests/fixtures/script-network-inventory.json. A re-pin that brings one more has to change that file in the same pull request, so a human reads it.

The browser side (every request of every browser test, planted requests, a planted id in the data) is in tests/test_portal_shell_hosted.py and tests/test_portal_shell.py.
"""
import collections, json, os, re, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import hosted_static  # noqa: E402
from portal_guards import DATA_ROUTES, SHELL_SCRIPTS, audit  # noqa: E402
from portal_scan import PLANT, RULES, key_rule, plant, scan_bytes, scan_text, scan_value  # noqa: E402
from test_hosted_static import REAL  # noqa: E402

FIXTURES = os.path.join(ROOT, "portal", "tests", "fixtures")
ORIGIN = "http://127.0.0.1:9"
STATIC = {"/app.js", "/item-pictures/map.json", "/shell/adapter.js"}
PAGES = ("/new/",)


def problems(*requests):
    return audit(list(requests), ORIGIN, STATIC, PAGES)


class GuardRules(unittest.TestCase):
    def test_a_clean_boot_is_clean(self):
        got = problems(("GET", ORIGIN + "/new/"), ("GET", ORIGIN + "/shell/adapter.js"), ("GET", ORIGIN + "/app.js?v=3"), ("GET", ORIGIN + "/portal/data/profile.json"),
                       ("GET", ORIGIN + "/portal/data/d1.json"), ("GET", "data:image/png;base64,AAAA"))
        self.assertEqual(got, [])

    def test_PLANTED_each_rule_fires_on_the_failure_it_exists_for(self):
        planted = {
            "a write to this server": (("POST", ORIGIN + "/unlink"), "is a write"),
            "a write of another kind": (("DELETE", ORIGIN + "/app.js"), "is a write"),
            "another host": (("GET", "https://example.org/x.js"), "leaves this server"),
            "another port": (("GET", "http://127.0.0.1:10/new/"), "leaves this server"),
            "a host that only starts with ours": (("GET", ORIGIN + ".example.org/app.js"), "leaves this server"),
            "an /api/ read that reaches the network": (("GET", ORIGIN + "/api/player/summary"), "/api/ request reached the network"),
            "a file that is not in the manifest": (("GET", ORIGIN + "/not-in-the-manifest.js"), "is not in the manifest"),
            "the second dataset": (("GET", ORIGIN + "/portal/data/d2.json"), "data route the page may not read"),
            "a classic page's data": (("GET", ORIGIN + "/classic/data/d1.json"), "data route the page may not read"),
            "a query on a data route": (("GET", ORIGIN + "/portal/data/d1.json?x=1"), "carries a query"),
            "a case that is not the manifest's": (("GET", ORIGIN + "/App.js"), "is not in the manifest"),
            "a path with a dot segment": (("GET", ORIGIN + "/shell/../app.js"), "is not in the manifest"),
        }
        for what, (request, words) in planted.items():
            got = problems(request)
            self.assertTrue(any(words in p for p in got), "%s: %s" % (what, got))

    def test_a_write_to_a_data_route_or_an_api_path_is_reported_twice_over(self):
        got = problems(("POST", ORIGIN + "/api/player/factions"))
        self.assertEqual(len(got), 2, got)


class ScanRules(unittest.TestCase):
    def test_PLANTED_each_kind_of_value_is_found(self):
        cases = {"steam": PLANT["steam"], "17 digits": "8656119" + "0000000001", "handle": PLANT["handle"], "uuid": PLANT["uuid"], "hex": PLANT["hex"], "token": PLANT["token"],
                 "dak": PLANT["dak"], "windows path": PLANT["winPath"], "unix path": PLANT["unixPath"], "host": PLANT["host"], "lan": PLANT["lan"], "mail": PLANT["mail"],
                 "bearer": "Bearer " + "abcdEFGH0123" * 2, "private key": "-----BEGIN " + "RSA PRIVATE KEY-----", "assigned": 'token: "' + "q" * 20 + '"',
                 "cookie": "sid=" + "x" * 20, "file url": "file" + ":///x", "loopback": "http://127.0.0.1:1/", "token run": "Ab1" + "Cd2Ef3Gh4" * 5}
        for what, text in cases.items():
            self.assertTrue(scan_text(text), "%s is not found: %s" % (what, text))

    def test_PLANTED_each_spelling_of_a_key_is_found_and_the_keys_the_answers_use_are_not(self):
        for k in ("platformId", "platform_id", "Platform-ID", "PLATFORM ID", "funcomId", "FlsId", "account_id", "controllerId", "playerStateId", "actor_id", "partition_id", "dbId",
                  "row_id", "player_id", "ids", "identity", "steam_id", "email", "token", "accessToken", "csrf_token", "clientSecret", "password", "api_key", "Authorization",
                  "cookie", "session_id", "sid"):
            self.assertTrue(key_rule(k), k)
        for k in ("id", "base_id", "inventory_id", "term_id", "reigning_faction_id", "house_name", "location", "x", "name", "rows", "maxSlots", "stacks"):
            self.assertIsNone(key_rule(k), k)

    def test_PLANTED_the_walk_finds_a_key_and_a_value_at_any_depth_and_in_a_key_and_a_number(self):
        found = scan_value({"a": [{"b": {"platform_id": 1}}], "c": {"name": "x " + PLANT["token"]}, PLANT["steam"]: 1, "n": int(PLANT["steam"])})
        where = sorted(f[0] for f in found)
        self.assertIn("$.a[0].b.platform_id", where)
        self.assertIn("$.c.name", where)
        self.assertTrue(any("(the key)" in w for w in where))
        self.assertIn("$.n", where)
        for f in found:
            self.assertLessEqual(len(f[2]), 24)  # a failure message never prints a whole secret

    def test_what_the_answers_legitimately_carry_is_not_a_finding(self):
        self.assertEqual(scan_value({"observedAt": 1764900000, "quantity": 4000, "name": "Stillsuit Body (grade 3)", "id": 12, "base_id": 2, "version": "1.6.0.1", "big": 4294967296,
                                     "text": "Only the recipes this character knows are listed (40 of 40)."}), [])

    def test_the_python_and_the_node_side_read_the_same_rules(self):
        self.assertEqual(RULES["schema"], 1)
        self.assertGreaterEqual(len(RULES["values"]), 15)
        with open(os.path.join(FIXTURES, "scan-rules.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), RULES)

    def test_PLANTED_a_dataset_with_ids_everywhere_is_found_by_the_walk(self):
        data = {"player": {"overview": {"characterName": "Aaa"}, "rows": [{"item": "Literjon", "stacks": 3}]}}
        self.assertEqual(scan_value(data), [])
        found = scan_value(plant(data))
        self.assertGreaterEqual(len(found), 3 * 13)  # three objects, thirteen planted fields each (the walk finds each by key, by value or both)


# ---- the files the server can serve for the new page

MAPS = ("/item-pictures/map.json", "/row-pictures/map.json")
PUBLIC_COMMITS = {"/notices/tau-HOSTED-NOTICES.txt": ("ca618636c97afe717a9c69a2317b6bb8b1e62af4",)}  # the one commit id a served file holds; any other 32-digit hex run in it is still a finding
TEXT_TYPES = (".js", ".html", ".css", ".json", ".svg", ".txt", ".md")
CODE_TYPES = (".js", ".html")


def summarize(found):
    """One line: the findings grouped by file and rule, with a count and the first (cut) sample, so a failure says what and where without a wall of text."""
    groups = collections.OrderedDict()
    for f in found:
        where, rule, sample = f[0], f[1], f[2]
        n, first = groups.get((where, rule), (0, sample))
        groups[(where, rule)] = (n + 1, first)
    return " | ".join("%s: %s x%d, e.g. %r" % (k[0], k[1], n, first) for k, (n, first) in list(groups.items())[:25]) + (" | ... %d groups" % len(groups) if len(groups) > 25 else "")


def served():
    """(url, bytes) for every file of the table: the vendored files, the shell's eight, the 30 empty answers (which have no bytes to scan) and the 96 reward aliases (item pictures under another address)."""
    table = hosted_static.Table.load(REAL)
    out = [(u, e.body) for u, e in sorted(table.entries.items())] + [(u, e.body) for u, e in sorted(table.shell.items())] + [(u, e.body) for u, e in sorted(table.neutral.items())] + [(u, e.body) for u, e in sorted(table.aliases.items())]
    return out


PAGES = ("/new/", "/new/notices")  # the shell page and the Notices page: read as text by the scan, like a file with an extension


def is_text(url):
    return url.endswith(TEXT_TYPES) or url in PAGES  # the shell's two pages have no extension in their address but are text


class ServedFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = served()

    def test_the_scan_covers_every_file_the_server_can_serve(self):
        urls = [u for u, _ in self.files]
        self.assertGreater(len(urls), 2200)
        for u in SHELL_SCRIPTS + PAGES + tuple(hosted_static.ALL_NEUTRAL[:2]):
            self.assertIn(u, urls)
        self.assertEqual(len(urls), len(set(urls)))
        self.assertEqual(len(self.files), len(hosted_static.Table.load(REAL)))

    def test_no_served_file_holds_an_identifier_a_secret_a_local_path_or_an_internal_host(self):
        found = []
        for url, body in self.files:
            if is_text(url):
                text = body.decode("utf-8", errors="replace")
                for commit in PUBLIC_COMMITS.get(url, ()):  # the licence texts name the commit of a public repository whose notice they reproduce: 40 hex digits, a commit id and not a token
                    self.assertIn(commit, text, url)
                    text = text.replace(commit, "<commit id>")
                found.extend((url, rule, sample) for rule, sample in scan_text(text) if not (url in MAPS and rule.startswith("mixed-case token")))  # a long CamelCase item name is not a token
            else:  # a picture or a font: the rules that make sense for bytes (a path or a name written into the metadata of a picture is the usual leak)
                found.extend((url, rule, sample) for rule, sample in scan_bytes(body))
        self.assertFalse(found, "FINDINGS " + summarize(found))

    def test_no_served_data_file_has_an_identity_or_a_secret_key(self):
        found = []
        data = 0
        # the pictures' maps are keyed by the game's item names under "ids": names, not accounts (an item called EventRaiderToken is a game item); nothing else in them is excused
        item_names = lambda url, w, rule: url in MAPS and w.startswith("$.ids") and (rule in ("identity key", "secret key") or rule.startswith("mixed-case token"))
        for url, body in self.files:
            if url.endswith(".json"):
                data += 1
                found.extend((url + " " + w, rule, sample) for w, rule, sample in scan_value(json.loads(body.decode("utf-8"))) if not item_names(url, w, rule))
        self.assertGreater(data, 0)
        self.assertFalse(found, "FINDINGS " + summarize(found))

    def test_the_identity_names_the_vendored_code_mentions_are_the_ones_pinned_and_no_more(self):
        """The editor's own page code names its identity fields (it draws them in a panel the read-only page never draws, and it reads a player id for the Landsraad), and the
        stand-in names them to remove them. The vendored code is the pinned commit's, never edited here; a re-pin that names one more has to be read by a human, so the names are
        counted per file and compared with the fixture."""
        seen = collections.defaultdict(collections.Counter)
        for url, body in self.files:
            if url.endswith(CODE_TYPES) and not url.startswith("/shell/") and url != "/new/":  # the shell's own files change with every adapter group; what they send out is what the answer scans cover
                for word in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", body.decode("utf-8", errors="replace")):
                    if key_rule(word) == "identity key":
                        seen[url][word] += 1
        actual = {u: dict(sorted(c.items())) for u, c in sorted(seen.items())}
        with open(os.path.join(FIXTURES, "script-identity-names.json"), encoding="utf-8") as f:
            pinned = json.load(f)["files"]
        self.assertTrue(actual == pinned, "the served code names other identity fields than the pinned list; read the diff, then update portal/tests/fixtures/script-identity-names.json. ACTUAL " + json.dumps(actual, sort_keys=True))

    def test_PLANTED_a_file_with_a_leak_in_it_is_found_by_the_same_scan(self):
        for text in ("var a = '%s';" % PLANT["winPath"].replace("\\", "\\\\"), "// from %s" % PLANT["host"], "fetch('http://%s/x')" % PLANT["lan"], "%s" % PLANT["steam"]):
            self.assertTrue(scan_text(text), text)
        png = b"\x89PNG\r\n\x1a\n" + b"tEXtSoftware\x00" + PLANT["winPath"].encode() + b"\x00\x00"
        self.assertTrue(scan_bytes(png))  # a path in a picture's metadata
        self.assertFalse(scan_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4))  # random bytes are not a finding


# ---- what the served scripts can ask the network for

KINDS = {
    "fetch": r"\bfetch\s*\(",
    "XMLHttpRequest": r"XMLHttpRequest",
    "WebSocket": r"\bWebSocket\b",
    "EventSource": r"\bEventSource\b",
    "sendBeacon": r"sendBeacon",
    "importScripts": r"importScripts",
    "Worker": r"\bnew\s+(Shared)?Worker\b|serviceWorker",
    "dynamic import": r"\bimport\s*\(",
    "window.open": r"window\.open\s*\(|\bopen\s*\(\s*['\"]http",
    "location change": r"\blocation\s*(\.\s*(assign|replace|href)\b\s*[=(]|\s*=[^=])",
    "form": r"<form\b|\.submit\s*\(",
    "non-GET method": r"method\s*:\s*['\"](?!GET\b)[A-Za-z]+['\"]",
    "storage": r"\b(local|session)Storage\b|document\.cookie|indexedDB",
}
URL = re.compile(r"https?://[A-Za-z0-9._~:-]+")


def inventory():
    kinds, hosts = {}, {}
    for url, body in served():
        if not url.endswith(CODE_TYPES + (".svg", ".css")):
            continue
        text = body.decode("utf-8", errors="replace")
        row = {k: len(re.findall(rx, text)) for k, rx in KINDS.items()}
        row = {k: n for k, n in row.items() if n}
        if row:
            kinds[url] = row
        for host in sorted({m.group(0).split("//", 1)[1].split(":")[0] if m.group(0).count(":") > 1 else m.group(0).split("//", 1)[1] for m in URL.finditer(text)}):
            hosts.setdefault(host, []).append(url)
    return {"kinds": kinds, "hosts": hosts}


class ScriptNetwork(unittest.TestCase):
    def test_what_the_served_scripts_can_ask_the_network_for_is_the_pinned_inventory(self):
        actual = inventory()
        with open(os.path.join(FIXTURES, "script-network-inventory.json"), encoding="utf-8") as f:
            pinned = json.load(f)
        self.assertTrue(actual == {"kinds": pinned["kinds"], "hosts": pinned["hosts"]},
                         "a served script can reach the network in a way the inventory does not list; read the diff of the scripts, then update portal/tests/fixtures/script-network-inventory.json. ACTUAL " + json.dumps(actual, sort_keys=True))

    def test_the_inventory_allows_no_write_no_socket_no_beacon_no_worker_and_no_outside_address_that_the_page_loads(self):
        actual = inventory()
        for url, row in actual["kinds"].items():
            for kind in ("XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "importScripts", "Worker", "dynamic import", "window.open", "form", "non-GET method"):
                self.assertNotIn(kind, row, "%s uses %s" % (url, kind))
        for host, urls in actual["hosts"].items():
            self.assertIn(host, ("www.w3.org",), "%s names %s" % (urls, host))  # only an XML namespace, which is a name and not an address the page loads

    def test_PLANTED_the_inventory_counts_what_is_planted_in_a_script(self):
        text = "fetch('/x'); new WebSocket('wss://x'); navigator.sendBeacon('/y'); x = {method: 'POST'}; window.open('http://a.example/')"
        got = {k: len(re.findall(rx, text)) for k, rx in KINDS.items()}
        for k in ("fetch", "WebSocket", "sendBeacon", "non-GET method", "window.open"):
            self.assertEqual(got[k], 1, k)
        self.assertEqual(URL.findall(text), ["http://a.example"])


if __name__ == "__main__":
    unittest.main()
